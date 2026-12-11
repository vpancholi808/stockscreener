"""Growth of capital, and where the capital could land.

The markup for the two panels the Portfolio page gains, kept here rather
than in the view for the reason atlas.py, rail.py, book.py and detail.py
are: one module draws it, so a second surface cannot draw a different
chart. The data comes from `web/series.py`; nothing here computes a
statistic and nothing here reads a database.

Drawn to `.design/replay.html` and `.design/var.html`:

  * the growth chart — legend, "Growth of $X · Weeks of A to B", the
    dotted baseline at the invested capital, rebalance ticks, the five-tile
    stat row beneath, and the linear/log and range controls;
  * the wealth-threshold panel — fan chart, four threshold tiles, and the
    quantile table with its standard-error column.

EVERY CONTROL DOES SOMETHING
----------------------------
The range and scale segments are rendered from state the caller passes in
and the caller owns the widgets, under Streamlit as real controls restyled
through `st-key-*`. Dead chrome would be worse than no chrome.

NO SERIES IS EVER INVENTED
--------------------------
`empty_html` is what these panels render until the table has rows, and it
names what it is waiting on — the rule the Upcoming panel follows. An
earlier draft of that panel shipped plausible sample dates and was
rejected; a chart that silently falls back to a generated series is the
same failure with better manners. The previews in `.design/` are
synthetic and say so on their face.

COLOUR
------
`--up` for the book, `--bench` for the benchmark, `--down` for a loss
threshold, and nothing else. The benchmark is neither good nor bad, so it
takes neither of the direction colours; it also carries a dash pattern, so
the two lines are separable with colour removed. Every value resolves
through tokens.py.
"""
from __future__ import annotations

import html
import math
from typing import Optional, Sequence

from . import detail as D

# The growth chart's geometry, measured off `.design/replay.html`.
CW, CH, CL, CR, CT, CB = 960, 380, 74, 16, 18, 46
GRID_TICKS = 5

# The fan chart's, measured off `.design/var.html`. The right margin is
# wide because the "invested" and threshold rules carry their labels
# outside the plot.
FW, FH, FL, FR, FT, FB = 1020, 330, 76, 70, 16, 38

# The range segments. `None` is every bar stored.
RANGES = (("6M", 26), ("1Y", 53), ("3Y", 157), ("MAX", None))
SCALES = (("Linear", "lin"), ("Log", "log"))


def _money(v: Optional[float]) -> str:
    """Whole currency units, grouped, with a real minus sign."""
    if v is None or v != v:
        return ""
    return ("$%s" % format(int(round(v)), ",d")).replace("-", "−")


def _pp(v: Optional[float], digits: int = 1) -> str:
    """A signed percentage. Empty when absent — never a dash, never a zero."""
    if v is None or v != v:
        return ""
    return ("%s%.*f%%" % ("+" if v >= 0 else "−", digits, abs(100.0 * v)))


def _pct(v: Optional[float], digits: int = 1) -> str:
    if v is None or v != v:
        return ""
    return ("%.*f%%" % (digits, 100.0 * v)).replace("-", "−")


def _window(curve, bars: Optional[int]) -> dict:
    """The slice on screen, with BOTH lines rebased to the same capital.

    Rebasing matters: a shorter range starts at a different point on each
    line, and leaving them un-rebased silently compares two different
    starting values and draws a gap that was never there.
    """
    n = len(curve.dates)
    keep = n if not bars else max(2, min(int(bars), n))
    i0 = n - keep
    dates = curve.dates[i0:]
    pf = [float(x) for x in curve.portfolio[i0:]]
    bm = [float(x) for x in curve.benchmark[i0:]] if curve.benchmark else []
    cap = float(curve.capital)
    if pf and pf[0] > 0:
        pf = [x / pf[0] * cap for x in pf]
    if bm and bm[0] > 0:
        bm = [x / bm[0] * cap for x in bm]
    return {"dates": dates, "pf": pf, "bm": bm, "capital": cap,
            "rebalance": [i - i0 for i in curve.rebalance if i >= i0]}


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _month(iso: str) -> str:
    """"2026-03-16" -> "Mar 26". The x-axis label, as drawn."""
    try:
        year, mon, _ = str(iso).split("-")
        return "%s %s" % (MONTHS[int(mon) - 1], year[2:])
    except (ValueError, IndexError):
        return str(iso)


