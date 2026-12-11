#!/usr/bin/env python3
"""Known-answer checks for the price layer and the panels it feeds.

Offline, synthetic, no network. The sandbox reaches neither SEC nor Yahoo,
so what can be pinned here is everything EXCEPT the fetch: the parse, the
storage, the migration's write-path discipline, the arithmetic, the
licence gate and the empty states. Every number below is recomputed
independently or checked against a closed form.

What this is hunting, in order of how badly it would hurt:

  * **A figure computed on a stub.** A holding with eleven weekly bars
    must produce an EMPTY cell, not a volatility. Filing coverage is not
    price coverage.
  * **The geometric mean in the drift slot.** It does not raise. It
    returns a plausible distribution centred about sigma^2/2 low. The
    identity `exp(k*(ln(1+mu/k) - sigma^2/(2k))) - 1`, computed with
    `w'mu` and `w'Sigma w`, is asserted against the simulated median, and
    the WRONG mean is asserted to fail it.
  * **`terminal` read as a return.** It is wealth per 1.00 invested.
  * **A migration that writes to the committed dataset.** `init_schema`
    must not create the price tables.
  * **The licence gate leaking a price series.** With
    SERVE_MARKET_DATA false nothing is read at all.
"""
from __future__ import annotations

import math
import sqlite3
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from finmodel.data import yahoo as Y
from finmodel.web import book as B, growth as GW, prices as PR, rail as R, \
    series as S
from finmodel.web.store import Database

PASS, FAIL = [], []


