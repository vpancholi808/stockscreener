# Turning on prices

Three gates stand between the code and a number on the screen. All three
must be open, and they are independent — opening two shows nothing.

| gate | what it is | where |
|---|---|---|
| 1. code | `price_history` / `benchmark_history` and the panels | merged on `main` |
| 2. data | the tables have rows | a database the app reads |
| 3. licence | `SERVE_MARKET_DATA=true` | the deployment's environment |

Gate 1 is done. This file is gates 2 and 3.

## Why the data does not live in the repository

`.github/workflows/price-history.yml` runs with `permissions: contents: read`
and commits nothing. Deliberately, for two independent reasons:

- A price series is scraped vendor data. This repository is public, so
  committing it **is** publishing it — the one thing `export_dataset.py`
  exists to prevent and `SERVE_MARKET_DATA` exists to gate.
- Git keeps every version. Weekly bars for the index are ~6 MB, so a weekly
  refresh adds ~6 MB to the repository *every time*, against a committed
  `data/sp500.db` of half a megabyte. Daily is ~31 MB a refresh.

So the prices go to a database the app reads at runtime, not into the repo.

## Gate 2 — a database

Any Postgres will do; the row count is small (≈122k weekly rows for the
whole index, benchmark included). `web/store.py` has spoken Postgres off
`DATABASE_URL` since long before the price layer existed, so this is
configuration, not code.

1. Create a Postgres instance (Neon, Supabase and Railway all have free
   tiers that are comfortably large enough).
2. Copy its connection string. It looks like
   `postgresql://user:password@host/dbname`.
3. Add it as a **repository secret** named `DATABASE_URL`:
   repo → Settings → Secrets and variables → Actions → New repository secret.
   It must be a secret, never a value in a workflow file — workflow files are
   readable by anyone who can see a public repository.
4. Add the same connection string to the Streamlit app, so the app reads what
   the worker wrote: Streamlit Cloud → your app → ⋮ → Settings → Secrets.

## Gate 2 — the fetch

Actions → **price history** → Run workflow:

| input | set it to | why |
|---|---|---|
| `limit` | `0` | all ~503 constituents; the default 40 is a smoke test |
| `interval` | `1wk` | ~6 MB; `1d` is ~31 MB and the approved chart is weekly |
| `years` | `5` | matches the filing history |
| `benchmark` | `SPY` | it trades, so its adjusted series is a **total** return. `^GSPC` is a price return and loses to the holdings by roughly the dividend yield every year |
| `use_live_database` | **`yes`** | without this it writes a throwaway SQLite file and uploads it as an artifact, and the app never sees it |

Run it once at `limit: 40` first. The first live run is the only place the
fetch is exercised at all — the development sandbox reaches no feed — so a
shape change in yfinance or pandas shows up there and nowhere else.

## Gate 3 — the licence flag

`SERVE_MARKET_DATA=true` in the deployment's environment. On Streamlit Cloud
that is the same Secrets box as `DATABASE_URL`.

With it unset, `series.from_database` checks the gate **first** and reads
nothing at all, and the panels render an empty state. That is correct
behaviour, not a bug.

## What stays dark regardless

The static GitHub Pages site. It is files on a CDN with no server, so it
reads the committed dataset — and `export_dataset.py` empties both price
tables before that dataset ships. Prices are a Streamlit-app feature.

## Checking it worked

The run's job summary prints the row counts and the audit findings. In the
app, the Portfolio page should show, after a build: a Return and a
Volatility column per holding, the growth-of-capital chart against the
benchmark, and the wealth-threshold panel.

If a panel is still empty it names which gate it is waiting on — the gate is
closed, the table has no rows, these holdings have none, or the history is
too short. Four different sentences for four different causes.