def chart_svg(curve, bars: Optional[int] = 53, scale: str = "lin") -> str:
    """The growth-of-capital chart: both lines, the baseline, the ticks.

    The dotted rule sits at the INVESTED capital, not at the series
    minimum, so the area a reader sees is money made or lost rather than a
    shape scaled to its own range — the argument atlas.py makes for its
    zero baseline, applied to a wealth path.
    """
    v = _window(curve, bars)
    pf, bm = v["pf"], v["bm"]
    if len(pf) < 2:
        return ""
    cap = v["capital"]
    values = pf + bm + [cap]
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.12 or max(abs(hi) * 0.02, 1.0)
    lo, hi = lo - pad, hi + pad

    use_log = scale == "log" and lo > 0
    if use_log:
        llo, lhi = math.log(max(lo, 1e-9)), math.log(max(hi, 1e-9))

        def y_of(value):
            frac = ((math.log(max(value, 1e-9)) - llo) / (lhi - llo)
                    if lhi > llo else 0.5)
            return CT + (1 - frac) * (CH - CT - CB)
    else:
        def y_of(value):
            frac = (value - lo) / (hi - lo) if hi > lo else 0.5
            return CT + (1 - frac) * (CH - CT - CB)

    def x_of(i):
        return CL + (i / (len(pf) - 1)) * (CW - CL - CR)

    grid, labels = "", ""
    for k in range(GRID_TICKS):
        if use_log:
            value = math.exp(llo + (lhi - llo) * k / (GRID_TICKS - 1))
        else:
            value = lo + (hi - lo) * k / (GRID_TICKS - 1)
        y = y_of(value)
        grid += '<line class="gw-g" x1="%d" y1="%.1f" x2="%d" y2="%.1f"/>' % (
            CL, y, CW - CR, y)
        labels += ('<text class="gw-yl" x="%d" y="%.1f">%s</text>'
                   % (CL - 10, y + 4, html.escape(_money(value))))

    def points(series):
        return " ".join("%.1f,%.1f" % (x_of(i), y_of(x))
                        for i, x in enumerate(series))

    pf_points = points(pf)
    area = "%d,%d %s %.1f,%d" % (CL, CH - CB, pf_points,
                                 x_of(len(pf) - 1), CH - CB)

    bm_line = ""
    if len(bm) == len(pf):
        bm_line = ('<polyline class="gw-bm" points="%s" fill="none"/>'
                   % points(bm))

    y_cap = y_of(cap)
    base = ('<line class="gw-base" x1="%d" y1="%.1f" x2="%d" y2="%.1f"/>'
            '<text class="gw-bl" x="%d" y="%.1f">invested</text>'
            % (CL, y_cap, CW - CR, y_cap, CW - CR - 2, y_cap - 6))

    step = max(1, round(len(pf) / 7))
    x_labels = "".join(
        '<text class="gw-xl" x="%.1f" y="%d">%s</text>'
        % (x_of(i), CH - 16, html.escape(_month(v["dates"][i])))
        for i in range(0, len(pf), step))

    marks = "".join(
        '<rect class="gw-rb" x="%.1f" y="%d" width="3" height="7" rx="1.5">'
        '<title>Rebalanced %s</title></rect>'
        % (x_of(i) - 1.5, CH - CB - 6, html.escape(v["dates"][i]))
        for i in v["rebalance"] if 0 <= i < len(pf))

    return (
        '<svg class="gw-c" viewBox="0 0 %d %d" width="100%%" height="%d" '
        'role="img" aria-label="Growth of %s from %s to %s">'
        '<defs><linearGradient id="gwfill" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="var(--up)" stop-opacity=".22"/>'
        '<stop offset="1" stop-color="var(--up)" stop-opacity="0"/>'
        '</linearGradient></defs>%s%s'
        '<polygon points="%s" fill="url(#gwfill)"/>%s'
        '<polyline class="gw-pf" points="%s" fill="none"/>%s%s%s</svg>'
        % (CW, CH, CH, html.escape(_money(cap)),
           html.escape(v["dates"][0]), html.escape(v["dates"][-1]),
           grid, labels, area, bm_line, pf_points, base, marks, x_labels))


