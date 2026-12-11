"""Ratio coverage: which ratios this dataset can actually compute, and why not.

The company page shows a grid of eight categories, each with a segmented
bar and an "N of 10" count. The counts are COMPUTED, never written down.
That is the whole point of the panel: a reader looking at eight ratio
categories has no way to tell which of them the page is silently unable to
answer, and a hardcoded number would be wrong the first time the schema
changed.

WHAT THE AUDIT FOUND
--------------------
`data/concepts.py` extracts 35 line items — 13 income statement, 15 balance
sheet, 7 cash flow — and `financial_history` stores eleven of them plus two
keys. Everything else is parsed, used once to compute the summary row in
`companies`, and dropped at the database boundary:

    cash, short_term_investments, receivables, inventory, current_assets,
    current_liabilities, payables, short_term_debt, long_term_debt,
    total_liabilities, retained_earnings, goodwill, ppe_net, cogs,
    rd_expense, sga_expense, operating_expenses, interest_expense,
    pretax_income, income_tax, eps_diluted, shares_diluted,
    investing_cash_flow, financing_cash_flow, depreciation_amortization,
    stock_based_comp, dividends_paid

So every liquidity ratio, every working-capital ratio and most of the
efficiency ratios are not blocked by the data being unavailable from SEC —
they are blocked by this project's own schema. A reader is owed that
distinction, which is why a blocked category names its reason rather than
carrying one fixed string: "needs schema" and "needs a price feed" are
different problems with different fixes, and "not filed" is neither.

HOW AVAILABILITY IS DERIVED
---------------------------
From the row, not from a table of answers. `coverage()` is handed the
company row, its filed history and the market row, and asks two questions
of every input a ratio names:

  * is this field a column the schema carries at all?  If not, the ratio is
    blocked by SCHEMA (or by PRICES, for the valuation ratios, whose inputs
    live in the licence-gated `market_data` table).
  * does THIS filer actually carry a number in it?  If not, the ratio is
    blocked by DATA — the column exists and the company did not report it,
    which is a statement about the filer and not about the pipeline.

A field is therefore "in the schema" exactly when the row dict has the key,
null or not, which is what `SELECT *` gives back. Nothing here restates the
DDL, so a migration that adds `current_assets` to `financial_history` moves
the liquidity count on its own.

NO VERDICTS
-----------
Same rule as research.py and the market summary. This panel says what can
be computed, never whether the readings are good.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

# Why a ratio cannot be computed. Ordered by how far upstream the fix is:
# a missing schema column is a migration, a missing price feed is a licence,
# a missing cell is the filer's own disclosure.
SCHEMA = "schema"
PRICES = "prices"
DATA = "data"

REASON_LABEL = {
    SCHEMA: "needs schema",
    PRICES: "needs a price feed",
    DATA: "not filed",
}

# How many ratios each category is scored out of. Every category defines
# exactly this many, so "7 of 10" compares across the grid.
PER_CATEGORY = 10


@dataclass(frozen=True)
class Ratio:
    """One named ratio and the fields it needs to exist.

    `years` is how many filed periods the inputs must appear in: a growth
    rate needs two, a compound rate three, a level one. `priced` marks the
    inputs as living in `market_data`, which is the licence-gated table —
    that is a different blocker from a column this schema never had.
    """

    name: str
    inputs: tuple[str, ...]
    years: int = 1
    priced: bool = False


@dataclass
class CategoryCoverage:
    """One cell of the grid."""

    name: str
    available: int
    total: int
    reason: Optional[str] = None          # SCHEMA / PRICES / DATA, or None
    blocked: list[tuple[str, str]] = field(default_factory=list)

    @property
    def reason_label(self) -> str:
        return REASON_LABEL.get(self.reason or "", "")

    @property
    def detail(self) -> str:
        """Every blocked ratio with its reason, for the cell's tooltip.

        A ratio held back by the licence gate is COUNTED, not named. The
        gate withholds the multiples themselves, and a tooltip that reads
        "Trailing P/E — needs a price feed" has put the vocabulary of the
        withheld layer back on the page; `test_streamlit.py` checks for
        exactly those strings with the flag off.
        """
        named = ["%s — %s" % (n, REASON_LABEL.get(r, r))
                 for n, r in self.blocked if r != PRICES]
        priced = sum(1 for _n, r in self.blocked if r == PRICES)
        if priced:
            named.append("%d %s a price feed"
                         % (priced, "ratio needs" if priced == 1
                            else "ratios need"))
        return "; ".join(named)


def _r(name: str, *inputs: str, years: int = 1, priced: bool = False) -> Ratio:
    return Ratio(name=name, inputs=tuple(inputs), years=years, priced=priced)


# ---------------------------------------------------------------------------
# The definitions, in ONE place. The company page renders them, the static
# site embeds the counts derived from them, and nothing else may restate a
# category's membership.
#
# Field names are the column names the database actually uses, so a field
# that is not a column anywhere is exactly what "needs schema" means.
# ---------------------------------------------------------------------------
CATEGORIES: dict[str, tuple[Ratio, ...]] = {
    "Profitability": (
        _r("Gross margin", "gross_profit", "revenue"),
        _r("Operating margin", "operating_income", "revenue"),
        _r("Net margin", "net_income", "revenue"),
        _r("EBITDA margin", "ebitda", "revenue"),
        _r("Return on equity", "net_income", "total_equity"),
        _r("Return on assets", "net_income", "total_assets"),
        _r("Return on invested capital",
           "operating_income", "total_debt", "total_equity"),
        _r("Free cash flow margin", "fcf", "revenue"),
        _r("R&D intensity", "rd_expense", "revenue"),
        _r("SG&A ratio", "sga_expense", "revenue"),
    ),
    "Leverage": (
        _r("Debt / equity", "total_debt", "total_equity"),
        _r("Debt / assets", "total_debt", "total_assets"),
        _r("Net debt / EBITDA", "net_debt", "ebitda"),
        _r("Net debt / equity", "net_debt", "total_equity"),
        _r("Equity multiplier", "total_assets", "total_equity"),
        _r("Debt / free cash flow", "total_debt", "fcf"),
        _r("Liabilities / assets", "total_liabilities", "total_assets"),
        _r("Long-term debt share", "long_term_debt", "total_debt"),
        _r("Short-term debt share", "short_term_debt", "total_debt"),
        _r("Goodwill / equity", "goodwill", "total_equity"),
    ),
    "Cash flow": (
        _r("Operating cash flow margin", "operating_cash_flow", "revenue"),
        _r("Free cash flow", "operating_cash_flow", "capex"),
        _r("Capital intensity", "capex", "revenue"),
        _r("Cash conversion", "operating_cash_flow", "ebitda"),
        _r("Cash realisation", "fcf", "net_income"),
        _r("Sloan accruals", "net_income", "operating_cash_flow",
           "total_assets"),
        _r("Depreciation / revenue", "depreciation_amortization", "revenue"),
        _r("Stock compensation / revenue", "stock_based_comp", "revenue"),
        _r("Dividends / free cash flow", "dividends_paid", "fcf"),
        _r("Reinvestment rate", "investing_cash_flow", "operating_cash_flow"),
    ),
    "Growth": (
        _r("Revenue growth", "revenue", years=2),
        _r("Gross profit growth", "gross_profit", years=2),
        _r("Operating income growth", "operating_income", years=2),
        _r("Net income growth", "net_income", years=2),
        _r("EBITDA growth", "ebitda", years=2),
        _r("Free cash flow growth", "fcf", years=2),
        _r("Total asset growth", "total_assets", years=2),
        _r("Equity growth", "total_equity", years=2),
        _r("Revenue CAGR", "revenue", years=3),
        _r("Diluted EPS growth", "eps_diluted", years=2),
    ),
    "Liquidity": (
        _r("Current ratio", "current_ratio"),
        _r("Quick ratio", "cash", "short_term_investments", "receivables",
           "current_liabilities"),
        _r("Cash ratio", "cash", "current_liabilities"),
        _r("Working capital", "current_assets", "current_liabilities"),
        _r("Working capital / revenue", "current_assets",
           "current_liabilities", "revenue"),
        _r("Cash / total assets", "cash", "total_assets"),
        _r("Defensive interval", "cash", "receivables", "operating_expenses"),
        _r("Current liabilities / equity", "current_liabilities",
           "total_equity"),
        _r("Inventory / current assets", "inventory", "current_assets"),
        _r("Receivables / current assets", "receivables", "current_assets"),
    ),
    "Efficiency": (
        _r("Asset turnover", "revenue", "total_assets"),
        _r("Equity turnover", "revenue", "total_equity"),
        _r("Fixed asset turnover", "revenue", "ppe_net"),
        _r("Inventory turnover", "cogs", "inventory"),
        _r("Receivables turnover", "revenue", "receivables"),
        _r("Days sales outstanding", "receivables", "revenue"),
        _r("Days inventory outstanding", "inventory", "cogs"),
        _r("Days payable outstanding", "payables", "cogs"),
        _r("Cash conversion cycle", "receivables", "inventory", "payables",
           "cogs", "revenue"),
        _r("Working capital turnover", "revenue", "current_assets",
           "current_liabilities"),
    ),
    "Coverage": (
        _r("Interest coverage", "interest_coverage"),
        _r("Net debt / EBITDA", "net_debt", "ebitda"),
        _r("Debt / EBITDA", "total_debt", "ebitda"),
        _r("Operating cash flow / debt", "operating_cash_flow", "total_debt"),
        _r("Free cash flow / debt", "fcf", "total_debt"),
        _r("EBITDA / interest", "ebitda", "interest_expense"),
        _r("Fixed charge coverage", "operating_income", "interest_expense"),
        _r("Cash / short-term debt", "cash", "short_term_debt"),
        _r("Dividend coverage", "fcf", "dividends_paid"),
        _r("Tax-adjusted interest burden", "pretax_income",
           "interest_expense"),
    ),
    # Every input here is a `market_data` column, so this category reports
    # the licence gate rather than the schema. SEC publishes no price and
    # nothing forward-looking, so none of it can come from a filing.
    "Valuation": (
        _r("Trailing P/E", "pe", priced=True),
        _r("Forward P/E", "forward_pe", priced=True),
        _r("Price / book", "pb", priced=True),
        _r("Price / sales", "ps", priced=True),
        _r("EV / EBITDA", "ev_ebitda", priced=True),
        _r("EV / sales", "ev_sales", priced=True),
        _r("PEG", "peg", priced=True),
        _r("Free cash flow yield", "fcf_yield", priced=True),
        _r("Earnings yield", "earnings_yield", priced=True),
        _r("Dividend yield", "dividend_yield", priced=True),
    ),
}

CATEGORY_NAMES = tuple(CATEGORIES)


def _usable(v: Any) -> bool:
    """A number the page could print. NaN is missing, not zero.

    The rule `glyphs._vals` and `rail._num` already apply: pandas produces
    NaN for every absent cell and `float("nan")` formats without raising,
    so a NaN counted as present would inflate every coverage number on the
    page by exactly the readings a reader cannot see.
    """
    if v is None:
        return False
    if isinstance(v, bool):
        return True
    if isinstance(v, (int, float)):
        return v == v
    return v != ""


def _schema_and_values(company: dict, history: Sequence[dict],
                       market: Optional[dict]) -> tuple[set, dict]:
    """(every column the rows carry, {field: how many years hold a number}).

    The schema set comes from the KEYS of the rows, because `SELECT *`
    returns one key per column whether or not the cell is filled. Nothing
    here parses the DDL — a migration that adds a column makes it appear
    on its own.
    """
    schema: set = set(company or {})
    counts: dict = {}
    for k, v in (company or {}).items():
        if _usable(v):
            counts[k] = max(counts.get(k, 0), 1)
    for row in history or ():
        schema |= set(row)
        for k, v in row.items():
            if _usable(v):
                counts[k] = counts.get(k, 0) + 1 if k not in (company or {}) \
                    else counts.get(k, 0) + 1
    if market:
        schema |= set(market)
        for k, v in market.items():
            if _usable(v):
                counts[k] = max(counts.get(k, 0), 1)
    # `history` and `companies` share names (revenue, ebitda, ...). The
    # company row contributes at most one period, so a field present in
    # both must not count the latest year twice when a growth rate asks
    # for two.
    for k in list(counts):
        in_hist = sum(1 for row in history or () if _usable(row.get(k)))
        if in_hist:
            counts[k] = in_hist
    return schema, counts


def coverage(company: dict, history: Sequence[dict] = (),
             market: Optional[dict] = None,
             serve_market_data: bool = False) -> list[CategoryCoverage]:
    """The eight cells of the grid, computed from this company's own rows.

    Never raises on a short or ragged row: a company with no filed history
    simply reports what the summary row alone can answer.
    """
    company = dict(company or {})
    history = list(history or ())
    schema, counts = _schema_and_values(company, history, market)

    # The licence-gated columns, taken from the market row when there is
    # one. With the gate closed there is no row to read, so the valuation
    # ratios are declared `priced` instead of looked up — the reason is a
    # property of the ratio, not of whether a row happened to arrive.
    out: list[CategoryCoverage] = []
    for name, ratios in CATEGORIES.items():
        got = 0
        blocked: list[tuple[str, str]] = []
        for r in ratios:
            if r.priced and not serve_market_data:
                blocked.append((r.name, PRICES))
                continue
            missing_schema = [f for f in r.inputs if f not in schema]
            if missing_schema:
                blocked.append((r.name, PRICES if r.priced else SCHEMA))
                continue
            if all(counts.get(f, 0) >= r.years for f in r.inputs):
                got += 1
            else:
                blocked.append((r.name, DATA))
        reason = None
        if blocked:
            # The reason a reader is owed is the one that blocks the most
            # of the category; ties go to the furthest upstream fix, which
            # is the order SCHEMA, PRICES, DATA is written in.
            tally = {k: sum(1 for _n, rr in blocked if rr == k)
                     for k in (SCHEMA, PRICES, DATA)}
            reason = max((SCHEMA, PRICES, DATA), key=lambda k: tally[k])
            if not tally[reason]:
                reason = None
        out.append(CategoryCoverage(name=name, available=got,
                                    total=len(ratios), reason=reason,
                                    blocked=blocked))
    return out


# --------------------------------------------------------------------- markup
# Four columns on a wide page, two on a narrow one. Colours are tokens:
# the filled segment is `faint` ink and the empty one the hairline, so the
# bar reads at both themes without a second palette.
CSS = """
.rgrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));
  gap:14px;font-size:13px;line-height:1.45}
