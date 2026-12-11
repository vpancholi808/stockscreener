"""Streamlit app suite — renders every page and exercises the interactive paths.

Offline and self-contained, like the other suites: it seeds a throwaway SQLite
database with the generated demo set, then drives the app through Streamlit's
AppTest harness. No network, no SEC, no browser.

What this is actually guarding against, having been caught by hand once each:

  * a page raising on render (an import, a column that is not there, a format
    string applied to the wrong scale)
  * passing the wrong shape into a model function — assess_portfolio takes
    ticker -> weight, and a list of dicts raised AttributeError
  * the SERVE_MARKET_DATA licensing gate leaking price-derived fields
"""
from __future__ import annotations

import os
import sys
import tempfile
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="finmodel_st_")
os.environ["DATABASE_URL"] = "sqlite:///%s/test.db" % _TMP

from streamlit.testing.v1 import AppTest  # noqa: E402

VIEWS = ROOT / "views"
failures: list[str] = []


def fail(msg: str) -> None:
    failures.append(msg)
    print("  FAIL  %s" % msg)


def ok(msg: str) -> None:
    print("  ok    %s" % msg)


def widget(items, label: str):
    """A widget by its LABEL, not its position.

    AppTest returns sidebar widgets after the main body's, so an index into
    `at.text_input` moves the moment the page grows an input anywhere —
    which is exactly what adding the right rail did. The label is what the
    test actually means.
    """
    for w in items:
        if str(w.label).strip().lower() == label.strip().lower():
            return w
    raise AssertionError("no widget labelled %r among %s"
                         % (label, [str(w.label) for w in items]))


def run(path: str, timeout: int = 300, **query) -> AppTest:
    at = AppTest.from_file(str(ROOT / path), default_timeout=timeout)
    for k, v in query.items():
        at.query_params[k] = v
    at.run()
    return at


def check(at: AppTest, label: str) -> bool:
    if at.exception:
        first = at.exception[0]
        detail = (first.value or "").strip().splitlines()
        fail("%s raised: %s" % (label, detail[0] if detail else first))
        for line in (first.stack_trace or [])[-4:]:
            print("        %s" % line.rstrip())
        return False
    return True


def seed_database() -> int:
    from finmodel.web.loader import compute_benchmarks
    from finmodel.web.seed import seed, seed_price_history, seed_prices
    from finmodel.web.store import Database

    db = Database()
    db.init_schema()
    seed(db)
    seed_prices(db)
    # Generated weekly series, so the price-fed panels have something to
    # draw. The sandbox reaches no feed; `export_dataset.py` empties the
    # tables, so nothing generated can reach the committed dataset.
    seed_price_history(db, verbose=False)
    compute_benchmarks(db)
    db.compute_sector_percentiles()
    n = db.stats()["companies"]
    db.close()

    # AppTest runs share a process, so the caches populated while the database
    # was empty survive into the next phase and would report zero companies.
    import finmodel.web.ui as _u
    _u.clear_caches()
    _u.get_db.clear()
    return n


# --------------------------------------------------------------------------
print("\n[1] empty database -> first-run panel")
at = run("streamlit_app.py")
if check(at, "empty-db screener"):
    if not any("Load demo data" in str(b.label) for b in at.button):
        fail("empty database should offer the demo-data button")
    elif not at.warning:
        fail("empty database should warn rather than render empty tables")
    else:
        ok("empty state offers demo data instead of blank tables")

print("\n[2] seed")
count = seed_database()
if count < 100:
    fail("seed loaded only %d companies" % count)
else:
    ok("seeded %d companies" % count)

print("\n[3] every page renders")

# The navigation is DECLARED, not discovered, so what is navigable is a
# fact about app.PAGES and nothing else. Two views are deliberately off
# it and still on disk; both are rendered below, because a page nobody
# can reach from the sidebar still has to work when it is reached by URL
# or put back.
from finmodel.web import app as _app  # noqa: E402

_nav = [url for _p, _t, _i, url, _d in _app.PAGES]
if _nav == ["screener", "company", "portfolio"]:
    ok("the navigation carries exactly screener, company and portfolio")
else:
    fail("navigation is %r, expected screener, company, portfolio" % _nav)
for _gone in ("views/frontier.py", "views/methodology.py"):
    if not (ROOT / _gone).exists():
        fail("%s was deleted; it is off the navigation, not removed" % _gone)
    elif any(p == _gone for p, _t, _i, _u, _d in _app.PAGES):
        fail("%s is back in the navigation" % _gone)
    else:
        ok("%s is off the navigation and still on disk" % _gone)