def stat_row(curve, bars: Optional[int] = 53) -> str:
    """The five tiles under the chart, on the window actually drawn.

    Final value, total return, the gap to the benchmark, max drawdown and
    volatility. A reading the window cannot support is an EMPTY tile value,
    which is why the benchmark tile goes blank rather than reporting a gap
    against nothing.
    """
    v = _window(curve, bars)
    pf, bm = v["pf"], v["bm"]
    if len(pf) < 2:
        return ""
    total = pf[-1] / pf[0] - 1.0
    from .series import _max_drawdown, _path_volatility
    dd = _max_drawdown(pf)
    vol = _path_volatility(pf, curve.periods_per_year)
    bench_total = (bm[-1] / bm[0] - 1.0) if len(bm) == len(pf) and bm else None
    excess = None if bench_total is None else total - bench_total
    bench_dd = _max_drawdown(bm) if len(bm) == len(pf) and bm else None
    label = curve.benchmark_symbol or "benchmark"

    tiles = [
        ("Final value", _money(pf[-1]), "from %s" % _money(pf[0]),
         total >= 0),
        ("Total return", _pp(total), "over the window", total >= 0),
        ("vs %s" % label,
         ("%s pp" % _pp(excess)) if excess is not None else "",
         ("%s %s" % (label, _pp(bench_total))) if bench_total is not None
         else "no benchmark series stored",
         None if excess is None else excess >= 0),
        ("Max drawdown", _pct(dd),
         ("%s %s" % (label, _pct(bench_dd))) if bench_dd is not None else "",
         False if dd else None),
        ("Volatility", _pct(vol),
         "annualised from %d bars/yr" % curve.periods_per_year, None),
    ]
    cells = ""
    for lab, value, sub, good in tiles:
        cls = "" if good is None else (" up" if good else " down")
        cells += ('<div class="gw-s"><div class="gw-sl">%s</div>'
                  '<div class="gw-sv%s">%s</div><div class="gw-ss">%s</div>'
                  '</div>' % (html.escape(lab), cls if value else "",
                              html.escape(value), html.escape(sub)))
    return '<div class="gw-stats">%s</div>' % cells


def legend_html(symbol: str = "") -> str:
    """The two-line legend. The dash pattern is repeated from the chart, so
    the key works for a reader who cannot separate the two hues."""
    return (
        '<div class="gw-leg">'
        '<span><svg width="22" height="8" aria-hidden="true">'
        '<line x1="0" y1="4" x2="22" y2="4" stroke="var(--up)" '
        'stroke-width="2.2"/></svg>Portfolio</span>'
        '<span><svg width="22" height="8" aria-hidden="true">'
        '<line x1="0" y1="4" x2="22" y2="4" stroke="var(--bench)" '
        'stroke-width="2.2" stroke-dasharray="4 3"/></svg>%s</span></div>'
        % html.escape(symbol or "Benchmark"))


def caption_html(curve, bars: Optional[int] = 53) -> str:
    """"Growth of $10,000 · Weeks of A to B", as drawn.

    The unit comes from the series' own frequency rather than being
    assumed: a monthly panel labelled "Weeks" is the sort of error nobody
    reads twice.
    """
    v = _window(curve, bars)
    if not v["dates"]:
        return ""
    unit = {252: "Days", 52: "Weeks", 12: "Months",
            4: "Quarters"}.get(curve.periods_per_year, "Periods")
    return ('<p class="gw-sub">Growth of <b>%s</b> &middot; %s of %s to %s</p>'
            % (html.escape(_money(curve.capital)), html.escape(unit),
               html.escape(v["dates"][0]), html.escape(v["dates"][-1])))


