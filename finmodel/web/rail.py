"""The right rail: Portfolio, Watchlist and Upcoming.

One module produces the rail for BOTH surfaces, the same way atlas.py
produces the sector strip for both: `build_site.py` renders it into the
static page and `views/screener.py` renders it through `ui`. Shipping a
panel on one surface and not the other is a mistake this project has made
twice.

WHERE THE TICKERS LIVE
----------------------
In the viewer's browser, under `localStorage`, behind the three calls
`list / add / remove`. The static site is files on a CDN with no server to
write to, so a database table could only ever be filled by the Streamlit
app and the published site would have no lists at all. The interface is
deliberately narrow so a table can replace the backing store later without
the panels changing.

Consequences this file has to live with, and does:

  * **Every read and write is wrapped.** `localStorage` throws in a private
    window and with site data blocked, and comes back empty after a clear.
    The panels render their empty state in all three cases; a storage
    failure must never be visible as a broken panel.
  * **It is per-browser and per-device.** Nothing syncs, nothing is sent
    anywhere, and nobody else — including whoever built this — can see it.
    `STORAGE_NOTE` says so once, quietly, under the panels. Calling it
    "your portfolio" would imply an account.
  * **Only tickers in the loaded dataset can be added.** An unknown ticker
    is rejected rather than stored, because a stored one that matches
    nothing renders a row of blanks, which looks like missing data rather
    than a typo.

In Streamlit, `localStorage` is not reachable from Python and no
third-party component is being added for it, so `SessionLists` keeps the
same three calls over `st.session_state`. Per session rather than per
browser — it is lost on reload, and the panel says which store it is on.

WEIGHTS, AND WHY THE STORED SHAPE CHANGED
-----------------------------------------
The Portfolio page builds a complete book with weights, and those holdings
have to be able to land here. A list of bare ticker strings cannot carry a
weight, so an entry is now `[TICKER, weight]` and `weight` may be null for
a ticker somebody typed by hand, which has no weight and must not be given
one. A legacy entry that is a plain string reads as exactly that.

What did NOT change is the contract every existing caller uses: `list()`
still returns tickers and nothing else, so the panels, the renderers and
`rows_for` are unaffected by the shape. `weights()` is the new read and
`replace()` the new bulk write — one call, because a built portfolio
arrives as a set and adding it a ticker at a time would hit the cap
part-way through and leave half a book stored.

The Weight column comes from `COLUMNS`, which both renderers are built
from, so it appears on both surfaces or neither. The browser store reads
the pair shape for the same reason: a list written on one surface has to
be readable on the other.

THE PANELS CARRY NO VERDICT
---------------------------
Same rule as research.py and the market summary: these show the filed
figures for companies the reader chose. No ranking of them, no buy, sell or
hold, nothing in an empty state or a tooltip that reads as one.
"""
from __future__ import annotations

import html
import json
from typing import Any, Callable, Iterable, Optional, Sequence

from . import events as E, glyphs as G, tokens as T

# Both lists are short on purpose. This is a rail beside a screener, not a
# portfolio manager; a long list belongs on the Portfolio page.
MAX_TICKERS = 12

PORTFOLIO = "portfolio"
WATCHLIST = "watchlist"

# Storage keys. Namespaced because an artifact-style origin is shared with
# whatever else the page keeps, and `theme` already lives there.
STORAGE_KEYS = {PORTFOLIO: "finmodel.portfolio", WATCHLIST: "finmodel.watchlist"}

STORAGE_NOTE = ("Kept in this browser only — per device, never sent anywhere, "
                "and not visible to anyone else. Clearing site data clears it.")

SESSION_NOTE = ("Kept for this session only — it is not saved to the browser "
                "and is lost on reload. Nothing is sent anywhere.")

# One short line each. These were paragraphs, which in a 316px rail is
# four wrapped lines of prose where the approved layout has one — the
# panel stops reading as a dashboard tile and starts reading as a form.
# The sentence still has to say what to do, because a blank box says
# nothing at all.
# No em dash in either: `test_rail.py` asserts a panel carries none,
# because a dash in a column of numbers reads as a value, and the hidden
# empty state ships inside the same panel as the rows.
EMPTY = {
    PORTFOLIO: "No holdings yet. Add a ticker.",
    WATCHLIST: "Nothing watched yet. Add a ticker.",
}

