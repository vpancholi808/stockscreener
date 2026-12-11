"""Fill the price layer: `price_history` and `benchmark_history`.

One worker pass, in the same position as `loader.attach_valuation` and
`loader.attach_profiles`: it talks to the network, writes a table, and the
app only ever reads what it left behind. The web app must never reach a
price feed in a request, for the reason it must never reach SEC in one.

WHY THIS DOES NOT WRITE A SECOND PRICE FETCHER
----------------------------------------------
`data/yahoo.py` already handles the four things that go wrong with a naive
`yf.download`: the result shape changes with the request, failures are
silent, caches go stale invisibly because Yahoo restates history
retroactively, and bad prints survive into the fourth moment. All of that
is reused here. Everything below is either a pure function over the frame
it returns, or the write.

TOTAL RETURN ON BOTH SIDES
--------------------------
`auto_adjust=True`, for the holdings and for the benchmark, from the same
request and therefore the same vintage and the same calendar. A
price-return strategy measured against a total-return benchmark loses
roughly the dividend yield every year and reads as a strategy failure; a
benchmark pulled on a different vintage produces a gap that is entirely
bookkeeping.

WEEKLY IS THE DEFAULT, AND THAT IS A SIZE DECISION
--------------------------------------------------
503 tickers x 5 years of daily bars is about 634,000 rows — roughly 31 MB
with volume, against a `data/sp500.db` that is half a megabyte today, and
git keeps every version of it. Weekly is about a fifth of that, it is what
the approved growth chart is drawn at, and it serves every figure this
page reports. `interval` is an explicit parameter of this function and of
the workflow that calls it, so daily is a decision somebody makes rather
than a default nobody noticed.

THE BENCHMARK IS NOT A FILER
----------------------------
It has no CIK and no row in `companies`, so it goes in its own table
rather than under a sentinel CIK that every join would have to exclude.

LICENSING
---------
Everything this writes is scraped vendor data, in exactly the position
`market_data` is in: SEC filings are US government work and public
domain, a price series generally is not redistributable.
`export_dataset.py` empties both tables, so the committed copy never
carries them, and every figure derived from them on the page sits behind
`SERVE_MARKET_DATA`.
"""
from __future__ import annotations

from typing import Iterable, Optional

import pandas as pd

from .store import Database

# Weekly. See the module docstring: this is a repository-size decision, not
# a modelling one, and it is the resolution the approved chart is drawn at.
DEFAULT_INTERVAL = "1wk"

# SPY, not ^GSPC. The index level is a price return; the ETF trades and its
# adjusted series is a total return, which is what the holdings are measured
# on. Comparing a total-return book against a price-return index is the
# dividend-yield-shaped error the module docstring warns about.
DEFAULT_BENCHMARK = "SPY"

DEFAULT_YEARS = 5


def _iso(value) -> Optional[str]:
    """A pandas timestamp as ISO yyyy-mm-dd, which is what the column holds.

    Text, like `period_end` on `financial_history`: SQLite has no date type
    and lexicographic order on yyyy-mm-dd is chronological on both backends.
    """
    try:
        ts = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if ts is None or ts is pd.NaT:
        return None
    return ts.strftime("%Y-%m-%d")


def price_rows(prices: pd.DataFrame, cik_by_ticker: dict) -> list[dict]:
    """A price frame -> rows for `Database.upsert_prices`. Pure.

    `prices` is one column per ticker, as `data.yahoo` returns it, already
    adjusted. `close` and `adj_close` carry the same number because the
    download is `auto_adjust=True` and the quoted close is not separately
    available from it; storing both keeps the column available for a feed
    that does distinguish them, and means nothing downstream has to guess
    which one it is reading.

    A NaN cell is skipped, never written as zero: a missing bar is a day a
    security did not trade, and a zero price is a security through zero.
    A ticker with no CIK in the map is skipped — the table's key is the CIK.
    """
    rows: list[dict] = []
    if prices is None or prices.empty:
        return rows
    wanted = {str(t).upper(): cik_by_ticker[t] for t in cik_by_ticker}
    for column in prices.columns:
        cik = wanted.get(str(column).upper())
        if cik is None:
            continue
        series = prices[column].dropna()
        for stamp, value in series.items():
            day = _iso(stamp)
            if day is None:
                continue
            price = float(value)
            if price != price or price <= 0:
                continue
            rows.append({"cik": int(cik), "date": day, "close": price,
                         "adj_close": price, "volume": None})
    return rows


def benchmark_rows(series, symbol: str) -> list[dict]:
    """A benchmark series -> rows for `Database.upsert_benchmark_prices`."""
    out: list[dict] = []
    if series is None or len(series) == 0:
        return out
    if isinstance(series, pd.DataFrame):
        if symbol in series.columns:
            series = series[symbol]
        elif series.shape[1] == 1:
            series = series.iloc[:, 0]
        else:
            return out
    for stamp, value in series.dropna().items():
        day = _iso(stamp)
        if day is None:
            continue
        price = float(value)
        if price != price or price <= 0:
            continue
        out.append({"symbol": str(symbol).upper(), "date": day,
                    "close": price, "adj_close": price})
    return out