def rebalance_pill(curve) -> str:
    """What the curve actually is, stated where a reader will read it.

    It says "re-run on today's holdings", not "point in time", because that
    is what it is: the screen ran once, on the filings available now, and
    the result was then carried back over past prices. A point-in-time
    replay re-runs the screen at each rebalance date with `as_of=DATE`, and
    labelling this one as though it had would be the most flattering lie on
    the page.
    """
    if not curve.rebalance_label:
        return ('<div class="gw-cap">Held unchanged, <b>no rebalancing</b>'
                '</div>')
    return ('<div class="gw-cap">Rebalanced <b>%s</b> &middot; re-run on '
            'today’s holdings, not point in time</div>'
            % html.escape(curve.rebalance_label))


def segments_html(name: str, options: Sequence[tuple], current) -> str:
    """A read-only segmented control, for a surface that owns no widgets.

    Under Streamlit the caller supplies real widgets instead and this is
    not used; it exists so a static surface can draw the same chrome
    rather than the two diverging.
    """
    out = ['<div class="gw-seg" data-seg="%s">' % html.escape(name)]
    for label, value in options:
        pressed = "true" if value == current else "false"
        out.append('<button type="button" data-v="%s" aria-pressed="%s">%s'
                   '</button>'
                   % (html.escape(str(value), quote=True), pressed,
                      html.escape(label)))
    out.append("</div>")
    return "".join(out)


# ------------------------------------------------------------ the fan panel
def fan_svg(outlook) -> str:
    """The fan chart: two percentile bands, the median, two marked rules.

    Bands are per 1.00 invested in `outlook.bands`; they are multiplied by
    the capital here so the axis is money, which is the question the panel
    answers. The 95% threshold carries its own value as a label because a
    rule with no number on it is decoration.
    """
    bands, steps = outlook.bands or {}, list(outlook.steps or ())
    need = (0.05, 0.25, 0.50, 0.75, 0.95)
    if not steps or any(q not in bands for q in need):
        return ""
    cap = float(outlook.capital)
    series = {q: [float(x) * cap for x in bands[q]] for q in need}
    n = min(len(steps), min(len(series[q]) for q in need))
    if n < 2:
        return ""
    values = series[0.05][:n] + series[0.95][:n] + [cap]
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.08 or max(abs(hi) * 0.02, 1.0)
    lo, hi = lo - pad, hi + pad

    def x_of(i):
        return FL + (i / (n - 1)) * (FW - FL - FR)

    def y_of(value):
        frac = (value - lo) / (hi - lo) if hi > lo else 0.5
        return FT + (1 - frac) * (FH - FT - FB)

    grid, labels = "", ""
    for k in range(5):
        value = lo + (hi - lo) * k / 4
        y = y_of(value)
        grid += '<line class="gw-g" x1="%d" y1="%.1f" x2="%d" y2="%.1f"/>' % (
            FL, y, FW - FR, y)
        labels += ('<text class="gw-yl" x="%d" y="%.1f">%s</text>'
                   % (FL - 10, y + 4, html.escape(_money(value))))

    def band(upper, lower):
        up = " ".join("%.1f,%.1f" % (x_of(i), y_of(upper[i]))
                      for i in range(n))
        dn = " ".join("%.1f,%.1f" % (x_of(i), y_of(lower[i]))
                      for i in reversed(range(n)))
        return "%s %s" % (up, dn)

    y_cap = y_of(cap)
    threshold = cap * (1.0 + (outlook.quantiles or {}).get(0.05, 0.0))
    y_thr = y_of(threshold)

    x_labels = ""
    step = max(1, round(n / 6))
    for i in range(0, n, step):
        months = steps[i] * outlook.horizon_years * 12
        x_labels += ('<text class="gw-xl" x="%.1f" y="%d">%dm</text>'
                     % (x_of(i), FH - 14, round(months)))

    median = " ".join("%.1f,%.1f" % (x_of(i), y_of(series[0.50][i]))
                      for i in range(n))
    return (
        '<svg class="gw-f" viewBox="0 0 %d %d" width="100%%" height="%d" '
        'role="img" aria-label="Simulated wealth bands over %g year(s)">'
        '%s%s<polygon class="gw-b1" points="%s"/>'
        '<polygon class="gw-b2" points="%s"/>'
        '<line class="gw-base" x1="%d" y1="%.1f" x2="%d" y2="%.1f"/>'
        '<text class="gw-bl2" x="%d" y="%.1f">invested</text>'
        '<line class="gw-vthr" x1="%d" y1="%.1f" x2="%d" y2="%.1f"/>'
        '<text class="gw-tl" x="%d" y="%.1f">%s</text>'
        '<polyline class="gw-pf" points="%s" fill="none"/>%s</svg>'
        % (FW, FH, FH, outlook.horizon_years,
           grid, labels,
           band(series[0.95][:n], series[0.05][:n]),
           band(series[0.75][:n], series[0.25][:n]),
           FL, y_cap, FW - FR, y_cap, FW - FR + 6, y_cap + 4,
           FL, y_thr, FW - FR, y_thr, FW - FR + 6, y_thr + 4,
           html.escape(_money(threshold)), median, x_labels))


