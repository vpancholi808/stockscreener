"""Company detail: statements, peer comparison and the research note."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from finmodel.scorecard import display_checks
from finmodel.web import glyphs as G, tokens as T, ui

SEVERITY_ICON = {
    "strength": "✅", "positive": "✅",
    "concern": "⚠️", "negative": "⚠️",
    "watch": "👁️", "neutral": "•", "context": "•",
}



_PEER_CSS = """
table.peers{width:100%;border-collapse:collapse;color:var(--ink);
  font-variant-numeric:tabular-nums}
table.peers td{padding:0 10px;height:33px;border-bottom:1px solid var(--hair);
  white-space:nowrap;vertical-align:middle;font-size:13px}
table.peers .m{color:var(--mute)}
table.peers .r{text-align:right;width:84px;font-weight:550}
table.peers .g{line-height:0;width:132px}
table.peers .dim{color:var(--faint);font-size:11px}
"""

_PAGE_CSS = """
.cohead{display:flex;align-items:center;gap:10px;padding-bottom:12px;
  border-bottom:1px solid var(--line);margin-bottom:16px;flex-wrap:wrap}
.cohead .gl-mono{width:26px;height:26px;flex:0 0 26px;font-size:10.5px;
  border-radius:6px;margin-right:2px}
.ctk{font-size:18px;font-weight:650;letter-spacing:-.02em;color:var(--ink)}
.cnm{font-size:14px;color:var(--mute)}
.cmeta{font-size:11px;color:var(--faint)}
.cright{margin-left:auto}
.kpis{display:flex;gap:34px;flex-wrap:wrap;margin:2px 0 14px}
.kpi .k{display:block;font-size:10px;letter-spacing:.08em;text-transform:uppercase;
  color:var(--faint);margin-bottom:3px}
.kpi .v{font-size:21px;font-variant-numeric:tabular-nums;letter-spacing:-.02em;
  color:var(--ink)}
.kpi .d{font-size:11.5px;color:var(--mute);margin-left:5px}
.lg{display:flex;gap:18px;font-size:10.5px;color:var(--faint);margin:-2px 0 4px}
.lg span{display:inline-flex;align-items:center;gap:6px}
.sw{width:9px;height:9px;border-radius:2px;background:currentColor;opacity:.16}
.swl{width:12px;height:2px;background:currentColor;border-radius:2px}
.sect{font-size:10px!important;font-weight:650!important;letter-spacing:.1em;
  text-transform:uppercase;color:var(--faint);margin:24px 0 10px;
  padding-bottom:7px;border-bottom:1px solid var(--line);line-height:1.4}
.checks{display:grid;grid-template-columns:repeat(2,1fr);gap:0 32px}
.chk{display:flex;align-items:baseline;gap:9px;padding:6px 0;
  border-bottom:1px solid var(--hair);font-variant-numeric:tabular-nums;
  font-size:12.5px;color:var(--ink)}
.chk .dot{font-size:8px;width:9px}
.chk.pass .dot{color:var(--up)}
.chk.fail .dot{color:var(--down)}
.chk.na .dot{color:var(--faint)}
.chk .cn{flex:1}
.chk .cv{font-weight:550}
.chk .ct{font-size:10.5px;color:var(--faint);width:60px;text-align:right}
.chk.na .cv{color:var(--faint);font-weight:400}
@media (max-width:760px){.checks{grid-template-columns:1fr}}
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


# --------------------------------------------------------------------------
st.title("Company analysis")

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

ticker = st.selectbox("Company", tickers, index=index)
if ticker != preset:
    st.query_params["ticker"] = ticker

company = ui.load_company(ticker)
if not company:
    st.error(f"No data for {ticker}.")
    st.stop()

name = company.get("name") or ticker
sector = company.get("sector") or "Unknown"
fy = company.get("fiscal_year")

# --- identity, anchor visual and scorecard --------------------------------
# Rendered as markup rather than st.header + five st.metric cards, for the
# same reason the screener is: the health segments, the hero chart and the
# threshold ticks are SVG, and st.metric can only show a number with a
# caption. st.markdown(unsafe_allow_html=True), never st.html — st.html
# sanitises <svg> away and leaves the layout standing with its glyphs gone.
_hist = company.get("history") or []
_score = company.get("health_score")


def _v(key):
    """None for NaN as well as missing; a NaN width renders as nothing."""
    x = company.get(key)
    return None if x is None or (isinstance(x, float) and x != x) else x


def _fmt(kind):
    return {"pct": ui.fmt_pct, "x": ui.fmt_x, "num": ui.fmt_num}.get(kind, ui.fmt_num)


