"""The Portfolio page: the funnel, the holdings table and the exposures.

Markup for the page that `portfolio_builder` feeds, kept here rather than
in the view for the reason atlas.py, rail.py and detail.py are: one module
draws it, so a second surface cannot end up drawing a different page.

WHAT THE FUNNEL IS FOR
----------------------
`build_portfolio` already returns `universe_size`, `rejected`,
`eligible_size` and the holdings; nothing displayed them together. A
reader shown eighteen names has no way to know whether they came from a
universe of twenty or five hundred, or which filter did the cutting.
`funnel_html` lays the whole descent out in one column: index universe,
one row per rejection reason, eligible, held.

TWO COLOURS THAT CARRY MEANING, AND NOT A THIRD
-----------------------------------------------
  * **Amber means a constraint is binding.** A position sitting exactly on
    the position cap, or a sector exactly on the sector cap, is there
    because the limit put it there and not because the strategy scored it
    that way. That is a different fact from "this is the biggest holding"
    and it is the one a reader needs.
  * **The sector bars are scaled to the CAP, not to 100%.** A full bar
    means the limit decided the number. Scaling to 100% draws a 40% sector
    as a bar not quite half full, which reads as headroom at exactly the
    moment there is none.

NO VERDICTS
-----------
Same rule as research.py and the market summary: this is screening output.
It describes the book the selected criteria produce and says nothing about
whether it should be held.
"""
from __future__ import annotations

import html
from typing import Any, Optional, Sequence

from . import detail as D, glyphs as G, tokens as T

# A weight within this of its cap is ON the cap. Floating-point
# normalisation leaves the clipped positions a few ulps short.
CAP_EPS = 1e-6

# (label, metrics key, formatter). The order the approved page draws them.
WEIGHTED = (
    ("ROIC", "weighted_roic", "pct"),
    ("ROE", "weighted_roe", "pct"),
    ("Operating margin", "weighted_operating_margin", "pct"),
    ("FCF margin", "weighted_fcf_margin", "pct"),
    ("Revenue growth", "weighted_revenue_growth", "pct"),
    ("Net debt / EBITDA", "weighted_net_debt_to_ebitda", "x"),
    ("Piotroski", "weighted_piotroski", "p9"),
    ("P/E", "weighted_pe", "x"),
    ("EV / EBITDA", "weighted_ev_ebitda", "x"),
    ("FCF yield", "weighted_fcf_yield", "pct"),
    ("Dividend yield", "weighted_dividend_yield", "pct"),
)


def _f(kind: str, v: Any) -> str:
    if kind == "p9":
        n = D._num(v)
        return "" if n is None else "%.1f / 9" % n
    return D.FMT.get(kind, D.FMT["num"])(v)


def _money0(v: Any) -> str:
    """Whole currency units, grouped. Empty when there is nothing to show."""
    n = D._num(v)
    if n is None:
        return ""
    return ("$%s" % format(round(n), ",d")).replace("-", "−")


# ------------------------------------------------------------------ pieces
def kpi_html(items: Sequence[tuple[str, str, str, bool]]) -> str:
    """Five tiles: (label, value, sub, on-a-cap)."""
    cells = "".join(
        '<div class="k"><div class="k-l">%s</div><div class="k-v">%s</div>'
        '<div class="k-s%s">%s</div></div>'
        % (html.escape(lab), html.escape(val), " cap" if cap else "",
           html.escape(sub))
        for lab, val, sub, cap in items)
    return '<div class="bk-kpi">%s</div>' % cells


def funnel_html(universe: int, rejected: dict, eligible: int,
                held: int) -> str:
    """Index universe → each cut → eligible → held, to one scale.

    Every bar is a fraction of the ORIGINAL universe, so the rows are
    comparable down the column: a cut of 275 out of 497 is visibly more
    than half the index and a cut of 9 is visibly nothing.
    """
    total = int(universe or 0)
    if total <= 0:
        return ""
    rows = [("Index universe", "every company with a sector", total, "keep")]
    for reason, n in sorted((rejected or {}).items(), key=lambda kv: -kv[1]):
        # "Quality filter: roic" -> "Failed roic". The strategy's own name
        # is already on the page, twice.
        label = "Failed " + str(reason).split(": ")[-1]
        rows.append((label, "removed by the strategy filter", int(n), "cut"))
    rows.append(("Eligible", "passed every filter", int(eligible or 0), "keep"))
    rows.append(("Held", "after the allocation cap", int(held or 0), "keep"))

    out = []
    for label, sub, n, kind in rows:
        pct = 100.0 * n / total
        out.append(
            '<div class="fn-r"><div class="fn-l">%s<small>%s</small></div>'
            '<div class="fn-t"><span class="%s" style="width:%.1f%%"></span>'
            '</div><div class="fn-n%s">%s%d</div></div>'
            % (html.escape(label), html.escape(sub), kind, min(pct, 100.0),
               " mut" if kind == "cut" else "",
               "−" if kind == "cut" else "", n))
    return '<div class="fn">%s</div>' % "".join(out)