def fan_legend_html() -> str:
    return (
        '<div class="gw-leg2">'
        '<span><i class="gw-sw b1"></i>5th–95th percentile</span>'
        '<span><i class="gw-sw b2"></i>25th–75th</span>'
        '<span><i class="gw-sw md"></i>median path</span>'
        '<span><i class="gw-sw th"></i>95% threshold</span></div>')


def threshold_tiles(outlook) -> str:
    """The four tiles: two thresholds, the median, the chance of ending down.

    Expected shortfall is printed beside every VaR. Holding variance fixed,
    a fat-tailed model moves mass from the shoulders to the far tail, so
    inside the crossover a Student-t 95% VaR reads LOWER than a normal one
    and the portfolio looks safer for having admitted fat tails. ES
    averages everything past the cut and has no crossover, which is the
    whole argument for showing it here.
    """
    q = outlook.quantiles or {}
    cap = float(outlook.capital)

    def at(p):
        return _money(cap * (1.0 + q[p])) if p in q else ""

    tiles = [
        ("95% of the time, above", at(0.05),
         "VaR %s · ES %s" % (_pct(outlook.var95), _pct(outlook.es95)), "down"),
        ("99% of the time, above", at(0.01),
         "VaR %s · ES %s" % (_pct(outlook.var99), _pct(outlook.es99)), "down"),
        ("Median outcome", at(0.50),
         ("%s over %g year(s)" % (_pp(q.get(0.50)), outlook.horizon_years))
         if 0.50 in q else "", "up"),
        ("Chance of ending down", _pct(outlook.probability_below),
         ("median worst drop %s" % _pct(outlook.drawdown_median))
         if outlook.drawdown_median is not None else "", ""),
    ]
    cells = ""
    for lab, value, sub, cls in tiles:
        cells += ('<div class="gw-t"><div class="gw-tl2">%s</div>'
                  '<div class="gw-tv %s">%s</div><div class="gw-ts">%s</div>'
                  '</div>' % (html.escape(lab), cls if value else "",
                              html.escape(value), html.escape(sub)))
    return '<div class="gw-thr">%s</div>' % cells


QUANTILE_ROWS = (("Worst 1%", 0.01), ("Worst 5%", 0.05), ("Worst 10%", 0.10),
                 ("Lower quartile", 0.25), ("Median", 0.50),
                 ("Upper quartile", 0.75), ("Best 10%", 0.90),
                 ("Best 5%", 0.95), ("Best 1%", 0.99))


