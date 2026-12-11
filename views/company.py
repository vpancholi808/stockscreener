"""Company detail: identity, filed figures, peers, statements and coverage.

The layout is the approved one: breadcrumb, identity row, headline value
with its change pill, a chart with its own toolbar, then a tab bar over
cards. The markup comes from `finmodel.web.detail` so the static site's
company view and this page draw the same thing, the way atlas.py and
rail.py already serve both surfaces.

Rendered through st.markdown(unsafe_allow_html=True), never st.html:
st.html sanitises <svg> away, which once shipped a page whose chart,
health glyph and deviation bars were all missing while every test passed.

Streamlit widgets appear only where a real control is unavoidable — the
company picker, the chart's metric and span, and the tab bar — and each is
restyled to the approved chrome rather than the layout being bent to suit
the default.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from finmodel.scorecard import display_checks
from finmodel.web import detail as D, glyphs as G, ratios as RT, tokens as T, ui

SEVERITY_ICON = {
    "strength": "✅", "positive": "✅",
    "concern": "⚠️", "negative": "⚠️",
    "watch": "👁️", "neutral": "•", "context": "•",
}

# Streamlit's own chrome, pulled back to the approved shapes. Each selector
# is anchored on a `st-key-*` class, which Streamlit emits from the widget
# key, so none of this depends on a generated emotion hash.
_PAGE_CSS = """
.block-container{padding-top:2.2rem}
/* The chart toolbar: a strip welded to the top of the chart frame, with
   the metric select rendered as plain text rather than as a boxed input,
   and the span pills inside the frame under the chart. Both are real
   controls — chrome that does nothing would be worse than none. */
.st-key-co_tools{border:1px solid var(--line);border-bottom:0;
  border-radius:10px 10px 0 0;padding:3px 8px;
  margin-bottom:0;gap:.4rem;align-items:center}
.st-key-co_tools [data-testid="stElementContainer"]{margin:0}
.st-key-co_tools [data-testid="stWidgetLabel"]{display:none}
.st-key-co_metric{flex:0 0 auto!important;width:auto!important;
  max-width:230px}
.st-key-co_tools [role="group"]{background:none!important;border:0!important;
  box-shadow:none!important;min-height:30px!important}
.st-key-co_tools [role="combobox"]{font-size:13px!important;
  color:var(--ink)!important;padding-left:2px!important}
.co-tl{display:flex;align-items:center;color:var(--mute);opacity:.8;
  padding-left:4px}
/* The chart frame closes the toolbar's box and holds the span pills. */
.st-key-co_frame{border:1px solid var(--line);border-radius:0 0 10px 10px;
  padding:14px 18px 6px;margin-bottom:0;gap:0}
.st-key-co_frame [data-testid="stElementContainer"]{margin:0}
.st-key-co_frame [data-testid="stWidgetLabel"]{display:none}
.st-key-co_frame [role="radiogroup"]{background:none!important;
  border:0!important;gap:2px;padding:4px 0 2px}
.st-key-co_frame [role="radio"]{background:none!important;border:0!important;
  box-shadow:none!important;color:var(--mute)!important;
  border-radius:999px!important;padding:5px 14px!important;
  min-height:28px!important}
.st-key-co_frame [role="radio"][aria-checked="true"]{
  background:var(--hover)!important;color:var(--ink)!important}
.st-key-co_frame [role="radio"] p{font-size:12.5px!important;margin:0}
/* The tab bar: 26px apart, 13.5px, a 2px accent rule under the selected
   one and a single hairline under the row. */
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
.co-sum{display:flex;gap:11px;align-items:flex-start;padding:0 0 18px;
  border-bottom:1px solid var(--line);margin:0 0 20px}
