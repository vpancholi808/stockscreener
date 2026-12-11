"""The company page: identity, KPIs, chart chrome, tabs and cards.

One module produces this markup so the Streamlit page and the static
site's company view draw the same thing, the way atlas.py and rail.py
already do for the strip and the rail. Every surface here renders through
`st.markdown(..., unsafe_allow_html=True)` and never `st.html`, which
strips `<svg>` and would leave the chart and the health glyph gone with
the layout standing.

COLOUR MARKS THE FAVOURABLE DIRECTION, NOT THE INCREASE
-------------------------------------------------------
In the statement table a rise is green for revenue and red for debt. The
obvious rule — colour the increase — reads "good" at a reader scanning the
debt column while borrowing goes up, and it shipped that way once in a
layout mock. `STATEMENTS` therefore carries a `lower` flag per row and the
rows that carry it print a quiet "lower is better" beside the label, so
the polarity is visible and not just applied.

Any row added here must have its polarity decided explicitly. Cost of
goods sold, interest expense, total liabilities and the diluted share
count would all need the flag; inheriting the default would silently
colour each of them backwards.

AN ABSENT READING IS AN EMPTY CELL
----------------------------------
Not a zero, which is a different claim, and not an em-dash, which reads as
a value in a column of numbers. `_money`, `_pct` and `_x` here return ""
where `ui.fmt_*` return "—", because the table's job is to be scanned down
a column and the dash is the thing that breaks it.
"""
from __future__ import annotations

import html
from typing import Any, Optional, Sequence

from . import glyphs as G

# --------------------------------------------------------------- statements
# (field, label, lower_is_better). The flag decides the colour, and prints
# the hint beside the label. See the module docstring.
STATEMENTS: tuple[tuple[str, str, bool], ...] = (
    ("revenue", "Revenue", False),
    ("gross_profit", "Gross profit", False),
    ("operating_income", "Operating income", False),
    ("net_income", "Net income", False),
    ("ebitda", "EBITDA", False),
    ("operating_cash_flow", "Operating cash flow", False),
    ("capex", "Capital expenditure", True),
    ("fcf", "Free cash flow", False),
    ("total_assets", "Total assets", False),
    ("total_equity", "Total equity", False),
    ("total_debt", "Total debt", True),
)

# The metrics the chart can draw, all of them filed figures. There is no
# price series in this schema and none is invented here: a fundamentals
# page whose anchor visual is a made-up price line is worse than one with
# no chart at all.
CHART_METRICS: tuple[tuple[str, str], ...] = (
    ("revenue", "Revenue"),
    ("fcf", "Free cash flow"),
    ("operating_income", "Operating income"),
    ("net_income", "Net income"),
    ("ebitda", "EBITDA"),
    ("total_equity", "Total equity"),
)

TABS = ("Overview", "Analysis", "Earnings", "Financials", "Events", "Health")

# Tabs with no data source say so, in the pane, naming what is missing.
# Neither is a placeholder for rows that could be invented: quarterly
# figures need a parser that does not exist, and an events feed needs a
# provider that is not wired.
GAPS = {
    "Earnings": (
        "Quarterly figures are not parsed yet",
        "The pipeline reads annual 10-K periods only, so there is no "
        "quarter to report, no comparison against consensus and no "
        "trailing-twelve-month figure. The 10-Q data sits in the same "
        "EDGAR companyfacts payload already being fetched; what is missing "
        "is a quarterly period parser in statements.py and somewhere to "
        "store the rows."),
    "Events": (
        "No events source is connected",
        "Earnings dates, dividend and split dates and economic releases "
        "each come from a different feed, and none is wired into the "
        "schema. The derived filing windows on the screener's rail are the "
        "only dated rows this project can produce from filings alone."),
}


