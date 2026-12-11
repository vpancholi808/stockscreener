"""Portfolio construction and assessment.

Risk is enforced as *constraints*, not as a score: position caps, sector
caps, solvency floors and a minimum number of holdings. Where two caps
conflict the position cap wins and the result says so.

The layout is the approved one: a control bar, the strategy's own
description, a five-tile KPI row, then two columns — the holdings table on
the left, sector exposure and weighted characteristics on the right — and
below them the growth of capital and the wealth thresholds. The markup
comes from `finmodel.web.book`, `.growth` and `.detail` so a second
surface cannot draw a different page, and it renders through
st.markdown(unsafe_allow_html=True) — never st.html, which strips <svg>
and would take the health marks with it.

THE FUNNEL PANEL IS GONE
------------------------
"How the universe narrowed" was removed on request. `universe_size`,
`rejected` and `eligible_size` are still on the result object and
`book.py` simply no longer draws them; nothing was taken out of the model.

WHAT THE PRICE LAYER ADDS, AND WHAT IT WITHHOLDS
------------------------------------------------
With `price_history` populated and `SERVE_MARKET_DATA` set, the holdings
table gains a Return and a Volatility column, the KPI row gains the book's
expected return, and two panels appear below: the growth of the entered
capital against the benchmark, and the distribution of where that capital
could stand at a horizon.

With either missing, every one of those renders an honest empty state
naming which of the two it is waiting on. Nothing is simulated from
assumed inputs and no series is generated — the previews in `.design/` are
synthetic and say so on their face.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from finmodel.portfolio_builder import RISK_PROFILES, STRATEGIES
from finmodel.web import (book as B, detail as D, glyphs as G, growth as GW,
                          rail as R, series as SR, ui)

ALLOCATIONS = {
    "score": ("Strategy-weighted",
              "Weight by strategy score, capped per position."),
    "equal": ("Equal weight",
              "Every holding the same size. Hard to beat when expected "
              "returns are uncertain."),
    "inverse_vol": ("Inverse volatility",
                    "Smaller weights to more volatile names. Measured from "
                    "the stored price series, so it falls back to equal "
                    "weight for any name that has none."),
}

DEFAULT_CAPITAL = 10_000

# The horizon the wealth panel simulates, and the path count. 20,000 paths
# puts the 95% quantile's standard error around a tenth of a percentage
# point and the 99% around three times that, which is why the table prints
# both rather than letting a reader assume they are equally firm.
HORIZON_YEARS = 1.0
N_PATHS = 20_000

# Streamlit's own chrome, pulled back to the approved control bar. Anchored
# on `st-key-*`, which Streamlit emits from the widget key and which
# therefore survives an emotion-hash change between releases.
_PAGE_CSS = """
.block-container{padding-top:2.2rem}
h1.bk-h1{font-size:21px;font-weight:550;letter-spacing:-.02em;margin:0 0 3px;
  padding:0;color:var(--ink);line-height:1.3;font-family:inherit}
.bk-lede{color:var(--faint);font-size:12.5px;margin:0 0 18px}
.bk-desc{color:var(--faint);font-size:12px;margin:0 0 18px;line-height:1.6;
  max-width:760px}
.st-key-bk_bar{gap:.6rem;align-items:flex-end;margin-bottom:4px;
  flex-wrap:wrap}
.st-key-bk_bar [data-testid="stElementContainer"]{margin:0}
.st-key-bk_bar [data-testid="stWidgetLabel"] p{font-size:9px!important;
  letter-spacing:.07em;text-transform:uppercase;color:var(--faint);
  margin:0 0 3px}
.st-key-bk_bar [role="group"]{min-height:34px!important;
  border-radius:8px!important}
.st-key-bk_bar [data-testid="stSlider"]{padding:0 4px}
.st-key-bk_strategy,.st-key-bk_risk,.st-key-bk_alloc{
  flex:0 0 auto!important;width:auto!important;min-width:150px}
.st-key-bk_capital{flex:0 0 auto!important;width:auto!important;
  min-width:140px}
