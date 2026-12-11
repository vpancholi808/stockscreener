"""The Market Atlas strip: sector-level cash conversion, and what it says.

Two things live here, and both are shared verbatim by the static site
(build_site.py) and the Streamlit screener (views/screener.py). The project
has twice shipped a change to one surface and not the other; a change to how
a sector reads now happens once, in this file.

WHAT THE CARDS MEASURE
----------------------
Median free-cash-flow margin across a sector's constituents, by fiscal year,
computed from `financial_history` joined to `companies`. Nothing on this page
touches a price: SEC filings are US government work and republishable, and
scraped price data is not, so the one number a sector strip could most
obviously have shown — an index level — is the one number it must not.

The MEDIAN, not the mean, for the reason stated everywhere else in this
project: these distributions are skewed and one constituent at 60% would
drag a sector average above anything a typical filer converts.

WHY THE FILER COUNT IS ON THE CARD
----------------------------------
Fiscal years do not align across filers. In the live S&P 500 set the most
recent year holds 28 Information Technology filers and 1 Materials filer,
because most of the index has not filed its FY2026 10-K yet. A median over
one company is not a sector, and presenting it as one would invent a swing
that is pure sampling. `MIN_FILERS` drops any year below the floor, and the
count that survived is printed next to the number so a thin sample is never
presented silently.

A sector whose latest included year is FY2025 therefore sits next to one at
FY2026, and the span on each card says so. Forcing them onto a common year
would be the worse answer: it would throw away a real, complete observation
to make a grid look tidy.

WHAT THE SUMMARY MAY SAY
------------------------
Evidence, with the sample attached. No verdict, for a sector or a company —
the rule that keeps research.py free of a buy/sell/hold field is a rule
about this project's public surfaces, not about one module, and this slot
(the one Google Finance fills with news) is where a verdict would most
naturally creep in. Statements here are generated from the aggregates and
state magnitudes, directions and counts. They never say attractive, cheap,
expensive, strong or weak.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field
from statistics import median
from typing import Iterable, Optional, Sequence

from . import glyphs as G

# A year is reported for a sector only if at least this many of its filers
# have a usable revenue and free-cash-flow figure for it.
MIN_FILERS = 8

# Years shown per card. Five matches the filing history the loader keeps.
WINDOW = 5

# Below this many included years a card is not drawn at all: two points make
# a line that reads as a trend and is nothing of the kind.
MIN_YEARS = 3


@dataclass
class SectorSeries:
    """One card: a sector's median FCF margin per fiscal year."""
    sector: str
    years: list[int] = field(default_factory=list)
    values: list[float] = field(default_factory=list)
    filers: list[int] = field(default_factory=list)

    @property
    def current(self) -> float:
        return self.values[-1]

    @property
    def change(self) -> float:
        """Latest against the year before — in margin points, not percent."""
        return self.values[-1] - self.values[-2]

    @property
    def latest_year(self) -> int:
        return self.years[-1]

    @property
    def latest_filers(self) -> int:
        return self.filers[-1]

    @property
    def span(self) -> str:
        return "FY%s–FY%s" % (str(self.years[0])[2:], str(self.years[-1])[2:])

    def rising_streak(self) -> int:
        """Consecutive year-on-year rises ending at the latest year."""
        n = 0
        for a, b in zip(reversed(self.values[:-1]), reversed(self.values[1:])):
            if b > a:
                n += 1
            else:
                break
        return n

    def falling_streak(self) -> int:
        n = 0
        for a, b in zip(reversed(self.values[:-1]), reversed(self.values[1:])):
            if b < a:
                n += 1
            else:
                break
        return n


