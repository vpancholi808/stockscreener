"""Right-rail suite — the filing-window derivation, the panels, the gate.

Known-answer checks on hand-built fixtures, offline, in the style of the
other suites here. What this guards, and why each one is here:

  * **the derived filing window**, against dates computed by hand. The
    whole panel rests on three readings of a company's own history —
    cadence, next period end, filing lag — and every one of them is easy
    to get wrong by a year without the output looking wrong.
  * **no invented rows.** One period end, an implausible cadence, or a
    window that has already closed must produce NOTHING. The first sketch
    of this panel shipped plausible sample dates and was rejected for it;
    a derivation that silently falls back to a guess is the same failure
    with better manners.
  * **a window is never printed as a date.** The data supports "late
    February", not the 24th.
  * **the empty states.** A list with nothing in it and a calendar with no
    provider data both have to say so in a sentence, because a blank box
    reads as broken.
  * **unknown tickers are refused**, because a stored ticker with no data
    behind it renders a row of blank cells — which reads as missing data
    about a real company rather than as a typo.
  * **a NaN produces an EMPTY cell**, not "nan%", not a dash, not a zero.
  * **the licence gate is per row**, so an unlicensed vendor feed cannot
    blank a public-domain calendar sitting beside it in the same panel.
"""
from __future__ import annotations

import re
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from finmodel.web import events as E, rail as R  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print("  [%s] %s%s" % ("OK" if cond else "FAIL", name,
                           (" — " + detail) if detail else ""))
    if not cond:
        fails.append(name)


def hist(ends, filed=None, ticker="AAA"):
    filed = filed or [None] * len(ends)
    return [{"ticker": ticker,
             "fiscal_year": int(e[:4]) if e[:4].isdigit() else None,
             "period_end": e, "filed_date": f}
            for e, f in zip(ends, filed)]


TODAY = date(2026, 12, 10)

print("=" * 64)
print("  EXPECTED FILING WINDOW (web/events.filing_window)")
print("=" * 64)

# A June filer with three years of history. Every gap is 365 days, so the
# cadence is 365 and the next period end is 2027-06-30. The lag has run
# 53, 58 and 55 days, so the window is 2027-08-22 .. 2027-08-27 — read
# off the company's own filings and nothing else.
w = E.filing_window(
    hist(["2024-06-30", "2025-06-30", "2026-06-30"],
         ["2024-08-22", "2025-08-27", "2026-08-24"]), today=TODAY)
check("a window is produced", w is not None)
check("the next period end is one cadence on",
      w.period_end == date(2027, 6, 30), str(w.period_end))
check("the observed lags sit inside the window",
      w.earliest <= date(2027, 8, 22) and w.latest >= date(2027, 8, 27),
      "%s..%s" % (w.earliest, w.latest))
# A five-day spread across three filings is not evidence that the next one
# lands inside five days, so the window is widened to the floor.
check("a narrow observed spread is widened to the ten-day floor",
      (w.latest - w.earliest).days == E.MIN_SPREAD_DAYS
      and w.earliest == date(2027, 8, 19) and w.latest == date(2027, 8, 29),
      "%s..%s" % (w.earliest, w.latest))
check("the lag is measured, not assumed", w.lag_basis == "observed",
      w.lag_basis)
check("it reads as a window, not a date",
      E.window_label(w.earliest, w.latest, TODAY) == "late Aug 2027",
      E.window_label(w.earliest, w.latest, TODAY))
check("and carries no day number",
      not re.search(r"\b\d{1,2}\b",
                    E.window_label(w.earliest, w.latest, TODAY)
                    .replace("2027", "")))

# An August filer: the cadence is the filer's, not the calendar's.
aug = E.filing_window(
    hist(["2024-08-28", "2025-08-27", "2026-08-26"],
         ["2024-10-04", "2025-10-03", "2026-10-02"]), today=TODAY)
check("a non-calendar fiscal year is followed",
      aug.period_end == date(2027, 8, 25), str(aug.period_end))
check("and lands in the right month",
      E.window_label(aug.earliest, aug.latest, TODAY).endswith("Oct 2027"),
      E.window_label(aug.earliest, aug.latest, TODAY))