TITLES = {PORTFOLIO: "Portfolio", WATCHLIST: "Watchlist"}

# Column sets, per the approved layout: FCF margin and ROIC for the
# holdings, FCF margin and revenue growth for the watchlist. Each entry is
# (field, label, kind) and `kind` decides the formatter and whether the
# reading takes direction colour. Growth does; a margin does not, because a
# level is not a direction.
# `_weight` is not a column of `companies`: it is the stored weight, merged
# onto a copy of the company row by `rows_for` on this surface and by
# `railRender` on the other. A hand-typed ticker has no weight and gets an
# empty cell, which is the same rule every other absent reading follows —
# not a zero, which would claim a position of nothing.
WEIGHT_FIELD = "_weight"
COLUMNS = {
    PORTFOLIO: ((WEIGHT_FIELD, "Wt", "pct"), ("fcf_margin", "FCF", "pct"),
                ("roic", "ROIC", "pct")),
    WATCHLIST: (("fcf_margin", "FCF", "pct"), ("revenue_growth", "Rev gr.", "signed")),
}

UPCOMING_TITLE = "Upcoming"
UPCOMING_LABEL = "expected filing windows"

# What the panel says when no provider has anything. The reason matters:
# every row here is derived from a company's own filing history, and the
# existing database predates the two date columns that derivation needs.
UPCOMING_EMPTY = ("No dated events yet: filing windows need the period and "
                  "filing dates this dataset gains on the next worker run.")

UPCOMING_NOTE = ("Windows, not dates: a 10-K is expected within a company's "
                 "own usual lag after its own fiscal year end.")

KIND_LABEL = {E.FILING: "filing", E.EARNINGS: "earnings",
              E.ECONOMIC: "economic"}


# --------------------------------------------------------------------- stores
def normalise(ticker: Any) -> str:
    return str(ticker or "").strip().upper()