# ------------------------------------------------------------- formatting
def _num(v: Any) -> Optional[float]:
    """A usable number, or None. NaN is missing, never zero."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _money(v: Any) -> str:
    f = _num(v)
    if f is None:
        return ""
    a = abs(f)
    for cut, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= cut:
            return ("$%.1f%s" % (f / cut, suf)).replace("-", "−")
    return ("$%.0f" % f).replace("-", "−")


def _pct(v: Any, digits: int = 1) -> str:
    f = _num(v)
    if f is None:
        return ""
    return ("%.*f%%" % (digits, f * 100)).replace("-", "−")


def _x(v: Any, digits: int = 2) -> str:
    f = _num(v)
    if f is None:
        return ""
    return ("%.*f×" % (digits, f)).replace("-", "−")


FMT = {"money": _money, "pct": _pct, "x": _x,
       "num": lambda v: "" if _num(v) is None else
       ("%.2f" % _num(v)).replace("-", "−")}


# ------------------------------------------------------------------ markup
def crumb_html(ticker: str, sector: str, href: str = "") -> str:
    tail = "%s &middot; %s" % (html.escape(ticker), html.escape(sector or ""))
    first = ('<a href="%s">Screener</a>' % html.escape(href, quote=True)
             if href else "<span>Screener</span>")
    return ('<div class="co-crumb">%s<span class="sep">&rsaquo;</span>'
            '<b>%s</b></div>' % (first, tail))


def identity_html(ticker: str, name: str) -> str:
    return ('<div class="co-id">%s<h1 class="co-h1">%s</h1></div>'
            % (G.monogram(ticker, name), html.escape(name or ticker)))


def headline_html(value: str, change: Optional[float], change_text: str,
                  label: str, asof: str) -> str:
    """The big value, its change pill and the as-of line.

    The pill carries an arrow as well as a colour, because colour alone is
    the one channel a red-green reader does not have.
    """
    pill = ""
    if change is not None and change_text:
        up = change >= 0
        pill = ('<span class="co-pill %s"><i>%s</i>%s</span>'
                % ("up" if up else "down",
                   "&#9650;" if up else "&#9660;", html.escape(change_text)))
    return ('<div class="co-big"><span class="co-v">%s</span>%s'
            '<span class="co-l">%s</span></div>'
            '<div class="co-asof">%s</div>'
            % (html.escape(value), pill, html.escape(label),
               html.escape(asof)))


def kpi_html(items: Sequence[tuple[str, str, str, str]]) -> str:
    """The four-tile KPI row: (label, value, sub, sub-class).

    Four equal cells hairlined apart, as drawn: one grid with a 1px gap
    over the line colour rather than four bordered boxes, so the rules
    between them are single-width and meet at the corners.
    """
    cells = "".join(
        '<div class="k"><div class="k-l">%s</div><div class="k-v">%s</div>'
        '<div class="k-s %s">%s</div></div>'
        % (html.escape(lab), html.escape(val), cls, html.escape(sub))
        for lab, val, sub, cls in items)
    return '<div class="co-kpi">%s</div>' % cells


def card_html(title: str, note: str, body: str) -> str:
    if not body:
        return ""
    return ('<div class="co-card"><div class="co-ch" role="heading" '
            'aria-level="2"><span>%s</span><em>%s</em></div>%s</div>'
            % (html.escape(title), html.escape(note), body))


def gap_html(title: str, body: str) -> str:
    """A pane with no data source, saying so plainly."""
    return ('<div class="co-gap"><h3>%s</h3><p>%s</p></div>'
            % (html.escape(title), html.escape(body)))


def kgrid_html(items: Sequence[tuple[str, str]]) -> str:
    """Three columns of label/value pairs — company2's "From filings".

    A pair whose value is empty keeps its row and dims the label, so the
    grid stays rectangular and the absence is visible as an absence.
    """
    cells = "".join(
        '<div class="kg%s"><span class="kg-l">%s</span>'
        '<span class="kg-v">%s</span></div>'
        % ("" if v else " miss", html.escape(k), html.escape(v))
        for k, v in items)
    return '<div class="co-kgrid">%s</div>' % cells


def scorecard_html(checks: Sequence[tuple]) -> str:
    """Two columns of threshold checks.

    `checks` is (label, value_text, threshold_text, state) where state is
    True, False or None. None is an absent input, which is n/a and never a
    failure — a lender reports no gross profit and is not thereby
    unhealthy — so it is dimmed rather than marked.
    """
    cells = ""
    for label, val, thr, state in checks:
        cls = "na-ck" if state is None else ("bad" if not state else "")
        cells += ('<div class="ck %s"><span class="ck-l">%s</span>'
                  '<span class="ck-v">%s</span>'
                  '<span class="ck-t">%s</span></div>'
                  % (cls, html.escape(label), html.escape(val or "n/a"),
                     html.escape(thr)))
    return '<div class="co-scg">%s</div>' % cells


def _dev_bar(value: Optional[float], median: Optional[float],
             p25: Optional[float] = None,
             p75: Optional[float] = None,
             lower_is_better: bool = False) -> str:
    """A bar from the centre line, scaled by the interquartile range.

    A percentile answers "where in the queue" and nothing else — the 30th
    looks identical a hair under the median as at half of it — so this
    shows the SIZE of the gap and its direction, capped at two IQRs rather
    than rescaling the axis and flattening everyone else.
    """
    v, m = _num(value), _num(median)
    if v is None or m is None:
        return '<span class="co-na"></span>'
    span = 0.0
    lo, hi = _num(p25), _num(p75)
    if lo is not None and hi is not None and hi > lo:
        span = hi - lo
    if not span:
        span = abs(m) or 1.0
    frac = (v - m) / span
    capped = max(-2.0, min(2.0, frac))
    width = abs(capped) / 2 * 50.0          # half the track is two IQRs
    good = (v <= m) if lower_is_better else (v >= m)
    left = 50.0 if capped >= 0 else 50.0 - width
    return ('<span class="dv"><span class="dv-ax"></span>'
            '<span class="dv-b %s" style="left:%.1f%%;width:%.1f%%"></span>'
            '</span>' % ("pos" if good else "neg", left, width))


def sector_table_html(ticker: str, rows: Sequence[dict]) -> str:
    """Metric | company | median | deviation, as drawn.

    `rows` carry value, median, p25, p75, is_percent and direction, which
    is the comparison's own flag for whether a lower reading is the
    favourable one. Using it rather than a second list of metric names
    here means leverage and the valuation multiples are handled by
    whatever sectors.compare_to_sector already decided.
    """
    body = ""
    for r in rows:
        f = _pct if r.get("is_percent") else _x
        lower = r.get("direction") == -1
        body += ('<tr><td>%s</td><td class="n">%s</td>'
                 '<td class="n mut">%s</td><td>%s</td></tr>'
                 % (html.escape(str(r.get("label") or r.get("metric") or "")),
                    f(r.get("value")), f(r.get("sector_median")),
                    _dev_bar(r.get("value"), r.get("sector_median"),
                             r.get("p25"), r.get("p75"), lower)))
    if not body:
        return ""
    return ('<table class="co-t"><thead><tr><th>Metric</th>'
            '<th class="n">%s</th><th class="n">Median</th>'
            '<th>Deviation</th></tr></thead><tbody>%s</tbody></table>'
            % (html.escape(ticker), body))


def statements_html(history: Sequence[dict]) -> str:
    """Five fiscal years across, one line item per row.

    Colour marks the FAVOURABLE direction. See the module docstring: the
    rows flagged `lower` are coloured the other way round and say so.
    """
    rows = [r for r in (history or ()) if r.get("fiscal_year") is not None]
    if not rows:
        return ""
    head = "".join('<th class="n">FY%s</th>' % html.escape(str(r["fiscal_year"]))
                   for r in rows)
    body = ""
    for key, label, lower in STATEMENTS:
        vals = [_num(r.get(key)) for r in rows]
        if all(v is None for v in vals):
            continue
        hint = ('<span class="lowhint">lower is better</span>'
                if lower else "")
        cells = ""
        for i, v in enumerate(vals):
            prev = vals[i - 1] if i else None
            cls = "n"
            if i and v is not None and prev is not None and v != prev:
                better = (v < prev) if lower else (v > prev)
                cls += " up" if better else " down"
            cells += '<td class="%s">%s</td>' % (cls, _money(v))
        body += ('<tr><td class="rl">%s%s</td>%s</tr>'
                 % (html.escape(label), hint, cells))
    return ('<table class="co-t"><thead><tr><th></th>%s</tr></thead>'
            '<tbody>%s</tbody></table>' % (head, body))


# --------------------------------------------------------------------- CSS
# Everything resolves to tokens.py. The mock's literal hexes are not
# repeated here: `--panel` is the tile ground, `--line` the hairline,
# `--faint` the label ink, and both palettes already carry all three.
CSS = """
.co-crumb{font-size:12px;color:var(--faint);margin:0 0 14px}
.co-crumb a{color:var(--faint);text-decoration:none}
.co-crumb a:hover{color:var(--ink)}
.co-crumb .sep{margin:0 8px;opacity:.5}
.co-crumb b{color:var(--mute);font-weight:500}
.co-id{display:flex;align-items:center;gap:14px;margin:0 0 4px}
.co-id .gl-mono{width:40px;height:40px;flex:0 0 40px;border-radius:9px;
  font-size:14px;font-weight:650;letter-spacing:.02em;
  background:var(--panel);border:1px solid var(--line);color:var(--mute);
  margin-right:0}
