-- finmodel web schema (PostgreSQL)
--
-- Design notes:
--  * `companies` is deliberately WIDE and denormalized. A screener's hot path is
--    "filter + sort + paginate across the whole market", which is one indexed
--    scan over a few thousand rows. Normalizing would add joins for no gain.
--  * Price-derived fields live in their own table. SEC fundamentals are US
--    government work and public-domain, so they can be served publicly; price
--    data from a scraped feed usually cannot be redistributed. Keeping them
--    separate means the public API can serve `companies` alone and switch the
--    price layer on only when a redistributable feed is licensed.
--  * `financial_history` holds the per-year series that drive sparklines.
--  * Everything is written by the Python worker; the API only ever reads.

CREATE TABLE IF NOT EXISTS companies (
    cik                 INTEGER PRIMARY KEY,
    ticker              TEXT        NOT NULL,
    name                TEXT        NOT NULL,
    sector              TEXT        NOT NULL DEFAULT 'Unknown',
    fiscal_year         INTEGER,
    -- health scorecard
    health_passed       SMALLINT,
    health_total        SMALLINT,
    health_score        REAL,
    -- size & growth
    revenue             DOUBLE PRECISION,
    revenue_growth      REAL,
    ebitda              DOUBLE PRECISION,
    fcf                 DOUBLE PRECISION,
    net_debt            DOUBLE PRECISION,
    -- margins
    gross_margin        REAL,
    operating_margin    REAL,
    net_margin          REAL,
    fcf_margin          REAL,
    -- returns & leverage
    roe                 REAL,
    roic                REAL,
    net_debt_to_ebitda  REAL,
    interest_coverage   REAL,
    current_ratio       REAL,
    debt_to_equity      REAL,
    cash_conversion     REAL,
    -- forensic scores
    piotroski           SMALLINT,
    altman              REAL,
    beneish             REAL,
    accruals            REAL,
    shares_diluted      DOUBLE PRECISION,
    -- meta
    data_quality        TEXT,
    passes_screen       BOOLEAN     NOT NULL DEFAULT FALSE,
    sector_percentile   REAL,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS companies_ticker_key ON companies (ticker);
CREATE INDEX IF NOT EXISTS companies_sector_idx       ON companies (sector);
CREATE INDEX IF NOT EXISTS companies_health_idx       ON companies (health_score DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS companies_revenue_idx      ON companies (revenue DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS companies_roic_idx         ON companies (roic DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS companies_passes_idx       ON companies (passes_screen);
-- trigram index makes the search box fast on name as well as ticker
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX IF NOT EXISTS companies_name_trgm_idx    ON companies USING gin (name gin_trgm_ops);


CREATE TABLE IF NOT EXISTS financial_history (
    cik                 INTEGER     NOT NULL REFERENCES companies(cik) ON DELETE CASCADE,
    fiscal_year         INTEGER     NOT NULL,
    revenue             DOUBLE PRECISION,
    gross_profit        DOUBLE PRECISION,
    operating_income    DOUBLE PRECISION,
    net_income          DOUBLE PRECISION,
    ebitda              DOUBLE PRECISION,
    operating_cash_flow DOUBLE PRECISION,
    capex               DOUBLE PRECISION,
    fcf                 DOUBLE PRECISION,
    total_assets        DOUBLE PRECISION,
    total_equity        DOUBLE PRECISION,
    total_debt          DOUBLE PRECISION,
    -- The period's own end date, and the date the 10-K that first reported
    -- it was filed. `fiscal_year` is an integer label and the parser
    -- deliberately ignores the filer's own `fy` tag (see CLAUDE.md), so the
    -- dates behind the label have to be stored to be usable. The derived
    -- filing-window provider (web/events.py) reads these two and nothing
    -- else. Nullable: rows written before they existed carry neither, and
    -- the panel says so instead of guessing.
    period_end          TEXT,
    filed_date          TEXT,
    PRIMARY KEY (cik, fiscal_year)
);

CREATE INDEX IF NOT EXISTS history_cik_idx ON financial_history (cik);


-- Optional, licence-gated layer. Populated only when a redistributable price
-- feed is configured; the public API omits these fields otherwise.
CREATE TABLE IF NOT EXISTS market_data (
    cik                 INTEGER PRIMARY KEY REFERENCES companies(cik) ON DELETE CASCADE,
    price               DOUBLE PRECISION,
    shares_diluted      DOUBLE PRECISION,
    market_cap          DOUBLE PRECISION,
    enterprise_value    DOUBLE PRECISION,
    pe                  REAL,
    forward_pe          REAL,
    pb                  REAL,
    ps                  REAL,
    ev_ebitda           REAL,
    ev_sales            REAL,
    ev_ebit             REAL,
    peg                 REAL,
    fcf_yield           REAL,
    earnings_yield      REAL,
    dividend_yield      REAL,
    beta                REAL,
    volatility          REAL,
    return_1y           REAL,
    return_total        REAL,
    max_drawdown        REAL,
    price_observations  INTEGER,
    source              TEXT,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

    -- Yahoo profile fields (data/profiles.py). Analyst estimates and the
    -- 52-week range cannot come from filings; SEC publishes nothing
    -- forward-looking. Scraped vendor data, so withheld unless
    -- SERVE_MARKET_DATA is set.
    trailing_eps        REAL,
    forward_eps         REAL,
    payout_ratio        REAL,
    target_mean_price   REAL,
    analyst_count       INTEGER,
    week52_high         REAL,
    week52_low          REAL,
    yahoo_sector        TEXT,
    yahoo_industry      TEXT,
    website             TEXT
);


-- Per-sector reference statistics. `price_derived` marks rows built from
-- market prices, so the API can withhold them when the price feed's licence
-- does not permit redistribution.
CREATE TABLE IF NOT EXISTS sector_benchmarks (
    sector              TEXT    NOT NULL,
    metric              TEXT    NOT NULL,
    n_companies         INTEGER,
    count               INTEGER,
    median              DOUBLE PRECISION,
    mean                DOUBLE PRECISION,
    p25                 DOUBLE PRECISION,
    p75                 DOUBLE PRECISION,
    std                 DOUBLE PRECISION,
    price_derived       BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (sector, metric)
);

CREATE INDEX IF NOT EXISTS bench_sector_idx ON sector_benchmarks (sector);


-- One row per worker run, so the site can show data freshness honestly.
CREATE TABLE IF NOT EXISTS runs (
    id                  SERIAL PRIMARY KEY,
    started_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at         TIMESTAMPTZ,
    companies_loaded    INTEGER,
    companies_skipped   INTEGER,
    source              TEXT,
    notes               TEXT
);


-- >>> WRITE PATH ONLY — everything below this marker is created by
-- Database.ensure_price_tables(), never by init_schema().
--
-- store.py splits this file on the marker above and init_schema() runs only
-- the part before it. The reason is the one the period_end migration gives:
-- the app opens the committed data/sp500.db on every start, and
-- `CREATE TABLE IF NOT EXISTS` on a table that does not exist yet is a WRITE
-- — so merely viewing a page would rewrite a file in the repository. The
-- worker calls ensure_price_tables() before its first insert; until it does,
-- the tables are absent, every accessor returns [] and the page says what it
-- is waiting on.
--
-- These two tables are the price layer, in the same licensing position as
-- market_data: SEC filings are US government work and public domain, a
-- scraped price series generally is not redistributable. export_dataset.py
-- empties both, so the committed copy never carries them.

CREATE TABLE IF NOT EXISTS price_history (
    cik                 INTEGER NOT NULL REFERENCES companies(cik) ON DELETE CASCADE,
    date                TEXT    NOT NULL,          -- ISO yyyy-mm-dd
    close               DOUBLE PRECISION,
    adj_close           DOUBLE PRECISION,
    volume              DOUBLE PRECISION,
    PRIMARY KEY (cik, date)
);

CREATE INDEX IF NOT EXISTS price_history_date_idx ON price_history (date);

-- The benchmark is an index, not a filer: it has no CIK and no row in
-- `companies`, so it cannot live in price_history without either breaking
-- the foreign key above or inventing a sentinel CIK that every join would
-- then have to know to exclude. It gets its own table, keyed on the symbol.
CREATE TABLE IF NOT EXISTS benchmark_history (
    symbol              TEXT    NOT NULL,
    date                TEXT    NOT NULL,
    close               DOUBLE PRECISION,
    adj_close           DOUBLE PRECISION,
    PRIMARY KEY (symbol, date)
);

CREATE INDEX IF NOT EXISTS benchmark_history_date_idx ON benchmark_history (date);
