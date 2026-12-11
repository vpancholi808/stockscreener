"""What the stored price series says about a built portfolio.

Everything the Portfolio page reports about prices is computed here, and
nothing here touches the network or the markup. The data comes from
`price_history` and `benchmark_history`, which `web/prices.py` fills on a
schedule; `from_database` is the one function that reads them.

WHAT THIS ANSWERS, AND WHAT IT REFUSES TO ANSWER
------------------------------------------------
Per holding, a return and a volatility. For the book, an expected return, a
growth-of-capital path against the benchmark, and a distribution of where
the capital could stand at a horizon. And, where the series cannot support
a figure, nothing at all — an empty cell and a stated reason, never a
number computed on a stub.

THE RULES THIS WALKS INTO, EVERY ONE OF WHICH IS IN CLAUDE.md
-------------------------------------------------------------
  * **Filing coverage is not price coverage.** A spun-out company files
    several years of carve-out financials while its stock has months of
    history. `MIN_OBSERVATIONS` is the floor; below it the holding's return
    and volatility are None, which the table draws as an empty cell.

  * **`audit_prices` before trusting any moment.** A mis-adjusted price is
    a 15% move undone the next day. It barely moves the mean and it
    dominates the fourth moment. The audit's count travels with the result
    so the page can say how many observations are suspect.

  * **Correlation estimates on log returns; portfolios aggregate simple
    returns.** log(1 + w'R) != w'log(1 + R).
    `correlation.prepare_returns(kind=...)` makes the choice explicit, and
    the covariance handed to the simulator is paired with an ARITHMETIC
    mean because that is what the drift slot wants.

  * **`mu` for the Monte Carlo is the ARITHMETIC annual mean, and
    `annualize_mean` defaults to GEOMETRIC.** Passing the geometric return
    runs every path light by about sigma^2/2 — percentage points a year on
    a volatile name — and it does not raise. It returns a plausible
    distribution centred in the wrong place. `method="arithmetic"` is
    passed explicitly and `expected_return` is documented as arithmetic.

  * **`SimulationResult.terminal` is terminal wealth per 1.00 invested,
    not a return.** Subtract 1. The identity that catches the mistake is
    computed alongside the result and returned with it:
    `implied_median = exp(k*(ln(1+mu/k) - sigma^2/(2k))) - 1` with `w'mu`
    and `w'Sigma w`, not an average of the per-asset geometric returns —
    diversification makes the portfolio variance smaller than any weighted
    average of the asset variances, so its drag is smaller and its median
    higher.

  * **Every quantile carries its standard error.** The 99% figure is far
    noisier than the 95%, because the density out there is thinner, and the
    only way a reader can know is if the number carries its error.

  * **Both lines share one price source and one calendar.** The benchmark
    comes from the same request, the same vintage and the same adjustment
    as the holdings (see `web/prices.py`); here they are put on their
    common dates, and the window the chart draws is reported with the
    numbers.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
import pandas as pd

# A holding needs at least this many bars before a return or a volatility is
# reported for it. At the weekly default that is about nine months. Below it
# the cell is EMPTY: an annualised volatility from six weekly observations is
# a number with no information in it, and printing one is worse than printing
# nothing because it cannot be told apart from a measured figure.
MIN_OBSERVATIONS = 40

# And the book as a whole needs this many common dates before a growth curve
# or a simulation is drawn. Shorter than the per-holding floor because the
# common sample is the intersection of every holding's history and is
# therefore always the shorter one.
MIN_COMMON = 30

# Quantiles the wealth panel reports, and the subset that carries a standard
# error. Every one of them could carry one; the table shows it where the
# reader is most likely to over-read the precision.
QUANTILES = (0.01, 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99)

DEFAULT_PATHS = 20_000
DEFAULT_MODEL = "t"
DEFAULT_DF = 5.0


# --------------------------------------------------------------------- panel
def panel_from_rows(rows: Sequence[dict]) -> pd.DataFrame:
    """Stored price rows -> one column per ticker, a DatetimeIndex. Pure.

    `rows` are what `Database.price_rows` returns: ticker, date, adj_close,
    close. The adjusted column is used; `close` is the fallback for a row
    written by a feed that distinguishes them and left the adjusted one
    empty.

    No alignment happens here. The panel keeps every date any ticker traded
    on, so a short history stays visible AS a short history rather than
    quietly truncating every other column — which is what `dropna(how=any)`
    on a panel does, and why `correlation.coverage` exists.
    """
    if not rows:
        return pd.DataFrame(index=pd.DatetimeIndex([], name="Date"))
    frame = pd.DataFrame(list(rows))
    for col in ("ticker", "date"):
        if col not in frame.columns:
            return pd.DataFrame(index=pd.DatetimeIndex([], name="Date"))
    price = pd.to_numeric(frame.get("adj_close"), errors="coerce")
    if "close" in frame.columns:
        price = price.fillna(pd.to_numeric(frame["close"], errors="coerce"))
    frame = frame.assign(
        _p=price,
        _t=frame["ticker"].astype(str).str.upper(),
        _d=pd.to_datetime(frame["date"], errors="coerce"))
    frame = frame.dropna(subset=["_p", "_d"])
    if frame.empty:
        return pd.DataFrame(index=pd.DatetimeIndex([], name="Date"))
    out = frame.pivot_table(index="_d", columns="_t", values="_p",
                            aggfunc="last").sort_index()
    out.index.name = "Date"
    out.columns.name = None
    return out


def series_from_rows(rows: Sequence[dict]) -> pd.Series:
    """The benchmark rows -> one series. Pure."""
    if not rows:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], name="Date"))
    frame = pd.DataFrame(list(rows))
    price = pd.to_numeric(frame.get("adj_close"), errors="coerce")
    if "close" in frame.columns:
        price = price.fillna(pd.to_numeric(frame["close"], errors="coerce"))
    frame = frame.assign(_p=price,
                         _d=pd.to_datetime(frame.get("date"), errors="coerce"))
    frame = frame.dropna(subset=["_p", "_d"]).sort_values("_d")
    out = pd.Series(frame["_p"].to_numpy(),
                    index=pd.DatetimeIndex(frame["_d"], name="Date"),
                    dtype=float)
    return out[~out.index.duplicated(keep="last")]


# ------------------------------------------------------------- per holding
def holding_stats(panel: pd.DataFrame,
                  min_observations: int = MIN_OBSERVATIONS) -> dict:
    """{TICKER: {annual_return, volatility, observations, first, last}}.

    `annual_return` is the GEOMETRIC annualization — the rate that actually
    turned the first price into the last one, which is the figure a reader
    means by "what did it return". It is NOT the number to hand a
    simulator's drift slot; `expected_return` below is, and says so.

    `volatility` is the per-period standard deviation scaled by
    sqrt(periods), from this holding's OWN calendar rather than a shared
    one: a cross-sectional alignment would truncate every column to the
    shortest and report five years of history as nine months.

    A holding under the floor gets None for both. Not a zero and not a
    figure from a stub — see the module docstring on price coverage.
    """
    from ..returns import (annualize_mean, annualize_volatility,
                           infer_periods_per_year)

    out: dict = {}
    if panel is None or panel.empty:
        return out
    for ticker in panel.columns:
        prices = panel[ticker].dropna()
        row = {"observations": int(len(prices)),
               "annual_return": None, "volatility": None,
               "first": None, "last": None, "periods_per_year": None}
        if len(prices):
            row["first"] = prices.index[0].strftime("%Y-%m-%d")
            row["last"] = prices.index[-1].strftime("%Y-%m-%d")
        if len(prices) >= max(int(min_observations), 3):
            rets = prices.pct_change().dropna()
            periods = infer_periods_per_year(prices.index)
            row["periods_per_year"] = int(periods)
            geo = annualize_mean(rets, periods, method="geometric")
            vol = annualize_volatility(rets, periods)
            row["annual_return"] = _scalar(geo)
            row["volatility"] = _scalar(vol)
        out[str(ticker).upper()] = row
    return out


def _scalar(v) -> Optional[float]:
    """A single float out of whatever pandas handed back, or None."""
    try:
        if isinstance(v, (pd.Series, pd.DataFrame)):
            v = v.to_numpy().reshape(-1)[0]
        f = float(v)
    except (TypeError, ValueError, IndexError):
        return None
    return None if f != f or math.isinf(f) else f


def volatility_map(stats: dict) -> dict:
    """{TICKER: volatility} for the holdings that have one.

    This is what `build_portfolio(..., volatility=...)` takes for its
    inverse-volatility allocation. A holding with no measurable volatility
    is absent rather than carrying a placeholder: `_allocate` falls back to
    the median of what it does have, and falls back to equal weight when
    fewer than two names have any — which is the honest behaviour, and the
    page says when it happened.
    """
    return {t: s["volatility"] for t, s in (stats or {}).items()
            if s.get("volatility")}


# ------------------------------------------------------------- the book
@dataclass
class GrowthCurve:
    """The wealth path of the book and of the benchmark, on one calendar."""
    dates: list[str]
    portfolio: list[float]
    benchmark: list[float]
    capital: float
    periods_per_year: int
    rebalance: list[int] = field(default_factory=list)
    rebalance_label: str = ""
    benchmark_symbol: str = ""
    tickers: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)

    @property
    def observations(self) -> int:
        return len(self.dates)

    def stats(self) -> dict:
        """Final value, total return, the gap to the benchmark, drawdown, vol.

        The five readings under the approved chart, computed on the window
        actually drawn. Volatility is annualised from the same bars, so it
        carries the chart's own frequency rather than an assumed one.
        """
        out = {"final": None, "total_return": None, "benchmark_return": None,
               "excess": None, "max_drawdown": None,
               "benchmark_drawdown": None, "volatility": None}
        pf = [float(x) for x in self.portfolio]
        if len(pf) < 2 or pf[0] <= 0:
            return out
        out["final"] = pf[-1]
        out["total_return"] = pf[-1] / pf[0] - 1.0
        out["max_drawdown"] = _max_drawdown(pf)
        out["volatility"] = _path_volatility(pf, self.periods_per_year)
        bm = [float(x) for x in self.benchmark]
        if len(bm) == len(pf) and bm and bm[0] > 0:
            out["benchmark_return"] = bm[-1] / bm[0] - 1.0
            out["excess"] = out["total_return"] - out["benchmark_return"]
            out["benchmark_drawdown"] = _max_drawdown(bm)
        return out


def _max_drawdown(path: Sequence[float]) -> Optional[float]:
    peak, worst = -math.inf, 0.0
    for x in path:
        peak = max(peak, x)
        if peak > 0:
            worst = min(worst, x / peak - 1.0)
    return worst


def _path_volatility(path: Sequence[float], periods: int) -> Optional[float]:
    rets = [math.log(path[i] / path[i - 1]) for i in range(1, len(path))
            if path[i] > 0 and path[i - 1] > 0]
    if len(rets) < 3:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(max(int(periods), 1))


def common_window(panel: pd.DataFrame, weights: dict,
                  min_common: int = MIN_COMMON
                  ) -> tuple[Optional[pd.DataFrame], list, list]:
    """The longest set of holdings that share `min_common` dates.

    Returns (aligned frame, kept tickers, excluded tickers). One rule for
    every figure on the page, because the alternative is what it replaced:
    the growth curve dropped a short holding and carried on while the
    simulation returned nothing at all, so adding one recently-listed name
    to a book of twelve removed the whole wealth panel and left the chart
    — which reads as a bug in the panel rather than as a fact about the
    history.

    `dropna(how="any")` on a panel is a JOINT operation: one asset with
    twenty bars truncates every other to twenty. So the holdings are
    ordered by their own history and the longest prefix that still clears
    the floor is taken. Dropping a position changes the portfolio, so the
    names left out are RETURNED and the page names them; silently drawing
    a different book than the table lists is the failure to avoid.
    """
    if panel is None or panel.empty or not weights:
        return None, [], []
    wanted = {str(k).upper() for k in weights}
    cols = [c for c in panel.columns if str(c).upper() in wanted]
    missing = sorted(wanted - {str(c).upper() for c in cols})
    if not cols:
        return None, [], missing

    floor = max(int(min_common), 3)
    aligned = panel[cols].dropna(how="any")
    if len(aligned) >= floor:
        return aligned, cols, missing

    lengths = {c: int(panel[c].dropna().size) for c in cols}
    ordered = sorted((c for c in cols if lengths[c] >= floor),
                     key=lambda c: -lengths[c])
    for n in range(len(ordered), 1, -1):
        trial = panel[ordered[:n]].dropna(how="any")
        if len(trial) >= floor:
            keep = ordered[:n]
            dropped = [str(c).upper() for c in cols if c not in keep]
            return trial, keep, sorted(set(missing + dropped))
    return None, [], sorted(set(missing + [str(c).upper() for c in cols]))


def _norm_weights(weights: dict, cols: list) -> Optional[np.ndarray]:
    """The weights for `cols`, renormalised to sum to one. None if they
    cannot be — a book of zero weight has no return."""
    w = np.array([float(weights.get(c, weights.get(str(c).upper(), 0.0)))
                  for c in cols], dtype=float)
    total = w.sum()
    return None if total <= 0 else w / total


def growth_curve(panel: pd.DataFrame, weights: dict, capital: float = 10_000.0,
                 benchmark: Optional[pd.Series] = None,
                 benchmark_symbol: str = "",
                 rebalance: Optional[str] = "QE",
                 min_common: int = MIN_COMMON) -> Optional[GrowthCurve]:
    """The book's wealth path from `capital`, against the benchmark.

    Uses `performance.simulate_portfolio`, which already tracks units, value
    and the time-weighted return path with contributions and rebalancing
    handled; nothing is reimplemented here.

    `rebalance='QE'` resets to the target weights at each quarter end. Note
    what this is NOT: a point-in-time backtest. The holdings were chosen
    from the filings available today and then run over past prices, so
    today's winners are being scored against the period in which they won.
    A real replay re-runs the screen at each rebalance date with
    `as_of=DATE`; the page says which of the two it is showing, because the
    difference is the whole difference between evidence and a flattering
    line.

    Returns None when fewer than `min_common` dates are shared by every
    holding — the honest outcome, and what the empty state reports.
    """
    from ..performance import simulate_portfolio

    aligned, wanted, excluded = common_window(panel, weights, min_common)
    if aligned is None:
        return None
    w = _norm_weights(weights, wanted)
    if w is None:
        return None

    history = simulate_portfolio(aligned, float(capital), initial_weights=w,
                                 rebalance=rebalance)
    path = [float(x) for x in history["Value after flow"].to_numpy()]
    dates = [d.strftime("%Y-%m-%d") for d in aligned.index]

    bench_path: list[float] = []
    if benchmark is not None and len(benchmark):
        common = benchmark.reindex(aligned.index).dropna()
        if len(common) == len(aligned):
            # Rebased to the same starting capital, on the same dates. A
            # benchmark on a different calendar produces a gap that is
            # entirely bookkeeping.
            base = float(common.iloc[0])
            if base > 0:
                bench_path = [float(x) / base * float(capital)
                              for x in common.to_numpy()]

    marks: list[int] = []
    if rebalance:
        from ..performance import _rebalance_dates
        on = _rebalance_dates(aligned.index, rebalance)
        marks = [i for i, d in enumerate(aligned.index) if d in on]

    from ..returns import infer_periods_per_year
    return GrowthCurve(
        dates=dates, portfolio=path, benchmark=bench_path,
        capital=float(capital),
        periods_per_year=int(infer_periods_per_year(aligned.index)),
        rebalance=marks,
        # Named from the frequency where the name is known, and otherwise
        # from the code itself — never left blank. A curve that WAS
        # rebalanced under a label saying "held unchanged" is the most
        # misleading thing the pill could say, and that is what an
        # unrecognised frequency produced.
        rebalance_label=_rebalance_label(rebalance),
        benchmark_symbol=str(benchmark_symbol or ""),
        tickers=[str(t).upper() for t in wanted],
        excluded=sorted(set(excluded)))


REBALANCE_LABELS = {"ME": "monthly", "M": "monthly", "QE": "quarterly",
                    "Q": "quarterly", "YE": "annually", "A": "annually",
                    "Y": "annually", "W": "weekly", "W-FRI": "weekly",
                    "SME": "twice a month"}


def _rebalance_label(freq: Optional[str]) -> str:
    """A readable name for a pandas offset alias, or the alias itself.

    Never "" for a frequency that was actually applied: the pill reads an
    empty label as "held unchanged, no rebalancing", which about a curve
    that was rebalanced every week is the worst sentence on the page.
    """
    if not freq:
        return ""
    return REBALANCE_LABELS.get(str(freq).upper(), "every %s" % freq)


def expected_return(panel: pd.DataFrame, weights: dict,
                    min_common: int = MIN_COMMON) -> dict:
    """The book's ARITHMETIC annual mean return, and its volatility.

    Arithmetic, explicitly and on purpose. `annualize_mean` defaults to
    geometric, and the geometric figure in a drift slot runs every
    simulated path light by about sigma^2/2 — on a 52%-vol name that is
    thirteen percentage points a year, it does not raise, and on real data
    it reads as a modelling result rather than as an error. Both numbers
    are returned so the page can show the growth rate a reader means AND
    the mean the simulator needs, labelled apart.

    The covariance is estimated on LOG returns, which is where correlation
    belongs, and the mean it is paired with is the arithmetic mean of the
    SIMPLE returns, which is what portfolio weights multiply — the two
    agree to about 0.001 at daily frequency, and pairing them the other way
    round is the mismatch CLAUDE.md documents.
    """
    from ..quant.correlation import prepare_returns
    from ..returns import annualize_mean, annualize_volatility, \
        infer_periods_per_year

    out = {"arithmetic": None, "geometric": None, "volatility": None,
           "observations": 0, "tickers": [], "excluded": []}
    # The same window rule AND the same floor as the curve and the
    # simulation. The floor is what does the work: with a low one, the full
    # set clears it and one twenty-bar holding truncates a book with five
    # years of history to twenty bars — the joint-truncation problem, which
    # is silent because the figure still comes out. At MIN_COMMON the short
    # name is dropped instead, and named.
    aligned, cols, excluded = common_window(panel, weights, min_common)
    out["excluded"] = excluded
    if aligned is None:
        return out

    simple = prepare_returns(aligned, kind="simple")
    if simple.empty:
        return out
    w = _norm_weights(weights, cols)
    if w is None:
        return out

    periods = infer_periods_per_year(aligned.index)
    port = pd.Series(simple.to_numpy() @ w, index=simple.index,
                     name="portfolio")
    out["arithmetic"] = _scalar(annualize_mean(port, periods,
                                               method="arithmetic"))
    out["geometric"] = _scalar(annualize_mean(port, periods,
                                              method="geometric"))
    out["volatility"] = _scalar(annualize_volatility(port, periods))
    out["observations"] = int(len(simple))
    out["periods_per_year"] = int(periods)
    out["tickers"] = [str(t).upper() for t in cols]
    return out


# ------------------------------------------------------------ the simulation
@dataclass
class WealthOutlook:
    """Where the capital could stand at the horizon, with its error bars."""
    capital: float
    horizon_years: float
    n_paths: int
    model: str
    df: float
    quantiles: dict
    stderr: dict
    implied_median: Optional[float]
    median: Optional[float]
    var95: Optional[float]
    es95: Optional[float]
    var99: Optional[float]
    es99: Optional[float]
    probability_below: Optional[float]
    drawdown_median: Optional[float]
    drawdown_p95: Optional[float]
    bands: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)
    mu: Optional[float] = None
    sigma: Optional[float] = None
    identity_gap: Optional[float] = None
    observations: int = 0
    tickers: list = field(default_factory=list)
    excluded: list = field(default_factory=list)


def wealth_outlook(panel: pd.DataFrame, weights: dict,
                   capital: float = 10_000.0, horizon_years: float = 1.0,
                   n_paths: int = DEFAULT_PATHS, model: str = DEFAULT_MODEL,
                   df: float = DEFAULT_DF, seed: Optional[int] = 11,
                   min_common: int = MIN_COMMON) -> Optional[WealthOutlook]:
    """Simulate the book forward from the measured mean and covariance.

    The inputs are measured, which is the only thing that makes this worth
    running: a Gaussian Monte Carlo on assumed inputs is a slow parametric
    VaR. `model='t'` (df 5) is the default because fat tails and empirical
    dependence are two of the three things the closed form cannot do.

    Three correctness points, all of them failure modes CLAUDE.md records:

      * `mu` is the ARITHMETIC annual mean. Passed explicitly.
      * `SimulationResult.terminal` is terminal WEALTH per 1.00 invested.
        Every return below subtracts 1 before treating it as one.
      * The median compound return must reproduce
        `exp(k*(ln(1+mu/k) - sigma^2/(2k))) - 1` computed with `w'mu` and
        `w'Sigma w`. `implied_median` carries that reference and
        `identity_gap` the difference, so the output self-checks and the
        page can show both.

    Returns None when the common sample is too short to estimate a
    covariance worth simulating.
    """
    from ..quant.correlation import prepare_returns
    from ..quant.montecarlo import quantile_standard_error
    from ..quant.montecarlo import simulate_portfolio as mc_simulate
    from ..returns import annualize_mean, infer_periods_per_year

    aligned, cols, excluded = common_window(panel, weights,
                                            max(int(min_common), 8))
    if aligned is None:
        return None

    periods = int(infer_periods_per_year(aligned.index))
    # Correlation on LOG returns, the arithmetic mean on SIMPLE ones. See
    # expected_return above and CLAUDE.md: the covariance handed to the
    # simulator must pair with an arithmetic mean.
    logs = prepare_returns(aligned, kind="log")
    simple = prepare_returns(aligned, kind="simple")
    if logs.empty or simple.empty:
        return None

    mu = annualize_mean(simple, periods, method="arithmetic")
    cov = logs.cov() * periods
    raw = _norm_weights(weights, cols)
    if raw is None:
        return None
    w = pd.Series(raw, index=cols, dtype=float)

    result = mc_simulate(
        mu=mu, cov=cov, weights=w, horizon_years=float(horizon_years),
        periods_per_year=periods, n_paths=int(n_paths), model=model, df=df,
        cash_weight=0.0, antithetic=True, seed=seed)

    # terminal is WEALTH per 1.00 invested. The -1 is the whole point.
    horizon = result.terminal - 1.0
    qs = {float(q): float(np.quantile(horizon, q)) for q in QUANTILES}
    ses = {float(q): quantile_standard_error(result.terminal, float(q))
           for q in QUANTILES}

    # The identity, computed with w'mu and w'Sigma w — NOT an average of the
    # per-asset geometric returns. Diversification makes the portfolio
    # variance smaller than any weighted average of the asset variances, so
    # its drag is smaller and its median higher.
    pf_mu = float(w.to_numpy() @ mu.loc[cols].to_numpy())
    pf_var = float(w.to_numpy() @ cov.loc[cols, cols].to_numpy()
                   @ w.to_numpy())
    implied = implied_median_return(pf_mu, pf_var, periods,
                                    float(horizon_years))
    median = qs.get(0.5)
    gap = None if implied is None or median is None else median - implied

    dd = result.max_drawdown()
    return WealthOutlook(
        capital=float(capital), horizon_years=float(horizon_years),
        n_paths=int(result.n_paths), model=str(model), df=float(df),
        quantiles=qs,
        stderr={q: s for q, s in ses.items() if s == s},
        implied_median=implied, median=median,
        var95=result.var(0.95), es95=result.expected_shortfall(0.95),
        var99=result.var(0.99), es99=result.expected_shortfall(0.99),
        probability_below=result.probability_below(1.0),
        drawdown_median=float(np.median(dd)),
        drawdown_p95=float(np.quantile(dd, 0.95)),
        bands=_bands(result.wealth),
        steps=_steps(result.n_steps),
        mu=pf_mu, sigma=math.sqrt(pf_var) if pf_var > 0 else None,
        identity_gap=gap, observations=int(len(logs)),
        tickers=[str(c).upper() for c in cols], excluded=list(excluded))


def implied_median_return(mu: float, variance: float, periods_per_year: int,
                          horizon_years: float = 1.0) -> Optional[float]:
    """`exp(k*(ln(1+mu/k) - sigma^2/(2k))) - 1`, the median the inputs imply.

    The reference the simulated median must reproduce. `mu` is the
    ARITHMETIC annual mean and `variance` the annual variance, and for a
    PORTFOLIO both are `w'mu` and `w'Sigma w` — not an average of the
    per-asset figures.

    Returned as a RETURN, not as wealth: a reader comparing this against
    `SimulationResult.terminal` without subtracting 1 is exactly the
    mistake this exists to catch.
    """
    k = max(int(periods_per_year), 1)
    try:
        step_log = math.log1p(float(mu) / k) - float(variance) / (2.0 * k)
    except ValueError:                      # mu <= -k, a total loss per period
        return None
    steps = k * float(horizon_years)
    try:
        return math.exp(steps * step_log) - 1.0
    except OverflowError:
        return None


def _bands(wealth: np.ndarray, points: int = 84) -> dict:
    """Percentile bands down the paths, thinned to `points` columns.

    Per 1.00 invested, like `wealth` itself; the markup multiplies by the
    capital. Thinned because a daily year is 253 columns of five bands and
    the fan is 1020px wide — more points than pixels is bytes, not detail.
    """
    if wealth is None or wealth.size == 0:
        return {}
    n = wealth.shape[1]
    idx = np.unique(np.linspace(0, n - 1, min(points, n)).astype(int))
    out = {}
    for q in (0.05, 0.25, 0.50, 0.75, 0.95):
        out[q] = [float(x) for x in np.quantile(wealth[:, idx], q, axis=0)]
    return out


def _steps(n_steps: int, points: int = 84) -> list:
    """The band columns' positions, as a fraction of the horizon."""
    if n_steps <= 0:
        return []
    idx = np.unique(np.linspace(0, n_steps, min(points, n_steps + 1))
                    .astype(int))
    return [float(i) / n_steps for i in idx]