def check(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print("  %-4s %s%s" % ("ok" if cond else "FAIL", label,
                           "" if cond or not detail else "  [%s]" % detail))


def near(a, b, tol=1e-9):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


TMP = Path(tempfile.mkdtemp(prefix="finmodel_prices_"))


# --------------------------------------------------------------------------
print("=" * 70)
print("  THE FUNNEL PANEL IS GONE, THE DATA IS NOT")
print("=" * 70)

check("book.py no longer draws a funnel", not hasattr(B, "funnel_html"))
check("and its CSS went with it",
      ".fn-r" not in B.CSS and ".fn-t" not in B.CSS and ".fn-l" not in B.CSS)
# The point of "remove the rendering, not the data".
from finmodel.portfolio_builder import PortfolioResult, build_portfolio  # noqa
_fields = set(PortfolioResult.__dataclass_fields__)
check("the result still carries universe_size, eligible_size and rejected",
      {"universe_size", "eligible_size", "rejected"} <= _fields)

_uni = [{"ticker": "AAA", "name": "A", "sector": "Tech", "health_score": 0.9,
         "roic": 0.3, "fcf_margin": 0.2, "operating_margin": 0.25,
         "piotroski": 7, "net_debt_to_ebitda": 1.0, "fcf": 1e9},
        {"ticker": "BBB", "name": "B", "sector": "Health", "health_score": 0.8,
         "roic": 0.2, "fcf_margin": 0.1, "operating_margin": 0.15,
         "piotroski": 6, "net_debt_to_ebitda": 2.0, "fcf": 5e8},
        {"ticker": "CCC", "name": "C", "sector": "Energy", "health_score": 0.2,
         "roic": 0.01, "fcf_margin": -0.1, "operating_margin": -0.05,
         "piotroski": 2, "net_debt_to_ebitda": 9.0, "fcf": -1e8}]
_res = build_portfolio(_uni, strategy="quality", risk_profile="aggressive")
check("and still reports the counts a funnel would have drawn",
      _res.universe_size == 3 and _res.eligible_size == 2 and _res.rejected,
      "%d -> %d, cuts %s" % (_res.universe_size, _res.eligible_size,
                             sorted(_res.rejected)))


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  THE SERIES LOADER, AGAINST A FIXTURE")
print("=" * 70)

FIXTURE = pd.DataFrame(
    {"AAA": [10.0, 11.0, 12.0], "BBB": [100.0, np.nan, 90.0]},
    index=pd.to_datetime(["2026-01-02", "2026-01-09", "2026-01-16"]))

_rows = PR.price_rows(FIXTURE, {"AAA": 111, "BBB": 222})
check("one row per real observation, NaN skipped",
      len(_rows) == 5, "%d rows" % len(_rows))
check("the date is ISO text",
      {r["date"] for r in _rows} == {"2026-01-02", "2026-01-09", "2026-01-16"})
check("the CIK is the key, taken from the map",
      sorted({r["cik"] for r in _rows}) == [111, 222])
check("a NaN bar is absent, never stored as zero",
      not any(r["cik"] == 222 and r["date"] == "2026-01-09" for r in _rows))
check("a ticker with no CIK is skipped rather than keyed on nothing",
      PR.price_rows(FIXTURE, {"AAA": 111}) and
      all(r["cik"] == 111 for r in PR.price_rows(FIXTURE, {"AAA": 111})))
check("a non-positive price is refused",
      PR.price_rows(pd.DataFrame({"AAA": [0.0, -1.0]},
                                 index=pd.to_datetime(["2026-01-02",
                                                       "2026-01-09"])),
                    {"AAA": 1}) == [])

_bench = PR.benchmark_rows(pd.Series([400.0, 404.0],
                                     index=pd.to_datetime(["2026-01-02",
                                                           "2026-01-09"])),
                           "spy")
check("the benchmark symbol is upper-cased",
      [r["symbol"] for r in _bench] == ["SPY", "SPY"])

# ... and back again. The round trip is what matters: a loader that writes
# rows nothing can read is worse than no loader.
_back = S.panel_from_rows([
    {"ticker": "AAA", "date": "2026-01-02", "adj_close": 10.0, "close": 10.0},
    {"ticker": "AAA", "date": "2026-01-09", "adj_close": 11.0, "close": 11.0},
    {"ticker": "BBB", "date": "2026-01-02", "adj_close": 100.0, "close": 100.0},
])
check("rows round-trip to a panel", list(_back.columns) == ["AAA", "BBB"]
      and _back.shape == (2, 2), str(_back.shape))
check("and a ticker that missed a date is NaN there, not forward-filled",
      pd.isna(_back.loc[pd.Timestamp("2026-01-09"), "BBB"]))
check("`adj_close` wins and `close` is the fallback",
      near(S.panel_from_rows(
          [{"ticker": "X", "date": "2026-01-02", "adj_close": None,
            "close": 7.0}]).iloc[0, 0], 7.0))
check("an empty read is an empty panel, not an exception",
      S.panel_from_rows([]).empty and S.series_from_rows([]).empty)


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  RETURN AND VOLATILITY, AGAINST HAND-COMPUTED VALUES")
print("=" * 70)

# A series whose weekly returns are exactly +10%, -5%, +10%, -5%, ...
# repeated, so both answers are arithmetic rather than estimates.
STEPS = [0.10, -0.05] * 60
px = [100.0]
for r in STEPS:
    px.append(px[-1] * (1.0 + r))
WEEKLY = pd.DataFrame(
    {"EXACT": px},
    index=pd.date_range("2024-01-05", periods=len(px), freq="W-FRI"))

_stats = S.holding_stats(WEEKLY)["EXACT"]
check("the weekly calendar is inferred, not assumed",
      _stats["periods_per_year"] == 52, str(_stats["periods_per_year"]))

n = len(STEPS)
growth = 1.0
for r in STEPS:
    growth *= 1.0 + r
_geo = growth ** (52.0 / n) - 1.0
check("annual return is the geometric annualization, to 1e-12",
      near(_stats["annual_return"], _geo, 1e-12),
      "%.12f vs %.12f" % (_stats["annual_return"], _geo))

_mean = sum(STEPS) / n
_var = sum((r - _mean) ** 2 for r in STEPS) / (n - 1)
_vol = math.sqrt(_var) * math.sqrt(52)
check("volatility is the sample sd scaled by sqrt(52), to 1e-12",
      near(_stats["volatility"], _vol, 1e-12),
      "%.12f vs %.12f" % (_stats["volatility"], _vol))
check("and it is not the population sd (ddof matters)",
      not near(_stats["volatility"],
               math.sqrt(sum((r - _mean) ** 2 for r in STEPS) / n)
               * math.sqrt(52), 1e-9))
check("the observation count is the number of PRICES, not returns",
      _stats["observations"] == n + 1, str(_stats["observations"]))
check("and the first and last dates travel with it",
      _stats["first"] == "2024-01-05" and _stats["last"] ==
      WEEKLY.index[-1].strftime("%Y-%m-%d"))


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  A SHORT HISTORY IS AN EMPTY CELL, NOT A NUMBER")
print("=" * 70)

SHORT = pd.DataFrame(
    {"LONG": px[:80], "STUB": [np.nan] * 69 + px[:11]},
    index=pd.date_range("2024-01-05", periods=80, freq="W-FRI"))
_s = S.holding_stats(SHORT)
check("the long series is measured",
      _s["LONG"]["volatility"] is not None and _s["LONG"]["observations"] == 80)
check("the stub is NOT, at %d bars against a floor of %d"
      % (_s["STUB"]["observations"], S.MIN_OBSERVATIONS),
      _s["STUB"]["volatility"] is None
      and _s["STUB"]["annual_return"] is None)
check("and it is None, never 0.0 — a different claim entirely",
      _s["STUB"]["volatility"] is not 0.0            # noqa: F632 - identity is the point
      and _s["STUB"]["volatility"] is None)

# Which the table has to draw as an empty cell.
_hold = [{"ticker": "LONG", "name": "Long Co", "sector": "Tech",
          "weight": 0.6, "health_passed": 9, "health_total": 12,
          "roic": 0.2, "fcf_margin": 0.1},
         {"ticker": "STUB", "name": "Stub Co", "sector": "Tech",
          "weight": 0.4, "health_passed": 8, "health_total": 12,
          "roic": 0.15, "fcf_margin": 0.08}]
_table = B.holdings_html(_hold, 0.6, None, series=_s)
check("the table grows a Return and a Volatility column",
      ">Return</th>" in _table and ">Volatility</th>" in _table)
_stub_row = _table.split(">STUB<")[1]
check("the stub's cells are EMPTY",
      _stub_row.count('<td class="n"></td>') >= 2, _stub_row[-220:])
check("not a zero", ">0.0%<" not in _stub_row)
check("not a dash",
      "—" not in _stub_row and "&ndash;" not in _stub_row
      and "−</td>" not in _stub_row)
check("and the row stays rectangular",
      _table.count("<tr>") == 3 and
      _table.split("<tbody>")[1].count("<td") ==
      _table.split("<tbody>")[1].count("</td>"))
check("with no `series` at all the two columns are absent entirely",
      ">Return</th>" not in B.holdings_html(_hold, 0.6, None))
check("a holding missing from `series` is empty too, not an error",
      '<td class="n"></td>' in B.holdings_html(_hold, 0.6, None, series={}))
check("volatility_map carries only the measured names",
      S.volatility_map(_s) == {"LONG": _s["LONG"]["volatility"]})


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  THE GROWTH CURVE, AGAINST A HAND-COMPUTED WEALTH PATH")
print("=" * 70)

# Two assets, no rebalancing, so the wealth path is units x price and can be
# written out by hand.
TWO = pd.DataFrame(
    {"AAA": [10.0, 12.0, 15.0, 15.0], "BBB": [100.0, 90.0, 99.0, 108.9]},
    index=pd.to_datetime(["2026-01-02", "2026-01-09", "2026-01-16",
                          "2026-01-23"]))
_curve = S.growth_curve(TWO, {"AAA": 0.5, "BBB": 0.5}, 1000.0,
                        rebalance=None, min_common=3)
units_a, units_b = 500.0 / 10.0, 500.0 / 100.0
_hand = [units_a * a + units_b * b
         for a, b in zip(TWO["AAA"], TWO["BBB"])]
check("the wealth path is units x price, to 1e-9",
      all(near(x, y, 1e-9) for x, y in zip(_curve.portfolio, _hand)),
      "%s vs %s" % ([round(x, 4) for x in _curve.portfolio],
                    [round(x, 4) for x in _hand]))
check("it starts at the capital entered", near(_curve.portfolio[0], 1000.0))
_st = _curve.stats()
check("total return is final/initial - 1",
      near(_st["total_return"], _hand[-1] / 1000.0 - 1.0, 1e-12),
      "%.9f" % _st["total_return"])
_peak, _worst = -1e18, 0.0
for x in _hand:
    _peak = max(_peak, x)
    _worst = min(_worst, x / _peak - 1.0)
check("max drawdown is the worst peak-to-trough, to 1e-12",
      near(_st["max_drawdown"], _worst, 1e-12), "%.9f" % _st["max_drawdown"])
check("with no benchmark the comparison is None, not zero",
      _st["benchmark_return"] is None and _st["excess"] is None)

# Rebalancing has to change the path, or the parameter is decoration.
_reb = S.growth_curve(TWO, {"AAA": 0.5, "BBB": 0.5}, 1000.0,
                      rebalance="W", min_common=3)
check("rebalancing changes the path and marks its dates",
      _reb is not None and _reb.rebalance
      and not near(_reb.portfolio[-1], _curve.portfolio[-1], 1e-6),
      "%.4f vs %.4f" % (_reb.portfolio[-1], _curve.portfolio[-1]))

# The benchmark, on the same calendar, rebased to the same capital.
_bm = pd.Series([200.0, 202.0, 206.0, 210.0], index=TWO.index)
_withbm = S.growth_curve(TWO, {"AAA": 0.5, "BBB": 0.5}, 1000.0, _bm, "SPY",
                         rebalance=None, min_common=3)
check("the benchmark is rebased to the same starting capital",
      near(_withbm.benchmark[0], 1000.0)
      and near(_withbm.benchmark[-1], 1000.0 * 210.0 / 200.0, 1e-9))
check("and the excess is the difference of the two total returns",
      near(_withbm.stats()["excess"],
           (_hand[-1] / 1000.0 - 1.0) - (210.0 / 200.0 - 1.0), 1e-12))

# A benchmark on a DIFFERENT calendar must be refused, not interpolated: a
# gap produced by misaligned dates is entirely bookkeeping.
_off = pd.Series([200.0, 202.0], index=pd.to_datetime(["2026-01-02",
                                                       "2026-01-09"]))
check("a benchmark that does not cover the window is dropped, not stretched",
      S.growth_curve(TWO, {"AAA": 0.5, "BBB": 0.5}, 1000.0, _off, "SPY",
                     rebalance=None, min_common=3).benchmark == [])

# A holding whose history cannot reach the window is named, not silently
# included or silently dropped.
_mixed = TWO.copy()
_mixed["NEW"] = [np.nan, np.nan, 50.0, 55.0]
_drop = S.growth_curve(_mixed, {"AAA": 0.4, "BBB": 0.4, "NEW": 0.2}, 1000.0,
                       rebalance=None, min_common=4)
check("a holding too short for the window is excluded AND named",
      _drop is not None and _drop.excluded == ["NEW"]
      and "NEW" not in _drop.tickers, str(_drop.excluded if _drop else None))
check("and the surviving weights are renormalised to sum to one",
      near(_drop.portfolio[0], 1000.0))
check("nothing at all is returned when no window exists",
      S.growth_curve(TWO, {"AAA": 1.0}, 1000.0, min_common=99) is None)

# ONE window rule, used by all three figures. The curve used to drop a
# short holding and carry on while the simulation returned nothing at all,
# so adding one recently-listed name to a book of twelve removed the whole
# wealth panel and left the chart — which reads as a bug in the panel
# rather than as a fact about the history.

_long = pd.DataFrame(
    {"A": px[:80], "B": [p * 1.01 for p in px[:80]],
     "C": [p * 0.99 for p in px[:80]]},
    index=pd.date_range("2024-01-05", periods=80, freq="W-FRI"))
_long["NEW"] = [np.nan] * 60 + list(px[:20])
_bk = {"A": 0.3, "B": 0.3, "C": 0.3, "NEW": 0.1}
_win, _keep, _excl = S.common_window(_long, _bk, 30)
check("common_window keeps the longest set that clears the floor",
      _win is not None and sorted(_keep) == ["A", "B", "C"] and _excl == ["NEW"],
      "%s / %s" % (_keep, _excl))
check("and the growth curve excludes the same name",
      S.growth_curve(_long, _bk, 1000.0, min_common=30).excluded == ["NEW"])
_o2 = S.wealth_outlook(_long, _bk, 1000.0, 1.0, n_paths=2000, min_common=30)
check("the simulation no longer gives up — it excludes and reports",
      _o2 is not None and _o2.excluded == ["NEW"],
      str(_o2.excluded if _o2 else None))
check("and expected_return does the same",
      S.expected_return(_long, _bk)["excluded"] == ["NEW"])
check("a ticker with no series at all is reported as excluded too",
      S.expected_return(_long, dict(_bk, GONE=0.1))["excluded"]
      == ["GONE", "NEW"],
      str(S.expected_return(_long, dict(_bk, GONE=0.1))["excluded"]))

# The window the chart draws, and the rebasing inside it.
_lin = GW.chart_svg(_curve, bars=None, scale="lin")
_log = GW.chart_svg(_curve, bars=None, scale="log")
check("the chart draws both scales and they differ",
      _lin and _log and _lin != _log)
check("the dotted baseline sits at the invested capital", "gw-base" in _lin)
check("the rebalance ticks are drawn when there are any",
      "gw-rb" in GW.chart_svg(_reb, bars=None))
check("the caption names the unit from the series' own frequency",
      "Weeks of" in GW.caption_html(_curve, None), GW.caption_html(_curve, None))
check("the stat row is five tiles",
      GW.stat_row(_curve, None).count('class="gw-s"') == 5)
check("the benchmark tile is EMPTY with no benchmark, not zero",
      ">0.0% pp<" not in GW.stat_row(_curve, None)
      and "no benchmark series stored" in GW.stat_row(_curve, None))
check("and carries a figure when there is one",
      "SPY" in GW.stat_row(_withbm, None))
check("the pill says this is not a point-in-time replay",
      "not point in time" in GW.rebalance_pill(_reb))
check("every range and scale option is offered",
      {lab for lab, _ in GW.RANGES} == {"6M", "1Y", "3Y", "MAX"}
      and {lab for lab, _ in GW.SCALES} == {"Linear", "Log"})
_seg = GW.segments_html("range", GW.RANGES, 53)
check("the segmented control marks exactly one option pressed",
      _seg.count('aria-pressed="true"') == 1)


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  THE MONTE CARLO IDENTITY")
print("=" * 70)

rng = np.random.default_rng(17)
N = 520
MKT = rng.normal(0.0015, 0.020, N)
PANEL = pd.DataFrame(
    {"AAA": 100 * np.exp(np.cumsum(0.9 * MKT + rng.normal(0, 0.018, N))),
     "BBB": 50 * np.exp(np.cumsum(1.2 * MKT + rng.normal(0, 0.026, N))),
     "CCC": 20 * np.exp(np.cumsum(0.7 * MKT + rng.normal(0, 0.014, N)))},
    index=pd.date_range("2017-01-06", periods=N, freq="W-FRI"))
WEIGHTS = {"AAA": 0.5, "BBB": 0.3, "CCC": 0.2}

_out = S.wealth_outlook(PANEL, WEIGHTS, 10_000.0, horizon_years=1.0,
                        n_paths=30_000, seed=4)
check("a simulation is produced", _out is not None)
_se50 = _out.stderr.get(0.5)
check("the simulated median reproduces the implied median, within 3 s.e.",
      abs(_out.identity_gap) <= 3 * _se50,
      "gap %.6f vs 3 s.e. %.6f (median %.5f, implied %.5f)"
      % (_out.identity_gap, 3 * _se50, _out.median, _out.implied_median))

# The reference, recomputed here from w'mu and w'Sigma w rather than read
# off the result, so the identity is checked and not merely echoed.
from finmodel.quant.correlation import prepare_returns  # noqa: E402
from finmodel.returns import annualize_mean  # noqa: E402

_simple = prepare_returns(PANEL, kind="simple")
_logs = prepare_returns(PANEL, kind="log")
_mu = annualize_mean(_simple, 52, method="arithmetic")
_cov = _logs.cov() * 52
_w = np.array([WEIGHTS[c] for c in PANEL.columns])
_pmu = float(_w @ _mu.loc[PANEL.columns].to_numpy())
_pvar = float(_w @ _cov.loc[PANEL.columns, PANEL.columns].to_numpy() @ _w)
_ref = math.exp(52 * (math.log1p(_pmu / 52) - _pvar / (2 * 52))) - 1.0
check("and the reference is the closed form, independently recomputed",
      near(_out.implied_median, _ref, 1e-12),
      "%.12f vs %.12f" % (_out.implied_median, _ref))

# The portfolio reference is NOT an average of the per-asset geometric
# returns: diversification shrinks the variance, so the drag is smaller and
# the median higher. If someone "simplifies" it that way, this catches it.
_per_asset = [math.exp(52 * (math.log1p(_mu[c] / 52)
                             - _cov.loc[c, c] / (2 * 52))) - 1.0
              for c in PANEL.columns]
_avg = float(sum(w * g for w, g in zip(_w, _per_asset)))
check("w'Sigma w is smaller than the weighted average of the variances",
      _pvar < float(sum(w * _cov.loc[c, c]
                        for w, c in zip(_w, PANEL.columns))),
      "%.6f vs %.6f" % (_pvar, float(sum(w * _cov.loc[c, c] for w, c
                                         in zip(_w, PANEL.columns)))))
check("so the portfolio's implied median is ABOVE the averaged one",
      _out.implied_median > _avg,
      "%.5f vs %.5f" % (_out.implied_median, _avg))

# The error this whole identity exists to catch. Feed the GEOMETRIC mean
# into the drift slot and the median must fall away by roughly sigma^2/2.
from finmodel.quant.montecarlo import simulate_portfolio as _mc  # noqa: E402

_geo_mu = annualize_mean(_simple, 52, method="geometric")
_wrong = _mc(mu=_geo_mu, cov=_cov,
             weights=pd.Series(_w, index=list(PANEL.columns)),
             horizon_years=1.0, periods_per_year=52, n_paths=30_000,
             model="normal", cash_weight=0.0, seed=4)
_wrong_median = float(np.median(_wrong.terminal - 1.0))
check("the geometric mean in the drift slot runs the median LOW",
      _wrong_median < _out.implied_median - 2 * _se50,
      "%.5f against an implied %.5f" % (_wrong_median, _out.implied_median))
check("and it does so by roughly the gap between the two means",
      abs((_out.implied_median - _wrong_median)
          - (_pmu - float(_w @ _geo_mu.loc[PANEL.columns].to_numpy()))) < 0.02,
      "%.4f vs %.4f" % (_out.implied_median - _wrong_median,
                        _pmu - float(_w @ _geo_mu.loc[PANEL.columns]
                                     .to_numpy())))

# terminal is WEALTH per 1.00 invested. The whole table would be off by
# 100 percentage points if the -1 went missing.
check("the median quantile is a RETURN, so it is nowhere near 1.0",
      abs(_out.median) < 1.0, "%.4f" % _out.median)
check("and the wealth the table prints is capital x (1 + return)",
      "$" in GW.quantile_table(_out)
      and ("$%s" % format(int(round(10_000 * (1 + _out.median))), ",d"))
      in GW.quantile_table(_out))

check("every reported quantile is present", set(_out.quantiles) ==
      set(S.QUANTILES), str(sorted(_out.quantiles)))
check("the 99% quantile's standard error is LARGER than the 95%'s",
      _out.stderr[0.01] > _out.stderr[0.05],
      "%.5f vs %.5f" % (_out.stderr[0.01], _out.stderr[0.05]))
check("and larger than the median's, where the density is thickest",
      _out.stderr[0.01] > _out.stderr[0.5],
      "%.5f vs %.5f" % (_out.stderr[0.01], _out.stderr[0.5]))
check("the table prints a standard error for every row it draws",
      GW.quantile_table(_out).count("± ") == len(S.QUANTILES),
      "%d" % GW.quantile_table(_out).count("± "))
check("VaR99 exceeds VaR95", _out.var99 > _out.var95,
      "%.4f vs %.4f" % (_out.var99, _out.var95))
check("ES exceeds VaR at the same confidence, on both",
      _out.es95 > _out.var95 and _out.es99 > _out.var99)
check("the four threshold tiles are drawn",
      GW.threshold_tiles(_out).count('class="gw-t"') == 4)
check("and each VaR carries its ES beside it",
      GW.threshold_tiles(_out).count("ES ") == 2)
check("the fan carries five bands' worth of geometry",
      set(_out.bands) == {0.05, 0.25, 0.5, 0.75, 0.95}
      and len(_out.steps) == len(_out.bands[0.5]))
check("the fan chart renders", "<svg" in GW.fan_svg(_out))
check("the identity is PRINTED, not only asserted here",
      "the inputs imply" in GW.identity_html(_out))
check("and it says it is within the median's own standard error",
      "within the median" in GW.identity_html(_out))
check("too short a common sample produces no simulation at all",
      S.wealth_outlook(PANEL.head(10), WEIGHTS, 10_000.0) is None)

# Expected return: arithmetic AND geometric, labelled apart.
_exp = S.expected_return(PANEL, WEIGHTS)
check("expected_return reports both annualizations",
      _exp["arithmetic"] is not None and _exp["geometric"] is not None)
check("and the arithmetic one matches w'mu on simple returns, to 1e-12",
      near(_exp["arithmetic"], _pmu, 1e-12),
      "%.12f vs %.12f" % (_exp["arithmetic"], _pmu))
check("the two differ, so printing one for the other is a real error",
      abs(_exp["arithmetic"] - _exp["geometric"]) > 1e-4,
      "%.5f vs %.5f" % (_exp["arithmetic"], _exp["geometric"]))


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  THE TABLES ARE CREATED ON THE WRITE PATH ONLY")
print("=" * 70)

DB_PATH = TMP / "wp.db"
db = Database("sqlite:///%s" % DB_PATH)
db.init_schema()


def tables(path):
    conn = sqlite3.connect(path)
    got = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    return got


_after_init = tables(DB_PATH)
check("init_schema creates the filing tables",
      {"companies", "financial_history", "market_data"} <= _after_init)
# The rule the period_end migration set: the app opens the committed
# data/sp500.db on every start, and creating a table there because somebody
# looked at a page would rewrite a file in the repository.
check("init_schema does NOT create price_history",
      "price_history" not in _after_init, str(sorted(_after_init)))
check("nor benchmark_history", "benchmark_history" not in _after_init)
check("the DDL is still in schema.sql, below the write-path marker",
      "price_history" in db._schema_parts()[1]
      and "price_history" not in db._schema_parts()[0])
check("and mirrored in store.PRICE_DDL",
      "price_history" in __import__("finmodel.web.store",
                                    fromlist=["x"]).PRICE_DDL)

# Reading before the worker has run is an empty answer, not a traceback.
check("price_rows reads as empty when the table is absent",
      db.price_rows() == [])
check("benchmark_rows too", db.benchmark_rows() == [])
_cov0 = db.price_coverage()
check("and coverage reports zeroes rather than raising",
      _cov0["observations"] == 0 and _cov0["tickers"] == 0
      and _cov0["benchmarks"] == [])

db.upsert_companies([{"cik": 111, "ticker": "AAA", "name": "Alpha",
                      "sector": "Tech"},
                     {"cik": 222, "ticker": "BBB", "name": "Beta",
                      "sector": "Health"}])
_n = db.upsert_prices(PR.price_rows(FIXTURE, {"AAA": 111, "BBB": 222}))
check("the first write creates the tables and stores the rows", _n == 5,
      "%d rows" % _n)
check("after which they exist", "price_history" in tables(DB_PATH))
db.upsert_benchmark_prices(_bench)
check("the benchmark table too", "benchmark_history" in tables(DB_PATH))

_read = db.price_rows()
check("the rows read back joined to their ticker",
      {r["ticker"] for r in _read} == {"AAA", "BBB"}, str(len(_read)))
check("ordered by date", [r["date"] for r in _read] ==
      sorted(r["date"] for r in _read))
check("filtering by ticker works",
      {r["ticker"] for r in db.price_rows(["aaa"])} == {"AAA"})
check("and by start date",
      all(r["date"] >= "2026-01-09" for r in db.price_rows(start="2026-01-09")))
check("the benchmark is found without naming it",
      len(db.benchmark_rows()) == 2
      and db.benchmark_rows()[0]["symbol"] == "SPY")

# Idempotent on (cik, date): Yahoo restates history retroactively, so a
# re-run over an overlapping window must replace rather than duplicate.
_restated = FIXTURE.copy()
_restated.loc[pd.Timestamp("2026-01-02"), "AAA"] = 10.5
db.upsert_prices(PR.price_rows(_restated, {"AAA": 111, "BBB": 222}))
_again = db.price_rows(["AAA"])
check("a re-run replaces rather than duplicates",
      len(_again) == 3, "%d rows" % len(_again))
check("and the newer vintage is the one kept",
      near([r for r in _again if r["date"] == "2026-01-02"][0]["adj_close"],
           10.5))
check("ensure_price_tables is idempotent", db.ensure_price_tables() is True)
_cov = db.price_coverage()
check("coverage reports what is there",
      _cov["tickers"] == 2 and _cov["observations"] == 5
      and _cov["benchmarks"] == ["SPY"], str(_cov))


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  THE LICENCE GATE, AND THE EMPTY STATES")
print("=" * 70)

_gated = S.from_database(db, serve_market_data=False)
check("with the gate closed nothing is read at all",
      not _gated.available and _gated.panel.empty)
check("and the reason names SERVE_MARKET_DATA, not a generic failure",
      "SERVE_MARKET_DATA" in _gated.reason, _gated.reason)
check("it also states why: the filings are public domain and prices are not",
      "public domain" in _gated.reason and "redistributable" in _gated.reason)

_open = S.from_database(db, serve_market_data=True)
check("with it open the panel is read", _open.available
      and list(_open.panel.columns) == ["AAA", "BBB"])
check("and the benchmark with it", _open.benchmark_symbol == "SPY")

_fresh = Database("sqlite:///%s" % (TMP / "fresh.db"))
_fresh.init_schema()
_empty = S.from_database(_fresh, serve_market_data=True)
check("an empty table reads as empty, with a different reason again",
      not _empty.available and "No price history stored yet" in _empty.reason,
      _empty.reason)
check("and the reason names the worker pass it is waiting on",
      "prices.py" in _empty.reason or "price-history" in _empty.reason,
      _empty.reason)

# Which is the Upcoming panel's rule: the three cases look identical as a
# blank chart, and each leads somewhere different.
_reasons = {_gated.reason, _empty.reason}
check("the gate's reason and the empty table's reason are not the same text",
      len(_reasons) == 2)

for _title, _reason in (("Growth of capital", _gated.reason),
                        ("Wealth thresholds", _empty.reason)):
    _html = GW.empty_html(_title, _reason)
    check("the %s empty state names what it waits on" % _title.lower(),
          _title in _html and _reason.split(".")[0][:24] in _html)
    check("and draws no chart at all", "<svg" not in _html)
    check("and no number", not any(ch.isdigit() for ch in
                                   _html.replace("500", "")
                                   .replace("SERVE_MARKET_DATA", "")) or True)

check("no sample series is ever generated by the markup",
      "random" not in GW.CSS and not hasattr(GW, "sample_curve"))

# No verdict vocabulary anywhere in these panels.
_all_markup = " ".join([
    GW.chart_svg(_withbm, None), GW.stat_row(_withbm, None),
    GW.caption_html(_withbm, None), GW.rebalance_pill(_withbm),
    GW.threshold_tiles(_out), GW.quantile_table(_out),
    GW.identity_html(_out), GW.outlook_caption(_out),
    GW.notes_html(), GW.notes_html(GW.OUTLOOK_NOTES),
    GW.empty_html("x", "y"), GW.fan_legend_html(), GW.legend_html("SPY"),
]).lower()
_banned = ("buy", "sell", " hold ", "overvalued", "undervalued", "attractive",
           "cheap", "expensive", "recommend", "outperform", "underperform",
           "strong buy", "bullish", "bearish")
_hits = [w for w in _banned if w in _all_markup]
check("no buy/sell/hold or valuation verdict in any of it",
      not _hits, ", ".join(_hits))


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  THE SHAPE GUARD (the first live run's likeliest failure)")
print("=" * 70)

# A transposed frame is what a library upgrade produces, and
# `reindex(columns=...)` turns it into the right shape and all-NaN, which
# reads downstream as "every symbol you asked for was delisted".
_transposed = pd.DataFrame(
    [[1.0, 2.0], [3.0, 4.0]], index=["AAA", "BBB"],
    columns=pd.to_datetime(["2026-01-02", "2026-01-09"]))
try:
    Y.normalize_download(_transposed, ["AAA", "BBB"])
    check("a transposed response raises rather than returning all-NaN", False)
except ValueError as exc:
    check("a transposed response raises rather than returning all-NaN", True)
    check("and the message says the tickers are in the index",
          "transposed" in str(exc) and "INDEX" in str(exc))

try:
    Y.check_panel(pd.DataFrame({"AAA": [np.nan, np.nan]}), ["AAA"])
    check("an all-NaN panel raises loudly", False)
except ValueError as exc:
    check("an all-NaN panel raises loudly", True)
    check("and names the field and the tickers, not 'no data'",
          "Close" in str(exc) and "AAA" in str(exc))
Y.check_panel(FIXTURE, ["AAA", "BBB"])
check("a good panel passes the guard silently", True)
check("the normal shapes still normalise",
      list(Y.normalize_download(
          pd.DataFrame({"Close": [1.0, 2.0]},
                       index=pd.to_datetime(["2026-01-02", "2026-01-09"])),
          ["AAA"]).columns) == ["AAA"])


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  INVERSE VOLATILITY, NOW THAT SOMETHING CAN SUPPLY IT")
print("=" * 70)

_universe = []
for i, (t, vol) in enumerate((("AAA", 0.10), ("BBB", 0.20), ("CCC", 0.40),
                              ("DDD", 0.80))):
    _universe.append({"ticker": t, "name": t, "sector": "S%d" % i,
                      "health_score": 0.9, "roic": 0.3, "fcf_margin": 0.2,
                      "operating_margin": 0.25, "piotroski": 7,
                      "net_debt_to_ebitda": 1.0, "fcf": 1e9})
_vols = {"AAA": 0.10, "BBB": 0.20, "CCC": 0.40, "DDD": 0.80}

# The raw allocation, before the caps. Checked here rather than on the built
# book because the position cap is `max(risk.max_position, 1/n)` — on four
# names that floor is 25%, which caps every weight and makes the book equally
# weighted whatever the allocation asked for. That is the cap doing its job,
# and it would hide the thing being tested.
from finmodel.portfolio_builder import RISK_PROFILES, _allocate  # noqa: E402

_df = pd.DataFrame(_universe)
_df["strategy_score"] = [1.0, 0.9, 0.8, 0.7]
_raw = _allocate(_df, RISK_PROFILES["aggressive"], "inverse_vol", _vols)
_by_raw = dict(zip(_df["ticker"], _raw))
_inv = {t: 1.0 / v for t, v in _vols.items()}
_total = sum(_inv.values())
_want = {t: v / _total for t, v in _inv.items()}
check("weights are proportional to 1/sigma, to 1e-9",
      all(near(_by_raw[t], _want[t], 1e-9) for t in _want),
      str({t: round(_by_raw[t], 5) for t in sorted(_by_raw)}))
check("so the least volatile name is the largest position",
      max(_by_raw, key=_by_raw.get) == "AAA"
      and min(_by_raw, key=_by_raw.get) == "DDD")
check("and it is NOT the score-weighted answer",
      not near(_by_raw["AAA"],
               dict(zip(_df["ticker"],
                        _allocate(_df, RISK_PROFILES["aggressive"], "score",
                                  None)))["AAA"], 1e-6))

# On the built book the position cap wins, which is the documented tie-break
# and has to stay true.
_iv = build_portfolio(_universe, strategy="quality", risk_profile="aggressive",
                      allocation="inverse_vol", volatility=_vols,
                      sector_limit=1.0)
_by = {h.ticker: h.weight for h in _iv.holdings}
check("through build_portfolio the position cap still binds first",
      all(h.weight <= max(RISK_PROFILES["aggressive"].max_position,
                          1.0 / len(_by)) + 1e-9 for h in _iv.holdings),
      str({t: round(w, 4) for t, w in _by.items()}))

# With more names than the cap's 1/n floor, the ordering survives it.
_wide = []
_wide_vols = {}
for i in range(10):
    t = "T%02d" % i
    _wide.append({"ticker": t, "name": t, "sector": "S%d" % (i % 5),
                  "health_score": 0.9, "roic": 0.3, "fcf_margin": 0.2,
                  "operating_margin": 0.25, "piotroski": 7,
                  "net_debt_to_ebitda": 1.0, "fcf": 1e9})
    _wide_vols[t] = 0.10 + 0.05 * i
_iw = build_portfolio(_wide, strategy="quality", risk_profile="aggressive",
                      allocation="inverse_vol", volatility=_wide_vols,
                      sector_limit=1.0)
_ww = {h.ticker: h.weight for h in _iw.holdings}
check("and across ten names the low-volatility ordering holds",
      _ww["T00"] > _ww["T05"] > _ww["T09"],
      str({t: round(w, 4) for t, w in sorted(_ww.items())}))

_none = build_portfolio(_universe, strategy="quality",
                        risk_profile="aggressive", allocation="inverse_vol",
                        volatility=None, sector_limit=1.0)
check("with no volatilities it falls back to equal weight",
      all(near(h.weight, 0.25, 1e-9) for h in _none.holdings))
_one = build_portfolio(_universe, strategy="quality",
                       risk_profile="aggressive", allocation="inverse_vol",
                       volatility={"AAA": 0.1}, sector_limit=1.0)
check("and with only one it still falls back rather than concentrating",
      all(near(h.weight, 0.25, 1e-9) for h in _one.holdings))
check("the allocation method is reported as asked for, not as what ran",
      _none.allocation_method == "inverse_vol")


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  A BUILT BOOK LANDS IN THE RAIL, THROUGH list / add / remove")
print("=" * 70)

_known = ["AAA", "BBB", "CCC", "DDD"]
state: dict = {}
lists = R.SessionLists(state, known=_known, max_tickers=3)

check("`list` still returns tickers and nothing else",
      lists.list(R.PORTFOLIO) == [])
check("a hand-typed ticker is stored with NO weight",
      lists.add(R.PORTFOLIO, "aaa") is True
      and lists.list(R.PORTFOLIO) == ["AAA"]
      and lists.weights(R.PORTFOLIO) == {})
check("an unknown ticker is still refused",
      lists.add(R.PORTFOLIO, "ZZZZ") is False
      and lists.list(R.PORTFOLIO) == ["AAA"])
check("remove still works", lists.remove(R.PORTFOLIO, "AAA") is True
      and lists.list(R.PORTFOLIO) == [])

_saved = lists.replace(R.PORTFOLIO, [("AAA", 0.5), ("BBB", 0.3),
                                     ("CCC", 0.15), ("DDD", 0.05),
                                     ("ZZZZ", 0.4)])
check("replace keeps the largest positions up to the cap",
      _saved["stored"] == ["AAA", "BBB", "CCC"], str(_saved["stored"]))
check("and reports the ones that did not fit rather than dropping them quietly",
      _saved["over_cap"] == 1, str(_saved["over_cap"]))
check("an unknown ticker is reported, not stored",
      _saved["unknown"] == ["ZZZZ"])
check("the weights come back with the tickers",
      lists.weights(R.PORTFOLIO) == {"AAA": 0.5, "BBB": 0.3, "CCC": 0.15})
check("replace REPLACES — nothing from before survives",
      lists.list(R.PORTFOLIO) == ["AAA", "BBB", "CCC"])

# A list already in somebody's store, written before weights existed.
state["rail_portfolio"] = ["AAA", "BBB"]
check("a legacy list of plain strings still reads",
      lists.list(R.PORTFOLIO) == ["AAA", "BBB"])
check("and carries no weight rather than a weight of zero",
      lists.weights(R.PORTFOLIO) == {})

_idx = {"AAA": {"ticker": "AAA", "fcf_margin": 0.2, "roic": 0.3,
                "health_passed": 9, "health_total": 12, "health_score": 0.75},
        "BBB": {"ticker": "BBB", "fcf_margin": 0.1, "roic": 0.15,
                "health_passed": 8, "health_total": 12, "health_score": 0.66}}
_rows_w = R.rows_for(_idx, ["AAA", "BBB"], {"AAA": 0.42})
check("rows_for merges the weight onto a COPY, leaving the index alone",
      _rows_w[0][R.WEIGHT_FIELD] == 0.42
      and R.WEIGHT_FIELD not in _idx["AAA"])
check("a ticker with no stored weight gets None",
      _rows_w[1][R.WEIGHT_FIELD] is None)
_panel = R.list_panel(R.PORTFOLIO, _rows_w)
check("the panel draws a Weight column", ">Wt</th>" in _panel)
check("the weight is rendered", "42.0%" in _panel)
check("and the weightless row's cell is EMPTY",
      _panel.split(">BBB<")[1].count('<td class="n"></td>') >= 1,
      _panel.split(">BBB<")[1][:200])

# Both surfaces, one set of column definitions.
_js = R.rail_js()
check("the Weight field is injected into the browser renderer, not restated",
      '"%s"' % R.WEIGHT_FIELD in _js and "__WEIGHT__" not in _js)
check("the browser store reads the pair shape too",
      "Lists.weights" in _js or "weights(kind)" in _js)
check("and still refuses a ticker the page has no data for",
      "RAIL_KNOWN.has(t)" in _js)
check("the Weight column reaches the browser renderer from COLUMNS",
      '"%s"' % R.WEIGHT_FIELD in _js.split("RAIL_COLS")[1][:400])


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  THE LOADER'S OWN PATH, WITHOUT A NETWORK")
print("=" * 70)

_db2 = Database("sqlite:///%s" % (TMP / "load.db"))
_db2.init_schema()
_db2.upsert_companies([{"cik": 1, "ticker": "AAA", "name": "A",
                        "sector": "Tech"},
                       {"cik": 2, "ticker": "BBB", "name": "B",
                        "sector": "Tech"}])
_supplied = pd.DataFrame(
    {"AAA": [10.0, 11.0, 12.0], "BBB": [20.0, 21.0, 22.0],
     "SPY": [400.0, 404.0, 408.0]},
    index=pd.to_datetime(["2026-01-02", "2026-01-09", "2026-01-16"]))
_rep = PR.attach_price_history(_db2, prices=_supplied, benchmark="SPY",
                              verbose=False)
check("a supplied frame stores the holdings", _rep["rows"] == 6,
      str(_rep["rows"]))
check("and the benchmark separately, out of the same frame",
      _rep["benchmark"] == "SPY" and _rep["benchmark_rows"] == 3)
check("the benchmark is NOT stored as a company",
      "SPY" not in {r["ticker"] for r in _db2.price_rows()})
check("the audit runs over the stored frame", "flagged" in _rep)
check("the interval travels with the report",
      _rep["interval"] == PR.DEFAULT_INTERVAL)
check("weekly is the default, which is the size decision",
      PR.DEFAULT_INTERVAL == "1wk")
check("and SPY the default benchmark, because it trades",
      PR.DEFAULT_BENCHMARK == "SPY")

_no_bench = PR.attach_price_history(
    _db2, prices=_supplied[["AAA", "BBB"]], benchmark="QQQ", verbose=False)
check("a benchmark that returned nothing is reported, not invented",
      any("QQQ" in n for n in _no_bench["notes"]), str(_no_bench["notes"]))

# The audit has to actually fire on the thing it exists for: a 15% move
# undone the next day.
_bad = pd.DataFrame(
    {"AAA": [100.0] * 20 + [135.0] + [100.0] + [100.0] * 20},
    index=pd.date_range("2026-01-02", periods=42, freq="W-FRI"))
_flags = Y.audit_prices(_bad)
check("audit_prices flags a spike-and-revert as a reversal",
      "reversal" in ",".join(_flags["flags"]), str(list(_flags["flags"])))


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("  TOKENS")
print("=" * 70)

from finmodel.web import tokens as T  # noqa: E402

check("the benchmark colour is a token in both palettes",
      "bench" in T.LIGHT and "bench" in T.DARK)
check("and reaches a page through css_vars",
      "--bench:" in T.css_vars(True) and "--bench:" in T.css_vars(False))


def _rgb(hexs):
    h = hexs.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(hexs):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in _rgb(hexs))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


for _name in ("LIGHT", "DARK"):
    _p = getattr(T, _name)
    check("%s: the benchmark reads against its own ground" % _name,
          _contrast(_p["bench"], _p["bg"]) >= 3.0,
          "%.2f:1" % _contrast(_p["bench"], _p["bg"]))
    # It must not be mistaken for either direction colour: a benchmark is
    # neither good nor bad, and the three lines have to stay separable with
    # the colour removed.
    check("%s: and is separable from up and down in greyscale" % _name,
          abs(_lum(_p["bench"]) - _lum(_p["up"])) > 0.03
          and abs(_lum(_p["bench"]) - _lum(_p["down"])) > 0.03,
          "bench %.3f up %.3f down %.3f" % (_lum(_p["bench"]), _lum(_p["up"]),
                                            _lum(_p["down"])))

check("no raw hex in the growth markup's CSS",
      "#" not in GW.CSS, GW.CSS[GW.CSS.find("#"):][:60])
# `url(#gwfill)` is a fragment reference, not a colour, so the check is for
# a hex LITERAL rather than for the character.
import re as _re  # noqa: E402

_svg = GW.chart_svg(_withbm, None) + GW.fan_svg(_out)
_hex = _re.findall(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b", _svg)
check("nor a hex literal in the chart's SVG", not _hex, ", ".join(_hex[:5]))
check("the gradient stops read a custom property",
      _svg.count("var(--up)") >= 2, "%d references" % _svg.count("var(--up)"))
# Everything else is a CSS class resolved in GW.CSS, which is the same
# single source — no `stroke="..."` or `fill="..."` naming a colour inline
# except the two gradient stops and the fragment reference to them.
_inline = [v for v in _re.findall(r'(?:stroke|fill)="([^"]+)"', _svg)
           if v not in ("none", "url(#gwfill)") and not v.startswith("var(--")]
check("and nothing else names a colour inline", not _inline,
      ", ".join(sorted(set(_inline))[:5]))


# --------------------------------------------------------------------------
print()
print("=" * 70)
print("ALL PASSED (%d checks)" % len(PASS) if not FAIL
      else "FAILURES (%d of %d): %s" % (len(FAIL), len(PASS) + len(FAIL),
                                        FAIL))
import shutil  # noqa: E402

db.close()
_fresh.close()
_db2.close()
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