def _weight_of(v: Any) -> Optional[float]:
    """A stored weight, or None. NaN is absent, never zero."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def parse_entries(got: Any) -> list[tuple[str, Optional[float]]]:
    """Stored entries -> [(TICKER, weight|None)], tolerating both shapes.

    `[["AAA", 0.12], ["BBB", null]]` is what is written now, and `["AAA",
    "BBB"]` is what an older session or an older browser store holds. Both
    read, because a list already in somebody's browser must not be thrown
    away by a shape change — and a plain string genuinely has no weight,
    so it keeps None rather than being given one.
    """
    out: list[tuple[str, Optional[float]]] = []
    seen: set[str] = set()
    for item in (got or ()):
        if isinstance(item, (list, tuple)):
            ticker = normalise(item[0] if len(item) else "")
            weight = _weight_of(item[1] if len(item) > 1 else None)
        elif isinstance(item, dict):
            ticker = normalise(item.get("ticker"))
            weight = _weight_of(item.get("weight"))
        else:
            ticker, weight = normalise(item), None
        if ticker and ticker not in seen:
            seen.add(ticker)
            out.append((ticker, weight))
    return out


class SessionLists:
    """The `list / add / remove` interface over `st.session_state`.

    The Streamlit half of the storage decision. Same calls as the browser
    store in RAIL_JS, so `rows_html` below serves both and neither panel
    knows which one it is sitting on.

    `known` is the set of tickers in the loaded dataset. An unknown ticker
    is refused, not stored.
    """

    def __init__(self, state: Any, known: Optional[Iterable[str]] = None,
                 max_tickers: int = MAX_TICKERS):
        self.state = state
        self.known = {normalise(t) for t in (known or ())}
        self.max_tickers = max_tickers

    def _key(self, kind: str) -> str:
        return "rail_%s" % kind

    def _entries(self, kind: str) -> list[tuple[str, Optional[float]]]:
        try:
            got = self.state.get(self._key(kind)) or []
        except Exception:
            return []
        return parse_entries(got)

    def _write(self, kind: str,
               entries: Sequence[tuple[str, Optional[float]]]) -> bool:
        try:
            self.state[self._key(kind)] = [[t, w] for t, w in entries]
        except Exception:
            return False
        return True

    def list(self, kind: str) -> list[str]:
        """The tickers, in stored order. The contract every caller uses."""
        return [t for t, _w in self._entries(kind)]

    def weights(self, kind: str) -> dict[str, float]:
        """{TICKER: weight} for the entries that carry one."""
        return {t: w for t, w in self._entries(kind) if w is not None}

    def add(self, kind: str, ticker: str,
            weight: Optional[float] = None) -> bool:
        t = normalise(ticker)
        if not t or (self.known and t not in self.known):
            return False
        current = self._entries(kind)
        if any(t == x for x, _ in current) or len(current) >= self.max_tickers:
            return False
        return self._write(kind, current + [(t, _weight_of(weight))])

    def remove(self, kind: str, ticker: str) -> bool:
        t = normalise(ticker)
        current = self._entries(kind)
        if not any(t == x for x, _ in current):
            return False
        return self._write(kind, [(x, w) for x, w in current if x != t])

    def replace(self, kind: str, items: Iterable) -> dict:
        """Store a whole book at once, REPLACING what was there.

        One call rather than a loop of `add`, because a built portfolio
        arrives as a set: adding it a ticker at a time would refuse every
        name past the cap and leave a truncated book stored under a
        heading that says otherwise, and it would have to clear the
        existing list first to make room, so a failure half-way would lose
        what the reader had typed and store nothing in its place.

        `items` are (ticker, weight) pairs or bare tickers. Unknown
        tickers are dropped, for the reason `add` refuses them. The list
        keeps its `max_tickers` cap — this is a rail beside a screener,
        and the full book is on the page that built it — so the LARGEST
        positions by weight survive and the count that did not is
        returned, never silently discarded.

        Returns {"stored": [...], "unknown": [...], "over_cap": n,
                 "ok": bool}.
        """
        pairs: list[tuple[str, Optional[float]]] = []
        unknown: list[str] = []
        seen: set[str] = set()
        for item in (items or ()):
            if isinstance(item, (list, tuple)):
                t, w = normalise(item[0] if len(item) else ""), \
                    _weight_of(item[1] if len(item) > 1 else None)
            elif isinstance(item, dict):
                t, w = normalise(item.get("ticker")), \
                    _weight_of(item.get("weight"))
            else:
                t, w = normalise(item), None
            if not t or t in seen:
                continue
            seen.add(t)
            if self.known and t not in self.known:
                unknown.append(t)
                continue
            pairs.append((t, w))

        # Largest first, so the cap keeps the positions that matter. A
        # weightless entry sorts last rather than as zero.
        pairs.sort(key=lambda p: (p[1] is None, -(p[1] or 0.0)))
        over = max(0, len(pairs) - self.max_tickers)
        kept = pairs[:self.max_tickers]
        ok = self._write(kind, kept)
        return {"stored": [t for t, _ in kept], "unknown": unknown,
                "over_cap": over, "ok": bool(ok)}


# ----------------------------------------------------------------- formatting
def _num(row: dict, key: str) -> Optional[float]:
    """A usable number, or None. NaN is missing, not zero.

    The same filter `glyphs._vals` applies and for the same reason: pandas
    produces NaN for every absent cell, `float("nan")` formats without
    raising, and "nan%" in a table cell is worse than an empty one.
    """
    v = row.get(key)
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _pct(v: Optional[float]) -> str:
    """A margin as a percentage, or an EMPTY cell.

    Not an em-dash and not a zero: a dash reads as a value in a column of
    numbers, and a zero is a different claim entirely. The row stays
    intact; the cell is blank.
    """
    if v is None:
        return ""
    return ("%.1f%%" % (100 * v)).replace("-", "−")


def _cell(row: dict, key: str, kind: str) -> tuple[str, str]:
    """(text, css class) for one reading."""
    v = _num(row, key)
    text = _pct(v)
    if kind == "signed" and v is not None:
        return text, "n " + ("up" if v >= 0 else "down")
    return text, "n"


# -------------------------------------------------------------------- markup
CSS = """
.rail{display:flex;flex-direction:column;gap:22px;min-width:0}
/* Measured against the approved layout: a 1px hairline, an 11px radius,
   15px above the heading and 6px below the last row, and NO fill — the
   card is a rule drawn on the page ground, not a raised tile. */
.panel{border:1px solid var(--line);border-radius:11px;background:none;
  padding:15px 0 6px;overflow:hidden}
/* The same panel with the card supplied by whatever is holding it. */
.panel.bare{border:0;border-radius:0;background:none;padding:0;
  overflow:visible}