h1.co-h1{font-size:21px;font-weight:600;letter-spacing:-.02em;margin:0;
  padding:0;color:var(--ink);line-height:1.3;font-family:inherit}
.co-big{display:flex;align-items:baseline;gap:14px;margin:14px 0 2px;
  flex-wrap:wrap}
.co-v{font-size:32px;letter-spacing:-.025em;font-variant-numeric:tabular-nums;
  color:var(--ink)}
.co-pill{display:inline-flex;align-items:center;gap:7px;font-size:15px;
  font-variant-numeric:tabular-nums}
.co-pill.up{color:var(--up)}
.co-pill.down{color:var(--down)}
.co-pill i{width:19px;height:19px;border-radius:50%;display:grid;
  place-items:center;font-size:8px;font-style:normal}
.co-pill.up i{background:var(--up-soft)}
.co-pill.down i{background:var(--down-soft)}
.co-l{font-size:15px;color:var(--mute)}
.co-asof{font-size:12px;color:var(--faint);margin:0 0 18px}
.co-kpi{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;
  background:var(--line);border:1px solid var(--line);border-radius:11px;
  overflow:hidden;margin:0 0 20px;font-size:13px;line-height:1.45}
.co-kpi .k{background:var(--bg);padding:14px 16px;min-width:0}
.co-kpi .k-l{font-size:10px;letter-spacing:.06em;text-transform:uppercase;
  color:var(--faint)}
