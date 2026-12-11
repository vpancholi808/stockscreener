"""Screener: filter, sort and rank the universe.

Reached through streamlit_app.py, which declares the navigation.
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from finmodel.web import (atlas as A, glyphs as G, rail as R,
                          ratio_sets as RS, tokens as T, ui)


def _fb(v) -> str:
    """Billions, or a dot when there is nothing to show."""
    if v is None:
        return "\u00b7"
    return f"{v/1e9:,.0f}" if abs(v) >= 1e10 else f"{v/1e9:,.1f}"


def _g(row: dict, key: str):
    """None for NaN as well as for missing.

    pandas turns an absent number into NaN, and a NaN reaching a glyph
    draws a bar of width "nan" that silently renders as nothing — which
    looks identical to a legitimately short bar.
    """
    v = row.get(key)
    if v is None or (isinstance(v, float) and v != v):
        return None
    return v


_TABLE_CSS = """
.scrollwrap{max-height:70vh;overflow:auto;border-top:1px solid var(--line)}
table.screener{width:100%;border-collapse:collapse;color:var(--ink);
  font:13px/1.45 ui-sans-serif,-apple-system,"Segoe UI",Roboto,sans-serif}
table.screener th{position:sticky;top:0;z-index:3;background:var(--bg);
  font-size:9.5px;font-weight:600;letter-spacing:.085em;text-transform:uppercase;
  color:var(--faint);padding:10px 11px 7px;border-bottom:1px solid var(--line);
  white-space:nowrap;text-align:left}
table.screener th.c{text-align:center}
table.screener td{padding:0 11px;height:32px;border-bottom:1px solid var(--hair);
  white-space:nowrap;vertical-align:middle}
table.screener tbody tr:hover td{background:var(--hover)}
table.screener tr.ghead td{padding:0;height:auto;background:var(--bg);
  border-bottom:1px solid var(--line);position:sticky;top:31px;z-index:2}
table.screener tr.ghead:hover td{background:var(--bg)}
.gh{display:flex;align-items:center;gap:13px;padding:17px 11px 7px}
.gname{font-size:11.5px;font-weight:650}
.gmeta{font-size:10.5px;color:var(--faint);font-variant-numeric:tabular-nums}
.gright{margin-left:auto}
.gbarwrap{width:62px;height:3px;border-radius:2px;background:var(--hair);
  overflow:hidden}
.gbar{display:block;height:3px;background:var(--up);border-radius:2px;opacity:.8}
table.screener .tk{font-weight:650;width:62px}
table.screener .co>span{overflow:hidden;text-overflow:ellipsis;
  white-space:nowrap;display:inline-block;max-width:170px;
  vertical-align:middle}
table.screener .sc b{font-weight:500;font-size:12px;margin-left:8px;
  font-variant-numeric:tabular-nums;vertical-align:middle}
table.screener .g{line-height:0}
"""

# --------------------------------------------------------------------------
# The two-column split and the rail's own chrome.
#
# Streamlit sizes columns by RATIO, so a rail set by weight grows with the
# window: measured at 1920px it reached 417px against the approved 316.
# The column is therefore pinned in CSS, anchored on a marker element
# inside it rather than on nth-child, which would move the moment a column
# was added. `:has()` is how a parent is reached from that marker.
#
# Everything else here exists because stock widgets cannot reach the
# approved density: a full-width text input and two buttons per panel is
# roughly 120px of chrome under a 90px table.
# --------------------------------------------------------------------------
_SPLIT_CSS = """
[data-testid="stColumn"]:has(.rail-anchor){
  flex:0 0 316px!important;width:316px!important;min-width:316px!important;
  max-width:316px!important}
[data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] .rail-anchor)
  > [data-testid="stColumn"]:not(:has(.rail-anchor)){
  flex:1 1 0!important;min-width:0!important;max-width:none!important}
@media (max-width:1100px){
  [data-testid="stColumn"]:has(.rail-anchor){
    flex:1 1 100%!important;width:100%!important;min-width:0!important;
    max-width:none!important}
}
.rail-anchor{display:block;height:0;overflow:hidden}
/* The ratio-set bar, above the table it changes. */
.st-key-scr_bar{gap:.7rem;align-items:flex-end;margin-bottom:10px}
.st-key-scr_bar [data-testid="stElementContainer"]{margin:0}
.st-key-scr_bar [data-testid="stWidgetLabel"] p{font-size:9px!important;
  letter-spacing:.07em;text-transform:uppercase;color:var(--faint);
  margin:0 0 3px}