# No filed dates: the statutory 10-K band, reported as such.
nolag = E.filing_window(hist(["2024-12-31", "2025-12-31"]), today=TODAY)
check("without filed dates the statutory band is used",
      nolag.lag_basis == "statutory", nolag.lag_basis)
check("which is the 60-90 day deadline window",
      (nolag.earliest - nolag.period_end).days == 60
      and (nolag.latest - nolag.period_end).days == 90,
      "%d..%d" % ((nolag.earliest - nolag.period_end).days,
                  (nolag.latest - nolag.period_end).days))
# A 30-day band must not be described as a third of a month: calling the
# whole of March "mid March" claims a fortnight of precision it has not
# got. Wide windows name the month and nothing finer.
check("a month-wide band is named by its month, not by a third of one",
      E.window_label(nolag.earliest, nolag.latest, TODAY) == "Mar 2027",
      E.window_label(nolag.earliest, nolag.latest, TODAY))
check("a window across two months says both",
      E.window_label(date(2027, 2, 20), date(2027, 3, 5), TODAY)
      == "Feb–Mar 2027",
      E.window_label(date(2027, 2, 20), date(2027, 3, 5), TODAY))
check("and one across two years says both",
      E.window_label(date(2027, 12, 20), date(2028, 1, 10), TODAY)
      == "Dec 2027–Jan 2028",
      E.window_label(date(2027, 12, 20), date(2028, 1, 10), TODAY))

# Two filings that landed on the same day are not evidence of precision.
tight = E.filing_window(hist(["2024-12-31", "2025-12-31"],
                             ["2025-02-20", "2026-02-20"]), today=TODAY)
check("an identical lag is still drawn as a window",
      (tight.latest - tight.earliest).days >= E.MIN_SPREAD_DAYS,
      "%d days" % (tight.latest - tight.earliest).days)

print()
print("=" * 64)
print("  WHAT MUST PRODUCE NOTHING")
print("=" * 64)

check("one period end gives no window",
      E.filing_window(hist(["2025-12-31"]), today=TODAY) is None)
check("no period ends give no window",
      E.filing_window([{"ticker": "AAA", "period_end": None}],
                      today=TODAY) is None)
check("an unparseable date gives no window",
      E.filing_window(hist(["not-a-date", "also-not"]), today=TODAY) is None)
# Two period ends six months apart are not an annual cadence.
check("an implausible cadence gives no window",
      E.filing_window(hist(["2025-06-30", "2025-12-31"]),
                      today=TODAY) is None)
# Stale data: the window has closed, so the filing has almost certainly
# been made and this dataset has not caught up. Reporting the cycle after
# it would quietly skip a whole year.
stale = E.filing_window(hist(["2022-12-31", "2023-12-31"],
                             ["2023-02-20", "2024-02-20"]), today=TODAY)
check("a window that has already closed gives no window", stale is None)
check("a filed date before its period end is ignored rather than negated",
      E.filing_window(hist(["2024-12-31", "2025-12-31"],
                           ["2020-01-01", "2020-01-01"]),
                      today=TODAY).lag_basis == "statutory")

print()
print("=" * 64)
print("  PROVIDERS AND THE LICENCE GATE")
print("=" * 64)

rows = (hist(["2023-12-31", "2024-12-31", "2025-12-31"],
             ["2024-02-26", "2025-02-27", "2026-02-23"], ticker="AAA")
        + hist(["2024-08-28", "2025-08-27", "2026-08-26"],
               ["2024-10-04", "2025-10-03", "2026-10-02"], ticker="BBB")
        + hist(["2022-12-31", "2023-12-31"],
               ["2023-02-20", "2024-02-20"], ticker="OLD"))
prov = E.FilingWindowProvider(rows=rows, today=TODAY)
evs = prov.events()
check("one event per company with a usable window", len(evs) == 2,
      str([e.ticker for e in evs]))
check("ordered by date", [e.ticker for e in evs] == ["AAA", "BBB"],
      str([e.ticker for e in evs]))
check("the stale company is counted, not drawn", prov.stale == 1,
      str(prov.stale))
check("every row says what kind of thing it is",
      all(e.kind == E.FILING for e in evs))