.panel-h{display:flex;justify-content:space-between;align-items:baseline;
  gap:10px;padding:0 16px 11px;font-size:13px;font-weight:650;
  letter-spacing:-.01em;color:var(--ink);line-height:1.4;font-family:inherit}
.panel-h em{font-style:normal;font-size:10px;font-weight:400;
  color:var(--faint);letter-spacing:.04em;text-transform:uppercase}
/* Sized for a 316px rail and narrower: the Streamlit column is about
   280px with the sidebar open, and a panel that overflows is clipped by
   `overflow:hidden` rather than scrolled, which silently cuts the last
   reading off every row. Padding is 9px rather than 14 for that reason,
   and the first column may shrink. */
/* The panel clips its corners, so a table wider than the rail would be
   cut off mid-number with nothing to say so. The wrapper scrolls
   instead: a reading half visible is worse than one you have to reach
   for, because only the second looks wrong. */
[data-table]{overflow-x:auto}
table.rl{width:100%;border-collapse:collapse;color:var(--ink);
  font-variant-numeric:tabular-nums;font-size:12px;table-layout:auto}
table.rl th{font-size:10px;font-weight:500;letter-spacing:.04em;
  text-transform:uppercase;color:var(--faint);padding:0 8px 7px;
  text-align:right;white-space:nowrap;background:none;border:0}
table.rl th.l{text-align:left}
table.rl th.c{text-align:center}
table.rl td{padding:7px 8px;border-top:1px solid var(--line);
  white-space:nowrap;vertical-align:middle}
table.rl tbody tr:hover td{background:var(--hover)}
table.rl .rtk{font-weight:650;font-size:12px;letter-spacing:.01em;width:1%;
  max-width:72px;overflow:hidden;text-overflow:ellipsis}
table.rl .rtk a{color:var(--ink);text-decoration:none}
table.rl .rtk a:hover{text-decoration:underline}
table.rl .c{text-align:center;line-height:0}
table.rl .n{text-align:right}
table.rl .n.up{color:var(--up)}
table.rl .n.down{color:var(--down)}
table.rl .rx{width:1%;padding-left:0;text-align:right}
table.rl .rx button{background:none;border:0;padding:0 2px;cursor:pointer;
  color:var(--faint);font:inherit;font-size:13px;line-height:1}
table.rl .rx button:hover{color:var(--down)}
.rl-empty{padding:2px 16px 10px;color:var(--mute);font-size:12px;
  line-height:1.5}
.rl-add{display:flex;gap:6px;padding:8px 16px;border-top:1px solid var(--hair)}
.rl-add input{flex:1;min-width:0;background:none;color:var(--ink);
  border:1px solid var(--line);border-radius:7px;padding:5px 8px;
  font:inherit;font-size:12px}
.rl-add input::placeholder{color:var(--faint)}
.rl-add button{background:none;color:var(--mute);border:1px solid var(--line);
  border-radius:7px;padding:5px 9px;font:inherit;font-size:12px;cursor:pointer}
.rl-add button:hover{color:var(--ink);border-color:var(--mute)}
.rl-msg{padding:0 16px 8px;font-size:11.5px;color:var(--warn)}
.ev{display:flex;gap:9px;align-items:baseline;padding:7px 16px;
  border-top:1px solid var(--line)}
/* Wide enough for "mid Feb 2028" on one line: wrapping the date column
   breaks the alignment that makes the list scannable, and a two-line
   date beside a one-line label reads as two separate rows. */
.ev-d{font-size:10.5px;color:var(--faint);font-variant-numeric:tabular-nums;
  width:74px;flex:none;white-space:nowrap}
/* Wraps rather than truncating. "ALDP 10-K expec…" tells a reader less
   than two lines do, and the rail is narrow on both surfaces. */
.ev-t{font-size:12px;color:var(--ink);min-width:0;line-height:1.35}
.ev-k{font-size:9px;color:var(--faint);letter-spacing:.04em;
  text-transform:uppercase;margin-left:auto;flex:none}
.rl-note{margin:0;padding:0 2px;color:var(--faint);font-size:11px;
  line-height:1.5}
.atlas-grid{display:grid;grid-template-columns:minmax(0,1fr) 316px;gap:26px;
  align-items:start}