def _f(v) -> Optional[float]:
    """A real number, or None. NaN is missing, not zero."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def sector_series(rows: Iterable[dict], min_filers: int = MIN_FILERS,
                  window: int = WINDOW,
                  min_years: int = MIN_YEARS) -> list[SectorSeries]:
    """Aggregate filing rows into one series per sector.

    `rows` carry sector, fiscal_year, revenue and fcf — one row per company
    per year, exactly as `Database.sector_fcf_rows` returns them.

    A row contributes only if revenue is strictly positive: the margin is
    fcf/revenue, and a zero or negative denominator makes it undefined
    rather than extreme — the same rule `valuation._d` applies to a P/E on
    negative earnings. A missing fcf is dropped, never read as zero.

    Sorted by current value, descending.
    """
    by_sector: dict[str, dict[int, list[float]]] = {}
    for row in rows or ():
        sector = row.get("sector")
        year = row.get("fiscal_year")
        revenue = _f(row.get("revenue"))
        fcf = _f(row.get("fcf"))
        if not sector or year is None or fcf is None:
            continue
        if revenue is None or revenue <= 0:
            continue
        try:
            year = int(year)
        except (TypeError, ValueError):
            continue
        by_sector.setdefault(str(sector), {}).setdefault(year, []).append(
            fcf / revenue)

    out: list[SectorSeries] = []
    for sector, by_year in by_sector.items():
        years = sorted(y for y, vals in by_year.items()
                       if len(vals) >= min_filers)[-window:]
        if len(years) < min_years:
            continue
        out.append(SectorSeries(
            sector=sector,
            years=list(years),
            values=[median(by_year[y]) for y in years],
            filers=[len(by_year[y]) for y in years],
        ))
    out.sort(key=lambda s: -s.current)
    return out


# ---------------------------------------------------------------- statements
@dataclass
class Statement:
    headline: str
    body: str


def _pct(v: float, digits: int = 1) -> str:
    """A margin as a percentage, with a real minus sign."""
    return ("%.*f%%" % (digits, 100 * v)).replace("-", "−")


def _pp(v: float) -> str:
    return ("%+.1f pp" % (100 * v)).replace("-", "−")


def _filers(series: SectorSeries) -> str:
    n = series.latest_filers
    return "%d %s filer%s" % (n, series.sector, "" if n == 1 else "s")


def summary_statements(series: Sequence[SectorSeries],
                       limit: int = 4) -> list[Statement]:
    """Three or four findings, each a number with its sample attached.

    Candidates are generated in priority order and deduplicated by sector,
    so one sector cannot supply the whole panel. Every one of them is a
    description of the aggregates above. None of them is advice.
    """
    if not series:
        return []

    cands: list[tuple[Optional[str], Statement]] = []
    n_sectors = len(series)

    # 1. The highest current median.
    top = series[0]
    body = ("Median free-cash-flow margin across %s reached %s in FY%d, the "
            "highest of the %d sectors with enough filers to measure."
            % (_filers(top), _pct(top.current), top.latest_year, n_sectors))
    streak = top.rising_streak()
    if streak >= 2:
        body += " It has risen in each of the last %d years." % streak
    cands.append((top.sector, Statement(
        "%s converts the most revenue to cash" % top.sector, body)))

    # 2. Any sector whose median is negative — the finding the zero
    #    baseline on the card exists to make legible.
    negatives = [s for s in series if s.current < 0]
    if negatives:
        worst = negatives[-1]
        n_neg = sum(1 for v in worst.values if v < 0)
        body = ("Median free-cash-flow margin across %s was %s in FY%d, and "
                "has been negative in %d of the %d years shown. A negative "
                "median means more than half of those filers spent more on "
                "capital projects than their operations produced."
                % (_filers(worst), _pct(worst.current), worst.latest_year,
                   n_neg, len(worst.values)))
        cands.append((worst.sector, Statement(
            "%s stays free-cash-flow negative" % worst.sector, body)))

    # 3. Largest fall and 4. largest rise across the window.
    by_move = sorted(series, key=lambda s: s.values[-1] - s.values[0])
    for s, up in ((by_move[0], False), (by_move[-1], True)):
        move = s.values[-1] - s.values[0]
        if (up and move < 0.01) or (not up and move > -0.01):
            continue
        streak = s.rising_streak() if up else s.falling_streak()
        body = ("Median free-cash-flow margin across %s %s %s in FY%d from %s "
                "in FY%d, a move of %s."
                % (_filers(s), "rose to" if up else "fell to",
                   _pct(s.current), s.latest_year, _pct(s.values[0]),
                   s.years[0], _pp(move)))
        if streak >= 2:
            body += (" The last %d years moved in the same direction."
                     % streak)
        cands.append((s.sector, Statement(
            "%s margin %s over %s" % (s.sector, "widens" if up else "narrows",
                                      s.span), body)))

    # 5. What the panel itself is standing on. Coverage is the first thing
    #    a reader should be able to check and the last thing a dashboard
    #    normally shows.
    latest = max(s.latest_year for s in series)
    at_latest = [s for s in series if s.latest_year == latest]
    total = sum(s.latest_filers for s in series)
    body = ("Each card is a median over its sector's filers, counted on the "
            "card; %d filings in all. A fiscal year appears only where at "
            "least %d constituents have filed it, so %d of %d sectors carry "
            "FY%d and the rest stop at an earlier year."
            % (total, MIN_FILERS, len(at_latest), n_sectors, latest))
    cands.append((None, Statement("What is behind these numbers", body)))

    out: list[Statement] = []
    seen: set[str] = set()
    for sector, stmt in cands:
        if sector is not None and sector in seen:
            continue
        if sector is not None:
            seen.add(sector)
        out.append(stmt)
        if len(out) >= limit:
            break
    return out


# -------------------------------------------------------------------- markup
CSS = """
.atlas{margin:0 0 20px}
.atlas-strip{display:grid;gap:10px;margin:0 0 20px;
  grid-template-columns:repeat(auto-fill,minmax(172px,1fr))}
