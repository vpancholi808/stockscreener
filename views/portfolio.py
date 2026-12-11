"""Portfolio construction and assessment.

Risk is enforced as *constraints*, not as a score: position caps, sector
caps, solvency floors and a minimum number of holdings. Where two caps
conflict the position cap wins and the result says so.

The layout is the approved one: a control bar, the strategy's own
description, a five-tile KPI row, then two columns — the funnel and the
holdings table on the left, sector exposure and weighted characteristics
on the right. The markup comes from `finmodel.web.book` so a second
surface cannot draw a different page, and it renders through
st.markdown(unsafe_allow_html=True) — never st.html, which strips <svg>
and would take the health marks with it.

HOW THE UNIVERSE NARROWED
-------------------------
`build_portfolio` has always returned `universe_size`, `rejected` and
`eligible_size`; nothing showed them together. Eighteen names mean one
thing out of a universe of twenty and another out of five hundred, and
which filter did the cutting is the part a reader can act on.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
import streamlit as st

from finmodel.portfolio_builder import RISK_PROFILES, STRATEGIES
from finmodel.web import book as B, detail as D, glyphs as G, ui

ALLOCATIONS = {
    "score": ("Strategy-weighted",
              "Weight by strategy score, capped per position."),
    "equal": ("Equal weight",
              "Every holding the same size. Hard to beat when expected "
              "returns are uncertain."),
    "inverse_vol": ("Inverse volatility",
                    "Smaller weights to more volatile names. Needs price "
                    "history, so it falls back to equal weight without it."),
}

DEFAULT_CAPITAL = 10_000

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
def build(strategy: str, risk_profile: str, allocation: str,
          max_holdings: int, sector_limit: float,
          sectors: tuple[str, ...]) -> dict:
    from finmodel.portfolio_builder import build_portfolio
    rows = ui.load_universe()
    if sectors:
        wanted = {s.lower() for s in sectors}
        rows = [r for r in rows if str(r.get("sector", "")).lower() in wanted]
    try:
        result = build_portfolio(
            rows, strategy=strategy, risk_profile=risk_profile,
            allocation=allocation, max_holdings=max_holdings,
            sector_limit=sector_limit)
    except ValueError as e:
        return {"error": str(e)}
    out = result.as_dict()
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


def show_result(out: dict, max_position=None, max_sector=None,
                capital: float = 0.0, slot: str = "build") -> None:
    """The KPI row, the funnel and the two columns, as drawn.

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

    metrics = out.get("metrics") or {}
    largest = D._num(metrics.get("largest_position"))
    cap = D._num(max_position)
    at_cap = largest is not None and cap is not None and abs(largest - cap) < B.CAP_EPS
    md(B.kpi_html([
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
    ]))

    for w in out.get("warnings") or []:
        st.warning(w, icon="⚠️")
    for f in out.get("flags") or []:
        st.warning(f, icon="⚠️")

    # The approved split is `1fr 360px`. Streamlit sizes by ratio, which
    # grows the right column with the window, so it is pinned in CSS off
    # the marker below — the same anchor the screener's rail uses.
    left, right = st.columns([1, 0.42], gap="medium")
    with left:
        funnel = B.funnel_html(out.get("universe_size") or 0,
                               out.get("rejected") or {},
                               out.get("eligible_size") or 0, len(holdings))
        if funnel:
            md(D.card_html("How the universe narrowed",
                           "every company the strategy removed, and why",
                           funnel))
        md(D.card_html(
            "Holdings",
            "%d positions · allocation by %s"
            % (len(holdings), out.get("allocation_method") or "score"),
            B.holdings_html(holdings, max_position, capital)))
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

md(f"<style>{G.CSS}{D.CSS}{D.TABS_CSS}{B.CSS}{_PAGE_CSS}</style>"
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
