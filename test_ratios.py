#!/usr/bin/env python3
"""Known-answer checks for ratio coverage (finmodel/web/ratios.py).

The panel's whole claim is that its counts are DERIVED. A test that
restated the numbers would be the hardcoding the panel exists to avoid,
so these checks pin the derivation instead: that a category is scored out
of the same denominator everywhere, that a blocked ratio reports the right
blocker, that the blockers really are what the audit found, and that
filling a column moves the count on its own.

Offline, synthetic, no database.
"""
from __future__ import annotations

import sys

from finmodel.data import concepts as C
from finmodel.web import ratios as R

PASS, FAIL = [], []


def check(label, cond, detail=""):
    (PASS if cond else FAIL).append(label)
    print("  %-4s %s%s" % ("ok" if cond else "FAIL", label,
                           "" if cond or not detail else "  [%s]" % detail))


# The columns `financial_history` actually stores, and the summary row's
# own columns. Written here as the fixture the derivation is measured
# against — ratios.py itself reads them off the rows it is handed.
HISTORY_COLS = ("revenue", "gross_profit", "operating_income", "net_income",
                "ebitda", "operating_cash_flow", "capex", "fcf",
                "total_assets", "total_equity", "total_debt")
COMPANY_COLS = ("revenue", "revenue_growth", "ebitda", "fcf", "net_debt",
                "gross_margin", "operating_margin", "net_margin",
                "fcf_margin", "roe", "roic", "net_debt_to_ebitda",
                "interest_coverage", "current_ratio", "debt_to_equity",
                "cash_conversion", "piotroski", "altman", "beneish",
                "accruals", "shares_diluted")


def company(**over):
    row = {k: 1.0 for k in COMPANY_COLS}
    row.update({"cik": 1, "ticker": "TEST", "fiscal_year": 2026})
    row.update(over)
    return row


def history(years=5, **over):
    out = []
    for i in range(years):
        row = {k: float(i + 1) for k in HISTORY_COLS}
        row.update({"cik": 1, "fiscal_year": 2022 + i})
        row.update(over)
        out.append(row)
    return out


print("=" * 64)
print("  THE CATALOGUE")
print("=" * 64)

check("eight categories", len(R.CATEGORIES) == 8, str(list(R.CATEGORIES)))
for name, ratios in R.CATEGORIES.items():
    check("%s is scored out of %d" % (name, R.PER_CATEGORY),
          len(ratios) == R.PER_CATEGORY, "%d" % len(ratios))
    names = [r.name for r in ratios]
    check("%s names no ratio twice" % name, len(set(names)) == len(names))

check("every ratio declares at least one input",
      all(r.inputs for rs in R.CATEGORIES.values() for r in rs))
check("only the valuation ratios are priced",
      {n for n, rs in R.CATEGORIES.items() if any(r.priced for r in rs)}
      == {"Valuation"})

print()
print("=" * 64)
print("  THE BLOCKERS ARE THE ONES THE AUDIT FOUND")
print("=" * 64)

# concepts.py extracts 35 line items; financial_history keeps eleven.
EXTRACTED = (tuple(C.INCOME_STATEMENT) + tuple(C.BALANCE_SHEET)
             + tuple(C.CASH_FLOW))
check("concepts.py still extracts 35 line items", len(EXTRACTED) == 35,
      "%d" % len(EXTRACTED))
DROPPED = set(EXTRACTED) - set(HISTORY_COLS) - set(COMPANY_COLS)
check("and the schema drops most of them", len(DROPPED) >= 24,
      "%d dropped" % len(DROPPED))

# Every input that is neither a history column, a company column nor a
# market_data column has to be one of those dropped line items. If this
# fails, a ratio is naming a field that exists nowhere and its "needs
# schema" would be a typo rather than a finding.
PRICED = {r.inputs[0] for r in R.CATEGORIES["Valuation"]}
unknown = sorted(
    f for rs in R.CATEGORIES.values() for r in rs for f in r.inputs
    if f not in HISTORY_COLS and f not in COMPANY_COLS and f not in PRICED
    and f not in DROPPED)
check("every blocked input is a real dropped line item", not unknown,
      ", ".join(unknown))

print()
print("=" * 64)
print("  COVERAGE IS DERIVED FROM THE ROW")
print("=" * 64)

cov = {c.name: c for c in R.coverage(company(), history())}

check("liquidity is the current ratio alone",
      cov["Liquidity"].available == 1, "%d" % cov["Liquidity"].available)
check("and says the rest needs schema",
      cov["Liquidity"].reason == R.SCHEMA, str(cov["Liquidity"].reason))
check("valuation is empty with the licence gate closed",
      cov["Valuation"].available == 0)
check("and says it needs a price feed",
      cov["Valuation"].reason == R.PRICES, str(cov["Valuation"].reason))
check("efficiency reaches only the turnover ratios",
      cov["Efficiency"].available == 2, "%d" % cov["Efficiency"].available)
check("profitability loses exactly the two expense-line ratios",
      cov["Profitability"].available == 8,
      "%d" % cov["Profitability"].available)
