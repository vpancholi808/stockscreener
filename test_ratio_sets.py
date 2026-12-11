#!/usr/bin/env python3
"""Known-answer checks for the screener's ratio sets.

Offline, synthetic, no database. What these pin is the part that would be
invisible if it broke: that both surfaces are offered the SAME sets, that
`lower is better` flips the SORT and not a colour, that a missing reading
sorts last rather than as zero, and that the valuation set says why it is
empty instead of showing a wall of blanks.
"""
from __future__ import annotations

import json
import sys

from finmodel.web import ratio_sets as RS
from finmodel.web.store import SORTABLE

PASS, FAIL = [], []


def check(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print("  %-4s %s%s" % ("ok" if cond else "FAIL", label,
                           "" if cond or not detail else "  [%s]" % detail))


print("=" * 64)
print("  THE SETS")
print("=" * 64)

check("seven sets", len(RS.SETS) == 7, str(list(RS.SETS)))
check("overview is the default", RS.DEFAULT == "overview")
check("every set names at least one column",
      all(RS.columns(k) for k in RS.KEYS))
check("every column has metadata",
      all(c in RS.META for k in RS.KEYS for c in RS.columns(k)),
      ", ".join(sorted({c for k in RS.KEYS for c in RS.columns(k)}
                       - set(RS.META))))

# The sort column has to be one the database will actually order by, or
# the set silently falls back and the first row is about something else.
bad = [k for k in RS.KEYS if RS.sort_key(k) not in SORTABLE]
check("every set sorts by a column the store allows", not bad, ", ".join(bad))

# Only `companies` columns, except the valuation set, which is the whole
# point of the note it carries.
COMPANIES = set(SORTABLE) | {"ebitda", "fcf", "net_debt", "beneish",
                             "accruals", "cash_conversion", "health_score"}
off = {c for k in RS.KEYS if not RS.is_priced(k) for c in RS.columns(k)
       if c not in COMPANIES}
check("the unpriced sets read only from `companies`", not off, ", ".join(off))

print()
print("=" * 64)
print("  LOWER IS BETTER FLIPS THE SORT, NOT THE COLOUR")
print("=" * 64)

for col in ("accruals", "debt_to_equity", "net_debt_to_ebitda", "beneish",
            "pe", "forward_pe", "pb", "ev_ebitda", "peg"):
    check("%s is lower-is-better" % col, RS.lower(col))
for col in ("roic", "roe", "fcf_margin", "interest_coverage",
            "current_ratio", "revenue_growth", "piotroski", "altman"):
    check("%s is not" % col, not RS.lower(col))

check("a leverage set sorts ascending", RS.descending("leverage") is False)
check("a profitability set sorts descending", RS.descending("profitability"))

# The colour channel is untouched by `lower`: it marks direction, and only
# where the sign is the information.
_t, cls = RS.format_cell("net_debt_to_ebitda", -3.0)
check("a lower-is-better reading takes no colour", cls == "n", cls)
_t, cls = RS.format_cell("revenue_growth", -0.08)
check("a fall in a signed column does", cls == "n down", cls)
_t, cls = RS.format_cell("revenue_growth", 0.08)
check("and a rise the other way", cls == "n up", cls)
_t, cls = RS.format_cell("roic", 0.4)
check("a level takes none either way", cls == "n", cls)

print()
print("=" * 64)
print("  A MISSING READING IS AN EMPTY CELL, AND SORTS LAST")
print("=" * 64)

for col in RS.META:
    text, _cls = RS.format_cell(col, None)
    if text != "":
        check("%s renders None as empty" % col, False, repr(text))
check("every column renders None as an empty string",
      all(RS.format_cell(c, None)[0] == "" for c in RS.META))
check("and NaN the same way",
      all(RS.format_cell(c, float("nan"))[0] == "" for c in RS.META))
check("zero is still a reading", RS.format_cell("roic", 0.0)[0] == "0.0%")
check("a negative keeps a real minus sign",
      RS.format_cell("roic", -0.082)[0] == "−8.2%")

rows = [{"ticker": "A", "net_debt_to_ebitda": 2.0},
        {"ticker": "B", "net_debt_to_ebitda": None},
        {"ticker": "C", "net_debt_to_ebitda": -1.0},
        {"ticker": "D", "net_debt_to_ebitda": float("nan")}]
order = [r["ticker"] for r in RS.sort_rows(rows, "leverage")]
check("ascending on a lower-is-better column puts missing last",
      order[:2] == ["C", "A"] and set(order[2:]) == {"B", "D"}, str(order))

rows2 = [{"ticker": "A", "roic": 0.1}, {"ticker": "B", "roic": None},
         {"ticker": "C", "roic": 0.4}]
order2 = [r["ticker"] for r in RS.sort_rows(rows2, "profitability")]
check("descending puts missing last too", order2 == ["C", "A", "B"],
      str(order2))

print()
print("=" * 64)
print("  VALUATION SAYS WHY IT IS EMPTY")
print("=" * 64)

check("the valuation set is marked priced", RS.is_priced("valuation"))
check("and no other set is",
      not any(RS.is_priced(k) for k in RS.KEYS if k != "valuation"))
note = RS.note_for("valuation")
check("it carries a note", bool(note))
check("the note names market_data and the row count",
      "market_data" in note and "0 rows" in note)
check("it names the licence flag", "SERVE_MARKET_DATA" in note)
check("an unpriced set with data carries none",
      RS.note_for("profitability", [{"roic": 0.3}]) == "")
check("an unpriced set with nothing in it says so, and says it is a gap",
      "gap in the loaded dataset"
      in RS.note_for("profitability", [{"roic": None}]))
# Whole words: "market_data ... holds 0 rows" is not a hold rating, and a
# substring test that says it is would be the kind of check that gets
# relaxed later for the wrong reason.
import re  # noqa: E402

_VERDICT = re.compile(
    r"\b(buy|sell|hold|overvalued|undervalued|attractive|cheap|expensive)\b",
    re.I)
_hits = sorted({m.group(0) for k in RS.KEYS
                for m in _VERDICT.finditer(RS.note_for(k) or "")})
check("no verdict vocabulary in any note", not _hits, ", ".join(_hits))

print()
print("=" * 64)
print("  BOTH SURFACES GET THE SAME SETS")
print("=" * 64)

spec = json.loads(RS.spec_json())
check("the injected spec has every set",
      list(spec["sets"]) == list(RS.KEYS), str(list(spec["sets"])))
check("with the same columns",
      all(tuple(spec["sets"][k]["cols"]) == RS.columns(k) for k in RS.KEYS))
check("the same sort column",
      all(spec["sets"][k]["sort"] == RS.sort_key(k) for k in RS.KEYS))
check("the same lower-is-better flags",
      all(spec["meta"][c]["lower"] == RS.lower(c) for c in RS.META))
check("the same labels",
      all(spec["meta"][c]["l"] == RS.label(c) for c in RS.META))
check("every column names a formatter the page implements",
      {m["f"] for m in spec["meta"].values()}
      <= {"pct", "x", "n1", "p9", "pctl"},
      str({m["f"] for m in spec["meta"].values()}))
check("the note travels with it", spec["note"] == RS.VALUATION_NOTE)
check("so does the default", spec["default"] == RS.DEFAULT)
check("only overview asks for the glyph columns",
      [k for k in RS.KEYS if spec["sets"][k]["glyphs"]] == ["overview"])

print()
print("=" * 64)
print("  MARKUP")
print("=" * 64)

head = RS.header_html("leverage")
check("one header per column", head.count("<th") == 4, head)
cells = RS.cells_html("leverage", {"debt_to_equity": 0.5,
                                   "net_debt_to_ebitda": None,
                                   "interest_coverage": 12.0,
                                   "current_ratio": float("nan")})
check("one cell per column", cells.count("<td") == 4)
check("the missing ones are empty, not dashes",
      "—" not in cells and "nan" not in cells.lower()
      and cells.count("></td>") == 2, cells)
check("an unknown set falls back to the default rather than raising",
      RS.columns("no-such-set") == RS.columns(RS.DEFAULT))

print()
print("=" * 64)
if FAIL:
    print("  FAILURES (%d): %s" % (len(FAIL), FAIL))
    sys.exit(1)
print("  test_ratio_sets: all %d checks passed" % len(PASS))
