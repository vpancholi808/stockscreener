"""Shared data access, caching and formatting for the Streamlit app.

Streamlit re-executes the entire script top to bottom on every widget
interaction, so an uncached query runs again on every click. Everything here is
therefore cached in one of two ways:

  * @st.cache_resource for the database connection — one per process, reused
    across reruns and across sessions. Caching a connection as *data* would
    pickle it, which does not work and would open a new connection per rerun.
  * @st.cache_data for query results — keyed on the arguments, with a TTL so a
    worker run becomes visible without restarting the app.

The same two public-deployment constraints as the JSON API apply here, for the
same reasons, and are implemented the same way:

  * SERVE_MARKET_DATA (env, default false). SEC filings are US government work
    and public domain, so fundamentals and every ratio derived from them can be
    republished freely. Scraped price data generally cannot be redistributed
    under the provider's terms, so price-derived fields are withheld unless you
    have moved to a feed whose licence permits it.
  * Nothing here issues a buy/sell/hold verdict, and the disclaimer is rendered
    on every page rather than left to one of them to remember.
"""
from __future__ import annotations

import os
from typing import Any, Optional

import pandas as pd
import streamlit as st

from .store import Database

DISCLAIMER = (
    "Computed from public SEC filings for informational purposes only. "
    "Not investment advice. Figures are as last filed and may be out of date; "
    "verify against primary sources before acting."
)

NO_RECOMMENDATION = (
    "This reports what the filed figures show. It contains no buy, sell or "
    "hold recommendation, and none should be inferred."
)

# This repository's owner turned the gate ON for a coursework deployment:
# the data is public, the alternative was charts that never drew, and the
# judgement about redistribution is theirs to make. The argument against is
# unchanged and is set out in docs/PRICE_SETUP.md — a price series is
# scraped vendor data and this repository is public. Set
# SERVE_MARKET_DATA=false to put it back.
SERVE_MARKET_DATA = os.environ.get("SERVE_MARKET_DATA", "true").lower() == "true"

# Fields computed from a scraped price. Withheld unless SERVE_MARKET_DATA.
PRICE_DERIVED_METRICS = {
    "pe", "forward_pe", "pb", "ps", "ev_ebitda", "ev_sales", "ev_ebit",
    "peg", "fcf_yield", "earnings_yield", "dividend_yield",
}
MARKET_FIELDS = {
    "price", "market_cap", "enterprise_value", "beta", "volatility",
    "return_1y", "return_total", "max_drawdown", "price_observations",
    # Yahoo profile fields (data/profiles.py): vendor data, withheld on the
    # same terms as everything else sourced from a price feed.
    "trailing_eps", "forward_eps", "payout_ratio", "target_mean_price",
    "analyst_count", "week52_high", "week52_low",
} | PRICE_DERIVED_METRICS

CACHE_TTL = int(os.environ.get("UI_CACHE_TTL", "300"))


# --------------------------------------------------------------------------
# connection
# --------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def get_db() -> Database:
    """One connection per process, shared across reruns and sessions.

    The SQLite connection is opened with check_same_thread=False in store.py,
    which it has to be: Streamlit serves each session from a different thread.
    """
    db = Database()
    db.init_schema()          # idempotent; makes a fresh deployment work
    return db


def backend_name() -> str:
    return "PostgreSQL" if get_db().is_postgres else "SQLite"