.st-key-ratio_set{flex:0 0 auto!important;width:auto!important;
  min-width:186px}
.st-key-scr_csv{flex:0 0 auto!important;width:auto!important;
  margin-left:auto!important}
.st-key-scr_csv button{min-height:34px!important;border-radius:8px!important}
.scr-count{font-size:12.5px;color:var(--faint);
  font-variant-numeric:tabular-nums;padding-bottom:9px}
/* One bordered card per panel, holding the markup AND the controls, so
   the add row sits inside the frame as it does on the static page. */
[class*="st-key-railbox_"]{border:1px solid var(--line);border-radius:11px;
  background:var(--panel);padding:13px 0 0;margin-bottom:16px;gap:0;
  overflow:hidden}
[class*="st-key-railadd_"]{border-top:1px solid var(--hair);
  padding:7px 10px 7px;gap:.3rem;align-items:center}
[class*="st-key-railadd_"] [data-testid="stElementContainer"]{
  margin-bottom:0}
[class*="st-key-railadd_"] [data-testid="stTextInput"] label{display:none}
[class*="st-key-railadd_"] [data-testid="stTextInputRootElement"],
[class*="st-key-railadd_"] .react-aria-TextField>div{
  min-height:28px;height:28px;border-radius:7px;border:1px solid var(--line);
  background:none}
[class*="st-key-railadd_"] input{font-size:12px!important;padding:3px 8px!important;
  height:26px!important}
[class*="st-key-railadd_"] button{min-height:28px!important;height:28px!important;
  padding:0 10px!important;border-radius:7px!important;font-size:12px!important;
  border:1px solid var(--line)!important;background:none!important;
  color:var(--mute)!important;white-space:nowrap}
[class*="st-key-railadd_"] button:hover{color:var(--ink)!important;
  border-color:var(--mute)!important}
