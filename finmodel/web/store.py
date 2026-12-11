"""Database layer for the finmodel web app.

Works against either backend, chosen by DATABASE_URL:

    postgresql://user:pass@host/db     production
    sqlite:///finmodel_web.db          local development (the default)

The same SQL is used for both wherever possible; only the DDL and the
placeholder style differ. Keeping SQLite as a first-class backend means you can
develop and test the whole stack with no services running, then point
DATABASE_URL at Postgres for deployment without touching application code.

The worker writes; the API only reads.
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import pandas as pd

def _default_url() -> str:
    """Where to read from when DATABASE_URL is not set.

    Prefers the dataset committed to the repository. A fresh deployment —
    Streamlit Community Cloud, a container, a clone on someone else's laptop —
    then has real S&P 500 data on first boot with nothing to configure.

    This is why the file is committed rather than gitignored like every other
    database here. Building the hosted path around a managed Postgres made
    deployment a multi-step setup whose first step was signing up for a
    database, when the whole dataset is about a megabyte and the app only ever
    reads it. Postgres is still the right answer once the data needs to change
    between deploys; it is the wrong first requirement.

    Resolved against the package location, not the working directory, so it is
    found whatever directory the app is launched from.
    """
    shipped = Path(__file__).resolve().parents[2] / "data" / "sp500.db"
    if shipped.exists():
        return "sqlite:///%s" % shipped
    return "sqlite:///finmodel_web.db"

SQLITE_DDL = """
CREATE TABLE IF NOT EXISTS companies (
    cik INTEGER PRIMARY KEY, ticker TEXT NOT NULL, name TEXT NOT NULL,
    sector TEXT NOT NULL DEFAULT 'Unknown', fiscal_year INTEGER,
    health_passed INTEGER, health_total INTEGER, health_score REAL,
    revenue REAL, revenue_growth REAL, ebitda REAL, fcf REAL, net_debt REAL,
    gross_margin REAL, operating_margin REAL, net_margin REAL, fcf_margin REAL,
    roe REAL, roic REAL, net_debt_to_ebitda REAL, interest_coverage REAL,
    current_ratio REAL, debt_to_equity REAL, cash_conversion REAL,
    piotroski INTEGER, altman REAL, beneish REAL, accruals REAL,
    shares_diluted REAL,
    data_quality TEXT, passes_screen INTEGER NOT NULL DEFAULT 0,
    sector_percentile REAL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS companies_ticker_key ON companies (ticker);
CREATE INDEX IF NOT EXISTS companies_sector_idx  ON companies (sector);
CREATE INDEX IF NOT EXISTS companies_health_idx  ON companies (health_score DESC);
CREATE INDEX IF NOT EXISTS companies_revenue_idx ON companies (revenue DESC);
CREATE INDEX IF NOT EXISTS companies_passes_idx  ON companies (passes_screen);

CREATE TABLE IF NOT EXISTS financial_history (
    cik INTEGER NOT NULL, fiscal_year INTEGER NOT NULL,
    revenue REAL, gross_profit REAL, operating_income REAL, net_income REAL,
    ebitda REAL, operating_cash_flow REAL, capex REAL, fcf REAL,
    total_assets REAL, total_equity REAL, total_debt REAL,
    -- The period's own end date and the date the 10-K reporting it was
    -- first filed. `fiscal_year` is an integer label; a filing calendar
    -- needs the dates behind it. Both ISO text, both nullable: every row
    -- written before these columns existed has them empty, and the
    -- Upcoming panel says so rather than guessing.
    period_end TEXT, filed_date TEXT,
    PRIMARY KEY (cik, fiscal_year)
);
CREATE INDEX IF NOT EXISTS history_cik_idx ON financial_history (cik);

CREATE TABLE IF NOT EXISTS market_data (
    cik INTEGER PRIMARY KEY, price REAL, shares_diluted REAL, market_cap REAL,
    enterprise_value REAL, pe REAL, forward_pe REAL, pb REAL, ps REAL,
    ev_ebitda REAL, ev_sales REAL, ev_ebit REAL, peg REAL,
    fcf_yield REAL, earnings_yield REAL, dividend_yield REAL,
    beta REAL, volatility REAL, return_1y REAL, return_total REAL,
    max_drawdown REAL, price_observations INTEGER, source TEXT,
    -- Yahoo profile fields. Analyst estimates and the 52-week range cannot
    -- come from filings; SEC does not publish forward-looking data.
    trailing_eps REAL, forward_eps REAL, payout_ratio REAL,
    target_mean_price REAL, analyst_count INTEGER,
    week52_high REAL, week52_low REAL,
    yahoo_sector TEXT, yahoo_industry TEXT, website TEXT,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS sector_benchmarks (
    sector TEXT NOT NULL, metric TEXT NOT NULL, n_companies INTEGER,
    count INTEGER, median REAL, mean REAL, p25 REAL, p75 REAL, std REAL,
    price_derived INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (sector, metric)
);
CREATE INDEX IF NOT EXISTS bench_sector_idx ON sector_benchmarks (sector);

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT DEFAULT CURRENT_TIMESTAMP, finished_at TEXT,
    companies_loaded INTEGER, companies_skipped INTEGER, source TEXT, notes TEXT
);
"""

# The price layer. Mirrors the block below the WRITE-PATH-ONLY marker in
# schema.sql, and is executed by `ensure_price_tables` only — never by
# `init_schema`. `CREATE TABLE IF NOT EXISTS` is a no-op on a table that
# exists and a WRITE on one that does not, and the app opens the committed
# data/sp500.db on every start: creating these there because somebody looked
# at a page would rewrite a file in the repository. Same rule, same reason as
# `ensure_history_columns` (see CLAUDE.md).
#
# `date` is ISO text, like `period_end` on financial_history, because SQLite
# has no date type and lexicographic order on yyyy-mm-dd is chronological on
# both backends.
PRICE_DDL = """
CREATE TABLE IF NOT EXISTS price_history (
    cik INTEGER NOT NULL, date TEXT NOT NULL,
    close REAL, adj_close REAL, volume REAL,
    PRIMARY KEY (cik, date)
);
CREATE INDEX IF NOT EXISTS price_history_date_idx ON price_history (date);
-- An index is not a filer: no CIK, no `companies` row, so it gets its own
-- table rather than a sentinel CIK the joins would have to exclude.
CREATE TABLE IF NOT EXISTS benchmark_history (
    symbol TEXT NOT NULL, date TEXT NOT NULL,
    close REAL, adj_close REAL,
    PRIMARY KEY (symbol, date)
);
CREATE INDEX IF NOT EXISTS benchmark_history_date_idx
    ON benchmark_history (date);
"""

# The marker that splits schema.sql into the part init_schema runs and the
# part only ensure_price_tables runs.
WRITE_PATH_MARKER = "-- >>> WRITE PATH ONLY"

COMPANY_COLS = [
    "cik", "ticker", "name", "sector", "fiscal_year",
    "health_passed", "health_total", "health_score",
    "revenue", "revenue_growth", "ebitda", "fcf", "net_debt",
    "gross_margin", "operating_margin", "net_margin", "fcf_margin",
    "roe", "roic", "net_debt_to_ebitda", "interest_coverage",
    "current_ratio", "debt_to_equity", "cash_conversion",
    "piotroski", "altman", "beneish", "accruals", "shares_diluted",
    "data_quality", "passes_screen", "sector_percentile",
]

MARKET_COLS = [
    "cik", "price", "shares_diluted", "market_cap", "enterprise_value",
    "pe", "forward_pe", "pb", "ps", "ev_ebitda", "ev_sales", "ev_ebit",
    "peg", "fcf_yield", "earnings_yield", "dividend_yield", "beta",
    "volatility", "return_1y", "return_total", "max_drawdown",
    "price_observations", "source",
    # Yahoo profile fields (data/profiles.py). Scraped vendor data, so they
    # are withheld alongside the price-derived fields unless
    # SERVE_MARKET_DATA is set.
    "trailing_eps", "forward_eps", "payout_ratio", "target_mean_price",
    "analyst_count", "week52_high", "week52_low",
    "yahoo_sector", "yahoo_industry", "website",
]

BENCHMARK_COLS = [
    "sector", "metric", "n_companies", "count", "median", "mean",
    "p25", "p75", "std", "price_derived",
]

HISTORY_COLS = [
    "cik", "fiscal_year", "revenue", "gross_profit", "operating_income",
    "net_income", "ebitda", "operating_cash_flow", "capex", "fcf",
    "total_assets", "total_equity", "total_debt",
    "period_end", "filed_date",
]

# Columns added to `financial_history` after the table first shipped. A
# database created by an older build has the table and not these columns, so
# every write would fail on it; `ensure_history_columns` adds what is
# missing. Called from the WRITE path only (loader), never from
# init_schema: the app opens the committed dataset read-only in effect, and
# a schema change triggered by someone merely viewing a page would rewrite a
# file in the repository.
HISTORY_ADDED_COLS = (("period_end", "TEXT"), ("filed_date", "TEXT"))

PRICE_COLS = ["cik", "date", "close", "adj_close", "volume"]
BENCHMARK_HISTORY_COLS = ["symbol", "date", "close", "adj_close"]

# Columns a client is allowed to sort or filter on. Whitelisted because these
# names are interpolated into SQL; never let a request supply a raw column.
SORTABLE = {
    "health_score", "revenue", "revenue_growth", "ebitda", "fcf",
    "gross_margin", "operating_margin", "net_margin", "fcf_margin",
    "roe", "roic", "net_debt_to_ebitda", "interest_coverage",
    "current_ratio", "debt_to_equity", "cash_conversion",
    "piotroski", "altman", "beneish", "accruals", "sector_percentile",
    "ticker", "name", "sector",
}

NUMERIC_FILTERS = {
    "health_score", "revenue", "revenue_growth", "operating_margin",
    "gross_margin", "net_margin", "fcf_margin", "roe", "roic",
    "net_debt_to_ebitda", "interest_coverage", "current_ratio",
    "debt_to_equity", "piotroski", "altman",
}


def _clean(v):
    """NaN/NaT -> None so the DB stores a real NULL."""
    if v is None:
        return None
    if isinstance(v, float) and (v != v):
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(v, "item"):          # numpy scalar
        v = v.item()
    return v


@dataclass
class Database:
    url: str = ""
    _conn: Any = None
    is_postgres: bool = False
    _history_checked: bool = False
    _price_checked: bool = False

    def __post_init__(self):
        self.url = self.url or os.environ.get("DATABASE_URL") or _default_url()
        self.is_postgres = self.url.startswith(("postgres://", "postgresql://"))

    # ---- connection ------------------------------------------------------
    def connect(self):
        if self._conn is not None:
            return self._conn
        if self.is_postgres:
            import psycopg2
            import psycopg2.extras
            self._conn = psycopg2.connect(self.url)
        else:
            path = self.url.replace("sqlite:///", "") or "finmodel_web.db"
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def close(self):
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @property
    def ph(self) -> str:
        """Parameter placeholder for this backend."""
        return "%s" if self.is_postgres else "?"

    def _schema_parts(self) -> tuple[str, str]:
        """schema.sql split on WRITE_PATH_MARKER: (init DDL, write-path DDL).

        Keeping both halves in one file keeps the Postgres DDL in one place
        while letting `init_schema` run only the part that is safe to run on
        a database the app merely reads.
        """
        text = (Path(__file__).parent / "schema.sql").read_text()
        head, _, tail = text.partition(WRITE_PATH_MARKER)
        return head, tail

    def init_schema(self):
        conn = self.connect()
        cur = conn.cursor()
        if self.is_postgres:
            ddl = self._schema_parts()[0]
            # pg_trgm may be unavailable on a managed instance without
            # superuser; the index is an optimisation, not a requirement.
            try:
                cur.execute(ddl)
            except Exception:
                conn.rollback()
                stripped = "\n".join(
                    ln for ln in ddl.splitlines()
                    if "pg_trgm" not in ln and "gin_trgm_ops" not in ln)
                cur.execute(stripped)
        else:
            cur.executescript(SQLITE_DDL)
        conn.commit()

    def ensure_history_columns(self) -> list[str]:
        """Add the `financial_history` columns a newer build expects.

        `CREATE TABLE IF NOT EXISTS` does nothing to a table that already
        exists, so a database written by an earlier build keeps the old
        column set and every insert against the new one fails. This adds
        only what is missing and returns the names it added.

        Write path only. Never raises: a backend that refuses the ALTER
        leaves the caller to fail on the insert with a clearer message than
        a migration error would give.
        """
        added: list[str] = []
        try:
            conn = self.connect()
            cur = conn.cursor()
            if self.is_postgres:
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'financial_history'")
                have = {r[0] for r in cur.fetchall()}
            else:
                cur.execute("PRAGMA table_info(financial_history)")
                have = {r[1] for r in cur.fetchall()}
            if not have:                      # table not created yet
                return []
            for name, kind in HISTORY_ADDED_COLS:
                if name in have:
                    continue
                cur.execute("ALTER TABLE financial_history ADD COLUMN %s %s"
                            % (name, kind))
                added.append(name)
            if added:
                conn.commit()
        except Exception:
            return added
        return added

    def ensure_price_tables(self) -> bool:
        """Create `price_history` and `benchmark_history` if they are absent.

        WRITE PATH ONLY, for the reason stated on PRICE_DDL and in CLAUDE.md:
        `init_schema` runs on every app start against the committed
        data/sp500.db, and creating a table there is a write to a file in the
        repository. The loader calls this once per process before its first
        insert.

        Returns True when the tables are present afterwards. Never raises: a
        backend that refuses the DDL leaves the caller to fail on the insert,
        which says more than a migration error would.
        """
        try:
            conn = self.connect()
            cur = conn.cursor()
            if self.is_postgres:
                ddl = self._schema_parts()[1]
                # The marker line itself is a comment; everything after it is
                # the price DDL. Nothing to strip.
                cur.execute(ddl)
            else:
                cur.executescript(PRICE_DDL)
            conn.commit()
            return True
        except Exception:
            try:
                self.connect().rollback()
            except Exception:
                pass
            return False

    # ---- writes ----------------------------------------------------------
    def upsert_companies(self, rows: list[dict]):
        if not rows:
            return 0
        conn = self.connect()
        cols = COMPANY_COLS
        marks = ",".join([self.ph] * len(cols))
        if self.is_postgres:
            updates = ",".join("%s=EXCLUDED.%s" % (c, c) for c in cols if c != "cik")
            sql = ("INSERT INTO companies (%s) VALUES (%s) "
                   "ON CONFLICT (cik) DO UPDATE SET %s, updated_at=now()"
                   % (",".join(cols), marks, updates))
        else:
            sql = ("INSERT OR REPLACE INTO companies (%s) VALUES (%s)"
                   % (",".join(cols), marks))
        data = [tuple(_clean(r.get(c)) for c in cols) for r in rows]
        conn.cursor().executemany(sql, data)
        conn.commit()
        return len(data)

    def upsert_history(self, rows: list[dict]):
        if not rows:
            return 0
        conn = self.connect()
        # Once per process, and only here — the write path. A database from
        # an earlier build is missing period_end/filed_date, and every
        # insert below would fail on it.
        if not self._history_checked:
            self._history_checked = True
            self.ensure_history_columns()
        cols = HISTORY_COLS
        marks = ",".join([self.ph] * len(cols))
        if self.is_postgres:
            updates = ",".join("%s=EXCLUDED.%s" % (c, c)
                               for c in cols if c not in ("cik", "fiscal_year"))
            sql = ("INSERT INTO financial_history (%s) VALUES (%s) "
                   "ON CONFLICT (cik, fiscal_year) DO UPDATE SET %s"
                   % (",".join(cols), marks, updates))
        else:
            sql = ("INSERT OR REPLACE INTO financial_history (%s) VALUES (%s)"
                   % (",".join(cols), marks))
        data = [tuple(_clean(r.get(c)) for c in cols) for r in rows]
        conn.cursor().executemany(sql, data)
        conn.commit()
        return len(data)

    def upsert_prices(self, rows: list[dict]):
        """Write daily/weekly closes. `rows` carry PRICE_COLS.

        Idempotent on (cik, date), so a re-run over an overlapping window
        replaces what it covers rather than duplicating it — which matters
        because Yahoo restates history retroactively (see data/yahoo.py) and
        the newer vintage is the one to keep.
        """
        if not rows:
            return 0
        conn = self.connect()
        if not self._price_checked:
            self._price_checked = True
            self.ensure_price_tables()
        cols = PRICE_COLS
        marks = ",".join([self.ph] * len(cols))
        updates = ",".join("%s=EXCLUDED.%s" % (c, c) for c in cols[2:])
        if self.is_postgres:
            sql = ("INSERT INTO price_history (%s) VALUES (%s) "
                   "ON CONFLICT (cik, date) DO UPDATE SET %s"
                   % (",".join(cols), marks, updates))
        else:
            sql = ("INSERT INTO price_history (%s) VALUES (%s) "
                   "ON CONFLICT (cik, date) DO UPDATE SET %s"
                   % (",".join(cols), marks,
                      updates.replace("EXCLUDED.", "excluded.")))
        data = [tuple(_clean(r.get(c)) for c in cols) for r in rows]
        conn.cursor().executemany(sql, data)
        conn.commit()
        return len(data)

    def upsert_benchmark_prices(self, rows: list[dict]):
        """Write the benchmark series. `rows` carry BENCHMARK_HISTORY_COLS."""
        if not rows:
            return 0
        conn = self.connect()
        if not self._price_checked:
            self._price_checked = True
            self.ensure_price_tables()
        cols = BENCHMARK_HISTORY_COLS
        marks = ",".join([self.ph] * len(cols))
        updates = ",".join("%s=EXCLUDED.%s" % (c, c) for c in cols[2:])
        if self.is_postgres:
            sql = ("INSERT INTO benchmark_history (%s) VALUES (%s) "
                   "ON CONFLICT (symbol, date) DO UPDATE SET %s"
                   % (",".join(cols), marks, updates))
        else:
            sql = ("INSERT INTO benchmark_history (%s) VALUES (%s) "
                   "ON CONFLICT (symbol, date) DO UPDATE SET %s"
                   % (",".join(cols), marks,
                      updates.replace("EXCLUDED.", "excluded.")))
        data = [tuple(_clean(r.get(c)) for c in cols) for r in rows]
        conn.cursor().executemany(sql, data)
        conn.commit()
        return len(data)

    def price_rows(self, tickers: Optional[list[str]] = None,
                   start: Optional[str] = None) -> list[dict]:
        """One row per ticker per date: ticker, date, adj_close, close.

        Joined to `companies` so the caller works in tickers and never has to
        carry a CIK map. Ordered by date so a panel can be built without a
        sort.

        Returns [] when the table is absent, which is the same rule
        `filing_period_rows` follows and for the same reason: a dataset
        written before the table existed must produce an honest empty panel
        rather than a traceback on the page.
        """
        try:
            conn = self.connect()
            cur = conn.cursor()
            sql = ("SELECT c.ticker AS ticker, p.date AS date, "
                   "p.adj_close AS adj_close, p.close AS close "
                   "FROM price_history p JOIN companies c ON c.cik = p.cik")
            params: list = []
            where = []
            if tickers:
                marks = ",".join([self.ph] * len(tickers))
                where.append("UPPER(c.ticker) IN (%s)" % marks)
                params += [str(t).upper() for t in tickers]
            if start:
                where.append("p.date >= %s" % self.ph)
                params.append(str(start))
            if where:
                sql += " WHERE " + " AND ".join(where)
            cur.execute(sql + " ORDER BY p.date, c.ticker", params)
            return self._rows_to_dicts(cur)
        except Exception:
            return []

    def benchmark_rows(self, symbol: Optional[str] = None,
                       start: Optional[str] = None) -> list[dict]:
        """The benchmark series: symbol, date, adj_close, close. [] if absent.

        With no `symbol` it returns whichever one the table holds the most
        observations for, so a caller does not have to know which index the
        worker loaded.
        """
        try:
            conn = self.connect()
            cur = conn.cursor()
            if not symbol:
                cur.execute("SELECT symbol, COUNT(*) AS n FROM benchmark_history "
                            "GROUP BY symbol ORDER BY n DESC")
                found = self._rows_to_dicts(cur)
                if not found:
                    return []
                symbol = found[0]["symbol"]
            sql = ("SELECT symbol, date, adj_close, close FROM benchmark_history "
                   "WHERE symbol = %s" % self.ph)
            params: list = [symbol]
            if start:
                sql += " AND date >= %s" % self.ph
                params.append(str(start))
            cur.execute(sql + " ORDER BY date", params)
            return self._rows_to_dicts(cur)
        except Exception:
            return []

    def price_coverage(self) -> dict:
        """What the price layer actually holds — the empty state's evidence.

        {"tickers": n, "observations": n, "first": iso, "last": iso,
         "benchmarks": [symbol, ...]}. Zeroes and an empty list when the
        tables are absent, so a caller can say "no rows" and name the
        provider rather than guessing why a chart is blank.
        """
        out = {"tickers": 0, "observations": 0, "first": None, "last": None,
               "benchmarks": []}
        try:
            conn = self.connect()
            cur = conn.cursor()
            cur.execute("SELECT COUNT(DISTINCT cik) AS tickers, "
                        "COUNT(*) AS observations, MIN(date) AS first, "
                        "MAX(date) AS last FROM price_history")
            out.update(self._rows_to_dicts(cur)[0])
            cur.execute("SELECT symbol, COUNT(*) AS n FROM benchmark_history "
                        "GROUP BY symbol ORDER BY n DESC")
            out["benchmarks"] = [r["symbol"] for r in self._rows_to_dicts(cur)]
        except Exception:
            return out
        out["tickers"] = int(out.get("tickers") or 0)
        out["observations"] = int(out.get("observations") or 0)
        return out

    def upsert_market(self, rows: list[dict]):
        """Write market data, touching only the columns actually supplied.

        This is a partial upsert on purpose. Prices and valuation multiples
        arrive from one pass (loader.attach_valuation) and Yahoo profile
        fields from another (loader.attach_profiles), so whichever runs second
        must not blank the other's work.

        Writing the full MARKET_COLS list every time did exactly that:
        `r.get(c)` yields None for a key the caller never set, and both
        `INSERT OR REPLACE` and `DO UPDATE SET col=EXCLUDED.col` happily store
        that None over a good value. The symptom is silent — the row still
        exists, the screener still renders, the numbers are just gone.
        """
        if not rows:
            return 0
        conn = self.connect()

        supplied = {k for r in rows for k in r if k in MARKET_COLS}
        supplied.discard("cik")
        cols = ["cik"] + [c for c in MARKET_COLS if c in supplied]
        if len(cols) == 1:
            return 0

        marks = ",".join([self.ph] * len(cols))
        updates = ",".join("%s=EXCLUDED.%s" % (c, c) for c in cols[1:])
        if self.is_postgres:
            sql = ("INSERT INTO market_data (%s) VALUES (%s) "
                   "ON CONFLICT (cik) DO UPDATE SET %s, updated_at=now()"
                   % (",".join(cols), marks, updates))
        else:
            # ON CONFLICT DO UPDATE, not INSERT OR REPLACE: the latter deletes
            # the existing row first, so every unlisted column reverts to its
            # default. SQLite has supported this form since 3.24 (2018).
            sql = ("INSERT INTO market_data (%s) VALUES (%s) "
                   "ON CONFLICT (cik) DO UPDATE SET %s, "
                   "updated_at=CURRENT_TIMESTAMP"
                   % (",".join(cols), marks, updates.replace("EXCLUDED.",
                                                             "excluded.")))
        data = [tuple(_clean(r.get(c)) for c in cols) for r in rows]
        conn.cursor().executemany(sql, data)
        conn.commit()
        return len(data)

    def upsert_benchmarks(self, rows: list[dict]):
        if not rows:
            return 0
        conn = self.connect()
        cols = BENCHMARK_COLS
        marks = ",".join([self.ph] * len(cols))
        if self.is_postgres:
            updates = ",".join("%s=EXCLUDED.%s" % (c, c)
                               for c in cols if c not in ("sector", "metric"))
            sql = ("INSERT INTO sector_benchmarks (%s) VALUES (%s) "
                   "ON CONFLICT (sector, metric) DO UPDATE SET %s"
                   % (",".join(cols), marks, updates))
        else:
            sql = ("INSERT OR REPLACE INTO sector_benchmarks (%s) VALUES (%s)"
                   % (",".join(cols), marks))
        data = [tuple(_clean(r.get(c)) for c in cols) for r in rows]
        conn.cursor().executemany(sql, data)
        conn.commit()
        return len(data)

    def benchmarks(self, sector: str | None = None) -> list[dict]:
        conn = self.connect()
        cur = conn.cursor()
        if sector:
            cur.execute("SELECT * FROM sector_benchmarks WHERE sector = %s"
                        % self.ph, (sector,))
        else:
            cur.execute("SELECT * FROM sector_benchmarks ORDER BY sector, metric")
        return self._rows_to_dicts(cur)

    def peer_values(self, sector: str, metrics: list[str]) -> dict:
        """Raw peer readings for exact percentiles. Joins the price-derived
        columns so valuation multiples compare against real peers too."""
        safe = [m for m in metrics
                if m in NUMERIC_FILTERS or m in MARKET_COLS or m in COMPANY_COLS]
        if not safe:
            return {}
        company_cols = [m for m in safe if m in COMPANY_COLS]
        market_cols = [m for m in safe if m in MARKET_COLS and m != "cik"]
        sel = ([("c." + m) for m in company_cols]
               + [("m." + m) for m in market_cols])
        if not sel:
            return {}
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(
            "SELECT %s FROM companies c LEFT JOIN market_data m ON c.cik = m.cik "
            "WHERE c.sector = %s" % (",".join(sel), self.ph), (sector,))
        rows = self._rows_to_dicts(cur)
        out: dict[str, list] = {}
        for m in company_cols + market_cols:
            vals = [r.get(m) for r in rows]
            out[m] = [float(v) for v in vals if v is not None]
        return out

    def universe_rows(self, limit: int = 2000) -> list[dict]:
        """Flat company+market rows — the input to the portfolio builder."""
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(
            "SELECT c.*, m.market_cap, m.enterprise_value, m.pe, m.pb, m.ps, "
            "m.ev_ebitda, m.ev_sales, m.peg, m.fcf_yield, m.earnings_yield, "
            "m.dividend_yield, m.beta, m.volatility, m.return_1y, "
            "m.return_total, m.max_drawdown "
            "FROM companies c LEFT JOIN market_data m ON c.cik = m.cik "
            "LIMIT %s" % self.ph, (limit,))
        return self._rows_to_dicts(cur)

    def history_map(self) -> dict:
        """Filed history for every company, keyed by cik as a string.

        One query for the whole table. The screener draws a sparkline per
        row and Streamlit re-runs the script on every widget interaction,
        so a per-row query would be several hundred round trips for one
        keystroke in the search box.
        """
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("SELECT cik, fiscal_year, revenue, fcf "
                    "FROM financial_history ORDER BY cik, fiscal_year")
        out: dict = {}
        for row in self._rows_to_dicts(cur):
            out.setdefault(str(row["cik"]), []).append(row)
        return out

    def sector_fcf_rows(self) -> list[dict]:
        """One row per company per fiscal year: sector, year, revenue, fcf.

        The input to the Market Atlas sector strip (web/atlas.py), which
        takes the MEDIAN margin per sector per year. The median is computed
        in Python rather than in SQL because the two backends spell it
        differently — SQLite has no median at all and Postgres needs
        PERCENTILE_CONT — and because the filer count behind each year has
        to come back with the number regardless.

        Rows with a non-positive revenue are dropped here: the margin is
        fcf/revenue and a non-positive denominator makes it undefined, not
        extreme. A NULL fcf is dropped too, never read as zero.
        """
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(
            "SELECT c.sector AS sector, h.fiscal_year AS fiscal_year, "
            "h.revenue AS revenue, h.fcf AS fcf "
            "FROM financial_history h JOIN companies c ON c.cik = h.cik "
            "WHERE c.sector IS NOT NULL AND h.revenue > 0 "
            "AND h.fcf IS NOT NULL "
            "ORDER BY c.sector, h.fiscal_year")
        return self._rows_to_dicts(cur)

    def filing_period_rows(self) -> list[dict]:
        """One row per company per fiscal year: ticker, period end, filed.

        The input to the derived filing-window provider (web/events.py),
        which needs a company's own filing cadence and its own lag between
        a period closing and the 10-K appearing.

        Returns [] when the columns are absent. A database written before
        they existed has the table and not the columns, and the honest
        result is an empty panel that names what it is waiting on — not a
        traceback on the screener, and not a window invented from a
        statutory deadline the filer may not be subject to.
        """
        try:
            conn = self.connect()
            cur = conn.cursor()
            cur.execute(
                "SELECT c.ticker AS ticker, h.fiscal_year AS fiscal_year, "
                "h.period_end AS period_end, h.filed_date AS filed_date "
                "FROM financial_history h JOIN companies c ON c.cik = h.cik "
                "WHERE h.period_end IS NOT NULL "
                "ORDER BY c.ticker, h.fiscal_year")
            return self._rows_to_dicts(cur)
        except Exception:
            return []

    def compute_sector_percentiles(self):
        """Rank each company inside its own sector, not against the market.

        A 30% gross-margin rule is meaningless for a grocery distributor and
        trivial for software, so the headline rank is peer-relative."""
        conn = self.connect()
        df = pd.read_sql_query(
            "SELECT cik, sector, health_score, revenue_growth, operating_margin,"
            " fcf_margin, roic, roe FROM companies", conn)
        if df.empty:
            return 0
        cols = ["health_score", "revenue_growth", "operating_margin",
                "fcf_margin", "roic", "roe"]
        pct = pd.DataFrame(index=df.index)
        for c in cols:
            pct[c] = df.groupby("sector")[c].rank(pct=True, na_option="keep")
        # Average the six metric ranks into one composite score, then rank THAT
        # within sector. The second step matters: a mean of percentiles is not
        # itself a percentile — it compresses toward 0.5 and never reaches 1,
        # so reporting it as "Nth percentile" would misstate the company's
        # standing. Ranking the composite makes the number mean what the label
        # says: this company scores above N% of its sector peers.
        df["score"] = pct.mean(axis=1, skipna=True)
        df["composite"] = df.groupby("sector")["score"].rank(
            pct=True, na_option="keep")
        pairs = [(_clean(r.composite), int(r.cik))
                 for r in df.itertuples() if _clean(r.composite) is not None]
        conn.cursor().executemany(
            "UPDATE companies SET sector_percentile=%s WHERE cik=%s"
            % (self.ph, self.ph), pairs)
        conn.commit()
        return len(pairs)

    def record_run(self, loaded: int, skipped: int, source: str, notes: str = ""):
        conn = self.connect()
        ph = self.ph
        conn.cursor().execute(
            "INSERT INTO runs (companies_loaded, companies_skipped, source, notes,"
            " finished_at) VALUES (%s,%s,%s,%s,%s)"
            % (ph, ph, ph, ph, "now()" if self.is_postgres else "CURRENT_TIMESTAMP"),
            (loaded, skipped, source, notes))
        conn.commit()

    # ---- reads (API hot path) -------------------------------------------
    def _rows_to_dicts(self, cur) -> list[dict]:
        names = [d[0] for d in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]

    def screen(self, filters: Optional[dict] = None, sector: Optional[str] = None,
               search: Optional[str] = None, passing_only: bool = False,
               sort_by: str = "sector_percentile", desc: bool = True,
               limit: int = 50, offset: int = 0) -> dict:
        """Filter + sort + paginate. Returns {'rows': [...], 'total': n}."""
        conn = self.connect()
        ph = self.ph
        where, params = [], []

        if sector:
            where.append("sector = %s" % ph)
            params.append(sector)
        if passing_only:
            where.append("passes_screen = %s" % ph)
            params.append(True if self.is_postgres else 1)
        if search:
            where.append("(UPPER(ticker) LIKE %s OR UPPER(name) LIKE %s)" % (ph, ph))
            like = "%" + search.upper() + "%"
            params += [like, like]
        for key, bound in (filters or {}).items():
            if bound is None:
                continue
            base, _, op = key.rpartition("__")
            if base not in NUMERIC_FILTERS or op not in ("min", "max"):
                continue
            where.append("%s %s %s" % (base, ">=" if op == "min" else "<=", ph))
            params.append(bound)

        clause = (" WHERE " + " AND ".join(where)) if where else ""
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM companies" + clause, params)
        total = cur.fetchone()[0]

        col = sort_by if sort_by in SORTABLE else "sector_percentile"
        direction = "DESC" if desc else "ASC"
        # A missing reading sorts LAST, in both directions and on both
        # backends. `NULLS LAST` is Postgres-only and SQLite puts NULL
        # first on ASC, so every company with no interest coverage
        # recorded led the table the moment a ratio set sorted ascending —
        # which reads as "these are the most fragile names in the index".
        # `(col IS NULL)` is false before true on both engines.
        cur.execute(
            "SELECT * FROM companies%s ORDER BY (%s IS NULL), %s %s, "
            "revenue DESC LIMIT %s OFFSET %s"
            % (clause, col, col, direction, ph, ph),
            params + [limit, offset])
        return {"rows": self._rows_to_dicts(cur), "total": total}

    def company(self, ticker: str) -> Optional[dict]:
        conn = self.connect()
        cur = conn.cursor()
        cur.execute("SELECT * FROM companies WHERE UPPER(ticker) = %s" % self.ph,
                    (ticker.upper(),))
        rows = self._rows_to_dicts(cur)
        if not rows:
            return None
        company = rows[0]
        cur.execute(
            "SELECT * FROM financial_history WHERE cik = %s ORDER BY fiscal_year"
            % self.ph, (company["cik"],))
        company["history"] = self._rows_to_dicts(cur)
        cur.execute("SELECT * FROM market_data WHERE cik = %s" % self.ph,
                    (company["cik"],))
        md = self._rows_to_dicts(cur)
        company["market"] = md[0] if md else None
        return company

    def sectors(self) -> list[dict]:
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(
            "SELECT sector, COUNT(*) AS companies, "
            "SUM(CASE WHEN passes_screen THEN 1 ELSE 0 END) AS passing, "
            "AVG(health_score) AS avg_health, AVG(operating_margin) AS avg_op_margin, "
            "AVG(roic) AS avg_roic FROM companies GROUP BY sector "
            "ORDER BY companies DESC")
        return self._rows_to_dicts(cur)

    def stats(self) -> dict:
        conn = self.connect()
        cur = conn.cursor()
        cur.execute(
            "SELECT COUNT(*) AS companies, "
            "SUM(CASE WHEN passes_screen THEN 1 ELSE 0 END) AS passing, "
            "COUNT(DISTINCT sector) AS sectors, MAX(fiscal_year) AS latest_year "
            "FROM companies")
        out = self._rows_to_dicts(cur)[0]
        cur.execute("SELECT MAX(finished_at) AS last_run FROM runs")
        out["last_run"] = self._rows_to_dicts(cur)[0]["last_run"]
        cur.execute("SELECT COUNT(*) AS priced FROM market_data")
        out["priced"] = self._rows_to_dicts(cur)[0]["priced"]
        return out