# --------------------------------------------------------------------------
# reads
# --------------------------------------------------------------------------
@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_stats() -> dict:
    return get_db().stats()


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_sectors() -> list[dict]:
    return get_db().sectors()


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def sector_names() -> list[str]:
    return [r["sector"] for r in load_sectors() if r.get("sector")]


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_screen(filters: Optional[tuple] = None, sector: Optional[str] = None,
                search: str = "", passing_only: bool = False,
                sort_by: str = "sector_percentile", desc: bool = True,
                limit: int = 500, offset: int = 0) -> dict:
    """Filters arrive as a tuple of (key, value) pairs so they are hashable and
    the cache key is stable; a dict would not be."""
    return get_db().screen(
        filters=dict(filters or ()), sector=sector, search=search or None,
        passing_only=passing_only, sort_by=sort_by, desc=desc,
        limit=limit, offset=offset)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_company(ticker: str) -> Optional[dict]:
    return get_db().company(ticker)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_universe(limit: int = 100000) -> list[dict]:
    return get_db().universe_rows(limit=limit)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_tickers() -> list[str]:
    rows = get_db().screen(sort_by="ticker", desc=False, limit=10000)["rows"]
    return [r["ticker"] for r in rows if r.get("ticker")]


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_history_map() -> dict:
    """Filed history for every company, keyed by cik.

    Delegates to Database.history_map rather than running SQL here. The
    first version called conn.execute() directly, which SQLite tolerates
    and psycopg2 does not — a connection there has no execute(), only
    cursors — so it worked locally, passed the test suite, and raised
    AttributeError in the deployed app. Every other loader in this module
    goes through a Database method; this one now does too.
    """
    return get_db().history_map()


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_atlas_html() -> str:
    """The Market Atlas strip and summary, as markup, cached like every
    other read here.

    Cached as the rendered string rather than as the series objects: the
    aggregation is a scan of the whole history table and Streamlit re-runs
    the script on every keystroke in the search box. The markup depends on
    nothing the widgets change, so one computation serves every rerun.

    Returns "" when there is nothing to draw. The strip is decoration over
    a screener whose numbers stand on their own, so a failure here must
    cost the strip and not the page — `atlas.from_database` swallows the
    read, and an empty series renders no frame rather than an empty one.
    """
    from . import atlas
    try:
        return atlas.atlas_html(atlas.from_database(get_db()))
    except Exception:
        return ""


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_coverage(ticker: str) -> list:
    """Ratio coverage for one company, computed from its own rows.

    Cached like every other read here: the company page re-runs on every
    widget interaction and this walks the whole ratio catalogue against
    the company row, its filed history and the market row. The licence
    flag is passed in rather than read inside `ratios`, so the panel
    answers to the same SERVE_MARKET_DATA as the price columns and the
    calendar rather than to a second switch.
    """
    from . import ratios
    row = get_db().company(ticker) or {}
    return ratios.coverage(row, row.get("history") or [],
                           row.get("market") if SERVE_MARKET_DATA else None,
                           serve_market_data=SERVE_MARKET_DATA)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_atlas_parts() -> dict:
    """The sector strip and the market summary as separate markup.

    The approved layout starts the two-column split directly under the
    strip, so the summary sits in the main column beside the rail rather
    than full width above it. One cached read serves both pieces; cached
    as rendered strings for the reason `load_atlas_html` is.
    """
    from . import atlas
    try:
        series = atlas.from_database(get_db())
        if not series:
            return {"strip": "", "summary": ""}
        return {"strip": '<section class="atlas">%s</section>'
                         % atlas.strip_html(series),
                "summary": '<section class="atlas">%s</section>'
                           % atlas.summary_html(atlas.summary_statements(series))}
    except Exception:
        return {"strip": "", "summary": ""}


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_company_index() -> dict:
    """{TICKER: company row} — the rail's lookup for a stored ticker.

    One read for the whole table, like load_history_map: the rail redraws
    on every rerun and Streamlit reruns on every keystroke, so a query per
    stored ticker would be a round trip per character typed in the search
    box. Goes through Database.screen rather than new SQL here.
    """
    from . import rail
    rows = get_db().screen(sort_by="ticker", desc=False, limit=10000)["rows"]
    return rail.company_index(rows)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_upcoming_html() -> str:
    """The Upcoming panel, as markup, cached like every other read here.

    Cached as the rendered string for the same reason the sector strip is:
    the derivation is a scan of the whole history table and depends on
    nothing a widget changes. The TTL also means the day rolling over is
    picked up without a restart.

    Returns the empty panel on any failure. The rail sits beside a screener
    that stands on its own, so a broken read costs a panel and not a page —
    the rule `atlas.from_database` follows.
    """
    from . import rail
    try:
        rows = get_db().filing_period_rows()
    except Exception:
        rows = []
    return rail.upcoming_html(rows, serve_market_data=SERVE_MARKET_DATA,
                              gate=strip_market_events)