check("and names its source", all(e.source for e in evs))
check("a derived window is not marked exact",
      not any(e.exact for e in evs))
check("SEC filings are public domain, so the rows are publishable",
      all(e.publishable for e in evs))


class _Vendor:
    """Stand-in for an earnings feed: a vendor compilation, hence gated."""
    name = "Example vendor calendar"
    kind = E.EARNINGS
    licence = E.VENDOR

    def events(self):
        return [E.Event(when="2027-01-20", when_label="Jan 20",
                        label="AAA Q4 earnings", kind=E.EARNINGS,
                        source=self.name, licence=E.VENDOR, exact=True,
                        ticker="AAA")]


class _Gov:
    """Stand-in for a government release calendar: publishable as is."""
    name = "Example statistical agency"
    kind = E.ECONOMIC
    licence = E.PUBLIC_DOMAIN

    def events(self):
        return [E.Event(when="2027-01-13", when_label="Jan 13",
                        label="CPI — December", kind=E.ECONOMIC,
                        source=self.name, licence=E.PUBLIC_DOMAIN,
                        exact=True)]


class _Broken:
    name = "Broken provider"

    def events(self):
        raise RuntimeError("the calendar is on fire")


mixed = [prov, _Vendor(), _Gov(), _Broken()]
closed = E.collect(mixed, limit=20, serve_market_data=False)
open_ = E.collect(mixed, limit=20, serve_market_data=True)
check("the vendor row is withheld by default",
      not any(e.licence == E.VENDOR for e in closed),
      str([e.label for e in closed]))
check("and the public-domain rows beside it still render",
      any(e.kind == E.ECONOMIC for e in closed)
      and any(e.kind == E.FILING for e in closed),
      str([e.kind for e in closed]))
check("the vendor row appears once the gate is open",
      any(e.licence == E.VENDOR for e in open_))
check("a provider that raises costs its own rows only",
      len(closed) == 3 and len(open_) == 4,
      "%d closed, %d open" % (len(closed), len(open_)))
check("the merged list is in date order",
      [e.when for e in open_] == sorted(e.when for e in open_))
check("a precise date from a calendar stays precise",
      any(e.exact and e.when_label == "Jan 13" for e in open_))

# The same filter, supplied by the surface rather than the flag. This is
# how the Streamlit app passes ui.strip_market_events, so one switch
# governs both the price columns and these rows.
gated = E.collect(mixed, limit=20,
                  gate=lambda evs: [e for e in evs if e.publishable])
check("a surface-supplied gate is honoured",
      not any(e.licence == E.VENDOR for e in gated), str(len(gated)))

check("pending() names a provider that has nothing",
      any("nothing recorded" in n for n in E.pending([
          E.FilingWindowProvider(rows=[], today=TODAY)])))
check("pending() names a provider that cannot be read",
      any("could not be read" in n for n in E.pending([_Broken()])))
check("pending() explains a feed hidden by the gate",
      any("SERVE_MARKET_DATA" in n for n in E.pending([_Vendor()],
                                                      serve_market_data=False)))

print()
print("=" * 64)
print("  THE PANELS")
print("=" * 64)

up = R.upcoming_html(rows, serve_market_data=False, today=TODAY)
check("the Upcoming panel draws a row per window", up.count('class="ev"') == 2,
      "%d" % up.count('class="ev"'))
check("it prints a window and never an ISO date",
      not re.search(r"\d{4}-\d{2}-\d{2}", up)
      and re.search(r"(early|mid|late|\b)\s*(Jan|Feb|Mar|Apr|May|Jun|Jul|"
                    r"Aug|Sep|Oct|Nov|Dec)", up) is not None,
      up[up.find('class="ev-d"'):][:80])
check("and never a day number",
      not re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
                    r"\s+\d{1,2}\b", up))
check("it says these are windows", "Windows, not dates" in up)

blank = R.upcoming_html([], today=TODAY)
check("with no data the panel draws no rows", 'class="ev"' not in blank)
check("and says what it is waiting on",
      "Waiting on" in blank and "SEC filing history" in blank, blank[-200:])
check("it does not invent a sample row",
      not re.search(r"\b(Dec|Jan|Feb|Mar)\s+\d{1,2}\b", blank))