def quantile_table(outlook) -> str:
    """Outcome | return | wealth | standard error.

    The standard-error column is the reason this table exists rather than
    four numbers in a sentence. `sqrt(p(1-p)/n)/f(q)` with the density from
    the spacing of the order statistics: the same path count gives a far
    noisier 99% than 95%, because the density out there is thinner, and a
    VaR printed to four decimals off a thousand paths is mostly noise. The
    only way a reader can know is if the number carries its error.
    """
    q = outlook.quantiles or {}
    ses = outlook.stderr or {}
    cap = float(outlook.capital)
    body = ""
    for label, p in QUANTILE_ROWS:
        if p not in q:
            continue
        value = q[p]
        se = ses.get(p)
        body += ('<tr><td class="rl">%s</td><td class="n %s">%s</td>'
                 '<td class="n">%s</td><td class="n gw-se">%s</td></tr>'
                 % (html.escape(label), "up" if value >= 0 else "down",
                    html.escape(_pp(value)),
                    html.escape(_money(cap * (1.0 + value))),
                    html.escape("± %.2f pp" % (100 * se)
                                if se is not None else "")))
    if not body:
        return ""
    return ('<table class="co-t"><thead><tr><th>Outcome</th>'
            '<th class="n">Return</th><th class="n">Wealth</th>'
            '<th class="n">Standard error</th></tr></thead>'
            '<tbody>%s</tbody></table>' % body)


def outlook_caption(outlook) -> str:
    model = {"t": "Student-t (df %g)" % outlook.df, "normal": "Gaussian",
             "bootstrap": "iid bootstrap of the realised returns",
             "block": "block bootstrap of the realised returns"
             }.get(outlook.model, outlook.model)
    return ('<p class="gw-sub">Where <b>%s</b> could stand after <b>%g '
            'year(s)</b> &middot; %s simulated paths, %s</p>'
            % (html.escape(_money(outlook.capital)), outlook.horizon_years,
               format(outlook.n_paths, ",d"), html.escape(model)))


def identity_html(outlook) -> str:
    """The self-check, printed rather than only asserted in a test.

    The median compound return must reproduce
    `exp(k*(ln(1+mu/k) - sigma^2/(2k))) - 1` computed with `w'mu` and
    `w'Sigma w`. Showing both next to each other is what makes the drift
    error visible on real output: feed the geometric mean into the drift
    slot and the simulated median drops away from the implied one by about
    sigma^2/2, which no other number on the page would reveal.
    """
    if outlook.implied_median is None or outlook.median is None:
        return ""
    se = (outlook.stderr or {}).get(0.50)
    within = ("" if se is None else
              (" — within the median’s own standard error"
               if abs(outlook.identity_gap or 0) <= 3 * se
               else " — OUTSIDE three standard errors of the median, which "
                    "means the drift and the inputs disagree"))
    return ('<p class="gw-id">Simulated median <b>%s</b> against the '
            '<b>%s</b> the inputs imply (μ %s arithmetic, σ %s)%s.</p>'
            % (html.escape(_pp(outlook.median, 2)),
               html.escape(_pp(outlook.implied_median, 2)),
               html.escape(_pct(outlook.mu)), html.escape(_pct(outlook.sigma)),
               html.escape(within)))


# ----------------------------------------------------------- empty states
def empty_html(title: str, reason: str, waiting: str = "") -> str:
    """What a panel renders with no series: the reason, and nothing else.

    No sample curve, no assumed distribution, no placeholder axis. The
    reason has to distinguish the cases a blank chart cannot: the licence
    gate is closed, the table has no rows yet, these particular holdings
    have none, or the history is too short to measure. Each is a different
    fact and each leads somewhere different.
    """
    body = html.escape(reason)
    if waiting:
        body += "<br>" + html.escape(waiting)
    return ('<div class="co-gap gw-gap"><h3>%s</h3><p>%s</p></div>'
            % (html.escape(title), body))