def strip_market_events(evs: list) -> list:
    """The licensing gate, applied to calendar rows instead of columns.

    Same switch as `strip_market` and the `MARKET_FIELDS` column filter,
    read from the same module-level flag — not a second gate. A row from a
    US government calendar (SEC, BLS, BEA, Census, the Fed) is government
    work and publishable; a vendor's compilation of earnings dates is in
    the same position as the price and profile columns, so it is withheld
    unless SERVE_MARKET_DATA is set. Per row, so an unlicensed vendor feed
    never blanks a public-domain calendar beside it.
    """
    if SERVE_MARKET_DATA:
        return list(evs or ())
    return [e for e in (evs or ()) if getattr(e, "publishable", False)]


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_price_coverage() -> dict:
    """What the price layer holds, for the empty states. [] / zeroes if absent.

    Not behind the licence gate: this is a count of rows, not a price, and
    the panels need it to tell "the gate is closed" apart from "the worker
    has not run" — two different facts that look identical as a blank chart.
    """
    try:
        return get_db().price_coverage()
    except Exception:
        return {"tickers": 0, "observations": 0, "first": None, "last": None,
                "benchmarks": []}


def load_price_data(tickers: tuple[str, ...] = ()):
    """The stored price panel and benchmark for a set of holdings.

    NOT cached as data: the result carries a DataFrame and a Series, and
    `st.cache_data` pickles its return value — which works, but copies the
    whole panel on every rerun for no gain over the query it replaces. The
    rows underneath come from `Database.price_rows`, which is one indexed
    scan, and the figures computed from them are cached by the view.

    `SERVE_MARKET_DATA` is checked inside `series.from_database`, which
    reads nothing at all with the gate closed and returns the reason. The
    same module-level flag as `strip_market` and `strip_market_events` —
    there is no second switch.
    """
    from . import series
    return series.from_database(get_db(), tickers or None,
                                serve_market_data=SERVE_MARKET_DATA)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_benchmarks(sector: str) -> list[dict]:
    rows = get_db().benchmarks(sector)
    if SERVE_MARKET_DATA:
        return rows
    return [r for r in rows if not r.get("price_derived")]


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_research(ticker: str) -> Optional[dict]:
    """Research note plus peer comparisons, assembled exactly as the JSON API
    assembles it so the two surfaces cannot drift apart."""
    from ..research import generate_research
    from ..sectors import (BENCHMARK_METRICS, MetricStats, SectorBenchmark,
                           compare_to_sector)

    db = get_db()
    rows = db.universe_rows(limit=100000)
    match = [r for r in rows
             if str(r.get("ticker", "")).upper() == ticker.upper()]
    if not match:
        return None
    company = match[0]
    sector = company.get("sector") or "Unknown"

    stored = db.benchmarks(sector)
    bench = SectorBenchmark(
        sector=sector,
        n_companies=stored[0]["n_companies"] if stored else 0,
        metrics={r["metric"]: MetricStats(
            metric=r["metric"], count=r["count"] or 0, median=r["median"],
            mean=r["mean"], p25=r["p25"], p75=r["p75"], std=r["std"])
            for r in stored},
    )
    peers = db.peer_values(sector, list(BENCHMARK_METRICS))
    comparisons = compare_to_sector(company, bench, peer_values=peers)
    if not SERVE_MARKET_DATA:
        comparisons = {k: v for k, v in comparisons.items()
                       if k not in PRICE_DERIVED_METRICS}

    note = generate_research(company, comparisons)
    return {
        "note": note.as_dict(),
        "text": note.as_text(),
        "comparisons": [
            {"metric": c.metric, "label": c.label, "value": c.value,
             "sector_median": c.sector_median, "percentile": c.percentile,
             "direction": c.direction, "peers": c.peers,
             "is_percent": c.is_percent, "verdict": c.verdict(),
             "premium": c.premium}
            for c in comparisons.values() if c.available
        ],
    }