_kpis = [
    ("Revenue", ui.fmt_money(_v("revenue")), ui.fmt_pct(_v("revenue_growth")) + " YoY"),
    ("Free cash flow", ui.fmt_money(_v("fcf")), ui.fmt_pct(_v("fcf_margin")) + " margin"),
    ("Operating margin", ui.fmt_pct(_v("operating_margin")), ""),
    ("Return on capital", ui.fmt_pct(_v("roic")), ""),
    ("Sector rank",
     f"{_v('sector_percentile')*100:.0f}%" if _v("sector_percentile") is not None else "—",
     f"within {sector}"),
]

_checks_html = ""
for _k, _label, _cmp, _t, _kind in display_checks():
    _val = _v(_k)
    # An absent input is N/A, never a failure: a lender reports no gross
    # profit and is not thereby unhealthy.
    _st = None if _val is None else (_val >= _t if _cmp == "ge" else _val <= _t)
    _cls = "na" if _st is None else ("pass" if _st else "fail")
    _dot = "·" if _st is None else ("●" if _st else "○")
    _checks_html += (
        f'<div class="chk {_cls}"><span class="dot">{_dot}</span>'
        f'<span class="cn">{_label}</span>'
        f'<span class="cv">{"n/a" if _val is None else _fmt(_kind)(_val)}</span>'
        f'<span class="ct">{"≥ " if _cmp == "ge" else "≤ "}{_fmt(_kind)(_t)}</span></div>')

st.markdown(
    f"<style>{G.CSS}{_PAGE_CSS}</style>"
    f'<div class="cohead">{G.monogram(ticker)}'
    f'<span class="ctk">{ticker}</span><span class="cnm">{name}</span>'
    f'{G.health(company.get("health_passed"), company.get("health_total"), T.band(_score))}'
    f'<span class="cmeta">{company.get("health_passed")}/'
    f'{company.get("health_total")} applicable</span>'
    f'<span class="cmeta cright">{sector} · FY{fy} as filed</span></div>'
    f'<div class="kpis">'
    + "".join(f'<div class="kpi"><span class="k">{k}</span>'
              f'<span class="v">{v}</span>'
              + (f'<span class="d">{d}</span>' if d else "") + "</div>"
              for k, v, d in _kpis)
    + "</div>"
    + (G.dual_chart(_hist) +
       '<div class="lg"><span><i class="sw"></i>Revenue</span>'
       '<span><i class="swl"></i>Free cash flow</span></div>'
       if len(_hist) > 1 else "")
    + f'<div class="sect">Health scorecard</div>'
    f'<div class="checks">{_checks_html}</div>',
    unsafe_allow_html=True)

st.caption(
    "Dashed ticks are the scorecard thresholds. A missing input counts as "
    "**n/a, not a failure** — a lender reports no gross profit and is not "
    "thereby unhealthy — so the denominator is the number of checks that "
    "apply."
)

tab_fin, tab_peers, tab_research = st.tabs(
    ["Financials", "Versus sector", "Research note"])

# --------------------------------------------------------------------------
# financials
# --------------------------------------------------------------------------
with tab_fin:
    groups = {
        "Profitability": [
            ("gross_margin", "Gross margin", "pct"),
            ("operating_margin", "Operating margin", "pct"),
            ("net_margin", "Net margin", "pct"),
            ("roe", "Return on equity", "pct"),
            ("roic", "Return on invested capital", "pct"),
        ],
        "Cash": [
            ("fcf", "Free cash flow", "money"),
            ("fcf_margin", "FCF margin", "pct"),
            ("cash_conversion", "Cash conversion", "num"),
            ("ebitda", "EBITDA", "money"),
            ("accruals", "Sloan accruals", "num"),
        ],
        "Balance sheet": [
            ("net_debt", "Net debt", "money"),
            ("net_debt_to_ebitda", "Net debt / EBITDA", "x"),
            ("debt_to_equity", "Debt / equity", "x"),
            ("interest_coverage", "Interest coverage", "x"),
            ("current_ratio", "Current ratio", "x"),
        ],
        "Forensic": [
            ("piotroski", "Piotroski F-score", "int9"),
            ("altman", "Altman Z-score", "num"),
            ("beneish", "Beneish M-score", "num"),
        ],
    }
    fmt = {"pct": ui.fmt_pct, "money": ui.fmt_money, "x": ui.fmt_x,
           "num": ui.fmt_num}

    cols = st.columns(len(groups))
    for col, (title, items) in zip(cols, groups.items()):
        with col:
            st.subheader(title)
            for key, label, kind in items:
                v = company.get(key)
                if kind == "int9":
                    shown = "—" if v is None else f"{int(v)}/9"
                else:
                    shown = fmt[kind](v)
                st.markdown(f"**{shown}**  \n{label}")

    history = company.get("history") or []
    if history:
        st.divider()
        st.subheader("Five-year history")
        hist = pd.DataFrame(history).set_index("fiscal_year").sort_index()

        a, b = st.columns(2)
        with a:
            st.caption("Revenue and free cash flow")
            have = [c for c in ("revenue", "fcf") if c in hist.columns]
            if have:
                st.bar_chart(hist[have], height=260)
        with b:
            st.caption("Margins")
            m = pd.DataFrame(index=hist.index)
            if {"gross_profit", "revenue"} <= set(hist.columns):
                m["gross"] = hist["gross_profit"] / hist["revenue"]
            if {"operating_income", "revenue"} <= set(hist.columns):
                m["operating"] = hist["operating_income"] / hist["revenue"]
            if {"net_income", "revenue"} <= set(hist.columns):
                m["net"] = hist["net_income"] / hist["revenue"]
            if not m.empty:
                st.line_chart(m, height=260)

        with st.expander("History table"):
            st.dataframe(hist, width="stretch")
    else:
        st.caption("No filed history stored for this company.")

