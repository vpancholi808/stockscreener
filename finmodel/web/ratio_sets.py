"""Ratio sets: which columns the screener shows, and what it sorts by.

A screener with one fixed column set answers one question. The sets here
let a reader ask a different one — how profitable, how levered, how it
converts cash — without leaving the table, and each set brings its own
sort so the first row is the one the question was about.

Defined once and used by BOTH surfaces, the way COLUMNS in rail.py is:
`views/screener.py` renders the table server-side and `build_site.py`
injects `spec_json()` into the static page's own renderer. Two renderers
exist because only the browser can re-sort a table it already has; what
must not differ is WHICH columns a set contains, which is why neither
restates them.

A SMALLER NUMBER IS SOMETIMES THE BETTER READING
------------------------------------------------
`lower=True` on a column flips the SORT, and nothing else. It does not
flip a colour: colour on this page marks direction (a number rose, a
number fell) and overloading it with judgement is the thing research.py
refuses to do. Accruals, debt/equity, net debt/EBITDA, the Beneish score
and every valuation multiple carry it.

A MISSING VALUE SORTS LAST
--------------------------
Never as zero. A company with no interest coverage recorded is not the
most fragile company in the index, and sorting ascending on a column
where SQLite puts NULL first would put every one of them at the top.
`Database.screen` orders on `(col IS NULL)` first for that reason, on
both backends.

VALUATION IS EMPTY, AND SAYS SO
-------------------------------
Every column in that set lives in `market_data`, which models all of them
and holds zero rows. A wall of blank cells reads as "no company in the
S&P 500 has a P/E", so the set carries a note saying what is actually
missing. The option is not hidden and not disabled: what the dataset
cannot answer is as much a fact about it as what it can.
"""
from __future__ import annotations

import html
import json
from typing import Any, Callable, Optional, Sequence

from . import glyphs as G, tokens as T


def _pct(v, d=1) -> str:
    n = _num(v)
    return "" if n is None else ("%.*f%%" % (d, 100 * n)).replace("-", "−")


def _x(v, d=2) -> str:
    n = _num(v)
    return "" if n is None else ("%.*f×" % (d, n)).replace("-", "−")


def _num(v) -> Optional[float]:
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _n1(v) -> str:
    n = _num(v)
    return "" if n is None else ("%.1f" % n).replace("-", "−")


def _p9(v) -> str:
    n = _num(v)
    return "" if n is None else "%d / 9" % int(n)


def _pctl(v) -> str:
    n = _num(v)
    return "" if n is None else "%d" % round(100 * n)


# (label, formatter, lower-is-better, signed). `signed` marks a reading
# whose SIGN is the information — a growth rate — and which therefore
# takes a direction colour; a level does not, because a level has no
# direction.
META: dict[str, tuple[str, Callable[[Any], str], bool, bool]] = {
    "gross_margin": ("Gross", _pct, False, False),
    "operating_margin": ("Op margin", _pct, False, False),
    "net_margin": ("Net margin", _pct, False, False),
    "roe": ("ROE", _pct, False, False),
    "roic": ("ROIC", _pct, False, False),
    "fcf_margin": ("FCF margin", _pct, False, False),
    "cash_conversion": ("Cash conv.", _x, False, False),
    "accruals": ("Accruals", _pct, True, False),
    "debt_to_equity": ("D/E", _x, True, False),
    "net_debt_to_ebitda": ("Net debt/EBITDA", _x, True, False),
    "interest_coverage": ("Int. cover", _x, False, False),
    "current_ratio": ("Current", _x, False, False),
    "revenue_growth": ("Rev growth", _pct, False, True),
    "sector_percentile": ("Pctl", _pctl, False, False),
    "piotroski": ("Piotroski", _p9, False, False),
    "altman": ("Altman Z", _n1, False, False),
    "beneish": ("Beneish M", _n1, True, False),
    "pe": ("P/E", _x, True, False),
    "forward_pe": ("Fwd P/E", _x, True, False),
    "pb": ("P/B", _x, True, False),
    "ev_ebitda": ("EV/EBITDA", _x, True, False),
    "peg": ("PEG", _x, True, False),
}

# `overview` keeps the glyph columns the screener already draws — the
# sparklines, margin bullets and threshold marks are the reason that table
# is not a dataframe — so its `cols` are the readings a numeric renderer
# would show and `glyphs` says to draw the rich version instead.
SETS: dict[str, dict] = {
    "overview": {
        "label": "Overview", "sort": "sector_percentile", "glyphs": True,
        "cols": ("operating_margin", "fcf_margin", "roic", "revenue_growth",
                 "sector_percentile")},
    "profitability": {
        "label": "Profitability", "sort": "roic",
        "cols": ("gross_margin", "operating_margin", "net_margin", "roe",
                 "roic")},
    "cashflow": {
        "label": "Cash flow", "sort": "fcf_margin",
        "cols": ("fcf_margin", "cash_conversion", "accruals")},
    "leverage": {
        "label": "Leverage & liquidity", "sort": "net_debt_to_ebitda",
        "cols": ("debt_to_equity", "net_debt_to_ebitda", "interest_coverage",
                 "current_ratio")},
    "growth": {
        "label": "Growth", "sort": "revenue_growth",
        "cols": ("revenue_growth",)},
    "forensics": {
        "label": "Forensic scores", "sort": "piotroski",
        "cols": ("piotroski", "altman", "beneish")},
    # Sorting by `pe` is not available: the column is not on `companies`
    # and `Database.screen` only orders by what it can reach. The set falls
    # back to the sector rank, which is what the note below is about.
    "valuation": {
        "label": "Valuation", "sort": "sector_percentile", "priced": True,
        "cols": ("pe", "forward_pe", "pb", "ev_ebitda", "peg")},
}

