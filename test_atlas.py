"""Market Atlas suite — the sector strip, its aggregation and its theme.

Known-answer checks on synthetic rows, offline, in the style of the other
suites here. The three things this guards, each of which has a real failure
mode behind it:

  * the MEDIAN per sector per year, against a hand-computed fixture. A mean
    would pass almost every smoke test and be wrong on exactly the skewed
    sectors this project keeps running into.
  * the minimum-filer floor. The live index has one Materials filer in the
    most recent fiscal year; a median over one company is not a sector, and
    drawing it invents a swing that is pure sampling.
  * missing and undefined inputs producing an EMPTY mark rather than a
    number. A NaN that reaches an SVG draws a bar of width "nan", which
    renders as nothing and is indistinguishable from a short bar; a zero
    substituted for a missing value is a lie that looks like data.

Plus the theme: dark is the default now, and the Streamlit chrome colours
live in a TOML file that cannot import the palette, so the copy is asserted
rather than trusted.
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from finmodel.web import atlas as A, glyphs as G, tokens as T  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print("  [%s] %s%s" % ("OK" if cond else "FAIL", name,
                           (" — " + detail) if detail else ""))
    if not cond:
        fails.append(name)


def row(sector, year, revenue, fcf) -> dict:
    return {"sector": sector, "fiscal_year": year,
            "revenue": revenue, "fcf": fcf}


print("=" * 64)
print("  SECTOR AGGREGATION (web/atlas.sector_series)")
print("=" * 64)

# Nine filers a year for three years, margins fixed by construction so the
# median is arithmetic that can be checked by hand.
#
#   FY2023 margins: 0.01 .. 0.09   -> median 0.05   (the 5th of 9)
#   FY2024 margins: 0.02 .. 0.10   -> median 0.06
#   FY2025 margins: 0.10 .. 0.90   -> median 0.50
#
# The last year is deliberately skewed: its MEAN is 0.50 as well, so a
# fourth year is added below where the two genuinely differ.
rows = []
for i in range(1, 10):
    rows.append(row("Alpha", 2023, 1000.0, 10.0 * i))        # i/100
    rows.append(row("Alpha", 2024, 1000.0, 10.0 * i + 10))   # (i+1)/100
    rows.append(row("Alpha", 2025, 1000.0, 100.0 * i))       # i/10

series = A.sector_series(rows, min_filers=8, window=5, min_years=3)
check("one sector in, one series out", len(series) == 1)
s = series[0]
check("years in filing order", s.years == [2023, 2024, 2025], str(s.years))
check("median FY2023 = 0.05", abs(s.values[0] - 0.05) < 1e-12,
      "%.6f" % s.values[0])
check("median FY2024 = 0.06", abs(s.values[1] - 0.06) < 1e-12,
      "%.6f" % s.values[1])
check("median FY2025 = 0.50", abs(s.values[2] - 0.50) < 1e-12,
      "%.6f" % s.values[2])
check("filer count per year is carried", s.filers == [9, 9, 9], str(s.filers))
check("current is the latest value", abs(s.current - 0.50) < 1e-12)
check("change is latest minus previous", abs(s.change - 0.44) < 1e-12,
      "%.6f" % s.change)
check("span reads as fiscal years", s.span == "FY23–FY25", s.span)

# The median is not the mean, and a skewed year is where it matters. Eight
# filers at 1% and one at 90%: median 1%, mean 10.9%.
skew = ([row("Skew", 2023, 100.0, 1.0)] * 8
        + [row("Skew", 2023, 100.0, 90.0)]
        + [row("Skew", 2024, 100.0, 2.0)] * 9
        + [row("Skew", 2025, 100.0, 3.0)] * 9)
sk = A.sector_series(skew, min_filers=8, min_years=3)[0]
check("one outlier does not move the median",
      abs(sk.values[0] - 0.01) < 1e-12, "%.4f (mean would be 0.109)"
      % sk.values[0])

print()
print("=" * 64)
print("  THE %d-FILER FLOOR" % A.MIN_FILERS)
print("=" * 64)

# A fourth year with seven filers: one below the floor, and the live
# failure this reproduces — most of the index has not filed FY2026 yet.
thin = list(rows) + [row("Alpha", 2026, 1000.0, 900.0) for _ in range(7)]
t = A.sector_series(thin, min_filers=8, min_years=3)[0]
check("a year under the floor is excluded", 2026 not in t.years, str(t.years))
check("the excluded year does not become the current value",
      abs(t.current - 0.50) < 1e-12, "%.4f" % t.current)

thin8 = list(rows) + [row("Alpha", 2026, 1000.0, 900.0) for _ in range(8)]
t8 = A.sector_series(thin8, min_filers=8, min_years=3)[0]
check("exactly at the floor is included", t8.years[-1] == 2026, str(t8.years))
check("and brings its own filer count", t8.filers[-1] == 8, str(t8.filers))

# Floor applied per YEAR, not per sector: a sector with enough filers
# overall but too few in a given year loses that year only.
check("the floor is per year, not per sector",
      t.years == [2023, 2024, 2025] and len(t.values) == 3)

# Fewer than MIN_YEARS included years and the card is not drawn at all.
short = [row("Short", 2024, 100.0, 5.0) for _ in range(9)] + \
        [row("Short", 2025, 100.0, 6.0) for _ in range(9)]
check("a sector with two usable years draws no card",
      A.sector_series(short, min_filers=8, min_years=3) == [])

# Window: only the last five included years.
long_rows = []
for year in range(2015, 2026):
    long_rows += [row("Long", year, 100.0, 5.0) for _ in range(9)]
lg = A.sector_series(long_rows, min_filers=8, window=5, min_years=3)[0]
check("the window keeps the last five years",
      lg.years == [2021, 2022, 2023, 2024, 2025], str(lg.years))

print()
print("=" * 64)
print("  MISSING AND UNDEFINED INPUTS")
print("=" * 64)

# A margin on a non-positive denominator is undefined, not extreme — the
# rule valuation._d already applies to a P/E on negative earnings.
dirty = list(rows)
dirty += [row("Alpha", 2025, 0.0, 50.0),        # zero revenue
          row("Alpha", 2025, -100.0, 50.0),     # negative revenue
          row("Alpha", 2025, 1000.0, None),     # missing fcf
          row("Alpha", 2025, 1000.0, float("nan")),   # NaN fcf
          row("Alpha", 2025, float("nan"), 50.0),     # NaN revenue
          row(None, 2025, 1000.0, 50.0),        # no sector
          row("Alpha", None, 1000.0, 50.0)]     # no year
d = A.sector_series(dirty, min_filers=8, min_years=3)[0]
check("undefined rows are dropped, not counted", d.filers[-1] == 9,
      "%d filers" % d.filers[-1])
check("and the median is unchanged by them",
      abs(d.values[-1] - 0.50) < 1e-12, "%.6f" % d.values[-1])
check("no NaN reaches a value",
      all(v == v for sr in A.sector_series(dirty) for v in sr.values))

# The glyph itself: a NaN or a short series must produce the empty mark,
# never a number and never a zero-length bar that reads as a real low value.
check("a NaN series renders the empty mark, not a number",
      G.area_spark([float("nan"), float("nan")]) == G.NA)
check("a one-point series renders the empty mark",
      G.area_spark([0.4]) == G.NA)
check("an empty series renders the empty mark", G.area_spark([]) == G.NA)
check("the empty mark carries no digits",
      not re.search(r"\d", re.sub(r"<[^>]*>", "", G.NA)))
mixed = G.area_spark([0.1, float("nan"), 0.3])
check("a NaN inside a series does not emit 'nan' into the DOM",
      "nan" not in mixed.lower(), mixed[:60])

print()
print("=" * 64)
print("  ZERO BASELINE")
print("=" * 64)

check("an all-positive series draws no zero rule",
      "gl-zero" not in G.area_spark([0.1, 0.2, 0.3]))
check("a crossing series draws one",
      G.area_spark([-0.05, 0.02, 0.08]).count("gl-zero") == 1)
# The case the live data actually has: persistently negative, never
# crossing. Scaling such a series to its own min and max draws the same
# shape as a healthy one, which is why zero has to enter the frame.
util = G.area_spark([-0.093, -0.138, -0.124, -0.096, -0.094])
check("a persistently negative series draws one too",
      util.count("gl-zero") == 1)
check("the fill hangs from the rule, not from the frame",
      '<polygon points="0,3.0' in util, util[util.find("<polygon"):][:40])

print()
print("=" * 64)
print("  SUMMARY STATEMENTS")
print("=" * 64)

live = A.sector_series(
    [row("Information Technology", y, 100.0, v) for y in (2023, 2024, 2025)
     for v in ([20 + (y - 2023)] * 9)]
    + [row("Utilities", y, 100.0, v) for y in (2023, 2024, 2025)
       for v in ([-9 - (y - 2023)] * 9)]
    + [row("Energy", y, 100.0, v) for y in (2023, 2024, 2025)
       for v in ([15 - 3 * (y - 2023)] * 9)],
    min_filers=8, min_years=3)
stmts = A.summary_statements(live)
check("three or four statements are generated", 3 <= len(stmts) <= 4,
      "%d" % len(stmts))
blob = " ".join(s.headline + " " + s.body for s in stmts)
check("every statement carries a number",
      all(re.search(r"\d", s.body) for s in stmts))
check("the filer count travels with the number",
      all("filer" in s.body for s in stmts))
check("sectors are not repeated across statements",
      len({s.headline.split()[0] for s in stmts}) == len(stmts))
check("the negative sector is reported", "Utilities" in blob)

# The rule that keeps research.py free of a verdict applies to this slot
# too, and this slot is the one most likely to drift into one.
VERDICT = ["buy", "sell", "hold", "attractive", "expensive", "cheap",
           "overvalued", "undervalued", "outperform", "underperform",
           "recommend", "should own", "avoid", "opportunity", "bargain",
           "strong buy", "upside", "downside risk"]
hit = [w for w in VERDICT if w in blob.lower()]
check("no statement issues a verdict", not hit, "found: %s" % hit)

# And the markup around them.
html = A.atlas_html(live)
check("the strip renders one card per sector", html.count('class="ix"') == 3)
check("each card carries an area sparkline",
      html.count("gl-area") == 3)
strip = A.strip_html(live)
check("each card shows its span and filer count",
      strip.count("filers") == 3 and strip.count("FY23–FY25") == 3,
      "%d spans, %d counts" % (strip.count("FY23–FY25"),
                               strip.count("filers")))
check("the panel says it makes no recommendation",
      "no recommendation" in html)
check("an empty series renders nothing at all, not an empty frame",
      A.atlas_html([]) == "")
check("cards are ordered by current value, descending",
      [s.sector for s in live][0] == "Information Technology"
      and [s.sector for s in live][-1] == "Utilities",
      str([s.sector for s in live]))

# No price-derived field can reach this page: nothing here reads one.
# Word boundaries, because "pe" is a substring of preserveAspectRatio and a
# naive check passes for the wrong reason.
PRICED = r"\b(market_cap|enterprise_value|pe|pb|ps|peg|ev_ebitda|ev_sales|" \
         r"price|beta|dividend_yield|fcf_yield|forward_pe|market cap)\b"
_hits = sorted(set(m.group(0) for m in re.finditer(PRICED, html, re.I)))
check("no price-derived field appears in the markup", not _hits,
      "found: %s" % _hits)

print()
print("=" * 64)
print("  AGAINST THE DATABASE (round trip through store.Database)")
print("=" * 64)

from finmodel.web.seed import seed  # noqa: E402
from finmodel.web.store import Database  # noqa: E402

tmp = tempfile.mkdtemp(prefix="finmodel_atlas_")
db = Database("sqlite:///%s/t.db" % tmp)
db.init_schema()
seed(db, n_per_sector=12, verbose=False)

db_rows = db.sector_fcf_rows()
check("the query returns rows", len(db_rows) > 50, "%d rows" % len(db_rows))
check("it returns exactly the four fields the aggregator needs",
      set(db_rows[0]) == {"sector", "fiscal_year", "revenue", "fcf"},
      str(sorted(db_rows[0])))
check("no non-positive revenue survives the query",
      all((r["revenue"] or 0) > 0 for r in db_rows))
db_series = A.sector_series(db_rows)
check("seeded data produces cards", len(db_series) > 0,
      "%d sectors" % len(db_series))
check("from_database agrees with the two steps",
      [s.sector for s in A.from_database(db)] == [s.sector for s in db_series])


class _Broken:
    def sector_fcf_rows(self):
        raise RuntimeError("history table is on fire")


# The strip is decoration over a screener whose numbers stand on their own.
check("a failing read costs the strip, not the page",
      A.from_database(_Broken()) == [])
db.close()

print()
print("=" * 64)
print("  DARK IS THE DEFAULT")
print("=" * 64)

check("tokens declares dark as the default", T.DEFAULT_DARK is True)
check("the dark background is near-black",
      max(int(T.DARK["bg"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) <= 24,
      T.DARK["bg"])
check("the light palette is still there and still white",
      T.LIGHT["bg"] == "#ffffff")
check("css_vars carries color-scheme so the chrome follows",
      "color-scheme:dark;" in T.css_vars(True)
      and "color-scheme:light;" in T.css_vars(False))

# The glyph fills were calibrated on white. On black the same opacity is
# the background, so each palette carries its own and glyphs.py reads them.
for key in ("fill_op", "track_op", "l1_op", "off_op", "tick_op"):
    check("%s is heavier in dark than in light" % key,
          float(T.DARK[key]) > float(T.LIGHT[key]),
          "%s vs %s" % (T.DARK[key], T.LIGHT[key]))
check("glyph CSS reads the fill opacity as a property",
      "var(--fill-op" in G.CSS and "opacity:.10" not in G.CSS)
check("and still has a light-mode fallback for surfaces that define none",
      "var(--fill-op,.10)" in G.CSS)

# Direction colours have to survive the flip. Luminance against the page,
# and hue distance from each other (red-green deficiency is why these are
# teal and orange rather than green and red in the first place).
def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(h):
    def ch(c):
        c /= 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


for name in ("up", "down", "warn", "ink", "accent"):
    c = _contrast(T.DARK[name], T.DARK["bg"])
    check("dark %s reads against the page (%.1f:1)" % (name, c), c >= 4.5,
          T.DARK[name])
check("dark up/down stay far apart in hue",
      abs(_rgb(T.DARK["up"])[0] - _rgb(T.DARK["down"])[0]) > 100
      and abs(_rgb(T.DARK["up"])[2] - _rgb(T.DARK["down"])[2]) > 50,
      "%s vs %s" % (T.DARK["up"], T.DARK["down"]))
# Greyscale separation: the marks must survive a monochrome print too.
check("dark up/down separate in greyscale as well",
      abs(_lum(T.DARK["up"]) - _lum(T.DARK["down"])) > 0.05,
      "%.3f vs %.3f" % (_lum(T.DARK["up"]), _lum(T.DARK["down"])))
# A hairline on black is a step UP in luminance; reusing the light value
# would make it vanish.
check("the dark hairline is lighter than the page it sits on",
      _lum(T.DARK["line"]) > _lum(T.DARK["bg"]),
      "%s on %s" % (T.DARK["line"], T.DARK["bg"]))
check("the dark hover is between the page and the hairline",
      _lum(T.DARK["bg"]) < _lum(T.DARK["hover"]) < _lum(T.DARK["line"]))

# The static page: dark on the bare :root, light behind a query.
import build_site as _bs  # noqa: E402

_tpl = _bs.TEMPLATE
_dark_at = _tpl.index(":root{__DARK__}")
_light_at = _tpl.index("prefers-color-scheme:light")
check("the static page's unqualified :root is the dark palette",
      _dark_at < _light_at)
check("light remains reachable by preference and by toggle",
      'prefers-color-scheme:light' in _tpl
      and ':root[data-theme="light"]{__LIGHT__}' in _tpl)
check("the toggle's first press leaves the default rather than re-asserting it",
      "now === 'light' ? 'dark' : 'light'" in _tpl)

# Streamlit chrome: TOML cannot import the palette, so the copy is checked.
_cfg = (ROOT / ".streamlit" / "config.toml").read_text()


def _toml(key):
    m = re.search(r'^%s\s*=\s*"([^"]+)"' % key, _cfg, re.M)
    return m.group(1) if m else None


check("streamlit's base theme is dark", _toml("base") == "dark")
for key, token in (("backgroundColor", "bg"),
                   ("secondaryBackgroundColor", "panel"),
                   ("textColor", "ink"),
                   ("primaryColor", "accent")):
    check("config.toml %s still matches tokens.DARK[%r]" % (key, token),
          _toml(key) == T.DARK[token],
          "%s vs %s" % (_toml(key), T.DARK[token]))

print()
if fails:
    print("FAILURES (%d): %s" % (len(fails), fails))
    sys.exit(1)
print("test_atlas: all checks passed")