PAGES = [("streamlit_app.py", "router"),
         ("views/screener.py", "screener"),
         ("views/company.py", "company"),
         ("views/portfolio.py", "portfolio"),
         ("views/frontier.py", "frontier"),
         ("views/methodology.py", "methodology")]
for path, label in PAGES:
    at = run(path)
    if check(at, label):
        ok("%s renders" % label)

print("\n[4] screener filters narrow the result set")


def screener_rows(at):
    """Count <tr> with a ticker cell in the rendered table.

    The screener draws one HTML table rather than a dataframe, because
    sparklines, health segments and sticky sector headers are not things
    st.dataframe can express. Counting markup is therefore the only way
    to see how many companies came back — and it has the side benefit of
    failing if the glyphs stop rendering, which a dataframe row count
    never could.
    """
    body = "".join(str(e.body) for e in at.get("markdown"))
    return body.count("<td class='tk'>"), body


at = run("views/screener.py")
if check(at, "screener"):
    total, body = screener_rows(at)
    if total == 0:
        fail("the screener table rendered no rows")
    else:
        ok("screener renders %d rows as markup" % total)
    # CAVEAT, and it matters: AppTest inspects the string the app HANDS to
    # Streamlit, not what a browser ends up showing. These checks passed
    # while the page rendered no sparklines at all, because st.html
    # sanitises <svg> out — the markup was generated correctly and then
    # discarded downstream, which is invisible from here. st.markdown with
    # unsafe_allow_html keeps SVG, and the only way to know that is to load
    # the running app in a real browser and count the nodes.
    for marker, label in (("gl-health", "health segments"),
                          ("gl-sp", "sparklines"),
                          ("ghead", "sector group headers"),
                          ("atlas-strip", "the sector strip"),
                          ("gl-area", "sector card sparklines"),
                          ("atlas-sum", "the market summary")):
        if marker in body:
            ok("%s present" % label)
        else:
            fail("%s missing from the rendered page" % label)

    # Same strip as the static site, from the same module. The strip is
    # also where a verdict would most naturally creep in, so the page is
    # checked for one here as well as in test_atlas.py.
    cards = body.count('class="ix"')
    if cards >= 5 and cards == body.count("gl gl-area"):
        ok("sector strip draws %d cards, each with an area sparkline" % cards)
    else:
        fail("sector strip drew %d cards and %d sparklines"
             % (cards, body.count("gl gl-area")))
    _verdicts = [w for w in ("attractive", "overvalued", "undervalued",
                             "we recommend", "a buy", "a sell")
                 if w in body.lower()]
    if _verdicts:
        fail("the market summary issued a verdict: %s" % _verdicts)
    else:
        ok("the market summary states evidence and no verdict")

    widget(at.toggle, "Only companies passing the screen").set_value(True).run()
    if check(at, "passing-only toggle"):
        passing, _ = screener_rows(at)
        if passing >= total or passing == 0:
            fail("passing-only gave %d of %d" % (passing, total))
        else:
            ok("passing-only: %d of %d" % (passing, total))

# The renderer must stay st.markdown(unsafe_allow_html=True). st.html
# looks like the more correct call and silently strips every <svg> on the
# page, leaving the table standing with its glyphs gone.
_src = (ROOT / "views" / "screener.py").read_text()
if "unsafe_allow_html=True" in _src and "st.html(_table_html" not in _src:
    ok("the screener renders through st.markdown, which keeps SVG")
else:
    fail("screener must use st.markdown(unsafe_allow_html=True); "
         "st.html sanitises <svg> and the glyphs vanish")

print("\n[4b] the right rail: portfolio, watchlist, upcoming")


def rail_body(at) -> str:
    return "".join(str(e.body) for e in at.get("markdown"))