.st-key-bk_n,.st-key-bk_sector{flex:0 0 auto!important;width:200px!important}
.st-key-bk_build{flex:0 0 auto!important;width:auto!important}
.st-key-bk_build button{min-height:34px!important;border-radius:8px!important}
[data-testid="stColumn"]:has(.bk-side){flex:0 0 360px!important;
  width:360px!important;min-width:360px!important;max-width:360px!important}
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .bk-side)
  > [data-testid="stColumn"]:not(:has(.bk-side)){flex:1 1 0!important;
  min-width:0!important;max-width:none!important}
@media (max-width:1000px){
  [data-testid="stColumn"]:has(.bk-side){flex:1 1 100%!important;
    width:100%!important;min-width:0!important;max-width:none!important}
}
.bk-side{display:block;height:0;overflow:hidden}
/* The chart's own controls, pulled back to the approved segmented chrome.
   Anchored on `st-key-*`, which Streamlit derives from the widget key and
   which therefore survives an emotion-hash change between releases. */
.st-key-gw_ctl_build,.st-key-gw_ctl_assess{gap:.6rem;align-items:center;
  margin:-6px 0 10px;flex-wrap:wrap}
[class*="st-key-gw_ctl_"] [data-testid="stElementContainer"]{margin:0}
[class*="st-key-gw_ctl_"] [data-testid="stButtonGroup"]{gap:0}
/* The label is the widget's name, which the segment group does not show in
   the approved chrome — the two groups are self-evident beside the chart. */
[class*="st-key-gw_ctl_"] [data-testid="stWidgetLabel"]{display:none}
/* Streamlit's segmented control emits `data-variant="segmented_control"` on
   each button and marks the current one with `aria-checked`, not with a
   `data-testid`. Anchoring on the testid matched nothing and the buttons
   rendered at Streamlit's own 14px/16px against the approved 12px/13px —
   measured in the browser, which is the only place it shows. */
[class*="st-key-gw_ctl_"] button[data-variant="segmented_control"]{
  min-height:31px!important;height:31px!important;border-radius:0!important;
  border:1px solid var(--line)!important;margin:0 0 0 -1px!important;
  background:var(--panel)!important;font-size:12px!important;
  padding:7px 13px!important;color:var(--mute)!important;
  line-height:1.45!important}
[class*="st-key-gw_ctl_"] button[data-variant="segmented_control"] p{
  font-size:12px!important;line-height:1.45!important;margin:0}
[class*="st-key-gw_ctl_"] button[aria-checked="true"]{
  background:var(--hover)!important;color:var(--ink)!important;
  z-index:1;position:relative}
[class*="st-key-gw_ctl_"] button[data-variant="segmented_control"]:hover{
  color:var(--ink)!important}
[class*="st-key-gw_ctl_"] [role="radiogroup"]>button:first-child{
  border-radius:8px 0 0 8px!important;margin-left:0!important}
[class*="st-key-gw_ctl_"] [role="radiogroup"]>button:last-child{
  border-radius:0 8px 8px 0!important}
[class*="st-key-gw_ctl_"] .gw-cap{margin-left:auto}
[class*="st-key-bk_save_"]{gap:.7rem;align-items:center;margin:4px 0 16px;
  flex-wrap:wrap}
[class*="st-key-bk_save_"] [data-testid="stElementContainer"]{margin:0}
[class*="st-key-bk_save_"] button{min-height:32px!important;
  border-radius:8px!important}
[class*="st-key-bk_save_"] [data-testid="stCaptionContainer"] p{
  font-size:11.5px!important;color:var(--faint)!important;margin:0}