NOTES = (
    "<b>Both lines share one price source, one vintage and one calendar.</b> "
    "A benchmark pulled on a different vintage or aligned on different dates "
    "produces a gap that is entirely bookkeeping.",
    "<b>Dividends are treated the same way on both sides.</b> Both series are "
    "adjusted closes, so both are total return. A price-return strategy "
    "against a total-return benchmark loses roughly the dividend yield every "
    "year and reads as a strategy failure.",
    "<b>A security that did not trade cannot be held.</b> Filing coverage is "
    "not price coverage: a spun-out company can file several years of "
    "carve-out financials while its stock has months of history. A holding "
    "whose series is shorter than the window has an empty cell, and a "
    "holding dropped from the curve is named above it.",
    "<b>This is not a point-in-time backtest.</b> The screen ran once, on the "
    "filings public today, and the holdings were then carried back over past "
    "prices. A replay re-runs the screen at each rebalance date with "
    "<code>as_of=DATE</code>; without that, today’s winners are scored "
    "against the period in which they won.",
)

OUTLOOK_NOTES = (
    "<b>Every quantile carries its own standard error</b>, "
    "<code>sqrt(p(1−p)/n)/f(q)</code> with the density taken from the spacing "
    "of the order statistics. The 99% figure is noisier than the 95% because "
    "the density out there is thinner.",
    "<b>Expected shortfall is shown beside every VaR.</b> Holding variance "
    "fixed, a fat-tailed model moves mass from the shoulders to the far tail, "
    "so inside the crossover a Student-t quantile sits closer to the mean and "
    "a 95% VaR can read lower under fat tails. ES averages everything past "
    "the cut, so it has no crossover.",
    "<b>A simulation is not evidence.</b> It reproduces whatever was assumed. "
    "The mean, the covariance and the dependence here are measured from the "
    "stored series rather than assumed, which is what makes it worth running "
    "— but the only part that can be falsified is a backtest of the VaR "
    "against realised returns, Kupiec for coverage and Christoffersen for "
    "independence, and a passing Christoffersen at 99% means none was "
    "detected rather than that none is there.",
)


def notes_html(notes: Sequence[str] = NOTES) -> str:
    return '<p class="gw-note">%s</p>' % "<br>".join(notes)