at = run("views/screener.py")
if check(at, "screener rail"):
    body = rail_body(at)
    for marker, label in (('data-list="portfolio"', "the Portfolio panel"),
                          ('data-list="watchlist"', "the Watchlist panel"),
                          ('data-list="upcoming"', "the Upcoming panel")):
        if marker in body:
            ok("%s renders" % label)
        else:
            fail("%s missing from the rail" % label)

    # Nothing stored yet, so all three must show a sentence rather than an
    # empty box — and Upcoming must say what it is waiting on rather than
    # inventing a row.
    from finmodel.web import rail as _R  # noqa: E402

    if _R.EMPTY[_R.PORTFOLIO][:40] in body and _R.EMPTY[_R.WATCHLIST][:40] in body:
        ok("both lists show an empty state telling the reader how to fill it")
    else:
        fail("a list rendered empty with no empty state")
    if body.count('class="rtk"') == 0:
        ok("no rows are drawn for an empty list")
    else:
        fail("rows appeared with nothing stored")
    if _R.SESSION_NOTE[:30] in body or any(
            _R.SESSION_NOTE[:30] in str(c.value) for c in at.caption):
        ok("the rail says where the list is kept")
    else:
        fail("the rail does not say where the list is kept")

    # An unknown ticker must be refused, not stored: a stored ticker with
    # no data behind it draws a row of blank cells.
    widget(at.text_input, "Add to Portfolio").set_value("ZZZZ").run()
    [b for b in at.button if b.key == "rail_add_portfolio"][0].click().run()
    if check(at, "rail add unknown"):
        body = rail_body(at)
        if "not in this dataset" in body.lower():
            ok("an unknown ticker is refused with a reason")
        else:
            fail("an unknown ticker was not refused")
        if body.count('class="rtk"') == 0:
            ok("and nothing was stored for it")
        else:
            fail("an unknown ticker produced a row")

    # A real one must appear, with its health glyph and its readings.
    from finmodel.web.store import Database as _DB  # noqa: E402
    _known = [r["ticker"] for r in _DB().screen(limit=3)["rows"]]
    widget(at.text_input, "Add to Portfolio").set_value(_known[0]).run()
    [b for b in at.button if b.key == "rail_add_portfolio"][0].click().run()
    if check(at, "rail add known"):
        body = rail_body(at)
        if body.count('class="rtk"') == 1 and _known[0] in body:
            ok("a dataset ticker adds one row (%s)" % _known[0])
        else:
            fail("adding %s drew %d rows"
                 % (_known[0], body.count('class="rtk"')))
        if "gl-health" in body.split('data-rows="portfolio"')[-1][:800]:
            ok("the row carries the health glyph")
        else:
            fail("the row has no health glyph")
        # Removal has to work, or the list is a trap.
        [b for b in at.button if b.key == "rail_del_portfolio"][0].click().run()
        if check(at, "rail remove"):
            if rail_body(at).count('class="rtk"') == 0:
                ok("removing the ticker empties the list again")
            else:
                fail("the ticker survived removal")

print("\n[4c] no-match search")
at = run("views/screener.py")
if check(at, "screener"):
    widget(at.text_input, "Search").set_value("zzzz-no-such-company").run()
    if check(at, "no-match search"):
        if not at.info:
            fail("a search with no matches should show an empty-state message")
        else:
            ok("no-match search shows an empty state")

print("\n[5] portfolio builds under every strategy and risk profile")
from finmodel.portfolio_builder import RISK_PROFILES, STRATEGIES  # noqa: E402

built = 0
for strategy in STRATEGIES:
    for profile in RISK_PROFILES:
        at = run("views/portfolio.py")
        at.selectbox[0].set_value(strategy).run()
        at.selectbox[1].set_value(profile).run()
        [b for b in at.button if "Build portfolio" in str(b.label)][0].click().run()
        if check(at, "build %s/%s" % (strategy, profile)):
            built += 1
if built == len(STRATEGIES) * len(RISK_PROFILES):
    ok("%d strategy x risk-profile combinations build" % built)

print("\n[6] sector cap slider is an integer percent")
at = run("views/portfolio.py")
if check(at, "portfolio"):
    cap = next((s for s in at.slider
                if "Max weight in any one sector" in str(s.label)), None)
    if cap is None:
        fail("sector cap slider missing")
    elif not isinstance(cap.value, int) or not 10 <= cap.value <= 100:
        # A 0-1 fraction here renders as "0%" under a %d%% format.
        fail("sector cap should be an integer percent, got %r" % (cap.value,))
    else:
        ok("sector cap is %d%%" % cap.value)

print("\n[7] assess accepts the formats people actually paste")
CASES = [
    ("plain", "%s, 0.6\n%s, 0.4", False),
    ("percent signs", "%s, 60%%\n%s, 40%%", False),
    ("duplicate ticker", "%s, 0.5\n%s, 0.3\n%s, 0.2", True),
]
from finmodel.web.store import Database  # noqa: E402

_db = Database()
tickers = [r["ticker"] for r in _db.screen(limit=5)["rows"]]
_db.close()