/* A hairline box on the page ground, not a raised tile: the approved
   layout gives the sector card, the summary and the rail panels the same
   1px rule and no fill, so they read as one family. */
.ix{border:1px solid var(--line);border-radius:10px;padding:12px 13px 0;
  overflow:hidden;display:block;background:none;
  color:var(--ink);text-decoration:none}
.ix-n{font-size:11.5px;font-weight:600;margin-bottom:5px;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}
.ix-v{font-size:19px;font-variant-numeric:tabular-nums;letter-spacing:-.02em;
  line-height:1.2}
.ix-c{font-size:11.5px;font-variant-numeric:tabular-nums;margin:2px 0 4px;
  display:flex;gap:4px;align-items:center;color:var(--mute)}
.ix-c i{font-size:8.5px;font-style:normal;line-height:1}
.ix-c.up{color:var(--up)}
.ix-c.down{color:var(--down)}
.ix-m{font-size:10px;color:var(--faint);font-variant-numeric:tabular-nums;
  margin-bottom:6px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ix-s{margin:0 -13px}
.atlas-sum{border:1px solid var(--line);border-radius:11px;
  padding:15px 16px;background:none}
/* Two class names, not one. Streamlit styles headings inside its markdown
   container by element, and a single class loses the specificity contest —
   the panel heading rendered at Streamlit's h2 size, three times the size
   of the same heading on the static page. */
.atlas .atlas-h{font-size:13px;font-weight:650;letter-spacing:-.01em;
  margin:0 0 11px;padding:0;line-height:1.4;width:100%;
  display:flex;justify-content:space-between;align-items:baseline;gap:12px;
  color:var(--ink);font-family:inherit}
.atlas .atlas-h em{font-style:normal;font-size:10.5px;font-weight:400;
  color:var(--faint)}
.atlas-items{display:grid;gap:0 30px;
  grid-template-columns:repeat(auto-fit,minmax(330px,1fr))}
.nw{padding:11px 0;border-top:1px solid var(--hair)}
.nw-h{font-size:13px;font-weight:600;letter-spacing:-.01em;margin-bottom:4px;
  color:var(--ink)}
.nw-b{color:var(--mute);font-size:12.5px;line-height:1.5}
@media (max-width:640px){
  .atlas-strip{grid-template-columns:repeat(auto-fill,minmax(145px,1fr))}
  .ix-v{font-size:17px}
}
"""


def card_html(s: SectorSeries) -> str:
    """One sector tile: name, level, change pill, span + sample, area."""
    up = s.change >= 0
    arrow = "&#9650;" if up else "&#9660;"      # the non-colour channel
    return (
        '<div class="ix">'
        f'<div class="ix-n" title="{html.escape(s.sector)}">'
        f'{html.escape(s.sector)}</div>'
        f'<div class="ix-v">{_pct(s.current)}</div>'
        f'<div class="ix-c {"up" if up else "down"}">{_pp(s.change)} '
        f'<i>{arrow}</i></div>'
        f'<div class="ix-m">{s.span} &middot; {s.latest_filers} filers</div>'
        f'<div class="ix-s">{G.area_spark(s.values)}</div>'
        '</div>')


def strip_html(series: Sequence[SectorSeries]) -> str:
    if not series:
        return ""
    return ('<div class="atlas-strip">'
            + "".join(card_html(s) for s in series) + "</div>")


def summary_html(statements: Sequence[Statement]) -> str:
    if not statements:
        return ""
    items = "".join(
        f'<div class="nw"><div class="nw-h">{html.escape(s.headline)}</div>'
        f'<div class="nw-b">{html.escape(s.body)}</div></div>'
        for s in statements)
    # A div with an explicit heading role, not an <h2>. Streamlit rewrites
    # every heading in its markdown output, wrapping the whole of the tag's
    # contents in one anchor span — which collapses this two-part flex row
    # into a single child and runs the title straight into the label beside
    # it. The role keeps the semantics a screen reader needs.
    return ('<div class="atlas-sum">'
            '<div class="atlas-h" role="heading" aria-level="2">'
            '<span>Market summary</span>'
            '<em>from filed statements &middot; no recommendation</em></div>'
            f'<div class="atlas-items">{items}</div></div>')


def atlas_html(series: Sequence[SectorSeries],
               statements: Optional[Sequence[Statement]] = None) -> str:
    """Strip plus summary. Empty input renders nothing, not a broken frame."""
    if not series:
        return ""
    if statements is None:
        statements = summary_statements(series)
    return ('<section class="atlas">'
            + strip_html(series) + summary_html(statements) + "</section>")


def from_database(db) -> list[SectorSeries]:
    """Read and aggregate. Never raises: the strip is decoration.

    A history query that fails must not take down a screener whose numbers
    are all present and correct — the same rule the sparkline fetch in
    views/screener.py already follows, and for the same reason.
    """
    try:
        return sector_series(db.sector_fcf_rows())
    except Exception:
        return []