check("a provider failure still renders a panel, not a traceback",
      'data-list="upcoming"' in R.upcoming_html(
          [{"ticker": "AAA", "period_end": object()}], today=TODAY))

empty_panel = R.list_panel(R.PORTFOLIO)
check("an empty list panel renders its table and its empty note",
      'data-rows="portfolio"' in empty_panel
      and 'class="rl-empty"' in empty_panel)
check("the empty note tells the reader how to fill it",
      "Add a ticker" in empty_panel)
check("and no row is drawn", 'class="rtk"' not in empty_panel)

COMPANY = {"ticker": "AAA", "name": "Alpha Inc", "health_passed": 9,
           "health_total": 12, "health_score": 0.75, "fcf_margin": 0.237,
           "roic": 0.639, "revenue_growth": 0.111}
one = R.list_panel(R.PORTFOLIO, [COMPANY], href_fmt="#c/{t}")
check("a row carries the ticker, linked", 'href="#c/AAA"' in one)
check("and the health glyph", "gl-health" in one)
check("and its two readings", "23.7%" in one and "63.9%" in one)
check("the empty note is hidden once there is a row",
      'data-empty="portfolio" style="display:none"' in one)
check("the panel counts what it holds", ">1 of %d<" % R.MAX_TICKERS in one)

watch = R.list_panel(R.WATCHLIST, [COMPANY])
check("the watchlist shows revenue growth instead of ROIC",
      "11.1%" in watch and "63.9%" not in watch)
check("growth takes a direction colour", 'class="n up"' in watch)
check("a margin does not", watch.count('class="n"') >= 1)
neg = dict(COMPANY, revenue_growth=-0.082)
check("a fall takes the other one",
      'class="n down"' in R.list_panel(R.WATCHLIST, [neg]))
check("and a real minus sign, not a hyphen",
      "−8.2%" in R.list_panel(R.WATCHLIST, [neg]))

print()
print("=" * 64)
print("  MISSING AND UNDEFINED READINGS")
print("=" * 64)

nan_row = dict(COMPANY, fcf_margin=float("nan"), roic=None)
nan_panel = R.list_panel(R.PORTFOLIO, [nan_row])
check("a NaN reading leaves the cell empty, not 'nan'",
      "nan" not in nan_panel.lower(), nan_panel[nan_panel.find("rtk"):][:160])
check("and not a zero", ">0.0%<" not in nan_panel)
check("and not a dash", "—" not in nan_panel and "&ndash;" not in nan_panel)
# ticker + health + one cell per reading column + remove. The Portfolio
# panel gained a Weight column when the store learned to carry weights, so
# the count comes from COLUMNS rather than being written down — the point of
# the assertion is that the ROW stays rectangular when a reading is absent,
# not how many columns there happen to be.
_expect_td = 3 + len(R.COLUMNS[R.PORTFOLIO])
check("the row itself survives intact — ticker, health, every reading, remove",
      nan_panel.count('class="rtk"') == 1
      and nan_panel.count("<td") == _expect_td,
      "%d cells, expected %d" % (nan_panel.count("<td"), _expect_td))
check("an absent health score still draws a glyph band",
      "gl-health" in R.list_panel(R.PORTFOLIO,
                                  [dict(COMPANY, health_score=None)]))
_nohealth = R.list_panel(R.PORTFOLIO, [dict(COMPANY, health_total=None)])
check("an absent applicable count draws the empty mark, not twelve segments",
      "gl-health" not in _nohealth and 'class="gl-na"' in _nohealth)

print()
print("=" * 64)
print("  THE SESSION STORE (Streamlit's half of the interface)")
print("=" * 64)

state: dict = {}
lists = R.SessionLists(state, known=["AAA", "BBB"])
check("a new list is empty", lists.list(R.PORTFOLIO) == [])
check("a known ticker is accepted", lists.add(R.PORTFOLIO, "aaa") is True)
check("and normalised to upper case",
      lists.list(R.PORTFOLIO) == ["AAA"], str(lists.list(R.PORTFOLIO)))
check("an unknown ticker is refused",
      lists.add(R.PORTFOLIO, "ZZZZ") is False)