def clear_caches() -> None:
    load_stats.clear()
    load_sectors.clear()
    sector_names.clear()
    load_screen.clear()
    load_company.clear()
    load_universe.clear()
    load_tickers.clear()
    load_history_map.clear()
    load_atlas_html.clear()
    load_atlas_parts.clear()
    load_coverage.clear()
    load_company_index.clear()
    load_upcoming_html.clear()
    load_price_coverage.clear()
    load_benchmarks.clear()
    load_research.clear()


# --------------------------------------------------------------------------
# licensing gate
# --------------------------------------------------------------------------
def strip_market(df: pd.DataFrame) -> pd.DataFrame:
    if SERVE_MARKET_DATA:
        return df
    drop = [c for c in df.columns if c in MARKET_FIELDS]
    return df.drop(columns=drop) if drop else df


# --------------------------------------------------------------------------
# formatting
# --------------------------------------------------------------------------
def fmt_money(v: Any, unit: str = "$") -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "—"
    v = float(v)
    a = abs(v)
    for cut, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= cut:
            return f"{unit}{v / cut:,.2f}{suf}"
    return f"{unit}{v:,.0f}"


def fmt_pct(v: Any, digits: int = 1) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "—"
    return f"{float(v) * 100:.{digits}f}%"


def fmt_x(v: Any, digits: int = 1) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "—"
    return f"{float(v):.{digits}f}×"


def fmt_num(v: Any, digits: int = 2) -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "—"
    return f"{float(v):,.{digits}f}"


def health_label(passed: Any, total: Any) -> str:
    if passed is None or total in (None, 0):
        return "—"
    return f"{int(passed)}/{int(total)}"


# --------------------------------------------------------------------------
# page furniture
# --------------------------------------------------------------------------
def footer() -> None:
    st.divider()
    st.caption(DISCLAIMER)
    if not SERVE_MARKET_DATA:
        st.caption(
            "Price-derived fields (market cap, P/E, EV/EBITDA, yields, beta) "
            "are hidden because `SERVE_MARKET_DATA` is false. SEC filing data "
            "is public domain; scraped price data generally is not "
            "redistributable. Switch to a licensed feed before enabling it."
        )


def require_data() -> bool:
    """A fresh deployment has an empty database. Say so plainly and offer the
    offline demo set, rather than rendering empty tables that look broken."""
    stats = load_stats()
    if (stats.get("companies") or 0) > 0:
        return True

    st.warning("No data loaded yet.", icon="📭")
    st.markdown(
        "This is unexpected: a real S&P 500 dataset ships in the repository "
        "at `data/sp500.db` and is used automatically when `DATABASE_URL` is "
        "unset. Seeing this panel means that file is missing, or "
        "`DATABASE_URL` points somewhere empty.\n\n"
        "The app reads from a database a separate worker fills. Nothing is "
        "fetched on page load — SEC rate-limits to roughly 10 requests a "
        "second, so a request-time pull would be slow and would get the "
        "deployment blocked."
    )
    left, right = st.columns(2)
    with left:
        st.markdown(
            "**Demo data** — 141 companies across 10 sectors, five fiscal "
            "years, generated offline. No network, no SEC key. Good for "
            "seeing how the app works."
        )
        if st.button("Load demo data", type="primary", width="stretch"):
            with st.spinner("Seeding…"):
                from .seed import seed, seed_prices
                from .loader import compute_benchmarks
                db = get_db()
                seed(db)
                seed_prices(db)
                compute_benchmarks(db)
                db.compute_sector_percentiles()
            clear_caches()
            st.rerun()
    with right:
        st.markdown(
            "**Real filings** — run the worker from a terminal, then reload:\n"
            "```bash\n"
            'export EDGAR_USER_AGENT="Your Name you@email.com"\n'
            "python worker.py AAPL MSFT NVDA MU   # a few names\n"
            "python worker.py --sp500             # S&P 500\n"
            "```\n"
            "SEC requires a real name and email on every request. On a hosted "
            "deployment the worker needs a persistent database — see "
            "`STREAMLIT.md`."
        )
    footer()
    return False