for label, template, is_dup in CASES:
    at = run("views/portfolio.py")
    if is_dup:
        text = template % (tickers[0], tickers[0], tickers[1])
    else:
        text = template % (tickers[0], tickers[1])
    at.text_area[0].set_value(text).run()
    [b for b in at.button if str(b.label) == "Assess"][0].click().run()
    if check(at, "assess (%s)" % label):
        if at.error:
            fail("assess (%s) errored: %s" % (label, at.error[0].value))
        else:
            ok("assess handles %s" % label)

at = run("views/portfolio.py")
at.text_area[0].set_value("ZZZZ, 1.0").run()
[b for b in at.button if str(b.label) == "Assess"][0].click().run()
if check(at, "assess unknown ticker"):
    if not at.error:
        fail("an unknown ticker should produce a visible error")
    else:
        ok("unknown ticker reports an error rather than failing silently")

print("\n[8] price-derived fields stay behind SERVE_MARKET_DATA")


def priced_metrics_visible() -> bool:
    # The research note is cached, so the previous flag's result would be
    # replayed and the gate would appear to work in both directions.
    import finmodel.web.ui as _u
    _u.clear_caches()
    at = run("views/company.py")
    if not check(at, "company page"):
        return False
    # The peer comparison is markup now, not a dataframe: a deviation bar
    # is SVG and st.dataframe cannot draw one. The gate is what matters
    # here, not the widget, so look for the metric labels wherever they
    # are — both surfaces, so this keeps working if either changes.
    found = " ".join(
        [str(e.body) for e in at.get("markdown")]
        + [str(getattr(f.value, "columns", "")) + " "
           + " ".join(str(x) for x in getattr(f.value, "get", lambda *_: [])("Metric", []))
           for f in at.dataframe]
    ).lower()
    return any(k in found for k in ("p/e", "ev/", "yield", "p/b", "p/s", "peg"))


import finmodel.web.ui as _ui  # noqa: E402

_ui.SERVE_MARKET_DATA = False
if priced_metrics_visible():
    fail("price-derived metrics shown with SERVE_MARKET_DATA off — "
         "scraped price data is generally not redistributable")
else:
    ok("price-derived metrics withheld by default")

_ui.SERVE_MARKET_DATA = True
if not priced_metrics_visible():
    fail("price-derived metrics missing with SERVE_MARKET_DATA on")
else:
    ok("price-derived metrics served when explicitly enabled")
_ui.SERVE_MARKET_DATA = False

# --------------------------------------------------------------------------
# The price-fed panels. Three states have to be told apart: the licence
# gate closed, the table empty, and a real series. The first two look
# identical as a blank chart, which is exactly why each has to name itself.
# --------------------------------------------------------------------------
print("\n[8b] the growth and wealth panels, and what they say when empty")
import re as _re  # noqa: E402


def portfolio_markup() -> str:
    # The licence flag is part of `series_figures`' cache KEY, so the two
    # phases below cannot replay each other's answer however the memo is
    # scoped — which matters because an AppTest run builds its own function
    # objects and `clear()` from out here does not necessarily reach them.
    # The caches are cleared as well, because the DATABASE reads are keyed
    # on neither flag.
    _ui.clear_caches()
    a = run("views/portfolio.py")
    if not check(a, "portfolio page"):
        return ""
    body = " ".join(str(e.body) for e in a.get("markdown"))
    return _re.sub(r"<style>.*?</style>", "", body, flags=_re.S)


_ui.SERVE_MARKET_DATA = False
_closed = portfolio_markup()
if "SERVE_MARKET_DATA" in _closed and "co-gap gw-gap" in _closed:
    ok("with the gate closed both panels render an empty state naming it")
else:
    fail("the closed gate must name itself, not leave a blank panel")
if "<svg class=\"gw-c\"" in _closed or "<svg class=\"gw-f\"" in _closed:
    fail("a chart was drawn with the licence gate closed")
else:
    ok("and no chart, no fan and no distribution is drawn")
if ">Return</th>" in _closed or ">Volatility</th>" in _closed:
    fail("the price-derived columns appeared with the gate closed")
else:
    ok("the holdings table has no Return or Volatility column")
if "Expected return" in _closed:
    fail("an expected return was reported with the gate closed")
else:
    ok("and no expected-return tile")