# --------------------------------------------------------------------------
# versus sector
# --------------------------------------------------------------------------
with tab_peers:
    research = ui.load_research(ticker)
    comparisons = (research or {}).get("comparisons") or []
    if not comparisons:
        st.info(
            f"No peer comparison available. {sector} needs at least five "
            "constituents with the metric present before a benchmark is "
            "reported — a median over three companies is noise."
        )
    else:
        st.subheader(f"Against the {sector} median")
        st.caption(
            "Comparisons use the **median**, not the mean. Valuation multiples "
            "are right-skewed, so one company at 400× P/E drags a sector mean "
            "far above anything a typical constituent trades at."
        )
        rows = []
        for c in comparisons:
            val, med = c.get("value"), c.get("sector_median")
            is_pct = c.get("is_percent")
            rows.append({
                "Metric": c.get("label") or c.get("metric"),
                "Company": ui.fmt_pct(val) if is_pct else ui.fmt_num(val),
                "Sector median": ui.fmt_pct(med) if is_pct else ui.fmt_num(med),
                "Gap": ui.fmt_pct(c["premium"]) if c.get("premium") is not None else "—",
                "Percentile": c.get("percentile"),
                "Standing": c.get("verdict"),
                "Peers": c.get("peers"),
            })
        # The same deviation bars as the static company page, from the
        # same glyphs module. A percentile answers "where in the queue"
        # and nothing else — the 30th looks identical a hair under the
        # median as at half of it — so the bar shows the SIZE of the gap
        # and its direction instead.
        bm = {b["metric"]: b for b in (ui.load_benchmarks(sector) or [])}
        body = ""
        for c in comparisons:
            key = c.get("metric")
            b = bm.get(key) or {}
            val, med = c.get("value"), c.get("sector_median")
            f = ui.fmt_pct if c.get("is_percent") else ui.fmt_num
            # `direction` is the comparison's own flag: 1 when a higher
            # reading is the better outcome, -1 when lower is. Using it
            # rather than a list of metric names here means leverage and
            # the valuation multiples are both handled by whatever
            # sectors.compare_to_sector already decided, instead of a
            # second copy of that knowledge drifting out of step.
            lower = c.get("direction") == -1
            body += (
                f'<tr><td class="m">{c.get("label") or key}</td>'
                f'<td class="r">{f(val)}</td>'
                f'<td class="g">{G.deviation(val, med, b.get("p25"), b.get("p75"), lower_is_better=lower)}</td>'
                f'<td class="dim">median {f(med)} · '
                f'{G.coverage(c.get("peers") or b.get("count"), b.get("n_companies"))}'
                f'</td></tr>')
        st.markdown(
            f"<style>{G.CSS}{_PEER_CSS}</style>"
            f'<table class="peers"><tbody>{body}</tbody></table>',
            unsafe_allow_html=True)
        st.caption(
            "Bars are centred on the sector median; one interquartile range "
            "is a quarter of the track, and a company beyond two is capped "
            "with a dot rather than rescaling the axis and flattening "
            "everyone else. **Descriptive colours: neither a signal nor a "
            "recommendation.**"
        )

with tab_research:
    research = ui.load_research(ticker)
    if not research:
        st.info("No research note available for this company.")
    else:
        note = research["note"]
        st.subheader(note.get("headline") or name)
        st.write(note.get("summary") or "")

        if note.get("valuation_label"):
            st.info(f"**Valuation context** — {note['valuation_label']}",
                    icon="🏷️")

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
            with st.expander("Limitations of this note", expanded=True):
                for c in note["caveats"]:
                    st.markdown(f"- {c}")

        st.warning(ui.NO_RECOMMENDATION, icon="⚖️")
        st.download_button(
            "Download note as text",
            research["text"].encode(),
            file_name=f"{ticker}_research.txt",
            mime="text/plain",
        )

ui.footer()
