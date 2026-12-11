"""US Treasury par yield curve — the risk-free rate, from its source.

`CapmConfig.risk_free_rate` defaults to 0.042 with a comment telling the
caller to set it to the current 10-year Treasury. Nothing in the pipeline
ever does, so every cost of equity, every WACC and therefore every DCF in
the project has been anchored to a constant someone typed once. A 100bp
error in rf moves a long-duration DCF by double-digit percentages, and it
moves it silently: the model still balances, the sensitivity grid still
looks reasonable, and nothing in the output says the anchor is stale.

The US Treasury publishes the Daily Treasury Par Yield Curve itself. It is
a US government work -- public domain, no API key, no terms of service to
negotiate, and no question about republishing it. That makes it unlike
every other outside source this project touches: it is NOT subject to
SERVE_MARKET_DATA, because that gate exists for scraped vendor data and
this is not that.

Design notes
------------
- **The network call and the parse are separate.** The sandbox this was
  written in reaches neither Treasury nor SEC, so `parse_csv` is tested
  against saved fixtures and `fetch` is exercised in CI. A module that can
  only be tested live is a module that is not tested.
- **A yield is returned as a decimal fraction**, 0.0421 rather than 4.21.
  Treasury publishes percent. Getting this wrong by a factor of 100 is the
  single most likely bug here, so `parse_csv` rejects anything outside a
  plausible band rather than passing it through.
- **The curve is returned whole, not just the 10-year.** Terminal value in
  a DCF discounts cash flows decades out; a short-dated bill is the wrong
  anchor for it, and the caller should be able to choose. `tenor` names
  the maturity explicitly.
- **Weekends and holidays have no observation.** The Treasury file simply
  has no row. `latest` walks back rather than interpolating, and reports
  the date it actually used, because a rate silently carried forward
  across a Fed meeting is worse than a stale one you can see.
"""
from __future__ import annotations

import csv
import io
import os
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Optional

# Treasury's own feed. Public domain; no key.
#   https://home.treasury.gov/.../TextView?type=daily_treasury_yield_curve
PAR_YIELD_CSV = (
    "https://home.treasury.gov/resource-center/data-chart-center/"
    "interest-rates/daily-treasury-rates.csv/{year}/all"
    "?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv"
)

# Column header -> tenor key. Treasury has renamed these over the years
# ("1 Mo" vs "1 Month"), so match loosely rather than exactly.
TENORS = ("1m", "2m", "3m", "4m", "6m", "1y", "2y", "3y",
          "5y", "7y", "10y", "20y", "30y")

_TENOR_RE = re.compile(r"^\s*(\d+)\s*(mo|month|yr|year)s?\s*$", re.I)

# A par yield outside this band is a unit error or a corrupt row, not a
# market move. US Treasury yields have never been negative and the 1981
# peak was about 15.8%.
PLAUSIBLE = (0.0, 0.25)

DEFAULT_TENOR = "10y"


def _tenor_key(header: str) -> Optional[str]:
    m = _TENOR_RE.match(header)
    if not m:
        return None
    n, unit = m.group(1), m.group(2).lower()
    return f"{n}{'m' if unit.startswith('mo') else 'y'}"


@dataclass(frozen=True)
class Curve:
    """One day's par yield curve. Yields are decimal fractions."""
    as_of: date
    yields: dict[str, float]

    def rate(self, tenor: str = DEFAULT_TENOR) -> Optional[float]:
        return self.yields.get(tenor)

    def __str__(self) -> str:
        shown = ", ".join(f"{k} {100 * v:.2f}%"
                          for k, v in sorted(self.yields.items(),
                                             key=lambda kv: _sort_key(kv[0]))
                          if k in ("3m", "2y", "10y", "30y"))
        return f"Treasury par curve {self.as_of.isoformat()}: {shown}"


def _sort_key(tenor: str) -> float:
    n = float(tenor[:-1])
    return n / 12.0 if tenor.endswith("m") else n


def parse_csv(text: str) -> list[Curve]:
    """Parse Treasury's daily par-yield CSV into curves, newest first.

    Rejects implausible values rather than passing them through: Treasury
    publishes percent, and a caller that treats 4.21 as a fraction prices
    equity at a 421% risk-free rate without anything raising.
    """
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return []

    mapping: dict[str, str] = {}
    for header in rows[0].keys():
        if header is None:
            continue
        key = _tenor_key(header.replace("Mo", " Mo").replace("Yr", " Yr")
                         if " " not in header else header)
        if key in TENORS:
            mapping[header] = key
    if not mapping:
        raise ValueError("no tenor columns found; Treasury changed the header "
                         f"format: {sorted(k for k in rows[0] if k)}")

    out: list[Curve] = []
    for row in rows:
        raw_date = (row.get("Date") or row.get("DATE") or "").strip()
        if not raw_date:
            continue
        try:
            as_of = datetime.strptime(raw_date, "%m/%d/%Y").date()
        except ValueError:
            try:
                as_of = datetime.strptime(raw_date, "%Y-%m-%d").date()
            except ValueError:
                continue

        yields: dict[str, float] = {}
        for header, key in mapping.items():
            cell = (row.get(header) or "").strip()
            if not cell or cell in ("N/A", "NA", "-"):
                continue
            try:
                pct = float(cell)
            except ValueError:
                continue
            frac = pct / 100.0
            if not (PLAUSIBLE[0] <= frac <= PLAUSIBLE[1]):
                raise ValueError(
                    f"{key} on {as_of} is {pct} -> {frac:.4f} as a fraction, "
                    f"outside {PLAUSIBLE}. Treasury publishes percent; this is "
                    "a unit error or a corrupt row.")
            yields[key] = frac
        if yields:
            out.append(Curve(as_of, yields))

    out.sort(key=lambda c: c.as_of, reverse=True)
    return out


def fetch(year: Optional[int] = None, timeout: int = 30) -> list[Curve]:
    """Download one calendar year of curves. Newest first.

    Separate from `parse_csv` on purpose: this needs the network and the
    parser does not.
    """
    import requests  # imported here so the parser works without it

    year = year or date.today().year
    url = PAR_YIELD_CSV.format(year=year)
    resp = requests.get(url, timeout=timeout,
                        headers={"User-Agent": os.environ.get(
                            "EDGAR_USER_AGENT", "finmodel")})
    resp.raise_for_status()
    return parse_csv(resp.text)


def latest(curves: Iterable[Curve], tenor: str = DEFAULT_TENOR,
           on_or_before: Optional[date] = None) -> Optional[Curve]:
    """The most recent curve carrying `tenor`, at or before a date.

    Walks back rather than interpolating. Weekends and holidays have no
    observation at all, and a rate quietly carried across a Fed meeting is
    worse than a stale one whose date you can see.
    """
    best: Optional[Curve] = None
    for c in curves:
        if on_or_before and c.as_of > on_or_before:
            continue
        if c.rate(tenor) is None:
            continue
        if best is None or c.as_of > best.as_of:
            best = c
    return best


def risk_free_rate(curves: Iterable[Curve], tenor: str = DEFAULT_TENOR,
                   on_or_before: Optional[date] = None
                   ) -> tuple[Optional[float], Optional[date]]:
    """The rate and the date it is actually from.

    Returns the date as well, deliberately. A risk-free rate without its
    vintage is how 4.2% ends up hard-coded in a config file for a year.
    """
    c = latest(curves, tenor, on_or_before)
    return (c.rate(tenor), c.as_of) if c else (None, None)