_ui.SERVE_MARKET_DATA = True
_openm = portfolio_markup()
for marker, label in (('<svg class="gw-c"', "the growth chart"),
                      ('<svg class="gw-f"', "the fan chart"),
                      ('class="gw-stats"', "the five-tile stat row"),
                      ('class="gw-thr"', "the four threshold tiles"),
                      ("Standard error", "the standard-error column"),
                      (">Return</th>", "the per-holding return column"),
                      (">Volatility</th>", "the per-holding volatility column"),
                      ("Expected return", "the expected-return tile"),
                      ("the inputs imply", "the Monte Carlo identity")):
    if marker in _openm:
        ok("%s is drawn when the series is there" % label)
    else:
        fail("%s is missing with a stored series" % label)
if "arithmetic" in _openm:
    ok("and the expected return says which annualization it is")
else:
    fail("the expected return must say it is the arithmetic mean")
# The identity, read off the rendered page rather than from the library.
_m = _re.search(r"Simulated median <b>([-+−\d.]+)%</b>.*?<b>([-+−\d.]+)%</b>",
                _openm)
if not _m:
    fail("the page does not print the implied median beside the simulated one")
else:
    _a, _b = (float(x.replace("−", "-").replace("+", "")) for x in _m.groups())
    if abs(_a - _b) < 1.0:
        ok("the printed median and the implied median agree to %.2f pp"
           % abs(_a - _b))
    else:
        fail("the printed median is %.2f pp from the implied one — the drift "
             "and the inputs disagree" % abs(_a - _b))
_ui.SERVE_MARKET_DATA = False
_ui.clear_caches()

print("\n[8c] a built book saves into the rail, through list/add/remove")

from finmodel.web import rail as R2  # noqa: E402

at = run("views/portfolio.py")
if check(at, "portfolio page"):
    _btn = [b for b in at.button if str(b.label) == "Save to Portfolio"]
    if not _btn:
        fail("there is no Save to Portfolio control")
    else:
        at.session_state["rail_portfolio"] = [["TYPED", None]]
        at = _btn[0].click().run()
        stored = at.session_state.get("rail_portfolio") or []
        pairs = R2.parse_entries(stored)
        if not pairs:
            fail("nothing was stored")
        elif any(t == "TYPED" for t, _w in pairs):
            fail("a hand-typed ticker survived a save that says it replaces")
        elif all(w is not None for _t, w in pairs):
            ok("%d holdings stored, every one with its weight" % len(pairs))
        else:
            fail("a saved holding lost its weight")
        if len(pairs) <= R2.MAX_TICKERS:
            ok("and the rail's cap of %d is respected" % R2.MAX_TICKERS)
        else:
            fail("the rail stored %d, past its cap of %d"
                 % (len(pairs), R2.MAX_TICKERS))
        if at.get("success"):
            ok("the result says what happened to what was there")
        else:
            fail("a destructive save must report what it did")

        # And the screener must render them, with the weights. Each AppTest
        # is its own session, so the store is handed across explicitly —
        # in the app both pages share one `st.session_state`, which is
        # what makes the save visible on the screener at all.
        _ui.clear_caches()
        sc = AppTest.from_file("views/screener.py", default_timeout=300)
        sc.session_state["rail_portfolio"] = list(stored)
        sc = sc.run()
        if check(sc, "screener after the save"):
            body = " ".join(str(e.body) for e in sc.get("markdown"))
            rows = _re.search(r'<tbody data-rows="portfolio">.*?</tbody>',
                              body, _re.S)
            if rows and all(t in rows.group(0) for t, _w in pairs[:3]):
                ok("the saved holdings appear in the screener's rail")
            else:
                fail("the saved holdings did not reach the rail panel")
            if ">Wt</th>" in body:
                ok("and the rail draws a Weight column on both surfaces")
            else:
                fail("the rail has no Weight column")

# --------------------------------------------------------------------------
# Frontier page. It needs no database, so it must render on a fresh
# deployment, and it must survive the parameter regimes that break the
# underlying mathematics rather than raising on them.
# --------------------------------------------------------------------------
print("\n[9] efficient frontier and the CAL")

SLIDERS = {"correlation": 0, "rf": 1, "loss": 2}


def frontier_at(**sliders):
    at = AppTest.from_file(str(ROOT / "views" / "frontier.py"),
                           default_timeout=120).run()
    for name, val in sliders.items():
        at.slider[SLIDERS[name]].set_value(val)
    return at.run() if sliders else at


at = frontier_at()
if at.exception:
    fail("frontier page raised: %s" % at.exception[0].message)
else:
    labels = {m.label for m in at.metric}
    if {"Min-variance return", "Best Sharpe ratio"} <= labels:
        ok("frontier page renders with no database")
    else:
        fail("frontier page rendered without its headline metrics: %s" % labels)