check("and not stored", lists.list(R.PORTFOLIO) == ["AAA"])
check("a duplicate is refused", lists.add(R.PORTFOLIO, "AAA") is False)
check("the two lists are independent",
      lists.add(R.WATCHLIST, "BBB") and lists.list(R.PORTFOLIO) == ["AAA"]
      and lists.list(R.WATCHLIST) == ["BBB"])
check("removal works", lists.remove(R.PORTFOLIO, "AAA")
      and lists.list(R.PORTFOLIO) == [])
check("removing what is not there is refused, not an error",
      lists.remove(R.PORTFOLIO, "AAA") is False)

full = R.SessionLists({}, known=[chr(65 + i) * 3 for i in range(20)])
for i in range(20):
    full.add(R.PORTFOLIO, chr(65 + i) * 3)
check("the list is capped", len(full.list(R.PORTFOLIO)) == R.MAX_TICKERS,
      str(len(full.list(R.PORTFOLIO))))


class _BadState(dict):
    """A store that throws, as localStorage does in a private window."""

    def get(self, *_a, **_k):
        raise RuntimeError("storage is blocked")

    def __setitem__(self, *_a):
        raise RuntimeError("storage is blocked")


bad = R.SessionLists(_BadState(), known=["AAA"])
check("a store that throws reads as an empty list",
      bad.list(R.PORTFOLIO) == [])
check("a store that throws refuses the write rather than raising",
      bad.add(R.PORTFOLIO, "AAA") is False)
check("and the panel still renders",
      'class="rl-empty"' in R.list_panel(R.PORTFOLIO,
                                         R.rows_for({}, bad.list(R.PORTFOLIO))))

idx = R.company_index([COMPANY, {"ticker": "bbb"}])
check("the company index is keyed on upper-case tickers",
      set(idx) == {"AAA", "BBB"}, str(sorted(idx)))
check("a stored ticker the dataset has lost is dropped, not drawn blank",
      [r["ticker"] for r in R.rows_for(idx, ["AAA", "GONE"])] == ["AAA"])

print()
print("=" * 64)
print("  NO VERDICT, AND NO PRICE")
print("=" * 64)

blob = " ".join([R.rail_html(upcoming=up, rows={R.PORTFOLIO: [COMPANY],
                                                R.WATCHLIST: [COMPANY]}),
                 blank, " ".join(R.EMPTY.values()), R.UPCOMING_EMPTY,
                 R.UPCOMING_NOTE, R.STORAGE_NOTE, R.SESSION_NOTE]).lower()
VERDICT = ["buy", "sell", "hold", "attractive", "expensive", "cheap",
           "overvalued", "undervalued", "outperform", "underperform",
           "recommend", "should own", "avoid", "opportunity", "bargain",
           "upside", "downside risk", "top pick"]
# Word boundaries, for the reason test_atlas.py's price check has them:
# "hold" is a substring of "placeholder", and a naive search fails on the
# aria-label of the add box rather than on anything anyone wrote.
hit = [w for w in VERDICT if re.search(r"\b%s\b" % re.escape(w), blob)]
check("nothing in the rail issues a verdict", not hit, "found: %s" % hit)

# Word boundaries: "pe" is a substring of preserveAspectRatio, and "ps" of
# other things, so a naive search passes for the wrong reason.
PRICED = r"\b(market_cap|enterprise_value|pe|pb|ps|peg|ev_ebitda|ev_sales|" \
         r"price|beta|dividend_yield|fcf_yield|forward_pe|market cap)\b"
hits = sorted(set(m.group(0) for m in re.finditer(PRICED, blob, re.I)))
check("no price-derived field reaches the rail", not hits, "found: %s" % hits)

print()
print("=" * 64)
print("  AGAINST THE DATABASE")
print("=" * 64)

from finmodel.web.seed import seed  # noqa: E402
from finmodel.web.store import Database, HISTORY_COLS  # noqa: E402

check("period_end and filed_date are columns the loader writes",
      "period_end" in HISTORY_COLS and "filed_date" in HISTORY_COLS)