# --------------------------------------------------------------------- CSS
# Every colour is a token: `--up` the book, `--bench` the benchmark,
# `--down` a loss threshold, `--faint` the labels, `--line` the hairlines.
# No hex appears here, which is what keeps both themes correct from one
# definition.
CSS = """
.gw-leg{display:flex;gap:20px;align-items:center;flex-wrap:wrap}
.gw-leg span{display:inline-flex;align-items:center;gap:8px;font-size:12.5px;
  color:var(--mute)}
.gw-leg svg{flex:none}
/* 14px/1.45 and 11.5px/1.75 are the approved sizes, and these two are
   <p> elements inside Streamlit's markdown container, whose own
   `[data-testid="stMarkdownContainer"] p` rule is 16px/1.6 and ties this
   one on specificity. Measured before the override: the caption rendered
   at 13px and the note at 16px/28px against a target of 11.5px/20.1px —
   which is three wrapped lines where the layout has four, and obviously
   wrong down a page. `!important` rather than a Streamlit-only selector,
   because the static surface has no such wrapper and the two must match. */
p.gw-sub,.gw-sub{color:var(--mute);font-size:14px!important;margin:9px 0 4px;
  line-height:1.45!important}
.gw-sub b{color:var(--ink);font-weight:550}
.gw-c,.gw-f{display:block;margin-top:14px;overflow:visible}
.gw-g{stroke:var(--hair);stroke-width:1}
.gw-yl,.gw-xl{fill:var(--faint);font-size:11px}
.gw-yl{text-anchor:end}
.gw-xl{text-anchor:middle}
.gw-pf{stroke:var(--up);stroke-width:2;stroke-linejoin:round}
.gw-bm{stroke:var(--bench);stroke-width:1.8;stroke-dasharray:5 4;
  stroke-linejoin:round}
/* The baseline sits at the invested capital, so the area a reader sees is
   money made or lost rather than a shape scaled to its own range. */
.gw-base{stroke:var(--mute);stroke-width:1;stroke-dasharray:3 4;opacity:.8}
.gw-bl{fill:var(--mute);font-size:10.5px;text-anchor:end;opacity:.9}
.gw-bl2{fill:var(--mute);font-size:11px}
.gw-vthr{stroke:var(--down);stroke-width:1.2;stroke-dasharray:5 3}
.gw-tl{fill:var(--down);font-size:11px}
.gw-rb{fill:var(--up);opacity:.85}
.gw-b1{fill:var(--up);opacity:.13}
.gw-b2{fill:var(--up);opacity:.26}
.gw-leg2{display:flex;gap:18px;flex-wrap:wrap;margin:14px 0 2px}
.gw-leg2 span{display:inline-flex;align-items:center;gap:7px;font-size:11.5px;
  color:var(--mute)}
.gw-sw{width:13px;height:9px;border-radius:2px;flex:none;display:inline-block}
.gw-sw.b1{background:var(--up);opacity:.26}
.gw-sw.b2{background:var(--up);opacity:.5}
.gw-sw.md{background:var(--up)}
.gw-sw.th{background:var(--down)}
.gw-stats,.gw-thr{display:grid;gap:1px;background:var(--line);
  border:1px solid var(--line);border-radius:10px;overflow:hidden;
  margin-top:18px;font-size:13px;line-height:1.45}
.gw-stats{grid-template-columns:repeat(5,minmax(0,1fr))}
.gw-thr{grid-template-columns:repeat(4,minmax(0,1fr));margin-top:16px}
.gw-s,.gw-t{background:var(--bg);padding:13px 15px;min-width:0}
.gw-sl,.gw-tl2{font-size:9.5px;letter-spacing:.07em;text-transform:uppercase;
  color:var(--faint)}
.gw-sv{font-size:19px;letter-spacing:-.02em;margin-top:4px;color:var(--ink);
  font-variant-numeric:tabular-nums}
.gw-tv{font-size:20px;letter-spacing:-.02em;margin-top:4px;color:var(--ink);
  font-variant-numeric:tabular-nums}
.gw-sv.up,.gw-tv.up{color:var(--up)}
.gw-sv.down,.gw-tv.down{color:var(--down)}
.gw-ss,.gw-ts{font-size:11px;color:var(--faint);margin-top:2px;
  font-variant-numeric:tabular-nums;min-height:1.45em}
.gw-ctl{display:flex;gap:9px;align-items:center;margin-top:12px;
  flex-wrap:wrap}
.gw-seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;
  overflow:hidden}
.gw-seg button{background:var(--panel);border:0;border-left:1px solid var(--line);
  color:var(--mute);font:inherit;font-size:12px;padding:7px 13px;
  cursor:pointer}
.gw-seg button:first-child{border-left:0}
.gw-seg button[aria-pressed=true]{background:var(--hover);color:var(--ink)}
.gw-cap{display:inline-flex;align-items:center;gap:9px;
  border:1px solid var(--line);border-radius:8px;padding:6px 13px;
  background:var(--panel);font-size:12px;color:var(--mute);margin-left:auto}
.gw-cap b{color:var(--ink);font-weight:500}
.gw-se{color:var(--faint);font-size:11.5px}
p.gw-id,.gw-id{margin:14px 0 0;font-size:11.5px!important;color:var(--faint);
  line-height:1.7!important}
.gw-id b{color:var(--mute);font-weight:550;font-variant-numeric:tabular-nums}
p.gw-note,.gw-note{margin-top:20px;font-size:11.5px!important;
  color:var(--faint);line-height:1.75!important}
.gw-note b{color:var(--mute);font-weight:550}
.gw-note code{font-size:11px;color:var(--mute)}
.gw-gap{padding:22px 22px;text-align:left}
.gw-gap p{margin:0;max-width:760px}
@media (max-width:900px){
  .gw-stats{grid-template-columns:repeat(2,minmax(0,1fr))}
  .gw-thr{grid-template-columns:repeat(2,minmax(0,1fr))}
  .gw-cap{margin-left:0}
}
"""