[class*="st-key-railadd_"] button p{font-size:12px!important;margin:0}
"""


def _table_html(df: "pd.DataFrame", ratio_set: str = RS.DEFAULT,
                sort_col: str = "health_score", desc: bool = True) -> str:
    """The screener as one grouped table, in the selected ratio set.

    `overview` keeps the glyph columns — the sparklines, margin bullets
    and threshold marks are why this is not a dataframe. Every other set
    is a numeric table over the same rows, with the columns and the
    `lower is better` flags coming from ratio_sets.py so the static
    page's renderer cannot end up showing a different set.
    """
    # Sparklines are decoration. Letting them fail the whole page was the
    # worse of the two bugs here: a history query that raised took down a
    # screener whose numbers were all present and correct. The table now
    # renders without them if the history is unavailable for any reason.
    try:
        hist = ui.load_history_map()
    except Exception:
        hist = {}
    rows = df.to_dict("records")

    groups: dict = {}
    for r in rows:
        groups.setdefault(r.get("sector") or "Unclassified", []).append(r)

    rich = RS.uses_glyphs(ratio_set)
    if rich:
        head = ("<tr><th>Ticker</th><th>Company</th><th class='c'>Health</th>"
                "<th>Revenue 5y</th><th>Free cash flow 5y</th><th>Margins</th>"
                "<th>ROIC</th><th>Leverage</th><th>Sector rank</th></tr>")
        ncols = 9
    else:
        head = ("<tr><th>Ticker</th><th>Company</th><th class='c'>Health</th>"
                + RS.header_html(ratio_set) + "</tr>")
        ncols = 3 + len(RS.columns(ratio_set))

    body = ""
    def _order(r):
        """Within a sector, by whatever the table is sorted on.

        A missing reading sorts LAST in both directions, the rule the SQL
        follows: a company with no interest coverage recorded is not the
        most fragile name in its sector, and treating the blank as zero
        would put every one of them at the top of an ascending sort.
        """
        v = _g(r, sort_col)
        if v is None or not isinstance(v, (int, float)):
            return (1, 0.0, 0.0)
        return (0, -v if desc else v, -(_g(r, "revenue") or 0))

    for sec in sorted(groups, key=lambda k: -len(groups[k])):
        rs = sorted(groups[sec], key=_order)
        npass = sum(1 for r in rs if r.get("passes_screen"))
        roics = sorted(v for v in (_g(r, "roic") for r in rs) if v is not None)
        med = f"{100*roics[len(roics)//2]:.1f}%" if roics else "\u00b7"
        body += (f"<tr class='ghead'><td colspan='{ncols}'><div class='gh'>"
                 f"<span class='gname'>{html.escape(sec)}</span>"
                 f"<span class='gmeta'>{len(rs)} companies</span>"
                 "<span class='gbarwrap'><span class='gbar' style='width:"
                 f"{100*npass/max(len(rs),1):.0f}%'></span></span>"
                 f"<span class='gmeta'>{npass} pass</span>"
                 f"<span class='gmeta gright'>median ROIC {med}</span>"
                 "</div></td></tr>")
        for r in rs:
            h = hist.get(str(r.get("cik")), [])
            fcfm = _g(r, "fcf_margin")
            tick = html.escape(str(r.get("ticker") or ""))
            name = html.escape((str(r.get("name") or "")).title()[:26])
            lead = (f"<tr><td class='tk'>{tick}</td>"
                    f"<td class='co'>{G.monogram(tick)}<span>{name}</span></td>"
                    f"<td class='c'>{G.health(r.get('health_passed'), r.get('health_total'), T.band(_g(r, 'health_score')))}</td>")
            if rich:
                body += (
                    lead +
                    f"<td class='sc'>{G.sparkline(h, 'revenue')}"
                    f"<b>{_fb(_g(r, 'revenue'))}</b></td>"
                    f"<td class='sc'>{G.sparkline(h, 'fcf')}</td>"
                    f"<td class='g'>{G.margin_bullet(_g(r, 'gross_margin'), _g(r, 'operating_margin'), fcfm, fcf_ok=None if fcfm is None else fcfm >= 0.05)}</td>"
                    f"<td class='g'>{G.threshold_bar(_g(r, 'roic'), 0, .45, .08)}</td>"
                    f"<td class='g'>{G.marker(_g(r, 'net_debt_to_ebitda'), -2, 5, 3)}</td>"
                    f"<td class='g'>{G.percentile(_g(r, 'sector_percentile'))}</td></tr>")
            else:
                body += lead + RS.cells_html(ratio_set, r) + "</tr>"

    return (f"<style>{G.CSS}{_TABLE_CSS}</style>"
            "<div class='scrollwrap'><table class='screener'>"
            f"<thead>{head}</thead><tbody>{body}</tbody></table></div>")


# Columns shown in the table, in order, with how to render each one.
DISPLAY = [
    ("ticker", "Ticker", None),
    ("name", "Company", None),
    ("sector", "Sector", None),
    ("fiscal_year", "FY", None),
    ("sector_percentile", "Sector rank", "pct_bar"),
    ("health_score", "Health", "pct_bar"),
    ("revenue", "Revenue", "money"),
    ("revenue_growth", "Growth", "pct"),
    ("operating_margin", "Op margin", "pct"),
    ("fcf_margin", "FCF margin", "pct"),
    ("roic", "ROIC", "pct"),
    ("roe", "ROE", "pct"),
    ("net_debt_to_ebitda", "ND/EBITDA", "x"),
    ("interest_coverage", "Int cov", "x"),
    ("current_ratio", "Current", "x"),
    ("piotroski", "Piotroski", "int"),
    ("altman", "Altman Z", "num"),
    ("data_quality", "Data", None),
]

# The first entry follows whatever ratio set is selected, including its
# direction: a leverage set sorts ascending because a smaller net debt is
# the better reading, and the explicit choices below override it.
RATIO_SET_SORT = "By ratio set"

SORT_OPTIONS = {
    RATIO_SET_SORT: None,
    "Sector rank": "sector_percentile",
    "Health score": "health_score",
    "Revenue": "revenue",
    "Revenue growth": "revenue_growth",
    "Operating margin": "operating_margin",
    "FCF margin": "fcf_margin",
    "ROIC": "roic",
    "ROE": "roe",
    "Net debt / EBITDA": "net_debt_to_ebitda",
    "Interest coverage": "interest_coverage",
    "Piotroski F-score": "piotroski",
    "Altman Z-score": "altman",
    "Ticker": "ticker",
}


def column_config() -> dict:
    cfg = {}
    for key, label, kind in DISPLAY:
        if kind == "pct_bar":
            cfg[key] = st.column_config.ProgressColumn(
                label, min_value=0.0, max_value=1.0, format="percent")
        elif kind == "pct":
            cfg[key] = st.column_config.NumberColumn(label, format="percent")
        elif kind == "money":
            cfg[key] = st.column_config.NumberColumn(label, format="compact")
        elif kind == "x":
            cfg[key] = st.column_config.NumberColumn(label, format="%.1f×")
        elif kind == "num":
            cfg[key] = st.column_config.NumberColumn(label, format="%.2f")
        elif kind == "int":
            cfg[key] = st.column_config.NumberColumn(label, format="%d")
        else:
            cfg[key] = st.column_config.TextColumn(label)
    return cfg


# --------------------------------------------------------------------------
st.title("Market Atlas")
st.caption(
    "Sector cash conversion and a company-level health screen, computed from "
    "SEC filings. No estimates, no price targets, no verdicts."
)

if not ui.require_data():
    st.stop()

stats = ui.load_stats()
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Companies", f"{stats.get('companies') or 0:,}")
c2.metric("Pass screen", f"{stats.get('passing') or 0:,}")
c3.metric("Sectors", stats.get("sectors") or 0)
c4.metric("Latest FY", stats.get("latest_year") or "—")
c5.metric("Backend", ui.backend_name())

# --------------------------------------------------------------------------
# Sector strip and market summary. Rendered through st.markdown, never
# st.html: st.html sanitises <svg> out, which once shipped a screener with
# every sparkline missing while the generated markup was perfectly correct
# and every test passed.
# --------------------------------------------------------------------------
st.markdown(f"<style>{G.CSS}{A.CSS}{R.CSS}{RS.CSS}{_SPLIT_CSS}</style>",
            unsafe_allow_html=True)

# The strip stays full width above the split; the summary moves into the
# main column below, so the rail runs beside the summary and the table
# rather than starting level with the table's first row.
_atlas = ui.load_atlas_parts()
if _atlas.get("strip"):
    st.markdown(_atlas["strip"], unsafe_allow_html=True)

# --------------------------------------------------------------------------
# filters
# --------------------------------------------------------------------------
with st.sidebar:
    st.header("Filters")
    search = st.text_input("Search", placeholder="Ticker or company name")
    sectors = ui.sector_names()
    sector = st.selectbox("Sector", ["All sectors"] + sectors)
    passing_only = st.toggle(
        "Only companies passing the screen",
        help="Passes the default scorecard thresholds — see Methodology.")

    st.subheader("Quality")
    min_health = st.slider("Min health score", 0.0, 1.0, 0.0, 0.05,
                           format="%.2f")
    min_roic = st.slider("Min ROIC %", -20, 60, -20, 1)
    min_op_margin = st.slider("Min operating margin %", -50, 60, -50, 1)
    min_fcf_margin = st.slider("Min FCF margin %", -50, 50, -50, 1)

    st.subheader("Growth and size")
    min_growth = st.slider("Min revenue growth %", -50, 100, -50, 1)
    min_revenue = st.number_input("Min revenue ($M)", 0, 1_000_000, 0, 100)

    st.subheader("Balance sheet")
    max_nd_ebitda = st.slider("Max net debt / EBITDA", -5.0, 15.0, 15.0, 0.5)
    min_int_cov = st.slider("Min interest coverage", 0.0, 30.0, 0.0, 0.5)
    min_current = st.slider("Min current ratio", 0.0, 5.0, 0.0, 0.1)

    st.subheader("Forensic")
    min_piotroski = st.slider("Min Piotroski F-score", 0, 9, 0, 1)
    min_altman = st.slider("Min Altman Z-score", -5.0, 10.0, -5.0, 0.5)

    st.divider()
    sort_label = st.selectbox("Sort by", list(SORT_OPTIONS), index=0)
    descending = st.toggle("Highest first", value=True)
    row_limit = st.select_slider("Rows", [50, 100, 250, 500, 1000], value=250)

    st.divider()
    if st.button("Refresh data", width="stretch",
                 help="Clear cached queries and re-read the database."):
        ui.clear_caches()
        st.rerun()

# Only send a filter when it is away from its default, so the SQL stays as
# cheap as possible and the cache key does not churn on untouched sliders.
filters: list[tuple[str, float]] = []
if min_health > 0:
    filters.append(("health_score__min", min_health))
if min_roic > -20:
    filters.append(("roic__min", min_roic / 100))
if min_op_margin > -50:
    filters.append(("operating_margin__min", min_op_margin / 100))
if min_fcf_margin > -50:
    filters.append(("fcf_margin__min", min_fcf_margin / 100))
if min_growth > -50:
    filters.append(("revenue_growth__min", min_growth / 100))
if min_revenue > 0:
    filters.append(("revenue__min", min_revenue * 1e6))
if max_nd_ebitda < 15.0:
    filters.append(("net_debt_to_ebitda__max", max_nd_ebitda))
if min_int_cov > 0:
    filters.append(("interest_coverage__min", min_int_cov))
if min_current > 0:
    filters.append(("current_ratio__min", min_current))
if min_piotroski > 0:
    filters.append(("piotroski__min", min_piotroski))
if min_altman > -5.0:
    filters.append(("altman__min", min_altman))

# The ratio set lives in the main column, with the table it changes, not
# in the sidebar with the filters: it is not a filter — the same companies
# come back either way — it chooses what the table is ABOUT.
ratio_set = st.session_state.get("ratio_set") or RS.DEFAULT

_sort_col = SORT_OPTIONS[sort_label]
if _sort_col is None:
    _sort_col, descending = RS.sort_key(ratio_set), RS.descending(ratio_set)

result = ui.load_screen(
    filters=tuple(filters),
    sector=None if sector == "All sectors" else sector,
    search=search,
    passing_only=passing_only,
    sort_by=_sort_col,
    desc=descending,
    limit=int(row_limit),
)

rows, total = result["rows"], result["total"]
st.divider()

if not rows:
    st.info("No companies match these filters. Widen them in the sidebar.")
    ui.footer()
    st.stop()

df = ui.strip_market(pd.DataFrame(rows))
shown = [(k, lab) for k, lab, _ in DISPLAY if k in df.columns]
table = df[[k for k, _ in shown]]

# --------------------------------------------------------------------------
# Two columns: the screener keeps the main column, the rail carries the
# lists and the filing calendar. The same shape as the static page, from
# the same module — shipping a panel on one surface and not the other is
# the mistake this project has made twice.
# --------------------------------------------------------------------------
# The weights are only a fallback: `_SPLIT_CSS` pins the rail column to
# 316px off the anchor inside it, because a ratio grows with the window
# and the approved rail does not.
main_col, rail_col = st.columns([3, 1], gap="medium")

with main_col:
    if _atlas.get("summary"):
        st.markdown(_atlas["summary"], unsafe_allow_html=True)
        st.caption(
            "Each card above is the **median free-cash-flow margin** across "
            f"that sector's filers, by fiscal year. A year counts only where "
            f"at least {A.MIN_FILERS} constituents have filed it, so the span "
            "and the filer count differ between cards — fiscal years do not "
            "align. A dotted rule marks zero wherever a sector's median goes "
            "negative."
        )

    with st.container(key="scr_bar", horizontal=True,
                      vertical_alignment="bottom"):
        st.selectbox(
            "Ratio set", list(RS.KEYS), key="ratio_set",
            format_func=lambda k: RS.LABELS[k],
            help="Swaps the metric columns and what the table sorts by. "
                 "Every column comes from the same companies table.")
        st.markdown(
            f'<div class="scr-count">{total:,} match'
            + ("" if total == 1 else "es")
            + (f" &middot; showing {len(table):,}" if total > len(table)
               else "") + "</div>", unsafe_allow_html=True)
        st.download_button(
            "Download CSV",
            df.to_csv(index=False).encode(),
            file_name="screen.csv",
            mime="text/csv",
            key="scr_csv",
        )

    _note = RS.note_for(ratio_set, rows)
    if _note:
        st.markdown('<div class="rs-note">%s</div>' % _note,
                    unsafe_allow_html=True)

    # Rendered as one HTML table rather than st.dataframe. A dataframe shows
    # numbers and nothing else: the sparklines, health segments, margin
    # bullets and threshold marks are SVG, and sector grouping with sticky
    # headers is not something a dataframe can express at all. glyphs.py is
    # server-side Python for exactly this reason - the static site and this
    # page draw the same marks from the same code, so they cannot drift the
    # way the two palettes once did.
    st.markdown(_table_html(df, ratio_set, _sort_col, descending),
                unsafe_allow_html=True)

    st.caption(
        "Grouped by sector, best first. **Colour marks exceptions only** - a "
        "healthy row is black, so the eye catches the problems. Sparklines "
        "show five-year direction. Dashed ticks are the scorecard thresholds. "
        "Open any ticker on the **Company** page for the full statements."
    )

# --------------------------------------------------------------------------
# The right rail. The tickers live in the browser on the static site; here
# there is no browser store to reach from Python and no third-party
# component is being added for one, so st.session_state backs the same
# three calls (list / add / remove) and the panels are rendered by the same
# module. Per session rather than per browser, and the note under the
# panels says so rather than implying it syncs.
# --------------------------------------------------------------------------
with rail_col:
    # The marker `_SPLIT_CSS` pins the column off. It draws nothing.
    st.markdown('<span class="rail-anchor"></span>', unsafe_allow_html=True)

    _index = {}
    try:
        _index = ui.load_company_index()
    except Exception:
        _index = {}
    _lists = R.SessionLists(st.session_state, known=_index.keys())

    for _kind in (R.PORTFOLIO, R.WATCHLIST):
        # One bordered card per panel, holding the table AND the control
        # row, so the add affordance sits inside the frame exactly as the
        # static page's `<form class="rl-add">` does.
        with st.container(key=f"railbox_{_kind}"):
            # The markup is written into a slot created BEFORE the widgets
            # below it, so the controls read underneath the table while the
            # list they change is drawn after they have run. Writing the
            # panel first would show the previous run's list.
            _slot = st.container()
            # One line: a small input and two icon-width controls. The
            # earlier pair of full-width buttons was 120px of chrome under
            # a 90px table and read as a form rather than a panel. The
            # keys are unchanged because they are the behaviour contract
            # the rail's tests hold it to.
            with st.container(key=f"railadd_{_kind}", horizontal=True,
                              vertical_alignment="center"):
                _typed = st.text_input(
                    f"Add to {R.TITLES[_kind]}", key=f"rail_in_{_kind}",
                    placeholder="Ticker", label_visibility="collapsed")
                _msg = ""
                _add = st.button("+", key=f"rail_add_{_kind}",
                                 help=f"Add to {R.TITLES[_kind]}")
                _del = st.button("×", key=f"rail_del_{_kind}",
                                 help=f"Remove from {R.TITLES[_kind]}")
            if _add:
                if not R.normalise(_typed):
                    _msg = "Type a ticker first."
                elif not _lists.add(_kind, _typed):
                    # Rejected, and which reason it was: an unknown ticker
                    # must not be stored, because a stored ticker with no
                    # data draws a row of blanks that reads as missing data
                    # rather than as a typo.
                    _t = R.normalise(_typed)
                    if _t not in _index:
                        _msg = f"{_t} is not in this dataset."
                    elif _t in _lists.list(_kind):
                        _msg = f"{_t} is already on the list."
                    else:
                        _msg = f"The list is full at {R.MAX_TICKERS}."
            if _del and not _lists.remove(_kind, _typed):
                _msg = (f"{R.normalise(_typed) or 'That ticker'} is not on "
                        "the list.")
            with _slot:
                st.markdown(
                    R.list_panel(_kind,
                                 # The weights come from the store, which
                                 # now carries them, and are merged onto a
                                 # COPY of each company row — `_index` is
                                 # the cached index the table reads too.
                                 R.rows_for(_index, _lists.list(_kind),
                                            _lists.weights(_kind)),
                                 href_fmt="company?ticker={t}",
                                 add_form=False, message=_msg,
                                 removable=False, frame=False),
                    unsafe_allow_html=True)

    # Upcoming: whatever the event providers returned, or a plain statement
    # of which one it is waiting on. Never a sample row.
    st.markdown(ui.load_upcoming_html(), unsafe_allow_html=True)
    st.caption(R.SESSION_NOTE)

ui.footer()