tmp = tempfile.mkdtemp(prefix="finmodel_rail_")
db = Database("sqlite:///%s/t.db" % tmp)
db.init_schema()
seed(db, n_per_sector=4, verbose=False)

prows = db.filing_period_rows()
check("the query returns period rows", len(prows) > 20, "%d rows" % len(prows))
check("it returns exactly the fields the provider needs",
      set(prows[0]) == {"ticker", "fiscal_year", "period_end", "filed_date"},
      str(sorted(prows[0])))
check("every row carries a parseable period end",
      all(E._d(r["period_end"]) is not None for r in prows))
check("the dates survive the round trip from the filings",
      any(r["ticker"] == "MU" and r["period_end"] == "2025-08-28"
          for r in prows),
      str([r for r in prows if r["ticker"] == "MU"][:1]))
check("a panel builds from the database rows",
      'data-list="upcoming"' in R.upcoming_html(prows, today=TODAY))


class _BrokenDb:
    def filing_period_rows(self):
        raise RuntimeError("the history table is on fire")


# The rail is decoration beside a screener whose numbers stand on their
# own, the same rule atlas.from_database follows.
try:
    _r = _BrokenDb().filing_period_rows()
except Exception:
    _r = []
check("a failing read costs the panel, not the page",
      'data-list="upcoming"' in R.upcoming_html(_r, today=TODAY))

# A database written before the two columns existed: the read must come
# back empty rather than raise, and the panel must say so.
legacy = Database("sqlite:///%s/legacy.db" % tmp)
conn = legacy.connect()
cur = conn.cursor()
cur.execute("CREATE TABLE companies (cik INTEGER PRIMARY KEY, ticker TEXT, "
            "name TEXT, sector TEXT)")
# The table as it stood before the two date columns: every other column
# the loader writes, and neither of those.
cur.execute("CREATE TABLE financial_history (%s)" % ", ".join(
    "%s %s" % (c, "INTEGER" if c in ("cik", "fiscal_year") else "REAL")
    for c in HISTORY_COLS if c not in ("period_end", "filed_date")))
cur.execute("INSERT INTO companies VALUES (1, 'AAA', 'Alpha', 'Tech')")
cur.execute("INSERT INTO financial_history (cik, fiscal_year, revenue) "
            "VALUES (1, 2025, 1000.0)")
conn.commit()
check("a database without the columns reads as empty, not as an error",
      legacy.filing_period_rows() == [])
check("and the panel says it is waiting on the provider",
      "Waiting on" in R.upcoming_html(legacy.filing_period_rows(),
                                      today=TODAY))
added = legacy.ensure_history_columns()
check("the write path adds the missing columns",
      set(added) == {"period_end", "filed_date"}, str(added))
check("and is idempotent", legacy.ensure_history_columns() == [])
legacy.upsert_history([{"cik": 1, "fiscal_year": 2025,
                        "period_end": "2025-12-31",
                        "filed_date": "2026-02-20"}])
check("after which a history row round-trips with its dates",
      legacy.filing_period_rows()[0]["period_end"] == "2025-12-31",
      str(legacy.filing_period_rows()))
legacy.close()
db.close()

print()
print("=" * 64)
print("  THE TWO RENDERERS AGREE")
print("=" * 64)

js = R.rail_js()
check("the browser store is injected with the shared keys",
      '"portfolio": "finmodel.portfolio"' in js.replace('":', '": ')
      or "finmodel.portfolio" in js)
check("and with the column definitions from COLUMNS, not a second copy",
      '"revenue_growth"' in js and '"roic"' in js and "__COLS__" not in js)
check("no placeholder survives",
      "__KEYS__" not in js and "__MAX__" not in js)
check("every storage call is wrapped",
      js.count("try {") >= 2 and js.count("catch (e)") >= 2
      and "getItem" in js.split("try {")[1]
      and "setItem" in js.split("try {")[2],
      "%d try blocks" % js.count("try {"))
check("the browser store refuses a ticker the page has no data for",
      "RAIL_KNOWN.has(t)" in js)
check("an absent reading renders as an empty string there too",
      "=== null ? ''" in js)

print()
if fails:
    print("FAILURES (%d): %s" % (len(fails), fails))
    sys.exit(1)
print("test_rail: all checks passed")