def attach_price_history(db: Optional[Database] = None,
                         tickers: Optional[Iterable[str]] = None,
                         benchmark: str = DEFAULT_BENCHMARK,
                         interval: str = DEFAULT_INTERVAL,
                         years: int = DEFAULT_YEARS,
                         prices: Optional[pd.DataFrame] = None,
                         batch_size: int = 50,
                         use_cache: bool = True,
                         max_age_hours: Optional[float] = 24.0,
                         verbose: bool = True) -> dict:
    """Download an adjusted price history and store it. The network pass.

    `prices` lets a caller supply an already-built frame — which is how the
    offline tests exercise the storage and audit paths without a feed, and
    how a licensed provider would be substituted.

    Returns a report: how many tickers resolved, how many rows landed, the
    vintage, the audit's count of suspect observations, and the tickers that
    returned nothing. The audit runs before the figures are trusted
    (`data/yahoo.audit_prices`): `reversal` is the strongest flag, because a
    real crash is not undone the next day and a mis-adjusted price is,
    almost exactly.
    """
    from ..data import yahoo as Y

    db = db or Database()
    conn = db.connect()
    cur = conn.cursor()
    cur.execute("SELECT cik, ticker FROM companies "
                "WHERE ticker IS NOT NULL AND ticker <> ''")
    companies = db._rows_to_dicts(cur)
    cik_by_ticker = {str(c["ticker"]).upper(): int(c["cik"])
                     for c in companies if c.get("cik") is not None}

    wanted = ([str(t).upper() for t in tickers] if tickers
              else sorted(cik_by_ticker))
    wanted = [t for t in wanted if t in cik_by_ticker]
    report: dict = {"requested": len(wanted), "resolved": 0, "rows": 0,
                    "benchmark": "", "benchmark_rows": 0, "missing": [],
                    "flagged": 0, "vintage": "", "interval": interval,
                    "notes": []}
    if not wanted:
        report["notes"].append("no loaded company carries a ticker")
        return report

    symbol = str(benchmark or "").upper()
    if prices is None:
        start = (pd.Timestamp.utcnow().tz_localize(None).normalize()
                 - pd.DateOffset(years=int(years))).strftime("%Y-%m-%d")
        if verbose:
            print("  fetching %s bars since %s for %d tickers + %s ..."
                  % (interval, start, len(wanted), symbol or "no benchmark"))
        request = wanted + ([symbol] if symbol else [])
        download = Y.download_prices(
            request, start=start, interval=interval,
            # Total return on BOTH sides, from one request and therefore one
            # vintage and one calendar.
            auto_adjust=True,
            # `none` keeps every ticker's own calendar: a common sample would
            # drop every date on which any one of five hundred names did not
            # trade, which is most of them. Alignment is the reading side's
            # job, per holding, where a short history is visible as a short
            # history.
            align="none", batch_size=batch_size, use_cache=use_cache,
            max_age_hours=max_age_hours, audit=False, verbose=verbose)
        frame = download.prices
        # Loud, not silent: a library upgrade that moves the field or the
        # column nesting returns the right shape and no data, which reads
        # downstream as "every symbol you asked for has been delisted".
        Y.check_panel(frame, request)
        report["vintage"] = download.vintage
        report["missing"] = list(download.missing)
        report["notes"] += list(download.notes)
    else:
        frame = prices

    if symbol and symbol in frame.columns:
        bench = benchmark_rows(frame[symbol], symbol)
        report["benchmark"] = symbol
        report["benchmark_rows"] = db.upsert_benchmark_prices(bench)
        frame = frame.drop(columns=[symbol])
    elif symbol:
        report["notes"].append(
            "the benchmark %s returned nothing, so the growth chart has "
            "nothing to compare against" % symbol)

    # Audited before anything is trusted. The flags are counted and the worst
    # offenders named rather than dropped: March 2020 produced genuine moves
    # past every threshold here, so this marks what to open, not what to
    # delete.
    try:
        flags = Y.audit_prices(frame)
        report["flagged"] = int(len(flags))
        if not flags.empty:
            worst = flags.groupby("ticker").size().sort_values(ascending=False)
            report["notes"].append(
                "audit flagged %d observation(s) across %d ticker(s) [%s]"
                % (len(flags), worst.size,
                   ", ".join("%s:%d" % (t, n) for t, n in worst.head(5).items())))
            report["audit"] = flags
    except Exception as exc:                 # an audit failure is not a load failure
        report["notes"].append("audit did not run: %s" % exc)

    rows = price_rows(frame, cik_by_ticker)
    report["rows"] = db.upsert_prices(rows)
    report["resolved"] = len({r["cik"] for r in rows})
    if verbose:
        print("  stored %d rows for %d tickers (%s), benchmark %s: %d rows"
              % (report["rows"], report["resolved"], interval,
                 report["benchmark"] or "none", report["benchmark_rows"]))
    return report