.rc-n{font-size:12px;margin-bottom:7px;color:var(--ink)}
.rc-b{display:flex;gap:2px}
.rc-b i{flex:1;height:5px;border-radius:1px;background:var(--hair);
  display:block}
.rc-b i.on{background:var(--faint)}
.rc-c{font-size:10.5px;color:var(--faint);margin-top:6px;
  font-variant-numeric:tabular-nums}
.rc-c b{font-weight:400;color:var(--down);opacity:.85}
@media (max-width:860px){.rgrid{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""


def cell_html(c: CategoryCoverage) -> str:
    """One category: name, segmented bar, count, and the blocker if any.

    The reason is rendered into the markup rather than attached by a CSS
    `::after`, which is how the mock did it: a fixed string in a stylesheet
    cannot say "needs a price feed" for one cell and "needs schema" for the
    next, and would go on saying whichever it was after the schema moved.
    """
    segs = "".join('<i class="on"></i>' if i < c.available else "<i></i>"
                   for i in range(c.total))
    note = ('<b> · %s</b>' % html.escape(c.reason_label)
            if c.reason and not c.available else "")
    title = html.escape(c.detail, quote=True)
    return ('<div class="rc"%s><div class="rc-n">%s</div>'
            '<div class="rc-b">%s</div>'
            '<div class="rc-c">%d of %d%s</div></div>'
            % (' title="%s"' % title if title else "",
               html.escape(c.name), segs, c.available, c.total, note))


def coverage_html(cells: Sequence[CategoryCoverage]) -> str:
    """The grid alone, with no card around it."""
    if not cells:
        return ""
    return '<div class="rgrid">%s</div>' % "".join(cell_html(c) for c in cells)


def panel_html(cells: Sequence[CategoryCoverage], card: bool = True) -> str:
    """The grid inside the page's standard bordered card."""
    grid = coverage_html(cells)
    if not grid:
        return ""
    head = ('<div class="cp-h" role="heading" aria-level="2">'
            '<span>Ratio coverage</span>'
            '<em>what this page can compute today</em></div>')
    if not card:
        return head + grid
    return '<div class="cp">%s%s</div>' % (head, grid)


def compact(cells: Sequence[CategoryCoverage]) -> list[list]:
    """`[[available, reason], ...]` in CATEGORY_NAMES order.

    What the static page embeds. The category names and the denominator
    are constants it already has, so only the two things that vary per
    company are shipped — 497 companies of full markup would be a megabyte
    of duplicated spans.
    """
    return [[c.available, c.reason or ""] for c in cells]