.co-sum p{margin:0;color:var(--mute);font-size:13.5px;line-height:1.6}
"""


def finding_list(items: list[dict], empty: str) -> None:
    if not items:
        st.caption(empty)
        return
    for f in items:
        kind = str(f.get("kind", "")).lower().split(".")[-1]
        icon = SEVERITY_ICON.get(kind, "•")
        st.markdown(f"{icon} **{f.get('topic', '')}** — {f.get('statement', '')}")
        if f.get("evidence"):
            st.caption(f"　　{f['evidence']}")


def md(body: str) -> None:
    st.markdown(body, unsafe_allow_html=True)


# --------------------------------------------------------------------------
if not ui.require_data():
    st.stop()

tickers = ui.load_tickers()
if not tickers:
    st.info("No companies in the database.")
    st.stop()

# A ticker in the URL makes a company page shareable: ?ticker=MU
qp = st.query_params
preset = (qp.get("ticker") or "").upper()
index = tickers.index(preset) if preset in tickers else 0

# The picker lives in the sidebar, not above the page. The approved layout
# opens on a breadcrumb and an identity row; a full-width selectbox over
# the top of them is the single element that would make the page not look
# like the thing that was signed off.
with st.sidebar:
    st.header("Company")
    ticker = st.selectbox("Company", tickers, index=index,
                          label_visibility="collapsed")
    if st.button("Refresh data", width="stretch",
                 help="Clear cached queries and re-read the database."):
        ui.clear_caches()
        st.rerun()

if ticker != preset:
    st.query_params["ticker"] = ticker

company = ui.load_company(ticker)
if not company:
    st.error(f"No data for {ticker}.")
    st.stop()

name = company.get("name") or ticker
sector = company.get("sector") or "Unknown"
fy = company.get("fiscal_year")
history = company.get("history") or []

md(f"<style>{G.CSS}{D.CSS}{RT.CSS}{_PAGE_CSS}</style>")


def v(key):
    """None for NaN as well as for missing; a NaN width draws nothing."""
    return D._num(company.get(key))


# --- identity, headline, as-of -------------------------------------------
md(D.crumb_html(ticker, sector, href="screener")
   + D.identity_html(ticker, name))

_growth = v("revenue_growth")
_rev = v("revenue")
_prev = None
if _rev is not None and _growth not in (None, -1):
    try:
        _prev = _rev / (1 + _growth)
    except ZeroDivisionError:
        _prev = None
_change_text = ""
if _growth is not None:
    _change_text = "%s%s vs FY%s" % (
        D._pct(_growth, 2),
        " (%s)" % D._money(_rev - _prev) if _prev is not None else "",
        (fy - 1) if isinstance(fy, int) else "prior year")
md(D.headline_html(
    D._money(_rev) or "", _growth, _change_text,
    "Revenue · FY%s" % fy if fy else "Revenue",
    "Filed with the SEC · fiscal year %s, annual periods · USD"
    % (fy if fy else "—")))

# --- chart toolbar and chart ---------------------------------------------
# Both controls are real: the select changes the bars and the span changes
# how many filed years are drawn. Drawing dead chrome would be worse than
# leaving it out.
_spans = {"3Y": 3, "5Y": 5, "MAX": len(history) or 5}
with st.container(key="co_tools", horizontal=True,
                  vertical_alignment="center"):
    md('<span class="co-tl"><svg width="15" height="15" viewBox="0 0 24 24" '
       'fill="none" stroke="currentColor" stroke-width="1.8">'
       '<path d="M3 17l6-6 4 4 8-8"/></svg></span>')
    _metric = st.selectbox(
        "Metric", [lab for _k, lab in D.CHART_METRICS], index=0,
        key="co_metric", label_visibility="collapsed")

with st.container(key="co_frame"):
    # The chart is written into a slot opened BEFORE the span control, so
    # the pills sit under the chart as drawn while the value they produce
    # is still available to draw it with. Rendering the chart first would
    # draw the previous run's span.
    _slot = st.container()
    _span = st.segmented_control(
        "Span", list(_spans), default="5Y", key="co_span",
        label_visibility="collapsed") or "5Y"

    _key = dict((lab, k) for k, lab in D.CHART_METRICS)[_metric]
    _rows = sorted(history, key=lambda r: r.get("fiscal_year") or 0)
    _rows = _rows[-_spans[_span]:] if _spans[_span] else _rows
    for _r in _rows:
        _rv = D._num(_r.get("revenue"))
        _oi = D._num(_r.get("operating_income"))
        _r["operating_margin"] = ((_oi / _rv) if _rv not in (None, 0)
                                  and _oi is not None else None)
    with _slot:
        md(D.hero_chart(_rows, metric=_key)
           or '<p class="co-asof" style="margin:0">No filed history stored '
              'for this company.</p>')

# --------------------------------------------------------------------------
# Tabs. Two of them have no data source and say so in the pane rather than
# being hidden: a reader who expects quarterly figures is owed the reason
# there are none, and inventing rows to fill a tab is the failure this
# project rejects everywhere else.
# --------------------------------------------------------------------------
tab_ov, tab_an, tab_ea, tab_fi, tab_ev, tab_he = st.tabs(list(D.TABS))

# --- overview -------------------------------------------------------------
with tab_ov:
    _passed, _total = company.get("health_passed"), company.get("health_total")
    md(D.kpi_html([
        ("Revenue", D._money(_rev) or "", D._pct(_growth) + " year over year"
         if _growth is not None else "",
         "up" if (_growth or 0) >= 0 else "down"),
        ("FCF margin", D._pct(v("fcf_margin")) or "",
         (D._money(v("fcf")) + " free cash flow") if v("fcf") is not None else "",
         ""),
        ("ROIC", D._pct(v("roic")) or "",
         ("ROE " + D._pct(v("roe"))) if v("roe") is not None else "", ""),
        ("Health",
         ("%d / %d" % (_passed, _total)) if _passed is not None and _total
         else "",
         ("%d checks applicable" % _total) if _total else "", ""),
    ]))

    _bits = []
    if _rev is not None:
        _bits.append("Revenue of %s in FY%s" % (D._money(_rev), fy))
    if _growth is not None:
        _bits.append("%s on the prior year" % D._pct(_growth))
    if v("fcf_margin") is not None:
        _bits.append("free cash flow margin of %s" % D._pct(v("fcf_margin")))
    if v("roic") is not None:
        _bits.append("return on invested capital of %s" % D._pct(v("roic")))
    _sent = ", ".join(_bits) + "." if _bits else ""
    if _passed is not None and _total:
        _sent += " %d of %d applicable health checks passed." % (_passed, _total)
    if _sent:
        md('<div class="co-sum"><p>%s</p></div>' % _sent)

    md(D.card_html("From filings", "SEC, annual periods", D.kgrid_html([
        ("Revenue", D._money(_rev)),
        ("Revenue growth", D._pct(_growth)),
        ("Gross margin", D._pct(v("gross_margin"))),
        ("Operating margin", D._pct(v("operating_margin"))),
        ("Net margin", D._pct(v("net_margin"))),
        ("EBITDA", D._money(v("ebitda"))),
        ("Free cash flow", D._money(v("fcf"))),
        ("FCF margin", D._pct(v("fcf_margin"))),
        ("Net debt", D._money(v("net_debt"))),
        ("ROIC", D._pct(v("roic"))),
        ("ROE", D._pct(v("roe"))),
        ("Health", "%d / %d" % (_passed, _total)
         if _passed is not None and _total else ""),
    ])))

    md(D.card_html("Balance sheet and forensic", "SEC, annual periods",
                   D.kgrid_html([
                       ("Net debt / EBITDA", D._x(v("net_debt_to_ebitda"))),
                       ("Debt / equity", D._x(v("debt_to_equity"))),
                       ("Interest coverage", D._x(v("interest_coverage"))),
                       ("Current ratio", D._x(v("current_ratio"))),
                       ("Cash conversion", D._x(v("cash_conversion"))),
                       ("Sloan accruals", D.FMT["num"](v("accruals"))),
                       ("Piotroski F-score",
                        "%d / 9" % v("piotroski") if v("piotroski") is not None
                        else ""),
                       ("Altman Z-score", D.FMT["num"](v("altman"))),
                       ("Beneish M-score", D.FMT["num"](v("beneish"))),
                   ])))

    # Ratio coverage. Computed from this company's own rows and the columns
    # the schema actually carries — never a written-down number.
    try:
        _cov = ui.load_coverage(ticker)
        md(RT.panel_html(_cov))
        st.caption(
            "Each category is scored out of ten named ratios defined in "
            "`finmodel/web/ratios.py`. A category reports **why** it is "
            "empty: `needs schema` means the line item is extracted from "
            "the filing and dropped at the database boundary, `needs a "
            "price feed` means the inputs are licence-gated, and `not "
            "filed` means this company did not report them."
        )
    except Exception:
        # A panel failing must not take down the page.
        st.caption("Ratio coverage is unavailable for this company.")

# --- analysis -------------------------------------------------------------
with tab_an:
    research = ui.load_research(ticker)
    comparisons = (research or {}).get("comparisons") or []
    if not comparisons:
        st.info(
            f"No peer comparison available. {sector} needs at least five "
            "constituents with the metric present before a benchmark is "
            "reported — a median over three companies is noise."
        )
    else:
        bm = {b["metric"]: b for b in (ui.load_benchmarks(sector) or [])}
        rows = []
        for c in comparisons:
            b = bm.get(c.get("metric")) or {}
            rows.append({**c, "p25": b.get("p25"), "p75": b.get("p75")})
        n = (list(bm.values()) or [{}])[0].get("n_companies")
        md(D.card_html(
            "Against the sector",
            "median of %s %s filers" % (n, sector) if n else
            "median of the %s filers" % sector,
            D.sector_table_html(ticker, rows)))
        st.caption(
            "Bars are centred on the sector median; one interquartile range "
            "is a quarter of the track, and a company beyond two is capped "
            "rather than rescaling the axis and flattening everyone else. "
            "Comparisons use the **median**, not the mean — valuation "
            "multiples are right-skewed. **Descriptive colours: neither a "
            "signal nor a recommendation.**"
        )

    if research:
        note = research["note"]
        st.subheader(note.get("headline") or name)
        st.write(note.get("summary") or "")
        left, right = st.columns(2)
        with left:
            st.markdown("#### What the figures support")
            finding_list(note.get("strengths") or [],
                         "Nothing in the filed figures stands out favourably.")
        with right:
            st.markdown("#### What the figures flag")
            finding_list(note.get("concerns") or [],
                         "No flags raised by the checks that ran.")
        if note.get("watch_items"):
            st.markdown("#### Worth watching")
            finding_list(note["watch_items"], "")
        if note.get("context"):
            st.markdown("#### Context")
            finding_list(note["context"], "")
        if note.get("caveats"):
            with st.expander("Limitations of this note", expanded=False):
                for c in note["caveats"]:
                    st.markdown(f"- {c}")
        st.warning(ui.NO_RECOMMENDATION, icon="⚖️")
        st.download_button(
            "Download note as text", research["text"].encode(),
            file_name=f"{ticker}_research.txt", mime="text/plain")

# --- earnings -------------------------------------------------------------
with tab_ea:
    md(D.gap_html(*D.GAPS["Earnings"]))

# --- financials -----------------------------------------------------------
with tab_fi:
    _stmt = D.statements_html(
        sorted(history, key=lambda r: r.get("fiscal_year") or 0))
    if _stmt:
        md(D.card_html("Financial statements",
                       "as filed · colour marks the favourable direction",
                       _stmt))
        st.caption(
            "A rise is marked favourable for revenue and unfavourable for "
            "capital expenditure and total debt, which carry a **lower is "
            "better** hint beside the label. An absent figure is an empty "
            "cell, never a zero."
        )
        with st.expander("History table"):
            st.dataframe(
                pd.DataFrame(history).set_index("fiscal_year").sort_index(),
                width="stretch")
    else:
        st.caption("No filed history stored for this company.")

# --- events ---------------------------------------------------------------
with tab_ev:
    md(D.gap_html(*D.GAPS["Events"]))

# --- health ---------------------------------------------------------------
with tab_he:
    checks = []
    for _k, _label, _cmp, _t, _kind in display_checks():
        _val = v(_k)
        # An absent input is n/a, never a failure: a lender reports no
        # gross profit and is not thereby unhealthy.
        _state = None if _val is None else (
            _val >= _t if _cmp == "ge" else _val <= _t)
        _f = D.FMT.get(_kind, D.FMT["num"])
        checks.append((_label, _f(_val), ("≥ " if _cmp == "ge" else "≤ ")
                       + _f(_t), _state))
    md(D.card_html("Health scorecard", "colour marks a miss, not a pass",
                   D.scorecard_html(checks)))
    st.caption(
        "A missing input counts as **n/a, not a failure**, so the "
        "denominator is the number of checks that apply. "
        f"{company.get('health_passed')} of {company.get('health_total')} "
        "applicable checks passed."
    )

ui.footer()