@media (max-width:1100px){
  .atlas-grid{grid-template-columns:minmax(0,1fr)}
}
"""


def row_html(kind: str, row: dict, href_fmt: str = "",
             removable: bool = True) -> str:
    """One list row: ticker, health glyph, one or two readings, remove.

    Rendered from the same column definitions the browser store uses, so
    the two surfaces cannot disagree about what a Watchlist row shows.
    """
    ticker = normalise(row.get("ticker"))
    label = html.escape(ticker)
    if href_fmt:
        label = '<a href="%s">%s</a>' % (
            html.escape(href_fmt.format(t=ticker), quote=True), label)
    cells = ""
    for key, _lab, kindof in COLUMNS[kind]:
        text, cls = _cell(row, key, kindof)
        cells += '<td class="%s">%s</td>' % (cls, text)
    glyph = G.health(row.get("health_passed"), row.get("health_total"),
                     T.band(_num(row, "health_score")))
    # The remove button is drawn only where something can act on it. On the
    # static page that is the browser store; under Streamlit removal is a
    # widget below the panel, and a × here would be a control that does
    # nothing when clicked.
    remove = ('<td class="rx"><button type="button" data-del="%s:%s" '
              'title="Remove %s" aria-label="Remove %s">&times;</button></td>'
              % (kind, ticker, ticker, ticker)) if removable else ""
    return ('<tr><td class="rtk">%s</td><td class="c">%s</td>%s%s</tr>'
            % (label, glyph, cells, remove))


def rows_html(kind: str, rows: Sequence[dict], href_fmt: str = "",
              removable: bool = True) -> str:
    return "".join(row_html(kind, r, href_fmt, removable) for r in rows)


def _head(kind: str, removable: bool = True) -> str:
    """The column labels, with the ticker column's left blank.

    As drawn: the ticker is the row's own label rather than a reading, so
    a header over it is a word where the approved layout has air. It keeps
    a `scope="col"` so the column is still announced as a header column.
    """
    cols = "".join('<th class="n">%s</th>' % html.escape(lab)
                   for _k, lab, _t in COLUMNS[kind])
    return ('<tr><th class="l" scope="col"></th><th class="c">Health</th>'
            '%s%s</tr>' % (cols, "<th></th>" if removable else ""))


def list_panel(kind: str, rows: Sequence[dict] = (), href_fmt: str = "",
               add_form: bool = True, message: str = "",
               removable: bool = True, frame: bool = True) -> str:
    """A Portfolio or Watchlist panel.

    Renders with no rows, which is the normal first state on both surfaces
    and the only state a static page can know at build time: the table and
    the empty note are both present and the client shows whichever applies.
    An empty list gets a sentence saying how to fill it, never a blank box.

    `frame=False` draws the panel's contents with no border of its own,
    for a surface that supplies the card itself — under Streamlit the
    control row has to be real widgets, so the border belongs to a
    container holding the markup AND the widgets rather than to the
    markup, which would otherwise close above them.
    """
    body = rows_html(kind, rows, href_fmt, removable)
    empty_style = "" if not rows else ' style="display:none"'
    table_style = ' style="display:none"' if not rows else ""
    out = ['<div class="panel%s" data-list="%s">'
           % ("" if frame else " bare", kind)]
    out.append('<div class="panel-h" role="heading" aria-level="2">'
               '<span>%s</span><em data-count="%s">%s</em></div>'
               % (TITLES[kind], kind,
                  "%d of %d" % (len(rows), MAX_TICKERS) if rows else ""))
    out.append('<div data-table="%s"%s><table class="rl"><thead>%s</thead>'
               '<tbody data-rows="%s">%s</tbody></table></div>'
               % (kind, table_style, _head(kind, removable), kind, body))
    out.append('<div class="rl-empty" data-empty="%s"%s>%s</div>'
               % (kind, empty_style, html.escape(EMPTY[kind])))
    if message:
        out.append('<div class="rl-msg" data-msg="%s">%s</div>'
                   % (kind, html.escape(message)))
    if add_form:
        out.append(
            '<form class="rl-add" data-add="%s" autocomplete="off">'
            '<input type="text" name="t" maxlength="12" '
            'placeholder="Add a ticker" aria-label="Add a ticker to %s">'
            '<button type="submit">Add</button></form>' % (kind, TITLES[kind]))
    out.append("</div>")
    return "".join(out)


def event_html(ev: E.Event) -> str:
    kind = KIND_LABEL.get(ev.kind, ev.kind)
    return ('<div class="ev"><span class="ev-d">%s</span>'
            '<span class="ev-t">%s</span><span class="ev-k">%s</span></div>'
            % (html.escape(ev.when_label), html.escape(ev.label),
               html.escape(kind)))


def upcoming_panel(evs: Sequence[E.Event] = (),
                   waiting: Sequence[str] = ()) -> str:
    """The Upcoming panel: whatever the providers returned, or why not.

    The rows are `Event`s and nothing here asks where one came from — a
    derived filing window, a government release calendar and a vendor
    earnings date all render the same way, differing only in the kind
    printed beside them. Adding a provider does not touch this function.
    """
    out = ['<div class="panel" data-list="upcoming">',
           '<div class="panel-h" role="heading" aria-level="2">'
           '<span>%s</span><em>%s</em></div>' % (UPCOMING_TITLE,
                                                 UPCOMING_LABEL)]
    if evs:
        out.append("".join(event_html(e) for e in evs))
        out.append('<div class="rl-empty">%s</div>' % html.escape(UPCOMING_NOTE))
    else:
        note = UPCOMING_EMPTY
        if waiting:
            note += " Waiting on: " + " ".join(waiting)
        out.append('<div class="rl-empty" data-empty="upcoming">%s</div>'
                   % html.escape(note))
    out.append("</div>")
    return "".join(out)


def rail_html(upcoming: str = "", rows: Optional[dict] = None,
              href_fmt: str = "", add_form: bool = True,
              note: str = STORAGE_NOTE, messages: Optional[dict] = None) -> str:
    """The whole rail: the two lists, Upcoming, and the storage note.

    `rows` maps a list name to the company rows to draw, for a surface that
    knows them server-side (Streamlit). A static page passes nothing and
    fills the tables in the browser.
    """
    rows = rows or {}
    messages = messages or {}
    parts = [list_panel(kind, rows.get(kind) or (), href_fmt, add_form,
                        messages.get(kind, ""))
             for kind in (PORTFOLIO, WATCHLIST)]
    parts.append(upcoming or upcoming_panel())
    parts.append('<p class="rl-note">%s</p>' % html.escape(note))
    return '<section class="rail">%s</section>' % "".join(parts)


# ------------------------------------------------------- the browser store
# The static site's half of the storage decision: the same three calls,
# over localStorage, with every one of them wrapped. A browser that refuses
# storage renders the empty state and keeps working — the list is simply
# not remembered, which is the honest outcome and not an error to report.
#
# The row markup below mirrors `row_html` above. Two renderers exist
# because only one of them can run on a static page: there is no server to
# ask for the rows of a list that lives in the visitor's browser. The
# column definitions are injected from COLUMNS so the two cannot drift in
# what they show, which is the part that matters.
RAIL_JS = """
const RAIL_KEYS = __KEYS__, RAIL_COLS = __COLS__, RAIL_MAX = __MAX__;
const RAIL_WEIGHT = __WEIGHT__;
// Every read and write is wrapped: localStorage throws in a private window
// and where site data is blocked, and returns null after a clear. All three
// have to look like "no list yet", never like a broken panel.
// An entry is [TICKER, weight] with a null weight for a hand-typed ticker,
// and a bare string for anything written before the weight existed. Both
// read: a list already in somebody's browser must survive the change, and
// a typed ticker genuinely has no weight rather than a weight of zero.
const Lists = {
  entries(kind){
    try {
      const raw = localStorage.getItem(RAIL_KEYS[kind]);
      if (!raw) return [];
      const got = JSON.parse(raw);
      if (!Array.isArray(got)) return [];
      const out = [], seen = new Set();
      for (const item of got){
        const pair = Array.isArray(item) ? item : [item, null];
        const t = String(pair[0] || '').trim().toUpperCase();
        const w = Number(pair[1]);
        if (!t || seen.has(t)) continue;
        seen.add(t);
        out.push([t, Number.isFinite(w) ? w : null]);
      }
      return out;
    } catch (e) { return []; }
  },
  list(kind){ return this.entries(kind).map(e => e[0]); },
  weights(kind){
    const out = {};
    for (const [t, w] of this.entries(kind)) if (w !== null) out[t] = w;
    return out;
  },
  _write(kind, arr){
    try { localStorage.setItem(RAIL_KEYS[kind], JSON.stringify(arr)); return true; }
    catch (e) { return false; }
  },
  add(kind, ticker, weight){
    const t = String(ticker || '').trim().toUpperCase();
    // Only a ticker the page actually has data for. A stored ticker that
    // matches nothing renders a row of blank cells, which reads as missing
    // data rather than as a typo.
    if (!t || !RAIL_KNOWN.has(t)) return 'unknown';
    const cur = this.entries(kind);
    if (cur.some(e => e[0] === t)) return 'duplicate';
    if (cur.length >= RAIL_MAX) return 'full';
    const w = Number(weight);
    cur.push([t, Number.isFinite(w) ? w : null]);
    return this._write(kind, cur) ? 'ok' : 'nostore';
  },
  remove(kind, ticker){
    const t = String(ticker || '').trim().toUpperCase();
    const cur = this.entries(kind).filter(e => e[0] !== t);
    return this._write(kind, cur) ? 'ok' : 'nostore';
  }
};