"""


def _unpriced(metrics: dict) -> dict:
    """Drop the price-derived weighted metrics, by NAME not by substring.

    This filter used to ask `any(p in k for p in PRICE_DERIVED_METRICS)`,
    and "pe" is a substring of "weighted_oPErating_margin". So the
    operating margin — a filed figure, public domain, nothing to do with a
    price — was being withheld on every deployment, and the page simply
    showed a blank cell with no reason given. The keys are
    `weighted_<metric>`, so the metric name is compared whole.
    """
    return {k: v for k, v in (metrics or {}).items()
            if k.replace("weighted_", "", 1) not in ui.PRICE_DERIVED_METRICS}


@st.cache_data(ttl=300, show_spinner=False)
def universe_volatility(licensed: bool) -> dict:
    """{TICKER: annualised volatility} over everything with stored prices.

    `licensed` is `ui.SERVE_MARKET_DATA`, passed in rather than read inside
    so it is part of the CACHE KEY. The gate genuinely changes the answer,
    and a memo that ignored it would replay the closed-gate result after
    the flag was turned on — which is the failure CLAUDE.md records about
    caches surviving across AppTest runs, and which makes a licence test
    pass in both directions.

    `build_portfolio` has always taken a `volatility` argument and an
    `inverse_vol` allocation mode, and both were dead because nothing could
    supply them: the schema held no price series. This is what fills them.

    Measured per ticker on that ticker's OWN calendar, so a name with a
    short history is absent rather than carrying a figure from a stub —
    `_allocate` then uses the median of what it does have for it, and falls
    back to equal weight entirely when fewer than two names have any.

    Empty with the licence gate closed, which makes inverse-volatility
    equal weight on an unlicensed deployment. The page says so rather than
    presenting the fallback as the method that ran.
    """
    data = ui.load_price_data()
    if not data.available:
        return {}
    return SR.volatility_map(SR.holding_stats(data.panel))


@st.cache_data(ttl=300, show_spinner=False)
def build(strategy: str, risk_profile: str, allocation: str,
          max_holdings: int, sector_limit: float,
          sectors: tuple[str, ...]) -> dict:
    from finmodel.portfolio_builder import build_portfolio
    rows = ui.load_universe()
    if sectors:
        wanted = {s.lower() for s in sectors}
        rows = [r for r in rows if str(r.get("sector", "")).lower() in wanted]
    # Only fetched for the mode that uses it: a volatility pass over the
    # whole universe is a scan of the price table, and the other two
    # allocations ignore the argument.
    vols = (universe_volatility(ui.SERVE_MARKET_DATA)
            if allocation == "inverse_vol" else None)
    try:
        result = build_portfolio(
            rows, strategy=strategy, risk_profile=risk_profile,
            allocation=allocation, max_holdings=max_holdings,
            volatility=vols or None, sector_limit=sector_limit)
    except ValueError as e:
        return {"error": str(e)}
    out = result.as_dict()
    if allocation == "inverse_vol":
        measured = sum(1 for h in out["holdings"]
                       if str(h.get("ticker", "")).upper() in (vols or {}))
        out["vol_measured"] = measured
        if measured < 2:
            out.setdefault("warnings", []).append(
                "Inverse-volatility weighting needs a measured volatility "
                "for at least two holdings and found %d, so the book is "
                "equally weighted. The price-history table is empty or "
                "withheld — the weights below are NOT inverse-volatility "
                "weights." % measured)
    if not ui.SERVE_MARKET_DATA:
        for h in out["holdings"]:
            h.pop("pe", None)
        out["metrics"] = _unpriced(out["metrics"])
    return out


@st.cache_data(ttl=300, show_spinner=False)
def assess(holdings: tuple[tuple[str, float], ...]) -> dict:
    """`holdings` arrives as a tuple of pairs so the cache key is hashable;
    assess_portfolio wants ticker -> weight."""
    from finmodel.portfolio_builder import assess_portfolio
    book: dict[str, float] = {}
    for ticker, weight in holdings:
        book[ticker] = book.get(ticker, 0.0) + weight
    result = assess_portfolio(book, ui.load_universe())
    if not ui.SERVE_MARKET_DATA and "holdings" in result:
        for h in result["holdings"]:
            h.pop("pe", None)
        result["metrics"] = _unpriced(result["metrics"])
    return result


def md(body: str) -> None:
    st.markdown(body, unsafe_allow_html=True)


@st.cache_data(ttl=300, show_spinner=False)
def series_figures(tickers: tuple[str, ...], weights: tuple[tuple[str, float], ...],
                   capital: float, scale: str, bars, licensed: bool) -> dict:
    """Everything the price layer says about one built book, cached.

    Keyed on the holdings and their weights rather than on the strategy, so
    changing only the range or the scale does not re-read the table or
    re-run the simulation — Streamlit re-executes the whole script on every
    widget interaction, and a 20,000-path simulation per click is not a
    chart control.

    `licensed` is `ui.SERVE_MARKET_DATA` and is in the key for the same
    reason it is in `universe_volatility`'s: the gate changes the answer,
    so a memo that ignored it would serve the closed-gate empty state
    after the flag was turned on.

    Returns the rendered markup plus the figures the rest of the page
    needs. The reason travels with it: `data.reason` distinguishes a closed
    licence gate from an empty table from these particular holdings having
    no series, and a blank chart cannot.
    """
    data = ui.load_price_data(tickers)
    if not data.available:
        return {"available": False, "reason": data.reason,
                "coverage": ui.load_price_coverage()}

    stats = SR.holding_stats(data.panel)
    book = {t: w for t, w in weights}
    expected = SR.expected_return(data.panel, book)
    curve = SR.growth_curve(data.panel, book, capital, data.benchmark,
                            data.benchmark_symbol)
    outlook = SR.wealth_outlook(data.panel, book, capital,
                                horizon_years=HORIZON_YEARS,
                                n_paths=N_PATHS)

    out: dict = {"available": True, "reason": data.reason, "stats": stats,
                 "expected": expected, "coverage": data.coverage,
                 "benchmark": data.benchmark_symbol,
                 "short": sorted(t for t, s in stats.items()
                                 if s.get("volatility") is None),
                 "missing": sorted(set(tickers) - set(stats))}
    if curve is None:
        out["growth"] = None
        out["growth_reason"] = (
            "The holdings share fewer than %d dates of stored price history, "
            "so there is no common window to grow capital over. Filing "
            "coverage is not price coverage."
            % SR.MIN_COMMON)
    else:
        out["growth"] = {
            "legend": GW.legend_html(curve.benchmark_symbol),
            "caption": GW.caption_html(curve, bars),
            "chart": GW.chart_svg(curve, bars, scale),
            "stats": GW.stat_row(curve, bars),
            "pill": GW.rebalance_pill(curve),
            "observations": curve.observations,
            "excluded": curve.excluded,
            "no_benchmark": not curve.benchmark,
        }
    if outlook is None:
        out["outlook"] = None
        out["outlook_reason"] = (
            "Too few common observations to estimate a covariance worth "
            "simulating. A distribution fitted to a dozen bars reproduces "
            "the dozen bars.")
    else:
        out["outlook"] = {
            "caption": GW.outlook_caption(outlook),
            "legend": GW.fan_legend_html(),
            "fan": GW.fan_svg(outlook),
            "tiles": GW.threshold_tiles(outlook),
            "table": GW.quantile_table(outlook),
            "identity": GW.identity_html(outlook),
            "observations": outlook.observations,
            "excluded": outlook.excluded,
        }
    return out


def save_to_rail(holdings: list, slot: str) -> None:
    """"Save to Portfolio" — the built book lands in the screener's rail.

    Through `rail.SessionLists`, which is the same `list / add / remove`
    interface the panels already sit on, and in one `replace` call. Not a
    second storage mechanism and not a write to `localStorage` from here:
    the whole reason that interface is three calls wide is so the backing
    store can change without the panels changing.

    EXPLICIT, AND IT REPLACES. Not automatic on every build, because a
    build happens on every slider nudge and silently wiping tickers
    somebody typed by hand is destructive. A built portfolio IS a complete
    set, so saving it replaces the stored list rather than merging into it
    — merging would leave a list that is neither the book nor what was
    typed, and no reader could tell which rows were which. The caption
    says so before the button is pressed, and the result says what
    happened after.

    The rail keeps its `MAX_TICKERS` cap: it is a panel beside a screener
    and the full book is on this page. `replace` keeps the largest
    positions by weight and reports the count it could not fit.
    """
    index = {}
    try:
        index = ui.load_company_index()
    except Exception:
        index = {}
    lists = R.SessionLists(st.session_state, known=index.keys())
    existing = lists.list(R.PORTFOLIO)
    items = [(str(h.get("ticker") or "").upper(), h.get("weight"))
             for h in holdings]

    with st.container(key="bk_save_%s" % slot, horizontal=True,
                      vertical_alignment="center"):
        pressed = st.button("Save to Portfolio", key="bk_save_btn_%s" % slot,
                            help="Puts these holdings, with their weights, in "
                                 "the Portfolio panel on the screener.")
        over = max(0, len(items) - R.MAX_TICKERS)
        st.caption(
            "Replaces the %d ticker(s) in the rail’s Portfolio panel.%s"
            % (len(existing),
               (" The panel holds %d, so the %d largest by weight are kept."
                % (R.MAX_TICKERS, R.MAX_TICKERS)) if over else ""))

    if not pressed:
        return
    result = lists.replace(R.PORTFOLIO, items)
    if not result["ok"]:
        st.warning("The list could not be written, so nothing was stored.",
                   icon="⚠️")
        return
    note = "Saved %d holding(s) to the Portfolio panel." % len(result["stored"])
    if result["over_cap"]:
        note += (" %d more did not fit — the panel holds %d, and the full "
                 "book stays on this page."
                 % (result["over_cap"], R.MAX_TICKERS))
    if result["unknown"]:
        note += (" Not stored because this dataset does not carry them: %s."
                 % ", ".join(result["unknown"]))
    note += (" It is kept for this session only, is not saved to the browser, "
             "and is not sent anywhere.")
    st.success(note, icon="✅")


def show_growth(figures: dict, slot: str, chosen_range: str,
                chosen_scale: str) -> None:
    """The growth-of-capital card, or an honest statement of what is missing.

    The range and scale controls are real widgets whose keys the figures
    were computed against, so pressing one redraws the chart rather than
    decorating the page. They are drawn only where there is a chart to
    control: a segmented control over an empty state is chrome that does
    nothing.
    """
    title = "Growth of capital"
    if not figures.get("available") or not figures.get("growth"):
        reason = (figures.get("growth_reason")
                  if figures.get("available") else figures.get("reason"))
        cover = figures.get("coverage") or {}
        waiting = ""
        if not figures.get("available") and (cover.get("observations") or 0):
            waiting = ("`price_history` currently holds %s observations for "
                       "%s tickers, %s to %s."
                       % (format(cover.get("observations") or 0, ",d"),
                          cover.get("tickers") or 0,
                          cover.get("first") or "?", cover.get("last") or "?"))
        md(GW.empty_html(title, reason or "No price series available.",
                         waiting))
        return

    g = figures["growth"]
    md('<div class="co-card">'
       '<div class="co-ch" role="heading" aria-level="2"><span>%s</span>%s'
       '</div>%s%s%s</div>'
       % (title, g["legend"], g["caption"], g["chart"], g["stats"]))

    with st.container(key="gw_ctl_%s" % slot, horizontal=True,
                      vertical_alignment="center"):
        st.segmented_control(
            "Range", [label for label, _n in GW.RANGES],
            default=chosen_range, key="gw_range_%s" % slot,
            label_visibility="collapsed")
        st.segmented_control(
            "Scale", [label for label, _v in GW.SCALES],
            default=chosen_scale, key="gw_scale_%s" % slot,
            label_visibility="collapsed")
        md(g["pill"])

    if g.get("excluded"):
        st.caption(
            "Left out of the curve because their stored history does not "
            "reach back far enough to share a window with the rest: %s. "
            "Dropping a position changes the portfolio, so the curve above "
            "is the remaining names reweighted, not the table."
            % ", ".join(g["excluded"]))
    if g.get("no_benchmark"):
        st.caption(
            "No benchmark series covers this window, so the comparison tile "
            "is blank rather than measured against nothing.")
    md(GW.notes_html())


def show_outlook(figures: dict) -> None:
    """The wealth-threshold card, or why there is none."""
    title = "Wealth thresholds"
    if not figures.get("available") or not figures.get("outlook"):
        reason = (figures.get("outlook_reason")
                  if figures.get("available") else figures.get("reason"))
        md(GW.empty_html(
            title, reason or "No price series available.",
            "Nothing here is simulated from assumed inputs: the mean, the "
            "covariance and the dependence are measured from the stored "
            "series or the panel is not drawn."))
        return
    o = figures["outlook"]
    md('<div class="co-card">'
       '<div class="co-ch" role="heading" aria-level="2">'
       '<span>%s</span><em>%s common observations</em></div>'
       '%s%s%s%s</div>'
       % (title, o["observations"], o["caption"], o["legend"], o["fan"],
          o["tiles"]))
    if o.get("excluded"):
        st.caption(
            "Simulated without %s: their stored history is too short to "
            "share a window long enough to estimate a covariance from. The "
            "distribution above is therefore the remaining names "
            "reweighted, not the whole book."
            % ", ".join(o["excluded"]))
    md(D.card_html("Where the horizon lands",
                   "every quantile with its own standard error",
                   o["table"] + o["identity"]))
    md(GW.notes_html(GW.OUTLOOK_NOTES))


def show_result(out: dict, max_position=None, max_sector=None,
                capital: float = 0.0, slot: str = "build") -> None:
    """The KPI row, the two columns, and the price-series panels, as drawn.

    `max_position` and `max_sector` come from the risk profile and are what
    makes a bar amber: a weight sitting exactly on its cap is there because
    the constraint put it there, which is a different fact from being the
    largest holding.
    """
    holdings = out.get("holdings") or []
    if not holdings:
        st.warning("No holdings survived the constraints. Loosen the risk "
                   "profile or widen the sector selection.")
        return

    book = tuple((str(h.get("ticker") or "").upper(),
                  float(h.get("weight") or 0.0)) for h in holdings)
    tickers = tuple(t for t, _w in book)

    # The chart controls. Real widgets, because dead chrome would be worse
    # than no chrome — they are read BEFORE the figures are computed so one
    # pass serves both.
    scale_key, range_key = "gw_scale_%s" % slot, "gw_range_%s" % slot
    chosen_range = st.session_state.get(range_key, "1Y")
    chosen_scale = st.session_state.get(scale_key, "Linear")
    bars = dict(GW.RANGES).get(chosen_range, 53)
    scale = "log" if chosen_scale == "Log" else "lin"

    # The licence gate lives inside `series.from_database`, which reads
    # nothing with it closed and returns the reason instead. This is called
    # either way on purpose: the empty state then says WHICH of the two
    # applies — gate closed, or table empty — and a blank chart cannot.
    with st.spinner("Reading the price series…"):
        figures = series_figures(tickers, book, float(capital or 0.0),
                                 scale, bars, ui.SERVE_MARKET_DATA)

    metrics = out.get("metrics") or {}
    largest = D._num(metrics.get("largest_position"))
    cap = D._num(max_position)
    at_cap = largest is not None and cap is not None and abs(largest - cap) < B.CAP_EPS
    tiles = [
        ("Holdings", str(metrics.get("holdings") or len(holdings)),
         "%s sectors" % metrics.get("sectors", ""), False),
        ("Largest position", D._pct(largest),
         "at the cap" if at_cap else ("below the cap" if cap else ""), at_cap),
        ("Top 5", D._pct(metrics.get("top5_concentration")), "of the book",
         False),
        ("Effective holdings",
         ("" if D._num(metrics.get("effective_holdings")) is None
          else "%.1f" % D._num(metrics.get("effective_holdings"))),
         "1 / Herfindahl", False),
        ("Weighted health", D._pct(metrics.get("weighted_health_score")),
         "of applicable checks", False),
    ]
    expected = (figures.get("expected") or {}) if figures.get("available") \
        else {}
    if expected.get("arithmetic") is not None:
        # ARITHMETIC, and labelled as such. It is the mean the simulator's
        # drift slot wants; the geometric figure beside it is the rate that
        # actually turned the first price into the last. Printing one
        # without saying which it is, is how the drift error survives.
        tiles.append(
            ("Expected return", D._pct(expected["arithmetic"]),
             "arithmetic p.a. · σ %s" % D._pct(expected.get("volatility")),
             False))
    md(B.kpi_html(tiles))

    for w in out.get("warnings") or []:
        st.warning(w, icon="⚠️")
    for f in out.get("flags") or []:
        st.warning(f, icon="⚠️")

    # The approved split is `1fr 360px`. Streamlit sizes by ratio, which
    # grows the right column with the window, so it is pinned in CSS off
    # the marker below — the same anchor the screener's rail uses.
    left, right = st.columns([1, 0.42], gap="medium")
    with left:
        md(D.card_html(
            "Holdings",
            "%d positions · allocation by %s%s"
            % (len(holdings), out.get("allocation_method") or "score",
               " · return and volatility from the stored series"
               if figures.get("available") else ""),
            B.holdings_html(holdings, max_position, capital,
                            series=figures.get("stats")
                            if figures.get("available") else None)))
        short = figures.get("short") or []
        if figures.get("available") and short:
            st.caption(
                "Return and volatility are blank for %s: fewer than %d "
                "stored bars each. Filing coverage is not price coverage — a "
                "spun-out company can file years of carve-out financials "
                "while its stock has months of history, and a volatility "
                "annualised from six observations is a number with no "
                "information in it."
                % (", ".join(short[:8]), SR.MIN_OBSERVATIONS))
    with right:
        md('<span class="bk-side"></span>')
        sect = B.sector_html(out.get("sector_weights") or {}, max_sector)
        if sect:
            md(D.card_html(
                "Sector exposure",
                "cap %s" % D._pct(max_sector, 0) if max_sector else "",
                sect))
        banner, grid = B.weighted_html(metrics)
        md(D.card_html("Weighted characteristics",
                       "out-of-bounds readings excluded", banner + grid))
        dropped = metrics.get("excluded_outliers")
        if dropped:
            st.caption(
                f"{dropped} reading(s) excluded as out of bounds. A company "
                "that has bought back most of its equity shows ROE in the "
                "hundreds of percent — a fact about its capital structure, "
                "not its profitability — and would destroy the average."
            )

    save_to_rail(holdings, slot)
    show_growth(figures, slot, chosen_range, chosen_scale)
    show_outlook(figures)

    md('<p class="bk-note">Weights are the strategy score normalised, then '
       'clipped so no position exceeds the profile’s cap and no sector '
       'exceeds its limit. The two caps are satisfied jointly by alternating '
       'until both hold — applying them in sequence lets sector '
       'redistribution push a position back over its own cap. A bar shown in '
       'amber is sitting exactly on its constraint.<br>Screening output, not '
       'advice. Figures come from SEC filings and may be up to twelve months '
       'old.</p>')

    hdf = pd.DataFrame(holdings)
    order = [c for c in ("ticker", "name", "sector", "weight",
                         "strategy_score", "health_passed", "health_total",
                         "roic", "fcf_margin", "revenue_growth",
                         "net_debt_to_ebitda", "pe") if c in hdf.columns]
    # Both tabs render on every run, so the two download buttons need
    # distinct keys; Streamlit derives an id from the parameters otherwise
    # and refuses the second one.
    st.download_button(
        "Download holdings CSV",
        hdf[order].to_csv(index=False).encode(),
        file_name="portfolio.csv", mime="text/csv",
        key="bk_csv_%s" % slot)


# --------------------------------------------------------------------------
if not ui.require_data():
    st.stop()

md(f"<style>{G.CSS}{D.CSS}{D.TABS_CSS}{B.CSS}{GW.CSS}{_PAGE_CSS}</style>"
   '<h1 class="bk-h1">Portfolio</h1>'
   '<p class="bk-lede">Screen the index by strategy, then allocate under '
   'risk constraints — or assess a book you already hold.</p>')

# The sector restriction is a power tool, not part of the approved control
# bar, so it sits in the sidebar with the rest of the filtering.
with st.sidebar:
    st.header("Universe")
    chosen = st.multiselect(
        "Restrict to sectors", ui.sector_names(),
        help="Leave empty to screen every sector.")

build_tab, assess_tab = st.tabs(["Build", "Assess what you hold"])

with build_tab:
    with st.container(key="bk_bar", horizontal=True,
                      vertical_alignment="bottom"):
        strategy = st.selectbox(
            "Strategy", list(STRATEGIES), key="bk_strategy",
            format_func=lambda k: STRATEGIES[k].name)
        profile = st.selectbox(
            "Risk profile", list(RISK_PROFILES), index=1, key="bk_risk",
            format_func=lambda k: RISK_PROFILES[k].name)
        allocation = st.selectbox(
            "Allocation", list(ALLOCATIONS), key="bk_alloc",
            format_func=lambda k: ALLOCATIONS[k][0])
        risk = RISK_PROFILES[profile]
        max_holdings = st.slider(
            "Max holdings", risk.min_holdings, 60,
            min(risk.target_holdings, 60), key="bk_n")
        # Integer percent, not a 0-1 fraction: a "%d%%" format applied to
        # 0.35 renders as "0%", which is what this used to show.
        sector_pct = st.slider(
            "Max weight in any one sector", 10, 100,
            int(round(risk.max_sector * 100)), 5, format="%d%%",
            key="bk_sector")
        # Weight times capital is the question every weight column raises,
        # and it needs no data this page does not already have.
        capital = st.number_input(
            "Capital", min_value=0, max_value=1_000_000_000,
            value=DEFAULT_CAPITAL, step=1_000, key="bk_capital",
            help="Used only to turn each weight into an amount. Nothing is "
                 "stored and nothing is sent anywhere.")
        rebuild = st.button("Build portfolio", key="bk_build")

    sector_limit = sector_pct / 100
    md('<p class="bk-desc">%s Held under the %s profile: at most %s in one '
       'position, %s in one sector, around %d holdings, health at or above '
       '%s.</p>'
       % (STRATEGIES[strategy].description, risk.name.lower(),
          D._pct(risk.max_position, 0), D._pct(risk.max_sector, 0),
          risk.target_holdings, D._pct(risk.min_health_score, 0)))

    if rebuild:
        # An explicit rebuild clears the memo so a worker run that landed
        # since the last look is picked up; the page otherwise renders from
        # the cache on every rerun, which is what makes it respond to a
        # slider without a round trip to the database.
        build.clear()

    with st.spinner("Screening and allocating…"):
        out = build(strategy, profile, allocation, int(max_holdings),
                    float(sector_limit), tuple(chosen))
    if out.get("error"):
        st.error(out["error"])
    else:
        show_result(out, max_position=risk.max_position,
                    max_sector=sector_limit, capital=float(capital))
        st.warning(
            "A screening result, not a recommendation. The allocation above "
            "reflects the criteria you selected, not advice about what you "
            "should own.", icon="⚖️")

with assess_tab:
    md('<p class="bk-desc">One ticker and weight per line, e.g. '
       '<code>AAPL 0.25</code>. Weights are normalised if they do not sum to '
       '1. This runs the same constraint and weighted-metric machinery '
       'against your weights instead of generated ones.</p>')
    # Default to tickers that are actually loaded, so the example works on a
    # demo deployment instead of reporting four unmatched symbols.
    sample = ui.load_tickers()[:4] or ["AAPL", "MSFT", "NVDA", "MU"]
    default = "\n".join(f"{t}, {w}" for t, w in
                        zip(sample, (0.30, 0.25, 0.25, 0.20)))
    raw = st.text_area(
        "Holdings — one per line, `TICKER, weight`", value=default, height=180,
        label_visibility="collapsed",
        help="Weights can be fractions or percentages; they are normalised. "
             "A repeated ticker has its weights added together.")

    if st.button("Assess", type="primary"):
        parsed: list[tuple[str, float]] = []
        bad: list[str] = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.replace("\t", ",").split(",")]
            if len(parts) < 2:
                bad.append(line)
                continue
            try:
                w = float(parts[1].rstrip("%"))
            except ValueError:
                bad.append(line)
                continue
            parsed.append((parts[0].upper(), w))
        if bad:
            st.warning("Could not read: " + "; ".join(bad))
        if not parsed:
            st.error("No readable holdings.")
        else:
            with st.spinner("Assessing…"):
                assessed = assess(tuple(parsed))
            if assessed.get("error"):
                st.error(assessed["error"])
                if assessed.get("unmatched"):
                    st.caption("Not in the database: "
                               + ", ".join(assessed["unmatched"]))
            else:
                if assessed.get("unmatched"):
                    st.warning(
                        "Not in the database, so excluded from every figure "
                        "below: " + ", ".join(assessed["unmatched"]))
                show_result(assessed,
                            max_position=RISK_PROFILES[profile].max_position,
                            max_sector=RISK_PROFILES[profile].max_sector,
                            capital=float(capital), slot="assess")

ui.footer()