.co-kpi .k-v{font-size:22px;letter-spacing:-.02em;margin-top:5px;
  font-variant-numeric:tabular-nums;color:var(--ink)}
.co-kpi .k-s{font-size:11.5px;margin-top:2px;color:var(--faint);
  font-variant-numeric:tabular-nums;min-height:1.45em}
.co-kpi .k-s.up{color:var(--up)}
.co-kpi .k-s.down{color:var(--down)}
/* 13px/1.45 is the approved body. Streamlit's markdown container sets
   16px and a 1.6 line-height, which pushes every row of every card two
   pixels taller than the layout that was signed off. */
.co-card,.cp{border:1px solid var(--line);border-radius:11px;
  padding:16px 18px;margin:0 0 20px;background:none;font-size:13px;
  line-height:1.45}
.co-ch,.cp-h{font-size:12px;font-weight:600;letter-spacing:.02em;
  margin:0 0 12px;padding:0;display:flex;justify-content:space-between;
  align-items:baseline;gap:12px;color:var(--ink);line-height:1.4;
  font-family:inherit;width:100%}
.co-ch em,.cp-h em{font-style:normal;font-size:10.5px;font-weight:400;
  color:var(--faint)}
.co-kgrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:1px;
  background:var(--line);border:1px solid var(--line);border-radius:9px;
  overflow:hidden}
.co-kgrid .kg{background:var(--bg);padding:11px 14px;display:flex;
  justify-content:space-between;align-items:baseline;gap:10px;min-width:0;
  font-size:13px;line-height:1.45}
.co-kgrid .kg-l{color:var(--mute);font-size:12.5px}
.co-kgrid .kg-v{font-variant-numeric:tabular-nums;white-space:nowrap;
  color:var(--ink)}
.co-kgrid .kg.miss .kg-l{color:var(--faint);opacity:.75}
.co-scg{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1px;
  background:var(--line);border:1px solid var(--line);border-radius:9px;
  overflow:hidden}