# rf above the global minimum-variance return has no tangency portfolio. The
# old normalisation divided by a negative number and returned the *minimum*
# Sharpe portfolio as the maximum; the page must say so instead.
at = frontier_at(rf=9.0)
if at.exception:
    fail("frontier page raised with rf above the GMV return: %s"
         % at.exception[0].message)
elif not any("No tangency portfolio" in w.value for w in at.warning):
    fail("rf above the GMV return did not produce the no-tangency warning")
elif any(m.label == "Best Sharpe ratio" and m.value != "—" for m in at.metric):
    fail("a Sharpe ratio was reported where no tangency portfolio exists")
else:
    ok("rf above the GMV return is explained, not silently sign-flipped")

# Near-perfect correlation leaves almost nothing to diversify away.
at = frontier_at(correlation=0.95)
if at.exception:
    fail("frontier page raised at correlation 0.95: %s" % at.exception[0].message)
elif at.error:
    fail("frontier page errored at correlation 0.95: %s" % at.error[0].value)
else:
    ok("frontier page handles near-perfect correlation")

# The loss tolerance must move the split, and a portfolio built for an X%
# bad year must actually imply an X% bad year.
low = frontier_at(loss=6.0)
high = frontier_at(loss=30.0)
def risky(a):
    return next((m.value for m in a.metric
                 if m.label == "In the risky mix"), None)
def badyear(a):
    return next((m.value for m in a.metric
                 if m.label == "Bad year (1 in 20)"), None)
lo_w, hi_w = risky(low), risky(high)
if lo_w is None or hi_w is None:
    fail("allocation split not rendered")
elif float(lo_w.rstrip("%")) >= float(hi_w.rstrip("%")):
    fail("a larger loss tolerance did not buy more risk (%s vs %s)"
         % (lo_w, hi_w))
else:
    ok("loss tolerance sets the split (%s at 6%%, %s at 30%%)" % (lo_w, hi_w))

delivered = badyear(low)
if delivered is None:
    fail("the delivered bad year is not reported")
elif abs(float(delivered.replace("\u2212", "-").rstrip("%")) + 6.0) > 0.01:
    fail("asked for a 6%% bad year and the allocation implies %s" % delivered)
else:
    ok("a 6%% tolerance delivers a %s bad year" % delivered)

# The held-portfolio diagnosis must agree with the library, not just render.
# Three surfaces compute this now — library, Streamlit, static page — and the
# whole point of the diagnosis is the number.
at = frontier_at()
labels = {m.label: m.value for m in at.metric}
want = {"Return given up", "Volatility carried for nothing", "Below the CAL"}
if not want <= set(labels):
    fail("diagnosis metrics missing: %s" % (want - set(labels)))
else:
    import pandas as _pd  # noqa: E402
    import numpy as _np  # noqa: E402
    from finmodel.quant import MarkowitzOptimizer as _MO  # noqa: E402
    _names = ["Short bonds", "Broad equity", "Growth equity", "Real assets"]
    _mu = _pd.Series([.04, .08, .12, .10], index=_names)
    _sd = _np.array([.10, .18, .30, .22])
    _c = _np.full((4, 4), 0.35)
    _np.fill_diagonal(_c, 1.0)
    _cov = _pd.DataFrame(_np.outer(_sd, _sd) * _c, index=_names, columns=_names)
    _d = _MO(_mu, _cov, rf=0.02).diagnose(
        dict(zip(_names, [.10, .20, .60, .10])))
    pairs = [("Return given up", _d.return_gap),
             ("Volatility carried for nothing", _d.volatility_gap),
             ("Below the CAL", _d.cal_gap)]
    bad = [n for n, v in pairs
           if abs(float(labels[n].rstrip("%")) / 100 - v) > 5e-5]
    if bad:
        fail("diagnosis disagrees with the library: %s" % bad)
    else:
        ok("diagnosis matches the library (%s given up, %s excess vol)"
           % (labels["Return given up"],
              labels["Volatility carried for nothing"]))

    if not any("Inside the frontier" in w.value for w in at.warning):
        fail("an inefficient default holding was not flagged")
    else:
        ok("an inefficient holding is flagged as inside the frontier")

# --------------------------------------------------------------------------
print()
if failures:
    print("FAILED (%d)" % len(failures))
    for f in failures:
        print("  - %s" % f)
    sys.exit(1)
print("test_streamlit: all checks passed")