def holdings_html(holdings: Sequence[dict], max_position: Optional[float],
                  capital: Optional[float] = None) -> str:
    """One row per position: weight bar, share, amount, health, ROIC, FCF.

    The amount column is weight times the capital the reader entered. It
    needs no new data and it is the question every weight column raises.
    It is omitted entirely when no capital is set rather than printed as
    zero.
    """
    rows = list(holdings or ())
    if not rows:
        return ""
    weights = [D._num(h.get("weight")) or 0.0 for h in rows]
    top = max(weights) or 1.0
    cap = D._num(max_position)
    money = D._num(capital)

    body = ""
    for h, w in zip(rows, weights):
        at_cap = cap is not None and abs(w - cap) < CAP_EPS
        amount = ('<td class="n">%s</td>' % _money0(w * money)) if money else ""
        body += (
            '<tr><td class="tk">%s</td><td class="nm">%s</td>'
            '<td class="sc">%s</td>'
            '<td class="wt"><div class="wt-t"><span class="%s" '
            'style="width:%.1f%%"></span></div></td>'
            '<td class="n">%s</td>%s<td class="bk-h">%s</td>'
            '<td class="n">%s</td><td class="n">%s</td></tr>'
            % (html.escape(str(h.get("ticker") or "")),
               html.escape(str(h.get("name") or "")),
               html.escape(str(h.get("sector") or "")),
               "atcap" if at_cap else "", 100.0 * w / top,
               D._pct(w, 2), amount,
               G.health(h.get("health_passed"), h.get("health_total"),
                        T.band(_band(h))),
               D._pct(h.get("roic")), D._pct(h.get("fcf_margin"))))

    head = ('<tr><th></th><th>Company</th><th>Sector</th><th>Weight</th>'
            '<th class="n">%%</th>%s<th>Health</th><th class="n">ROIC</th>'
            '<th class="n">FCF margin</th></tr>'
            % ('<th class="n">Amount</th>' if money else ""))
    # The cells cannot wrap — a ticker, a weight and an amount broken over
    # two lines stop the column being scannable — so the table is wider
    # than its column at narrow widths and the wrapper scrolls. Without
    # it the table simply overlaps the panel beside it.
    return ('<div class="bk-scroll"><table class="co-t bk-t"><thead>%s</thead>'
            '<tbody>%s</tbody></table></div>' % (head, body))


def _band(h: dict) -> Optional[float]:
    p, t = D._num(h.get("health_passed")), D._num(h.get("health_total"))
    return (p / t) if p is not None and t else None


def sector_html(sector_weights: dict, max_sector: Optional[float]) -> str:
    """One bar per sector, scaled to the cap with the cap marked.

    See the module docstring: scaling to 100% would draw a sector that has
    run into its limit as a bar not quite half full.
    """
    items = sorted((sector_weights or {}).items(), key=lambda kv: -kv[1])
    if not items:
        return ""
    cap = D._num(max_sector) or 1.0
    out = []
    for sector, w in items:
        v = D._num(w) or 0.0
        at_cap = abs(v - cap) < CAP_EPS
        out.append(
            '<div><div class="sx-l">%s</div><div class="sx-r">'
            '<div class="sx-t"><span class="%s" style="width:%.1f%%"></span>'
            '<i style="left:100%%"></i></div>'
            '<div class="sx-n">%s</div></div></div>'
            % (html.escape(str(sector)), "atcap" if at_cap else "",
               min(100.0, 100.0 * v / cap), D._pct(v)))
    return '<div class="sx">%s</div>' % "".join(out)


def weighted_html(metrics: dict) -> tuple[str, str]:
    """(banner, grid) for the weighted characteristics.

    The banner names the readings that are blank and why, rather than
    leaving a reader to wonder whether the portfolio has no P/E or the
    page failed to compute one. Price-derived measures are blank because
    the licence gate withholds them and `market_data` holds no rows; that
    is the same statement the ratio-coverage panel makes per company.
    """
    metrics = metrics or {}
    cells, missing = "", []
    for label, key, kind in WEIGHTED:
        shown = _f(kind, metrics.get(key))
        if not shown:
            missing.append(label)
        cells += ('<div class="wc-c%s"><span class="wc-l">%s</span>'
                  '<span class="wc-v">%s</span></div>'
                  % ("" if shown else " miss", html.escape(label), shown))
    banner = ""
    if missing:
        banner = ('<div class="bk-banner">%d of %d are blank: %s. They are '
                  'computed from a share price, which this deployment does '
                  'not serve.</div>'
                  % (len(missing), len(WEIGHTED),
                     html.escape(", ".join(missing))))
    return banner, '<div class="wc">%s</div>' % cells