check("growth has every series but diluted EPS",
      cov["Growth"].available == 9, "%d" % cov["Growth"].available)

# The reason a reader is shown must be the blocker, not a fixed string.
check("a blocked category never reports 'not filed' when the column is absent",
      cov["Liquidity"].reason != R.DATA)

print()
print("=" * 64)
print("  FILLING A COLUMN MOVES THE COUNT, WITHOUT EDITING ratios.py")
print("=" * 64)

# A migration that added the liquidity columns would be invisible to this
# module: it reads the keys off the rows. Simulate one.
migrated = R.coverage(company(),
                      history(current_assets=2.0, current_liabilities=1.0,
                              cash=1.0, receivables=1.0, inventory=1.0,
                              short_term_investments=1.0))
mig = {c.name: c for c in migrated}
check("adding the working-capital columns raises liquidity on its own",
      mig["Liquidity"].available > cov["Liquidity"].available,
      "%d -> %d" % (cov["Liquidity"].available, mig["Liquidity"].available))
check("and raises efficiency too",
      mig["Efficiency"].available > cov["Efficiency"].available)

print()
print("=" * 64)
print("  A NaN IS MISSING, NOT A READING")
print("=" * 64)

nanrow = company(roic=float("nan"))
check("NaN does not count as a value", not R._usable(float("nan")))
check("None does not either", not R._usable(None))
check("zero does", R._usable(0.0))

# A column present in the schema but empty for THIS filer is a statement
# about the filer, so it reports `not filed` and not `needs schema`.
noprofit = R.coverage(company(gross_margin=None),
                      history(gross_profit=None))
np_ = {c.name: c for c in noprofit}
check("a filer that reports no gross profit loses that ratio",
      np_["Profitability"].available < cov["Profitability"].available,
      "%d -> %d" % (cov["Profitability"].available,
                    np_["Profitability"].available))
check("and the reason names the filer, not the schema",
      any(r == R.DATA for _n, r in np_["Profitability"].blocked))

print()
print("=" * 64)
print("  GROWTH NEEDS MORE THAN ONE PERIOD")
print("=" * 64)

one = {c.name: c for c in R.coverage(company(), history(years=1))}
check("a single filed year supports no growth rate",
      one["Growth"].available == 0, "%d" % one["Growth"].available)
two = {c.name: c for c in R.coverage(company(), history(years=2))}
check("two years support the year-on-year rates but not the CAGR",
      two["Growth"].available == 8, "%d" % two["Growth"].available)
check("no history at all does not raise",
      isinstance(R.coverage(company(), []), list))
check("an empty company row does not raise either",
      len(R.coverage({}, [])) == 8)

print()
print("=" * 64)
print("  THE LICENCE GATE REACHES THE TOOLTIP")
print("=" * 64)

# The multiples themselves are withheld with the gate closed, so the cell
# that explains their absence must not spell them out. test_streamlit.py
# greps the rendered page for exactly these strings.
html = R.panel_html(R.coverage(company(), history())).lower()
leaks = [w for w in ("p/e", "ev /", "ev/", "yield", "p/b", "p/s", "peg")
         if w in html]
check("the closed gate leaks no multiple names into the markup", not leaks,
      ", ".join(leaks))
check("but it does say a price feed is what is missing",
      "needs a price feed" in html)

opened = R.coverage(company(), history(),
                    market={k: 1.0 for k in
                            ("pe", "forward_pe", "pb", "ps", "ev_ebitda",
                             "ev_sales", "peg", "fcf_yield",
                             "earnings_yield", "dividend_yield")},
                    serve_market_data=True)
check("the open gate computes every valuation ratio",
      {c.name: c for c in opened}["Valuation"].available == 10,
      "%d" % {c.name: c for c in opened}["Valuation"].available)

print()
print("=" * 64)
print("  MARKUP")
print("=" * 64)

cells = R.coverage(company(), history())
grid = R.coverage_html(cells)
check("one bar per category", grid.count('class="rc-b"') == 8)
check("ten segments in each bar", grid.count("<i") == 8 * R.PER_CATEGORY)
check("the filled count matches the number reported",
      grid.count('class="on"')
      == sum(c.available for c in cells))
check("no NaN reaches the document", "nan" not in grid.lower())
check("the reason is in the markup, not a stylesheet ::after",
      "needs a price feed" in grid and "::after" not in grid)
check("an empty grid renders nothing rather than a frame",
      R.coverage_html([]) == "" and R.panel_html([]) == "")
check("no verdict vocabulary",
      not any(w in grid.lower() for w in
              ("buy", "sell", " hold", "overvalued", "undervalued",
               "attractive", "cheap", "expensive")))
check("compact() is one pair per category, in order",
      [c[0] for c in R.compact(cells)] == [c.available for c in cells])

print()
print("=" * 64)
if FAIL:
    print("  FAILURES (%d): %s" % (len(FAIL), FAIL))
    sys.exit(1)
print("  test_ratios: all %d checks passed" % len(PASS))