KEYS = tuple(SETS)
DEFAULT = "overview"

LABELS = {k: v["label"] for k, v in SETS.items()}

VALUATION_NOTE = (
    "Valuation ratios need a share price. market_data models every column "
    "in this set and holds 0 rows, so none of them can be computed yet — "
    "and these are the fields withheld on the public site unless "
    "SERVE_MARKET_DATA is on. The set is left selectable because what this "
    "dataset cannot answer is as much a fact about it as what it can."
)


def get(key: str) -> dict:
    return SETS.get(key) or SETS[DEFAULT]


def columns(key: str) -> tuple:
    return tuple(get(key)["cols"])


def sort_key(key: str) -> str:
    return get(key)["sort"]


def descending(key: str) -> bool:
    """Sort direction for a set: ascending where smaller is better."""
    return not lower(sort_key(key))


def lower(col: str) -> bool:
    return bool(META.get(col, ("", _n1, False, False))[2])


def label(col: str) -> str:
    return META.get(col, (col, _n1, False, False))[0]


def is_priced(key: str) -> bool:
    return bool(get(key).get("priced"))


def uses_glyphs(key: str) -> bool:
    return bool(get(key).get("glyphs"))


def format_cell(col: str, value: Any) -> tuple[str, str]:
    """(text, css class) for one reading. An absent one is an EMPTY cell."""
    _lab, fmt, _low, signed = META.get(col, (col, _n1, False, False))
    text = fmt(value)
    if signed:
        n = _num(value)
        if n is not None:
            return text, "n " + ("up" if n >= 0 else "down")
    return text, "n"


def sort_rows(rows: Sequence[dict], key: str) -> list[dict]:
    """Sort in Python where the SQL could not, with missing last.

    Used for the valuation set and anywhere the sort column is not on
    `companies`. `(value is None, value)` puts every absent reading after
    every present one in both directions, which is the rule the SQL path
    follows too.
    """
    col = sort_key(key)
    desc = descending(key)
    def k(r):
        v = _num(r.get(col))
        return (v is None, -(v or 0.0) if desc else (v or 0.0))
    return sorted(rows, key=k)


# --------------------------------------------------------------------- markup
def header_html(key: str) -> str:
    return "".join('<th class="n">%s</th>' % html.escape(label(c))
                   for c in columns(key))


def cells_html(key: str, row: dict) -> str:
    out = ""
    for c in columns(key):
        text, cls = format_cell(c, row.get(c))
        out += '<td class="%s">%s</td>' % (cls, text)
    return out


def has_any(key: str, rows: Sequence[dict]) -> bool:
    cols = columns(key)
    return any(_num(r.get(c)) is not None for r in rows for c in cols)


def note_for(key: str, rows: Sequence[dict] = ()) -> str:
    """The one-line explanation a set owes the reader, or "".

    An empty column set is not the same thing as an empty result, and
    neither is the same as a licence gate. Only the first is a fact about
    the companies.
    """
    if is_priced(key):
        return VALUATION_NOTE
    if rows and not has_any(key, rows):
        return ("Every column in this set is empty for the matching "
                "companies. That is a gap in the loaded dataset, not a "
                "reading of zero.")
    return ""


def spec_json() -> str:
    """The sets and the per-column metadata, for the static page's renderer.

    Formatters cannot cross into JavaScript, so each column ships the NAME
    of a format — the static page holds one function per name. The set
    membership and the `lower` flags, which are the parts that could
    silently diverge, come from here.
    """
    fmt_name = {_pct: "pct", _x: "x", _n1: "n1", _p9: "p9", _pctl: "pctl"}
    meta = {k: {"l": lab, "f": fmt_name.get(f, "n1"), "lower": low,
                "signed": sgn}
            for k, (lab, f, low, sgn) in META.items()}
    sets = {k: {"l": v["label"], "sort": v["sort"], "cols": list(v["cols"]),
                "priced": bool(v.get("priced")),
                "glyphs": bool(v.get("glyphs"))}
            for k, v in SETS.items()}
    return json.dumps({"sets": sets, "meta": meta,
                       "note": VALUATION_NOTE, "default": DEFAULT},
                      separators=(",", ":"))


CSS = """
.rs-note{border:1px solid var(--warn);border-radius:8px;padding:10px 14px;
  font-size:11.5px;color:var(--warn);margin:0 0 12px;line-height:1.6;
  background:var(--down-soft);opacity:.95}
"""