.co-scg .ck{background:var(--bg);padding:9px 13px;display:flex;
  align-items:baseline;gap:10px;min-width:0;font-size:13px;
  line-height:1.45}
.co-scg .ck-l{flex:1;color:var(--ink);min-width:0}
.co-scg .ck-v{font-variant-numeric:tabular-nums;color:var(--ink)}
.co-scg .ck-t{font-size:10.5px;color:var(--faint);width:62px;
  text-align:right;font-variant-numeric:tabular-nums}
.co-scg .ck.bad .ck-v{color:var(--down)}
.co-scg .ck.bad .ck-l::before{content:"";display:inline-block;width:3px;
  height:3px;border-radius:50%;background:var(--down);vertical-align:middle;
  margin-right:7px}
.co-scg .ck.na-ck .ck-l,.co-scg .ck.na-ck .ck-v{color:var(--faint)}
/* Streamlit's markdown stylesheet sets a 16px body size and rules on
   every side of a cell. The approved table is 13px with one hairline
   between rows, so both are reset here rather than fought per surface. */
table.co-t{width:100%;border-collapse:collapse;color:var(--ink);
  font-size:13px;line-height:1.45;background:none;border:0;margin:0}
table.co-t thead,table.co-t tbody,table.co-t tr{background:none;border:0}
table.co-t th{font-size:10px;font-weight:500;letter-spacing:.05em;
  text-transform:uppercase;color:var(--faint);text-align:left;
  padding:0 9px 8px;background:none;border:0;white-space:nowrap}
table.co-t th.n{text-align:right}
table.co-t td{padding:7px 9px;border:0;border-top:1px solid var(--line);
  font-variant-numeric:tabular-nums;white-space:nowrap;font-size:13px;
  background:none;vertical-align:middle}
table.co-t .rl{color:var(--mute);white-space:nowrap}
table.co-t .n{text-align:right;white-space:nowrap}
table.co-t .n.up{color:var(--up)}
table.co-t .n.down{color:var(--down)}
table.co-t .mut{color:var(--faint)}
.lowhint{font-size:9.5px;color:var(--faint);margin-left:7px}
.co-na{display:inline-block;width:11px;border-bottom:1px solid var(--line);
  vertical-align:3px;opacity:.6}
.dv{width:280px;max-width:100%;position:relative;height:16px;display:block}
.dv-ax{position:absolute;left:50%;top:1px;bottom:1px;width:1px;
  background:var(--line)}
.dv-b{position:absolute;top:5px;height:6px;border-radius:1px}
.dv-b.pos{background:var(--up);opacity:.8}
.dv-b.neg{background:var(--down);opacity:.8}
.co-gap{border:1px dashed var(--line);border-radius:10px;padding:26px 22px;
  text-align:center}
.co-gap h3{margin:0 0 7px;font-size:14px;font-weight:600;color:var(--ink);
  padding:0;line-height:1.4;font-family:inherit}
.co-gap p{margin:0 auto;max-width:520px;color:var(--faint);font-size:12.5px;
  line-height:1.65}
.co-tools{display:flex;gap:6px;border:1px solid var(--line);border-bottom:0;
  border-radius:10px 10px 0 0;padding:6px 8px;align-items:center}
.co-chart{border:1px solid var(--line);border-radius:0 0 10px 10px;
  padding:14px 18px 10px}
.co-foot{margin-top:26px;font-size:11px;color:var(--faint);line-height:1.65}
.hero .bar{fill:currentColor;opacity:var(--l1-op,.16)}
.hero .mline{stroke:var(--up);stroke-width:1.8;stroke-linejoin:round;
  fill:none}
.hero .dot{fill:var(--up)}
.hero .ax{fill:var(--faint);font-size:10px;text-anchor:middle}
.hero .mlab{fill:var(--up);font-size:10.5px;text-anchor:end}
.hero .base{stroke:var(--faint);stroke-width:1;stroke-dasharray:2 3;
  opacity:.55}