const RAIL_BY_TICKER = new Map(
  (D.companies || []).map(r => [String(r.ticker || '').toUpperCase(), r]));
const RAIL_KNOWN = new Set(RAIL_BY_TICKER.keys());

function railNum(v){
  if (v === null || v === undefined) return null;
  const f = Number(v);
  return Number.isFinite(f) ? f : null;   // NaN is missing, never zero
}
function railPct(v){
  // An absent reading leaves the cell EMPTY. Not a dash, which reads as a
  // value in a column of numbers, and not a zero, which is a claim.
  const f = railNum(v);
  return f === null ? '' : (f * 100).toFixed(1).replace('-', '\\u2212') + '%';
}
function railRow(kind, r, weight){
  let cells = '';
  // The stored weight is merged onto a COPY: RAIL_BY_TICKER is shared with
  // the table and every other panel on the page.
  r = Object.assign({}, r);
  r[RAIL_WEIGHT] = (weight === undefined ? null : weight);
  for (const [key, , kindof] of RAIL_COLS[kind]){
    const f = railNum(r[key]);
    let cls = 'n';
    if (kindof === 'signed' && f !== null) cls += f >= 0 ? ' up' : ' down';
    cells += '<td class="' + cls + '">' + railPct(r[key]) + '</td>';
  }
  const t = String(r.ticker || '').toUpperCase();
  return '<tr><td class="rtk"><a href="#c/' + encodeURIComponent(t) + '">'
    + esc(t) + '</a></td><td class="c">' + health(r) + '</td>' + cells
    + '<td class="rx"><button type="button" data-del="' + kind + ':' + esc(t)
    + '" title="Remove ' + esc(t) + '" aria-label="Remove ' + esc(t)
    + '">\\u00d7</button></td></tr>';
}
function railRender(kind){
  const panel = document.querySelector('[data-list="' + kind + '"]');
  if (!panel) return;
  // Unknown tickers are dropped at render as well as at add, so a list
  // stored before a company left the dataset cannot draw a blank row.
  const tickers = Lists.list(kind).filter(t => RAIL_BY_TICKER.has(t));
  const wts = Lists.weights(kind);
  const body = panel.querySelector('[data-rows="' + kind + '"]');
  const wrap = panel.querySelector('[data-table="' + kind + '"]');
  const empty = panel.querySelector('[data-empty="' + kind + '"]');
  const count = panel.querySelector('[data-count="' + kind + '"]');
  if (body) body.innerHTML = tickers.map(
    t => railRow(kind, RAIL_BY_TICKER.get(t), wts[t])).join('');
  if (wrap) wrap.style.display = tickers.length ? '' : 'none';
  if (empty) empty.style.display = tickers.length ? 'none' : '';
  if (count) count.textContent = tickers.length
    ? tickers.length + ' of ' + RAIL_MAX : '';
}
function railMessage(kind, text){
  const panel = document.querySelector('[data-list="' + kind + '"]');
  if (!panel) return;
  let el = panel.querySelector('[data-msg="' + kind + '"]');
  if (!el){
    el = document.createElement('div');
    el.className = 'rl-msg';
    el.setAttribute('data-msg', kind);
    const form = panel.querySelector('[data-add="' + kind + '"]');
    panel.insertBefore(el, form);
  }
  el.textContent = text || '';
}
const RAIL_SAYS = {
  unknown: 'Not in this dataset.',
  duplicate: 'Already on the list.',
  full: 'The list is full at ' + RAIL_MAX + '.',
  nostore: 'This browser is not allowing storage, so the list cannot be kept.'
};
document.querySelectorAll('[data-add]').forEach(form => {
  form.addEventListener('submit', ev => {
    ev.preventDefault();
    const kind = form.getAttribute('data-add');
    const input = form.querySelector('input');
    const res = Lists.add(kind, input.value);
    railMessage(kind, res === 'ok' ? '' : (RAIL_SAYS[res] || ''));
    if (res === 'ok' || res === 'duplicate') input.value = '';
    railRender(kind);
  });
});
document.addEventListener('click', ev => {
  const btn = ev.target.closest ? ev.target.closest('[data-del]') : null;
  if (!btn) return;
  const [kind, ticker] = btn.getAttribute('data-del').split(':');
  Lists.remove(kind, ticker);
  railMessage(kind, '');
  railRender(kind);
});
['portfolio', 'watchlist'].forEach(railRender);
"""


def rail_js() -> str:
    """RAIL_JS with the shared constants injected.

    The column definitions come from COLUMNS rather than being restated in
    JavaScript, so the two renderers cannot end up showing different
    columns — the one divergence that would be invisible until someone
    compared the surfaces side by side.
    """
    return (RAIL_JS
            .replace("__KEYS__", json.dumps(STORAGE_KEYS))
            .replace("__COLS__", json.dumps(
                {k: [list(c) for c in v] for k, v in COLUMNS.items()}))
            .replace("__MAX__", str(MAX_TICKERS))
            .replace("__WEIGHT__", json.dumps(WEIGHT_FIELD)))


# -------------------------------------------------------------- data access
def providers_for(rows: Sequence[dict], today=None) -> list:
    """The event providers, in the order a new one would be added to.

    One today. A government release calendar (BLS, BEA, Census, the Fed) is
    public domain and would be appended here with
    `licence=events.PUBLIC_DOMAIN`; a vendor earnings feed with
    `licence=events.VENDOR`, which puts it behind the same
    SERVE_MARKET_DATA gate as the price columns. Neither touches the panel.
    """
    return [E.FilingWindowProvider(rows=list(rows or ()), today=today)]


def upcoming_html(rows: Sequence[dict], limit: int = 7,
                  serve_market_data: bool = False, today=None,
                  gate: Optional[Callable] = None) -> str:
    """Build the Upcoming panel from the providers. Never raises.

    `gate` is the per-row licensing filter; the Streamlit surface passes
    `ui.strip_market_events` so the panel answers to the same
    SERVE_MARKET_DATA flag as the price columns rather than a second one.
    """
    try:
        provs = providers_for(rows, today=today)
        evs = E.collect(provs, limit=limit,
                        serve_market_data=serve_market_data, gate=gate)
        waiting = [] if evs else E.pending(provs, serve_market_data)
        return upcoming_panel(evs, waiting)
    except Exception:
        return upcoming_panel()


def company_index(rows: Iterable[dict]) -> dict:
    """{TICKER: row} over whatever company rows the surface already has."""
    out: dict = {}
    for r in rows or ():
        t = normalise(r.get("ticker"))
        if t:
            out[t] = r
    return out


def rows_for(index: dict, tickers: Sequence[str],
             weights: Optional[dict] = None) -> list[dict]:
    """Company rows for a stored list, skipping tickers the data has lost.

    A ticker that is no longer in the dataset is dropped rather than drawn
    as a row of blanks: a blank row reads as missing data about a company
    rather than as a company that is no longer there.

    With `weights`, the stored weight is merged onto a COPY of each row
    under `WEIGHT_FIELD`. A copy because `index` is the cached company
    index shared with the table and every other panel, and writing a
    per-list field into it would leak this list's weights into them.
    """
    found = [index[t] for t in (normalise(x) for x in tickers) if t in index]
    if not weights:
        return found
    out = []
    for row in found:
        copy = dict(row)
        copy[WEIGHT_FIELD] = weights.get(normalise(row.get("ticker")))
        out.append(copy)
    return out
