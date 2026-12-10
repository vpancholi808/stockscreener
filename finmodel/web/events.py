"""Dated events for the Upcoming panel, from any number of providers.

WHAT AN EVENT IS
----------------
A row in the rail's Upcoming panel: something expected, with a date or a
date WINDOW, a short label, and — carried on the row itself, never inferred
by the panel — what kind of thing it is, where it came from and whether it
may be republished.

    Event(when="2027-02-24", when_label="late Feb", label="MU 10-K expected",
          kind=FILING, source="SEC filing history", licence=PUBLIC_DOMAIN)

THE PANEL RENDERS EVENTS, NOT FILINGS
-------------------------------------
There is exactly one provider today — the derived filing window below — and
the shape above is deliberately wider than it needs. Earnings dates and
economic releases are public facts and the obvious next additions. Adding
one should mean writing a provider and listing it; it must not mean
reopening the panel. So `kind`, `source` and `licence` are properties of a
row, and nothing downstream asks where a row came from.

A provider is any object with `name`, `kind`, `licence` and `events()`.
`collect` merges them, orders by date and drops what the licence does not
permit. A provider that raises costs its own rows and nothing else, for the
same reason `atlas.from_database` swallows its read: the rail is beside the
screener, not load-bearing for it.

LICENSING, PER ROW
------------------
US government calendars — BLS, BEA, Census, the Federal Reserve, and SEC
filings themselves — are US government work and publishable on the static
site unconditionally. A vendor's compilation of earnings dates is in the
same position as the price and profile fields: not ours to redistribute. So
each row carries a licence and the caller passes the same
`SERVE_MARKET_DATA` flag that gates `ui.strip_market` and the price columns.
There is no second switch.

NO INVENTED ROWS
----------------
A window is derived from a company's own filing history or it is not
produced. `pending()` reports which providers came back empty and why, so
the panel can say what it is waiting on instead of showing a tidy list of
plausible dates — which is what the first sketch of this panel did, and was
rejected for.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from statistics import median
from typing import Iterable, Optional, Sequence

# ------------------------------------------------------------------ vocabulary
FILING = "filing"
EARNINGS = "earnings"
ECONOMIC = "economic"
KINDS = (FILING, EARNINGS, ECONOMIC)

# Government work: publishable. Vendor compilation: gated, exactly as the
# price-derived columns are.
PUBLIC_DOMAIN = "public-domain"
VENDOR = "vendor"


@dataclass(frozen=True)
class Event:
    """One row of the Upcoming panel.

    `when` orders the list and is never rendered: a window must not be
    printed as the single date it sorts on. `when_label` is what the reader
    sees, and `exact` says which of the two it is, so a precise earnings
    date from a calendar and a two-week filing window can sit in one list
    without the window acquiring a precision it does not have.
    """
    when: str                       # ISO date, for ordering only
    when_label: str                 # what is rendered: "late Feb", "Feb 24"
    label: str
    kind: str = FILING
    source: str = ""
    licence: str = PUBLIC_DOMAIN
    exact: bool = False
    ticker: str = ""

    @property
    def publishable(self) -> bool:
        return self.licence == PUBLIC_DOMAIN


# --------------------------------------------------------------- date labelling
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _part(day: int) -> str:
    """early / mid / late — thirds of a month, not a fake precision."""
    if day <= 10:
        return "early"
    return "mid" if day <= 20 else "late"


#: A window wider than this is described by its month, not by a third of
#: one. The statutory band is 30 days: calling the whole of March "mid
#: March" would read as a fortnight's precision that the band does not
#: have, which is the error this label exists to avoid.
PART_OF_MONTH_DAYS = 12


def window_label(lo: date, hi: date, today: Optional[date] = None) -> str:
    """A window as words.

    Never a single date: the data supports "late February", not the 24th.
    A narrow window inside one month reads "late Feb"; a wide one reads
    "Feb"; one that straddles two reads "Feb–Mar". The year is appended
    only when it is not the current one, because in a narrow rail the
    common case is noise.
    """
    today = today or date.today()
    if lo > hi:
        lo, hi = hi, lo
    if (lo.year, lo.month) == (hi.year, hi.month):
        if (hi - lo).days > PART_OF_MONTH_DAYS:
            text = _MONTHS[lo.month - 1]
        else:
            mid = lo + (hi - lo) / 2
            text = "%s %s" % (_part(mid.day), _MONTHS[lo.month - 1])
    elif lo.year == hi.year:
        text = "%s–%s" % (_MONTHS[lo.month - 1], _MONTHS[hi.month - 1])
    else:
        return "%s %d–%s %d" % (_MONTHS[lo.month - 1], lo.year,
                                     _MONTHS[hi.month - 1], hi.year)
    return text if hi.year == today.year else "%s %d" % (text, hi.year)


# ----------------------------------------------------- derived filing windows
# A fiscal year is 350-380 days, the same band the statement parser uses to
# tell an annual period from a quarterly one.
MIN_CADENCE, MAX_CADENCE = 330, 400

# Two period ends are the minimum: one gives a date and no cadence, and a
# cadence assumed to be 365 days is an assumption about the filer, not a
# reading of their history.
MIN_PERIODS = 2

# Narrowest window we will draw. A lag measured from two filings that landed
# on the same day is not evidence that the next one will.
MIN_SPREAD_DAYS = 10

# Where no filed date is recorded, the 10-K deadline band: 60 days after
# fiscal year end for a large accelerated filer, 90 for a non-accelerated
# one. A regulatory fact rather than a guess, and reported as `statutory`
# so the panel can say which it used.
STATUTORY_LAG = (60, 90)


@dataclass
class FilingWindow:
    ticker: str
    period_end: date            # the period the filing will report
    earliest: date
    latest: date
    lag_basis: str              # "observed" | "statutory"
    periods: int

    @property
    def label(self) -> str:
        return "%s 10-K expected" % self.ticker


def _d(v) -> Optional[date]:
    if not v:
        return None
    text = str(v)[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def filing_window(rows: Iterable[dict], ticker: str = "",
                  today: Optional[date] = None) -> Optional[FilingWindow]:
    """The next 10-K window for ONE company, from its own filings.

    `rows` carry `period_end` and optionally `filed_date`, as
    `Database.filing_period_rows` returns them.

    Three readings of the company's own history, and nothing else:

      * the CADENCE — the median gap between its period ends. Taken from
        the filer rather than assumed to be 365 days, which is what a
        52/53-week retailer is not.
      * the next PERIOD END — one cadence past the latest one held.
      * the LAG — the median gap between a period closing and the 10-K
        appearing, with the observed spread as the width of the window. The
        statutory band is the fallback and is labelled as such.

    Returns None rather than a guess when the history cannot support a
    window: fewer than two period ends, an implausible cadence, or a window
    that has already closed. That last case means the filing has almost
    certainly been made and this dataset has not caught up — the honest
    report is the staleness, not a window two cycles out.
    """
    today = today or date.today()
    ends: list[date] = []
    lags: list[int] = []
    for r in rows or ():
        end = _d(r.get("period_end"))
        if end is None:
            continue
        ends.append(end)
        filed = _d(r.get("filed_date"))
        if filed is not None and filed > end:
            lags.append((filed - end).days)
        if not ticker and r.get("ticker"):
            ticker = str(r["ticker"])
    ends = sorted(set(ends))
    if len(ends) < MIN_PERIODS:
        return None

    gaps = [(b - a).days for a, b in zip(ends, ends[1:])]
    gaps = [g for g in gaps if MIN_CADENCE <= g <= MAX_CADENCE]
    if not gaps:
        return None
    cadence = int(round(median(gaps)))
    next_end = ends[-1] + timedelta(days=cadence)

    if lags:
        lo, hi = min(lags), max(lags)
        basis = "observed"
    else:
        lo, hi = STATUTORY_LAG
        basis = "statutory"
    if hi - lo < MIN_SPREAD_DAYS:
        pad = (MIN_SPREAD_DAYS - (hi - lo)) / 2.0
        lo, hi = lo - pad, hi + pad

    earliest = next_end + timedelta(days=lo)
    latest = next_end + timedelta(days=hi)
    if latest < today:
        return None             # already filed; this dataset is behind
    return FilingWindow(ticker=ticker, period_end=next_end, earliest=earliest,
                        latest=latest, lag_basis=basis, periods=len(ends))


def group_by_ticker(rows: Iterable[dict]) -> dict:
    out: dict = {}
    for r in rows or ():
        t = str(r.get("ticker") or "").upper()
        if t:
            out.setdefault(t, []).append(r)
    return out


@dataclass
class FilingWindowProvider:
    """Expected 10-K windows, derived from each company's own filings.

    The only provider that needs no network and no vendor, which is why it
    is the one that exists. It stays useful after a real calendar is added:
    a vendor earnings date and a filing window answer different questions.
    """
    rows: Sequence[dict] = field(default_factory=list)
    today: Optional[date] = None
    only: Optional[Sequence[str]] = None     # restrict to these tickers
    limit: int = 60

    name: str = "SEC filing history"
    kind: str = FILING
    licence: str = PUBLIC_DOMAIN

    #: Set by events(): companies whose window has already closed, i.e.
    #: whose next filing is newer than this dataset.
    stale: int = 0

    def events(self) -> list[Event]:
        today = self.today or date.today()
        wanted = {t.upper() for t in (self.only or ())}
        out: list[Event] = []
        stale = 0
        for ticker, rows in group_by_ticker(self.rows).items():
            if wanted and ticker not in wanted:
                continue
            w = filing_window(rows, ticker=ticker, today=today)
            if w is None:
                # Distinguish "no usable history" from "we are behind": only
                # the latter is worth counting, and it needs the periods to
                # be there in the first place.
                if len([r for r in rows if _d(r.get("period_end"))]) >= MIN_PERIODS:
                    stale += 1
                continue
            out.append(Event(
                when=w.earliest.isoformat(),
                when_label=window_label(w.earliest, w.latest, today),
                label=w.label, kind=self.kind, source=self.name,
                licence=self.licence, exact=False, ticker=ticker))
        self.stale = stale
        out.sort(key=lambda e: (e.when, e.ticker))
        return out[:self.limit]


# ------------------------------------------------------------------ collection
def collect(providers: Iterable, limit: int = 7,
            serve_market_data: bool = False, gate=None) -> list[Event]:
    """Merge providers into one ordered list, dropping what we may not serve.

    `serve_market_data` is the project's existing licensing switch, passed
    in rather than read here so one flag governs the whole surface. With it
    off, public-domain rows still render — the filter is per row, not per
    panel, so a vendor feed being unlicensed never blanks a government
    calendar beside it.

    `gate` lets a surface supply that filter instead: the Streamlit app
    passes `ui.strip_market_events`, which reads the same module-level flag
    as `ui.strip_market` and the price-column filter, so there is one
    switch rather than a second one here.

    A provider that raises is skipped. The rail is decoration over a
    screener that stands on its own.
    """
    events: list[Event] = []
    for p in providers or ():
        try:
            got = list(p.events() or ())
        except Exception:
            continue
        if gate is not None:
            events.extend(gate(got))
        else:
            events.extend(e for e in got if serve_market_data or e.publishable)
    events.sort(key=lambda e: (e.when, e.kind, e.label))
    return events[:limit]


def pending(providers: Iterable, serve_market_data: bool = False) -> list[str]:
    """Why the panel is empty, in the provider's own terms.

    An empty list of events is not self-explanatory: no data yet, nothing
    due, and a licence gate closed over every row look identical. This
    names each provider that returned nothing so the panel can say which
    one it is waiting on.
    """
    notes: list[str] = []
    for p in providers or ():
        name = getattr(p, "name", type(p).__name__)
        try:
            got = list(p.events() or ())
        except Exception:
            notes.append("%s could not be read." % name)
            continue
        if got and not serve_market_data and not any(e.publishable for e in got):
            notes.append("%s is a vendor feed and stays hidden while "
                         "SERVE_MARKET_DATA is false." % name)
        elif not got:
            notes.append("%s has nothing recorded yet." % name)
    return notes