# --------------------------------------------------------------------- CSS
# Every colour is a token. `--mute` carries the filled bars because they
# are quantity, not direction; `--warn` is reserved for a binding cap,
# which is the one thing on this page a reader has to notice.
CSS = """
.bk-kpi{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:1px;
  background:var(--line);border:1px solid var(--line);border-radius:10px;
  overflow:hidden;margin:0 0 18px;font-size:13px;line-height:1.45}
.bk-kpi .k{background:var(--bg);padding:13px 15px;min-width:0}
.bk-kpi .k-l{font-size:9.5px;letter-spacing:.07em;text-transform:uppercase;
  color:var(--faint)}
.bk-kpi .k-v{font-size:20px;letter-spacing:-.02em;margin-top:4px;
  font-variant-numeric:tabular-nums;color:var(--ink)}
.bk-kpi .k-s{font-size:11px;color:var(--faint);margin-top:2px;
  min-height:1.45em}
.bk-kpi .k-s.cap{color:var(--warn)}
.fn{display:flex;flex-direction:column;gap:7px;font-size:13px;
  line-height:1.45}
.fn-r{display:flex;align-items:center;gap:11px}
.fn-l{width:166px;font-size:12px;color:var(--ink);flex:none;line-height:1.3}
.fn-l small{color:var(--faint);display:block;font-size:10.5px}
.fn-t{flex:1;height:17px;background:var(--hair);border-radius:2px;
  position:relative;overflow:hidden;min-width:0}
.fn-t span{position:absolute;left:0;top:0;bottom:0;border-radius:2px}
.fn-t span.keep{background:var(--mute);opacity:.55}
.fn-t span.cut{background:var(--down);opacity:.34}
.fn-n{width:52px;text-align:right;font-variant-numeric:tabular-nums;
  font-size:12px;flex:none;color:var(--ink)}
.fn-n.mut{color:var(--faint)}
.bk-scroll{overflow-x:auto;max-width:100%}
table.bk-t .tk{font-weight:600;font-size:12px;width:1%;white-space:nowrap}
table.bk-t .nm{color:var(--ink);white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;max-width:190px}
table.bk-t .sc{color:var(--faint);font-size:11.5px;white-space:nowrap}
table.bk-t .wt{width:150px}
table.bk-t .bk-h{line-height:0;width:1%;white-space:nowrap}
/* The same health mark the screener and the rail draw, at the width the
   approved page gives it. One glyph, three surfaces. */
table.bk-t .bk-h .gl-health i{width:5px;height:11px}
/* An auto-layout table gives a cell the width of its content, and a bare
   track has none, so the bar collapsed to a stub. It fills the cell and
   may shrink to 90px under pressure rather than pushing the readings on
   its right off the end of the table. */
.wt-t{height:7px;background:var(--hair);border-radius:2px;
  position:relative;width:100%;min-width:90px}
.wt-t span{position:absolute;left:0;top:0;bottom:0;background:var(--mute);
  opacity:.75;border-radius:2px}
.wt-t span.atcap{background:var(--warn);opacity:1}
.sx{display:flex;flex-direction:column;gap:9px;font-size:13px;
  line-height:1.45}
.sx-r{display:grid;grid-template-columns:minmax(0,1fr) 54px;gap:10px;
  align-items:center}
.sx-l{font-size:12px;color:var(--ink);margin-bottom:4px}
.sx-t{height:7px;background:var(--hair);border-radius:2px;position:relative}
.sx-t span{position:absolute;left:0;top:0;bottom:0;background:var(--mute);
  opacity:.75;border-radius:2px}
.sx-t span.atcap{background:var(--warn);opacity:1}
/* The cap itself, marked on every track so a short bar still says what it
   is short of. */
.sx-t i{position:absolute;top:-3px;bottom:-3px;width:1px;
  background:var(--mute);opacity:.75}
.sx-n{text-align:right;font-variant-numeric:tabular-nums;font-size:12px;
  color:var(--ink)}
.wc{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1px;
  background:var(--line);border:1px solid var(--line);border-radius:9px;
  overflow:hidden;font-size:13px;line-height:1.45}
.wc-c{background:var(--bg);padding:9px 13px;display:flex;
  justify-content:space-between;gap:10px;min-width:0}
.wc-l{color:var(--mute)}
.wc-v{font-variant-numeric:tabular-nums;color:var(--ink)}
.wc-c.miss .wc-l{color:var(--faint);opacity:.75}
.bk-banner{border:1px solid var(--warn);border-radius:8px;padding:10px 14px;
  font-size:11.5px;color:var(--warn);margin:0 0 14px;line-height:1.6;
  background:var(--down-soft);opacity:.95}
.bk-note{margin-top:22px;font-size:11px;color:var(--faint);line-height:1.7}
@media (max-width:860px){
  .bk-kpi{grid-template-columns:repeat(2,minmax(0,1fr))}
  .fn-l{width:120px}
}
"""