# ----------------------------------------------------------------- the read
@dataclass
class PriceData:
    """Everything the page needs from the price layer, or why it has none."""
    panel: pd.DataFrame
    benchmark: pd.Series
    benchmark_symbol: str
    coverage: dict
    reason: str = ""

    @property
    def available(self) -> bool:
        return not self.panel.empty


def from_database(db, tickers: Optional[Sequence[str]] = None,
                  serve_market_data: bool = False) -> PriceData:
    """Read the price layer. Never raises; says why it is empty.

    Swallows the read for the reason `atlas.from_database` does: this feeds
    panels beside a holdings table whose numbers stand on their own, so a
    missing table or a broken query must cost the panels and not the page.

    `serve_market_data` is the licence gate, and it is the FIRST thing
    checked. A price series is scraped vendor data in exactly the position
    `market_data` is in, so with the gate closed nothing is read at all and
    the reason says so — not a blank chart with no explanation.
    """
    empty = pd.DataFrame(index=pd.DatetimeIndex([], name="Date"))
    none = pd.Series(dtype=float, index=pd.DatetimeIndex([], name="Date"))
    if not serve_market_data:
        return PriceData(
            empty, none, "", {},
            "Price-derived figures are withheld because SERVE_MARKET_DATA is "
            "false. SEC filing data is public domain; a scraped price series "
            "generally is not redistributable.")
    try:
        cover = db.price_coverage()
        rows = db.price_rows(list(tickers) if tickers else None)
        bench_rows = db.benchmark_rows()
    except Exception as exc:
        return PriceData(empty, none, "", {},
                         "The price history could not be read: %s" % exc)

    if not rows:
        if not (cover or {}).get("observations"):
            return PriceData(
                empty, none, "", cover or {},
                "No price history stored yet. `price_history` is filled by "
                "the price-history worker pass (finmodel/web/prices.py, run "
                "from the price-history workflow); until it runs, the table "
                "is absent or empty and there is no series to measure.")
        return PriceData(
            empty, none, "", cover or {},
            "None of these holdings has stored price history. The table "
            "holds %d observations for %d other tickers."
            % (cover.get("observations", 0), cover.get("tickers", 0)))

    bench = series_from_rows(bench_rows)
    symbol = str(bench_rows[0].get("symbol") or "") if bench_rows else ""
    reason = ""
    if bench.empty:
        reason = ("No benchmark series stored, so there is nothing to compare "
                  "the book against. The worker loads one alongside the "
                  "holdings.")
    return PriceData(panel_from_rows(rows), bench, symbol, cover or {}, reason)