@media (max-width:760px){
  .co-kpi{grid-template-columns:repeat(2,minmax(0,1fr))}
  .co-kgrid{grid-template-columns:minmax(0,1fr)}
  .co-scg{grid-template-columns:minmax(0,1fr)}
}
"""


# Streamlit's tab bar, pulled back to the approved shape: 26px apart,
# 13.5px, a 2px accent rule under the selected one and one hairline under
# the row. Shared by the company and portfolio pages so the two cannot
# end up with different tabs; anchored on `data-testid`, which is part of
# Streamlit's public surface, rather than on a generated emotion hash.
TABS_CSS = """
[data-testid="stTabs"] [role="tablist"]{gap:26px;background:none;
  border-bottom:1px solid var(--line);margin-bottom:0}
[data-testid="stTabs"] [data-testid="stTab"]{height:auto;padding:12px 1px;
  background:none;color:var(--mute)}
[data-testid="stTabs"] [data-testid="stTab"] p{font-size:13.5px!important;
  margin:0;line-height:1.4}
[data-testid="stTabs"] [data-testid="stTab"]:hover{color:var(--ink)}
[data-testid="stTabs"] [data-testid="stTab"][aria-selected="true"]{
  color:var(--ink)}
[data-testid="stTabs"] .react-aria-SelectionIndicator{
  background:var(--accent)!important;height:2px}
[data-testid="stTabs"] [role="tabpanel"]{padding-top:22px}
"""


def hero_chart(rows: Sequence[dict], metric: str = "revenue",
               line: str = "operating_margin",
               w: int = 840, h: int = 210, pad: int = 30) -> str:
    """Bars for one filed metric with the operating margin over them.

    Not a price chart. There is no price history table in this schema, so
    a price series here could only be invented — which is exactly what the
    layout mock did, and said so on its face.
    """
    rows = [r for r in (rows or ()) if _num(r.get(metric)) is not None]
    if len(rows) < 2:
        return ""
    vals = [_num(r.get(metric)) or 0.0 for r in rows]
    lo = min(0.0, min(vals))
    hi = max(vals)
    rng = (hi - lo) or 1.0
    ih = h - 50
    step = (w - pad * 2) / len(vals)
    bw = min(step * 0.52, 90.0)
    zero = 6 + ih * (hi - 0.0) / rng if lo < 0 else 6 + ih

    out = []
    for i, v in enumerate(vals):
        cx = pad + step * i + step / 2
        y = 6 + ih * (hi - max(v, 0.0)) / rng
        bh = abs(ih * v / rng)
        out.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" '
                   'rx="2" class="bar"/>'
                   % (cx - bw / 2, min(y, zero), bw, max(bh, 1.0)))
    if lo < 0:
        out.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" class="base"/>'
                   % (pad - 8, zero, w - pad + 8, zero))

    # The margin line keeps its own scale: it is a percentage against a
    # currency axis, so sharing one would flatten it to the baseline.
    ms = [_num(r.get(line)) for r in rows]
    if sum(1 for m in ms if m is not None) >= 2:
        good = [m for m in ms if m is not None]
        mlo, mhi = min(good + [0.0]), max(good)
        mrng = (mhi - mlo) or 1.0
        pts = []
        for i, m in enumerate(ms):
            if m is None:
                continue
            cx = pad + step * i + step / 2
            y = 18 + (ih - 36) * (mhi - m) / mrng
            pts.append((cx, y))
        if len(pts) >= 2:
            out.append('<polyline points="%s" class="mline"/>'
                       % " ".join("%.1f,%.1f" % p for p in pts))
            out += ['<circle cx="%.1f" cy="%.1f" r="2.6" class="dot"/>' % p
                    for p in pts]
            lastx, lasty = pts[-1]
            out.append('<text x="%.1f" y="%.1f" class="mlab">%s op '
                       'margin</text>'
                       % (lastx - 6, lasty - 10, _pct(ms[-1], 0)))

    out += ['<text x="%.1f" y="%d" class="ax">FY%s</text>'
            % (pad + step * i + step / 2, h - 14,
               html.escape(str(r.get("fiscal_year", ""))))
            for i, r in enumerate(rows)]
    # Uniform scaling: `preserveAspectRatio="none"` would stretch the axis
    # labels with the box and leave the type looking condensed at one
    # window width and stretched at another.
    return ('<svg viewBox="0 0 %d %d" width="100%%" height="%d" '
            'class="hero">%s</svg>' % (w, h, h, "".join(out)))
