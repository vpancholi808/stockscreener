#!/usr/bin/env python3
"""Build a self-contained static site from a loaded database.

    python worker.py --sp500
    python build_site.py --out site/index.html

One HTML file with the data embedded. No server, no database at view time,
no third-party requests — which means it can be served from GitHub Pages for
nothing, and it still works if you open the file from disk.

LICENSING. Price-derived fields are omitted unless SERVE_MARKET_DATA=true,
for the same reason the API and the Streamlit app omit them: SEC filings are
US government work and in the public domain, so fundamentals and every ratio
built from them can be republished freely, while scraped price data generally
cannot. A public static site is the most exposed surface this project has, so
the default here matters more than anywhere else.
"""
from __future__ import annotations

import argparse
import json
from finmodel.web import tokens as _tok
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# This repository's owner turned the gate ON for a coursework deployment:
# the data is public, the alternative was charts that never drew, and the
# judgement about redistribution is theirs to make. The argument against is
# unchanged and is set out in docs/PRICE_SETUP.md — a price series is
# scraped vendor data and this repository is public. Set
# SERVE_MARKET_DATA=false to put it back.
SERVE_MARKET_DATA = os.environ.get("SERVE_MARKET_DATA", "true").lower() == "true"

PRICE_DERIVED = {
    "price", "market_cap", "enterprise_value", "pe", "forward_pe", "pb", "ps",
    "ev_ebitda", "ev_sales", "ev_ebit", "peg", "fcf_yield", "earnings_yield",
    "dividend_yield", "beta", "volatility", "return_1y", "return_total",
    "max_drawdown", "trailing_eps", "forward_eps", "payout_ratio",
    "target_mean_price", "analyst_count", "week52_high", "week52_low",
}

COLUMNS = [
    ("ticker", "Ticker", "text"),
    ("name", "Company", "text"),
    ("health_score", "Health", "health"),
    ("revenue", "Revenue 5y \u00b7 $B", "sparkrev"),
    ("fcf", "Free cash flow 5y", "sparkfcf"),
    ("gross_margin", "Margins", "bullet"),
    ("roic", "ROIC", "tbar"),
    ("net_debt_to_ebitda", "Leverage", "marker"),
    ("sector_percentile", "Sector rank", "pctl"),
]

LOGO_DIR = Path(__file__).resolve().parent / "site" / "logos"

DISCLAIMER = ("Annual SEC filing data, as last filed. "
              "Not investment advice.")


def _thresholds() -> list:
    """From scorecard.display_checks, so the page and the score agree."""
    from finmodel.scorecard import display_checks
    return [list(c) for c in display_checks()]


def collect(db) -> dict:
    import pandas as pd

    conn = db.connect()
    companies = pd.read_sql_query("SELECT * FROM companies", conn)
    history = pd.read_sql_query(
        "SELECT * FROM financial_history ORDER BY cik, fiscal_year", conn)
    benchmarks = pd.read_sql_query("SELECT * FROM sector_benchmarks", conn)
    try:
        market = pd.read_sql_query("SELECT * FROM market_data", conn)
    except Exception:
        market = pd.DataFrame()

    if not SERVE_MARKET_DATA:
        benchmarks = benchmarks[~benchmarks["price_derived"].astype(bool)]
        market = pd.DataFrame()
    elif not market.empty:
        companies = companies.merge(market, on="cik", how="left",
                                    suffixes=("", "_mkt"))

    def clean(frame):
        return json.loads(frame.where(frame.notna(), None).to_json(
            orient="records"))

    hist_by_cik: dict = {}
    for row in clean(history):
        hist_by_cik.setdefault(str(row["cik"]), []).append(row)

    bench_by_sector: dict = {}
    for row in clean(benchmarks):
        bench_by_sector.setdefault(row["sector"], {})[row["metric"]] = row

    rows = clean(companies)
    if not SERVE_MARKET_DATA:
        rows = [{k: v for k, v in r.items() if k not in PRICE_DERIVED}
                for r in rows]

    stats = db.stats()

    # Ratio coverage, computed once per company at build time rather than
    # shipped as a rule and a reducer. Unlike the rail's lists it depends
    # on nothing the browser knows, so this is the atlas.py pattern: the
    # aggregation runs here and the page receives the answer. Only the two
    # things that vary are embedded — 497 companies of full markup would
    # be a megabyte of duplicated spans.
    from finmodel.web import ratios as _ratios
    cover = {}
    for r in rows:
        cik = str(r.get("cik"))
        try:
            cover[cik] = _ratios.compact(_ratios.coverage(
                r, hist_by_cik.get(cik, []), None,
                serve_market_data=SERVE_MARKET_DATA))
        except Exception:
            # A panel failing must not take down the build.
            continue

    return {
        "companies": rows,
        "coverage": cover,
        "coverage_names": list(_ratios.CATEGORY_NAMES),
        "coverage_total": _ratios.PER_CATEGORY,
        "coverage_why": dict(_ratios.REASON_LABEL),
        "history": hist_by_cik,
        "benchmarks": bench_by_sector,
        "stats": {k: (v if not hasattr(v, "item") else v.item())
                  for k, v in stats.items()},
        "columns": COLUMNS,
        "serves_market_data": SERVE_MARKET_DATA,
        "built": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "disclaimer": DISCLAIMER,
        # Emitted from ScorecardConfig rather than restated in JS, so the
        # page cannot show one threshold while the score uses another.
        "thresholds": _thresholds(),
        "logos": LOGO_DIR.is_dir() and any(LOGO_DIR.glob("*.png")),
    }


from finmodel.web import glyphs as _glyphs

_GLYPH_CSS = _glyphs.CSS + """
.gcell{line-height:0;white-space:nowrap}
.sv{font-weight:500;font-size:12px;font-variant-numeric:tabular-nums;
  margin-left:8px;vertical-align:middle;line-height:1.4;display:inline-block}
tr.ghead td{padding:0;border:0;border-bottom:1px solid var(--line);
  background:var(--bg);position:sticky;top:31px;z-index:2;cursor:default}
tr.ghead:hover td{background:var(--bg)}
.gh{display:flex;align-items:center;gap:13px;padding:17px 11px 7px}
.gname{font-size:11.5px;font-weight:650;letter-spacing:.01em}
.gmeta{font-size:10.5px;color:var(--faint);font-variant-numeric:tabular-nums}
.gright{margin-left:auto}
.gbarwrap{width:62px;height:3px;border-radius:2px;background:var(--hair);
  overflow:hidden}
.gbar{display:block;height:3px;background:var(--up);border-radius:2px;opacity:.8}
"""

# Page-level placement for the shared atlas markup. The cards, their type
# and their colours come from atlas.CSS, which both surfaces use; only the
# fit into this page's furniture lives here.
_ATLAS_PAGE_CSS = """
.atlas{margin:0 0 14px}
/* A grid child will not shrink below the intrinsic width of a wide table
   unless it is told it may, and the screener table is wider than the
   column. Without this the rail is pushed off the page instead of the
   table scrolling, which is what `.scroll` is there for. */
.atlas-main{min-width:0}
.atlas-note{margin:10px 2px 18px;color:var(--faint);font-size:11.5px;
  line-height:1.55;max-width:95ch}
"""

# The company view's own chrome: a KPI tile row and a tab bar over panes,
# to the approved shapes. The cards, tables and the coverage grid come
# from web/detail.py and web/ratios.py, which the Streamlit page also
# uses, so the two surfaces cannot draw a different company page.
_DETAIL_CSS = """
.cotabs{display:flex;gap:26px;border-bottom:1px solid var(--line);
  margin:18px 0 0;overflow-x:auto}
.cotabs button{background:none;border:0;border-bottom:2px solid transparent;
  color:var(--mute);font:inherit;font-size:13.5px;padding:12px 1px;
  cursor:pointer;margin-bottom:-1px;white-space:nowrap}
.cotabs button:hover{color:var(--ink)}
.cotabs button[aria-selected=true]{color:var(--ink);
  border-bottom-color:var(--accent)}
.copane{padding-top:22px}
.copane[hidden]{display:none}
"""

TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="description" content="Equity health screening computed from SEC filings.">
<style>
/* DARK IS THE DEFAULT (tokens.DEFAULT_DARK). The unqualified :root carries
   the dark palette, so a visitor who has expressed no preference gets it;
   light is reached by asking for it, either through the system setting or
   through the toggle, and neither palette is an inversion of the other —
   both are written against their own ground in tokens.py. The order below
   matters: the explicit data-theme rules come last so the toggle always
   beats the media query. */
:root{__DARK__}
@media (prefers-color-scheme:light){:root:not([data-theme="dark"]){__LIGHT__}}
:root[data-theme="light"]{__LIGHT__}
:root[data-theme="dark"]{__DARK__}
__GLYPHCSS__
__ATLASCSS__
body{margin:0;background:var(--base);color:var(--ink);
  font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,
  "Helvetica Neue",Arial,sans-serif;-webkit-text-size-adjust:100%}
.glass,.scroll,.tools,header,.stat,dialog,footer{
  background:var(--glass);
  -webkit-backdrop-filter:blur(22px) saturate(150%);
  backdrop-filter:blur(22px) saturate(150%);
  border:1px solid var(--border);border-radius:18px;
  box-shadow:var(--shadow),inset 0 1px 0 var(--edge)}
.wrap{max-width:1500px;margin:0 auto;
  padding-left:max(16px,env(safe-area-inset-left,0px));
  padding-right:max(16px,env(safe-area-inset-right,0px));
  padding-block:18px 40px}
header{padding:20px 22px 18px;margin-bottom:14px}
h1{margin:0 0 4px;font-size:26px;letter-spacing:-.02em}
.sub{color:var(--muted);margin:0 0 10px;max-width:70ch}
.nav{margin:0 0 14px}
.nav a{color:var(--accent);text-decoration:none;font-size:14px}
.nav a:hover{text-decoration:underline}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));
  gap:12px;margin-top:14px}
.stat{padding:12px 15px}
.stat b{display:block;font-size:24px;font-variant-numeric:tabular-nums}
.stat span{color:var(--faint);font-size:11px;text-transform:uppercase;
  letter-spacing:.07em}
.tools{display:flex;flex-wrap:wrap;gap:12px;align-items:center;
  padding:18px 14px 12px;position:sticky;top:10px;z-index:5;
  margin-bottom:12px;background:var(--bg)}
input,select,button{font:inherit;color:inherit;background:var(--glass-2);
  border:1px solid var(--border);border-radius:10px;padding:7px 10px}
input[type=search]{min-width:220px;flex:1 1 220px}
button{cursor:pointer}
button:hover{border-color:var(--accent)}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
label.chk{display:flex;align-items:center;gap:6px;color:var(--muted);
  font-size:14px;cursor:pointer}
.count{color:var(--muted);font-size:14px;margin-left:auto}
/* A floating label per control, as the approved control bar draws them:
   the bar had four unlabelled boxes and the reader had to open each one
   to learn what it was. The label sits on the border, so it needs the
   page ground behind it rather than a fill of its own. */
.ctl{position:relative;display:inline-flex}
.ctl>label{position:absolute;left:11px;top:-6px;font-size:9px;
  letter-spacing:.07em;text-transform:uppercase;color:var(--faint);
  background:var(--bg);padding:0 4px;pointer-events:none;line-height:1.3}
.ctl.grow{flex:1 1 220px;min-width:0}
.ctl.grow input{width:100%}
footer p{margin:0}
.fine{opacity:.75}
/* --- company page ------------------------------------------------- */
.dtk{font-weight:650;letter-spacing:-.02em}
.named{display:flex;align-items:center;max-width:230px}
.named span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#dname .gl-mono{width:24px;height:24px;flex:0 0 24px;font-size:10px;
  border-radius:6px;margin-right:9px}
.dsc{color:var(--faint);font-size:12px}
.kpis{display:flex;gap:34px;flex-wrap:wrap;margin:4px 0 14px}
.kpi .k{display:block;font-size:10px;letter-spacing:.08em;text-transform:uppercase;
  color:var(--faint);margin-bottom:3px}
.kpi .v{font-size:21px;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.kpi .d{font-size:11.5px;color:var(--mute);margin-left:5px}
svg.hero{color:var(--ink);display:block}
.ax{font-size:9.5px;fill:var(--faint);letter-spacing:.06em}
.lg{display:flex;gap:18px;font-size:10.5px;color:var(--faint);margin:-2px 0 4px}
.lg span{display:inline-flex;align-items:center;gap:6px}
.sw{width:9px;height:9px;border-radius:2px;background:currentColor;opacity:.16}
.swl{width:12px;height:2px;background:var(--up);border-radius:2px}
.db h3{font-size:10px;font-weight:650;letter-spacing:.1em;text-transform:uppercase;
  color:var(--faint);margin:26px 0 11px;padding-bottom:7px;
  border-bottom:1px solid var(--line)}
.checks{display:grid;grid-template-columns:repeat(2,1fr);gap:0 32px}
.chk{display:flex;align-items:baseline;gap:9px;padding:6px 0;
  border-bottom:1px solid var(--hair);font-variant-numeric:tabular-nums;
  font-size:12.5px}
.chk .dot{font-size:8px;width:9px}
.chk.pass .dot{color:var(--up)}
.chk.fail .dot{color:var(--down)}
.chk.na .dot{color:var(--faint)}
.chk .cn{flex:1}
.chk .cv{font-weight:550}
.chk .ct{font-size:10.5px;color:var(--faint);width:58px;text-align:right}
.chk.na .cv{color:var(--faint);font-weight:400}
.mini .r{text-align:right}
.mini .yoy{color:var(--mute)}
.mini .dim,.dim{color:var(--faint);font-size:11px}
.pad{margin-top:22px}
.mini .g{line-height:0;width:52px}
@media (max-width:760px){.checks{grid-template-columns:1fr}
  .kpis{gap:20px}.kpi .v{font-size:18px}}
/* A scrolling panel rather than a bare overflow wrapper. position:sticky
   inside an overflow-x container sticks to THAT scrollport, not the viewport,
   so a page-level sticky header there lands behind the first row. Giving the
   panel its own vertical scroll makes the header stick where it should, and
   a fixed header is what you want for 500 rows anyway. */
.scroll{overflow:auto;max-height:calc(100vh - 260px);padding:2px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:7px 10px;text-align:right;white-space:nowrap;
  border-bottom:1px solid var(--border);font-size:14px}
th:nth-child(-n+3),td:nth-child(-n+3){text-align:left}
/* The sticky header sits over scrolling rows, so it needs an opaque fill of
   its own: a translucent one lets the rows read straight through it. */
th{position:sticky;top:0;background:var(--glass-2);
  -webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);
  cursor:pointer;font-weight:600;color:var(--muted);font-size:11.5px;
  text-transform:uppercase;letter-spacing:.06em;user-select:none;z-index:4}
th:hover{color:var(--ink)}
th.sorted::after{content:"\\00a0▾";font-size:10px}
th.sorted.asc::after{content:"\\00a0▴"}
tbody tr{cursor:pointer}
tbody tr:hover{background:var(--accent-soft)}
td.tick{font-weight:600}
.bar{display:block;height:5px;border-radius:3px;background:var(--bar);
  position:relative;min-width:54px}
.bar i{position:absolute;inset:0 auto 0 0;background:var(--accent);
  border-radius:3px}
/* `--good`/`--bad` were names from a palette that no longer exists, so
   these two rules painted nothing. They resolve to tokens now. */
.pos{color:var(--up)} .neg{color:var(--down)}
.lowhint{font-size:9.5px;color:var(--faint);margin-left:7px}
dialog{color:var(--ink);max-width:880px;width:calc(100% - 32px);padding:0;
  background:var(--glass-2)}
dialog::backdrop{background:rgba(0,0,0,.45);
  -webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px)}
.dh{padding:20px 22px 14px;border-bottom:1px solid var(--border);
  display:flex;justify-content:space-between;gap:16px;align-items:flex-start}
.db{padding:18px 22px 24px;max-height:70vh;overflow:auto}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));
  gap:14px;margin:0 0 20px}
.grid div b{display:block;font-size:17px;font-variant-numeric:tabular-nums}
.grid div span{color:var(--muted);font-size:12px}
h3{font-size:13px;text-transform:uppercase;letter-spacing:.06em;
  color:var(--faint);margin:22px 0 8px}
.mini{width:100%;font-size:13px}
.mini td,.mini th{padding:5px 8px}
footer{margin-top:18px;padding:14px 11px 0;color:var(--faint);
  border-top:1px solid var(--line);font-size:11.5px;line-height:1.5;
  display:flex;flex-wrap:wrap;gap:4px 18px;
  font-size:13px}
footer p{max-width:85ch}
details{margin:10px 0}
summary{cursor:pointer;color:var(--accent)}
@media (prefers-reduced-motion:reduce){*{animation:none!important;
  transition:none!important}}
@media (max-width:700px){
  .stat b{font-size:19px}h1{font-size:21px}
  .scroll{max-height:calc(100vh - 330px)}
  input[type=search]{min-width:140px}
}
</style>
</head>
<body>
<div class="wrap">
<header>
  <h1>__TITLE__</h1>
  <p class="nav"><a href="./frontier.html">Efficient frontier &rarr;</a></p>
  <div class="stats" id="stats"></div>
</header>

<!-- Sector strip, rendered at build time rather than from the embedded
     JSON. The aggregation is a scan of the whole filing history and its
     result is the same for every visitor, so computing it once here is
     cheaper than shipping the rows and a reducer to each browser. If the
     strip is absent the page below is unaffected. -->
__ATLASSTRIP__

<!-- Two columns, and the split starts HERE — directly under the strip, not
     under the market summary. The summary is the first card of the main
     column, so the rail runs beside it as well as beside the table; with
     the summary full width above the grid the rail began level with the
     table's first row and the top of the page had a 316px hole in it.
     One column below 1100px, with the rail under the table rather than
     squeezed beside it. -->
<div class="atlas-grid">
<div class="atlas-main">
__ATLASSUM__
<div class="tools">
  <!-- The ratio set comes first: it is not a filter — the same companies
       come back either way — it chooses what the table is ABOUT. -->
  <span class="ctl"><label for="rset">Ratio set</label>
    <select id="rset"></select></span>
  <span class="ctl grow"><label for="q">Search</label>
    <input type="search" id="q" placeholder="Ticker or company"></span>
  <span class="ctl"><label for="sector">Sector</label>
    <select id="sector"><option value="">All sectors</option></select></span>
  <label class="chk"><input type="checkbox" id="passing"> Passing only</label>
  <span class="ctl"><label for="minhealth">Health</label>
  <select id="minhealth">
    <option value="0">Any health</option>
    <option value="0.5">Health 50%+</option>
    <option value="0.75">Health 75%+</option>
    <option value="1">Health 100%</option>
  </select></span>
  <button id="csv">Download CSV</button>
  <button id="theme" title="Toggle theme">◐</button>
  <span class="count" id="count"></span>
</div>

<div class="rs-note" id="rsnote" hidden></div>
<div class="scroll"><table id="t">
  <thead><tr id="hrow"></tr></thead>
  <tbody id="rows"></tbody>
</table></div>
</div>

<!-- Portfolio and Watchlist render their rows in the browser: the tickers
     live in localStorage, and a file on a CDN has no server to ask. The
     markup, the columns and the empty states come from web/rail.py, which
     the Streamlit rail also uses. Upcoming is rendered here at build time
     from the event providers. -->
__RAIL__
</div>

<footer>
  <p id="vintage"></p>
  <p id="licence" class="fine"></p><p id="disc"></p>
</footer>
</div>

<dialog id="dlg"><div class="dh">
  <div><h2 id="dname" style="margin:0;font-size:20px"></h2>
       <div id="dmeta" style="color:var(--muted);font-size:13px"></div></div>
  <button onclick="dlg.close()">Close</button>
</div><div class="db" id="dbody"></div></dialog>

<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const COLS = D.columns, rowsEl = document.getElementById('rows');

// Ratio sets. The membership and the `lower is better` flags come from
// finmodel/web/ratio_sets.py, injected below, so this renderer and the
// Streamlit one cannot end up offering different sets. Only the
// formatters are restated, because a Python function cannot cross into a
// script tag; each column ships the NAME of its format instead.
const RSETS = __RSETS__;
let rset = RSETS.default;
const RSFMT = {
  pct:  v => v == null ? '' : (v * 100).toFixed(1).replace('-', '\u2212') + '%',
  x:    v => v == null ? '' : v.toFixed(2).replace('-', '\u2212') + '\u00d7',
  n1:   v => v == null ? '' : v.toFixed(1).replace('-', '\u2212'),
  p9:   v => v == null ? '' : Math.round(v) + ' / 9',
  pctl: v => v == null ? '' : String(Math.round(100 * v))
};
// Columns for the current set. `overview` keeps the glyph columns the
// page already draws — the sparklines and threshold marks are the reason
// this is not a plain table — and every other set is the same three lead
// columns plus its own readings.
function curCols(){
  const set = RSETS.sets[rset] || RSETS.sets[RSETS.default];
  if (set.glyphs) return COLS;
  return [['ticker','Ticker','text'], ['name','Company','text'],
          ['health_score','Health','health']].concat(
    set.cols.map(c => [c, RSETS.meta[c].l, 'rs:' + RSETS.meta[c].f]));
}
const H = cik => (D.history[String(cik)] || []);
function _pts(vs, w, h){ const lo=Math.min(...vs), hi=Math.max(...vs),
  rng=(hi-lo)||1, st=w/(vs.length-1);
  return vs.map((v,i)=>[i*st, h-1.5-(v-lo)/rng*(h-3)]); }
function spark(cik, key, w=58, h=16){
  const vs = H(cik).map(r=>r[key]).filter(v=>v!=null);
  if (vs.length < 2) return '<span class="gl-na">·</span>';
  const p=_pts(vs,w,h), d=p.map(a=>a[0].toFixed(1)+','+a[1].toFixed(1)).join(' ');
  // direction over the WHOLE window, not the last step: one soft quarter at
  // the end of a five-year climb is noise, and colouring by it would make
  // the mark flip between filings without the business changing.
  const cls = vs[vs.length-1] > vs[0] ? 'gl-up'
            : vs[vs.length-1] < vs[0] ? 'gl-down' : 'gl-flat';
  const area = p[0][0].toFixed(1)+','+h+' '+d+' '+p[p.length-1][0].toFixed(1)+','+h;
  const [lx,ly]=p[p.length-1];
  return '<svg class="gl '+cls+'" width="'+w+'" height="'+h+'" viewBox="0 0 '+w+' '+h+'">'
    +'<polygon points="'+area+'" class="gl-fill"/>'
    +'<polyline points="'+d+'" fill="none" stroke="currentColor" stroke-width="1.3" '
    +'stroke-linejoin="round" stroke-linecap="round"/>'
    +'<circle cx="'+lx.toFixed(1)+'" cy="'+ly.toFixed(1)+'" r="1.9" fill="currentColor"/></svg>';
}
function health(r){
  const t = r.health_total, p = r.health_passed;
  if (!t) return '<span class="gl-na">·</span>';
  // Segments = APPLICABLE checks, so a bank shows five and a manufacturer
  // twelve. Padding a bank to twelve empty slots would redraw the bug this
  // project removed: it would look like seven failures.
  const sc = p/t, cls = sc>=.8 ? '' : sc>=.5 ? 'gl-warn' : 'gl-down';
  let out='';
  for (let i=0;i<t;i++) out += '<i class="'+(i<p?'on':'off')+'"></i>';
  return '<span class="gl-health '+cls+'" title="'+p+' of '+t+' applicable checks">'+out+'</span>';
}
function bullet(r, w=60){
  const g=r.gross_margin; if (g==null) return '<span class="gl-na">·</span>';
  const bw=v=>v==null?0:Math.max(0,Math.min(1,v))*w;
  let x='<rect width="'+bw(g).toFixed(1)+'" height="9" rx="1" class="gl-l1"/>';
  if (r.operating_margin>0) x+='<rect width="'+bw(r.operating_margin).toFixed(1)+'" height="9" rx="1" class="gl-l2"/>';
  if (r.fcf_margin>0){ const bad = r.fcf_margin<.05 ? ' gl-down':'';
    x+='<rect width="'+bw(r.fcf_margin).toFixed(1)+'" height="9" rx="1" class="gl-l3'+bad+'"/>'; }
  return '<svg class="gl" width="'+w+'" height="9" viewBox="0 0 '+w+' 9">'+x+'</svg>';
}
function tbar(v, lo, hi, mark, w=52){
  if (v==null) return '<span class="gl-na">·</span>';
  const pos=x=>Math.max(0,Math.min(1,(x-lo)/(hi-lo)))*w;
  // Only a miss takes colour. Colouring passes too put four green marks on
  // every row, and a page that is 90% green has no signal left in green.
  return '<svg class="gl '+(v>=mark?'':'gl-down')+'" width="'+w+'" height="11" viewBox="0 0 '+w+' 11">'
    +'<line x1="0" y1="9.5" x2="'+w+'" y2="9.5" class="gl-track"/>'
    +'<rect y="4" width="'+pos(v).toFixed(1)+'" height="5" rx="1" fill="currentColor"/>'
    +'<line x1="'+pos(mark).toFixed(1)+'" y1="1.5" x2="'+pos(mark).toFixed(1)+'" y2="10.5" class="gl-tick"/></svg>';
}
function marker(v, lo, hi, mark, w=52){
  if (v==null) return '<span class="gl-na">·</span>';
  const pos=x=>Math.max(0,Math.min(1,(x-lo)/(hi-lo)))*w, bad = v>mark;
  // A MARKER, not a filled bar. Leverage drawn as a growing bar reads as
  // strength, because the ROIC column beside it uses length for quality.
  return '<svg class="gl '+(bad?'gl-down':'')+'" width="'+w+'" height="11" viewBox="0 0 '+w+' 11">'
    +'<line x1="0" y1="5.5" x2="'+w+'" y2="5.5" class="gl-track2"/>'
    +'<line x1="'+pos(mark).toFixed(1)+'" y1="1" x2="'+pos(mark).toFixed(1)+'" y2="10" class="gl-tick"/>'
    +'<circle cx="'+pos(v).toFixed(1)+'" cy="5.5" r="3" fill="currentColor"/>'
    +(bad?'<circle cx="'+pos(v).toFixed(1)+'" cy="5.5" r="4.6" fill="none" stroke="currentColor" stroke-width="1" opacity=".5"/>':'')
    +'</svg>';
}
function pctl(v, w=42){
  if (v==null) return '<span class="gl-na">·</span>';
  return '<svg class="gl" width="'+w+'" height="11" viewBox="0 0 '+w+' 11">'
    +'<line x1="0" y1="5.5" x2="'+w+'" y2="5.5" class="gl-track2"/>'
    +'<circle cx="'+(Math.max(0,Math.min(1,v))*w).toFixed(1)+'" cy="5.5" r="2.8" fill="currentColor"/></svg>';
}
function monogram(t){
  const T = String(t||'?').toUpperCase();
  const base = T.split('-')[0].split('.')[0] || T;
  const label = base.length > 1 ? base.slice(0,2) : base.slice(0,1);
  // The monogram is always rendered and the logo sits ON TOP of it. An
  // image that 404s, times out, or is served as an HTML error page removes
  // itself and reveals the letters underneath, so a row never shows a
  // broken-image icon or a hole. That matters because logo coverage is
  // never complete — some issuers have no usable mark at any source — and
  // because the whole page must still work if the logo directory is
  // missing entirely.
  return '<span class="gl-mono" aria-hidden="true">' + label
    + (D.logos ? '<img src="logos/' + encodeURIComponent(T) + '.png" alt="" '
        + 'loading="lazy" onerror="this.remove()">' : '')
    + '</span>';
}
function cell(r, k, kind){
  if (kind.indexOf('rs:') === 0){
    // An absent reading is an EMPTY cell, never a dash standing in for a
    // number in a column that is read down.
    const v = r[k];
    return (v == null || (typeof v === 'number' && !isFinite(v)))
      ? '' : RSFMT[kind.slice(3)](v);
  }
  switch (kind){
    case 'health':   return health(r);
    case 'sparkrev': return spark(r.cik,'revenue') +
      (r.revenue==null?'':'<b class="sv">'+fmt.money(r.revenue)+'</b>');
    case 'sparkfcf': return spark(r.cik,'fcf');
    case 'bullet':   return bullet(r);
    case 'tbar':     return tbar(r.roic, 0, .45, .08);
    case 'marker':   return marker(r.net_debt_to_ebitda, -2, 5, 3);
    case 'pctl':     return pctl(r.sector_percentile);
    default:         return fmt[kind](r[k]);
  }
}

let sortKey = 'sector_percentile', sortAsc = false, defaultSort = true;

const fmt = {
  text: v => v == null ? '—' : String(v),
  int:  v => v == null ? '—' : String(Math.round(v)),
  num:  v => v == null ? '—' : v.toFixed(2),
  x:    v => v == null ? '—' : v.toFixed(1) + '\\u00d7',
  pct:  v => v == null ? '—' : (v * 100).toFixed(1) + '%',
  money: v => {
    if (v == null) return '—';
    const a = Math.abs(v);
    for (const [c, s] of [[1e12,'T'],[1e9,'B'],[1e6,'M'],[1e3,'K']])
      if (a >= c) return '$' + (v / c).toFixed(2) + s;
    return '$' + v.toFixed(0);
  },
  bar: v => v == null ? '—' :
    `<span class="bar" title="${(v*100).toFixed(0)}%"><i style="width:${
      Math.max(0, Math.min(1, v)) * 100}%"></i></span>`
};

function statCards() {
  const s = D.stats, el = document.getElementById('stats');
  const items = [['Companies', s.companies], ['Pass screen', s.passing || 0],
                 ['Sectors', s.sectors], ['Latest FY', s.latest_year]];
  el.innerHTML = items.map(([k, v]) =>
    `<div class="stat"><b>${v ?? '—'}</b><span>${k}</span></div>`).join('');
}

function header() {
  document.getElementById('hrow').innerHTML = curCols().map(([k, label]) =>
    `<th data-k="${k}">${label}</th>`).join('');
  document.querySelectorAll('th').forEach(th => th.onclick = () => {
    const k = th.dataset.k;
    if (sortKey === k) sortAsc = !sortAsc; else { sortKey = k; sortAsc = false; }
    defaultSort = false;
    render();
  });
}

function filtered() {
  const q = document.getElementById('q').value.trim().toUpperCase();
  const sec = document.getElementById('sector').value;
  const passing = document.getElementById('passing').checked;
  const minh = parseFloat(document.getElementById('minhealth').value);
  return D.companies.filter(r => {
    if (sec && r.sector !== sec) return false;
    if (passing && !r.passes_screen) return false;
    if (minh > 0 && !(r.health_score >= minh)) return false;
    if (q && !((r.ticker || '').toUpperCase().includes(q) ||
               (r.name || '').toUpperCase().includes(q))) return false;
    return true;
  });
}

function esc(t){ const d = document.createElement('div'); d.textContent = t;
  return d.innerHTML; }
function sectorFilter(){ return document.getElementById('sector').value; }
function rowHTML(r){
  return '<tr data-cik="' + r.cik + '">' + curCols().map(([k, , kind]) => {
    const v = r[k];
    let cls = kind === 'text' && k === 'ticker' ? 'tick' : '';
    if (kind === 'pct' && typeof v === 'number') cls += v < 0 ? ' neg' : '';
    if (['health','sparkrev','sparkfcf','bullet','tbar','marker','pctl'].includes(kind))
      cls += ' gcell';
    if (kind === 'text' && k === 'name')
      return '<td class="named">' + monogram(r.ticker) + '<span>'
           + esc(r.name || '') + '</span></td>';
    return '<td class="' + cls + '">' + cell(r, k, kind) + '</td>';
  }).join('') + '</tr>';
}

function render() {
  const rows = filtered().sort((a, b) => {
    const x = a[sortKey], y = b[sortKey];
    if (x == null && y == null) return 0;
    if (x == null) return 1;            // missing always sorts last
    if (y == null) return -1;
    const c = typeof x === 'string' ? x.localeCompare(y) : x - y;
    return sortAsc ? c : -c;
  });
  document.getElementById('count').textContent =
    rows.length + ' of ' + D.companies.length;
  document.querySelectorAll('th').forEach(th => {
    th.classList.toggle('sorted', th.dataset.k === sortKey);
    th.classList.toggle('asc', th.dataset.k === sortKey && sortAsc);
  });
  // Grouped by sector rather than served as one flat 490-row list. The
  // group header is sticky, so scrolling deep into Industrials still says
  // which sector you are in — without that a long list loses its place and
  // the sector-relative percentile in the last column means nothing.
  // Grouping is suppressed while a sector filter is active (there is only
  // one group) or while sorting by anything but the default, since a sort
  // across the whole table is the user asking NOT to have it partitioned.
  // Grouped in the DEFAULT view only. Once the reader picks a column to
  // sort by, they are asking to rank the whole index on that column, and
  // partitioning it into eleven sectors would silently answer a different
  // question. `defaultSort` tracks the untouched state rather than a
  // specific key, so changing the landing sort later cannot quietly
  // disable grouping the way hard-coding 'health_score' just did.
  const grouped = !sectorFilter() && defaultSort;
  let html = '';
  if (!grouped) {
    html = rows.map(rowHTML).join('');
  } else {
    const by = new Map();
    rows.forEach(r => {
      const s = r.sector || 'Unclassified';
      if (!by.has(s)) by.set(s, []);
      by.get(s).push(r);
    });
    [...by.entries()].sort((a, b) => b[1].length - a[1].length).forEach(([sec, rs]) => {
      const pass = rs.filter(r => r.passes_screen).length;
      const roics = rs.map(r => r.roic).filter(v => v != null).sort((a, b) => a - b);
      const med = roics.length ? fmt.pct(roics[Math.floor(roics.length / 2)]) : '\u00b7';
      html += '<tr class="ghead"><td colspan="' + curCols().length + '"><div class="gh">'
        + '<span class="gname">' + esc(sec) + '</span>'
        + '<span class="gmeta">' + rs.length + ' companies</span>'
        + '<span class="gbarwrap"><span class="gbar" style="width:'
        + (100 * pass / rs.length).toFixed(0) + '%"></span></span>'
        + '<span class="gmeta">' + pass + ' pass</span>'
        + '<span class="gmeta gright">median ROIC ' + med + '</span>'
        + '</div></td></tr>';
      html += rs.map(rowHTML).join('');
    });
  }
  rowsEl.innerHTML = html;
  rowsEl.querySelectorAll('tr[data-cik]').forEach(tr =>
    tr.onclick = () => detail(tr.dataset.cik));
}

function heroChart(hist, w=760, h=170, pad=22){
  const yrs = hist.map(x=>x.fiscal_year);
  const rev = hist.map(x=>x.revenue||0), fcf = hist.map(x=>x.fcf||0);
  const hi = Math.max(Math.max(...rev), Math.max(...fcf)) || 1;
  const ih = h-32, step = (w-pad*2)/rev.length, bw = step*.46;
  let bars=''; const pts=[];
  rev.forEach((v,i)=>{ const cx=pad+step*i+step/2, bh=v/hi*ih;
    bars += '<rect x="'+(cx-bw/2).toFixed(1)+'" y="'+(ih-bh+6).toFixed(1)+'" width="'
         +bw.toFixed(1)+'" height="'+bh.toFixed(1)+'" rx="1.5" class="gl-l1"/>';
    pts.push([cx, ih - fcf[i]/hi*ih + 6]); });
  const line = pts.map(a=>a[0].toFixed(1)+','+a[1].toFixed(1)).join(' ');
  // The overlaid series takes the `up` token, as the approved company
  // page draws it; currentColor here is page ink and the two series then
  // differ only by shape.
  const dots = pts.map(a=>'<circle cx="'+a[0].toFixed(1)+'" cy="'+a[1].toFixed(1)
    +'" r="2.6" class="dot"/>').join('');
  const labs = yrs.map((y,i)=>'<text x="'+(pad+step*i+step/2).toFixed(1)+'" y="'+(h-6)
    +'" text-anchor="middle" class="ax">FY'+String(y).slice(2)+'</text>').join('');
  return '<svg class="hero" viewBox="0 0 '+w+' '+h+'" width="100%" height="'+h+'">'
    +bars+'<polyline points="'+line+'" class="mline"/>'+dots+labs+'</svg>';
}

function deviation(v, b, w=120, lowerIsBetter=false){
  if (v==null || !b || b.median==null) return '<span class="gl-na">\u00b7</span>';
  const half=w/2;
  // The IQR sets the scale. A percentile answers "where in the queue" and
  // nothing else — the 30th looks the same a hair under the median as at
  // half of it. This shows the SIZE of the gap and its direction.
  let span = (b.p25!=null && b.p75!=null && b.p75>b.p25) ? (b.p75-b.p25) : 0;
  if (!span) span = Math.abs(b.median) || 1;
  const frac=(v-b.median)/span, capped=Math.max(-2,Math.min(2,frac));
  const x=half+capped/2*half;
  const good = lowerIsBetter ? v<=b.median : v>=b.median;
  return '<svg class="gl gl-dev '+(good?'':'gl-down')+'" width="'+w+'" height="13" viewBox="0 0 '+w+' 13">'
    +'<line x1="0" y1="6.5" x2="'+w+'" y2="6.5" class="gl-track"/>'
    +'<rect x="'+Math.min(half,x).toFixed(1)+'" y="4" width="'+Math.abs(x-half).toFixed(1)
    +'" height="5" rx="1" fill="currentColor"/>'
    +'<line x1="'+half.toFixed(1)+'" y1="1" x2="'+half.toFixed(1)+'" y2="12" class="gl-median"/>'
    +(Math.abs(frac)<=2?'':'<circle cx="'+x.toFixed(1)+'" cy="6.5" r="2.4" fill="currentColor"/>')
    +'</svg>';
}
function coverage(b){
  // Both numbers were already in sector_benchmarks and neither was shown.
  // A median over 68 of 75 peers and one over 12 of 75 are different
  // grades of evidence.
  if (!b || !b.n_companies) return '';
  return (b.count && b.count < b.n_companies)
    ? b.count + ' of ' + b.n_companies + ' peers'
    : b.n_companies + ' peers';
}
function spread(v, b, w=140){
  if (v==null || !b || b.p25==null || b.p75==null) return '<span class="gl-na">·</span>';
  let lo=Math.min(b.p25,v), hi=Math.max(b.p75,v), rng=(hi-lo)||1;
  lo-=rng*.15; hi+=rng*.15; rng=hi-lo;
  const pos=x=>(x-lo)/rng*w;
  const cls=(b.median!=null && v>=b.median)?'':'gl-down';
  return '<svg class="gl '+cls+'" width="'+w+'" height="13" viewBox="0 0 '+w+' 13">'
    +'<line x1="0" y1="6.5" x2="'+w+'" y2="6.5" class="gl-track"/>'
    +'<rect x="'+pos(b.p25).toFixed(1)+'" y="3.5" width="'
    +Math.max(pos(b.p75)-pos(b.p25),1).toFixed(1)+'" height="6" rx="1" class="gl-l1"/>'
    +(b.median==null?'':'<line x1="'+pos(b.median).toFixed(1)+'" y1="2" x2="'
      +pos(b.median).toFixed(1)+'" y2="11" class="gl-tick"/>')
    +'<circle cx="'+pos(v).toFixed(1)+'" cy="6.5" r="3.2" fill="currentColor"/></svg>';
}

function detail(cik) {
  const r = D.companies.find(c => String(c.cik) === String(cik));
  if (!r) return;
  const hist = D.history[String(cik)] || [];
  const bench = D.benchmarks[r.sector] || {};
  if (location.hash !== '#c/' + r.ticker) location.hash = 'c/' + r.ticker;

  document.getElementById('dname').innerHTML = monogram(r.ticker)
    + '<span class="dtk">' + esc(r.ticker) + '</span> ' + esc(r.name || '');
  document.getElementById('dmeta').innerHTML = health(r)
    + ' <span class="dsc">' + (r.health_passed ?? '?') + '/' + (r.health_total ?? '?')
    + ' applicable checks</span> · ' + esc(r.sector || '')
    + ' · FY' + r.fiscal_year + ' as filed';

  // The four-tile KPI row, to the approved shape: one grid hairlined
  // apart rather than four boxes, so the rules are single-width.
  const kpi = (k,v,d,c) => '<div class="k"><div class="k-l">'+k+'</div>'
    + '<div class="k-v">'+v+'</div><div class="k-s '+(c||'')+'">'
    + (d||'')+'</div></div>';
  let ov = '<div class="co-kpi">'
    + kpi('Revenue', fmt.money(r.revenue),
        r.revenue_growth==null ? '' : fmt.pct(r.revenue_growth)+' year over year',
        (r.revenue_growth||0) >= 0 ? 'up' : 'down')
    + kpi('FCF margin', fmt.pct(r.fcf_margin),
        r.fcf==null ? '' : fmt.money(r.fcf)+' free cash flow')
    + kpi('ROIC', fmt.pct(r.roic),
        r.roe==null ? '' : 'ROE '+fmt.pct(r.roe))
    + kpi('Health', (r.health_passed==null||!r.health_total) ? ''
        : r.health_passed+' / '+r.health_total,
        r.health_total ? r.health_total+' checks applicable' : '')
    + '</div>';

  // The anchor visual is revenue against free cash flow, not price. This
  // site does not serve prices, and for a fundamentals tool that is the
  // more honest anchor anyway.
  if (hist.length > 1) ov += heroChart(hist)
    + '<div class="lg"><span><i class="sw"></i>Revenue</span>'
    + '<span><i class="swl"></i>Free cash flow</span></div>';

  // Ratio coverage, computed at build time from the schema and this
  // company's own row. Never a written-down number.
  ov += ratioCoverage(cik);

  let healthPane = '<h3>Health scorecard</h3><div class="checks">';
  D.thresholds.forEach(([k, label, cmp, t, kind]) => {
    const v = r[k], f = kind==='pct' ? fmt.pct : fmt.x;
    // An absent input is N/A, never a failure: a lender reports no gross
    // profit and is not thereby unhealthy.
    const st = v==null ? null : (cmp==='ge' ? v>=t : v<=t);
    healthPane += '<div class="chk '+(st===null?'na':st?'pass':'fail')+'">'
      + '<span class="dot">'+(st===null?'·':st?'●':'○')+'</span>'
      + '<span class="cn">'+label+'</span>'
      + '<span class="cv">'+(v==null?'n/a':f(v))+'</span>'
      + '<span class="ct">'+(cmp==='ge'?'≥ ':'≤ ')+f(t)+'</span></div>';
  });
  healthPane += '</div>';

  let html = '';
  if (hist.length) {
    // (field, label, lowerIsBetter). Colour marks the FAVOURABLE
    // direction, not the increase: the obvious rule paints a rising debt
    // column green, which reads as "good" to anyone scanning it. Any row
    // added here needs its polarity decided explicitly — cost of goods
    // sold, interest expense, total liabilities and the share count would
    // all take the flag.
    const keys = [['revenue','Revenue',false],['gross_profit','Gross profit',false],
      ['operating_income','Operating income',false],['net_income','Net income',false],
      ['ebitda','EBITDA',false],['operating_cash_flow','Operating cash flow',false],
      ['capex','Capital expenditure',true],['fcf','Free cash flow',false],
      ['total_assets','Total assets',false],['total_equity','Total equity',false],
      ['total_debt','Total debt',true]];
    html += '<h3>Financial statements</h3><table class="mini"><tr><th></th>'
      + hist.map(h=>'<th class="r">FY'+String(h.fiscal_year).slice(2)+'</th>').join('')
      + '<th></th></tr>'
      + keys.map(([k,label,lower]) => {
          const vs = hist.map(h=>h[k]);
          if (vs.every(v => v == null)) return '';
          const cells = vs.map((v, i) => {
            let cls = 'r';
            const prev = i ? vs[i-1] : null;
            if (i && v != null && prev != null && v !== prev)
              cls += ((lower ? v < prev : v > prev) ? ' pos' : ' neg');
            // An absent figure is an EMPTY cell, never a dash standing in
            // for a number in a column that is read down.
            return '<td class="'+cls+'">'+(v==null?'':fmt.money(v))+'</td>';
          }).join('');
          return '<tr><td>'+label
            + (lower ? '<span class="lowhint">lower is better</span>' : '')
            + '</td>' + cells
            + '<td class="g">'+spark(cik,k,46,14)+'</td></tr>';
        }).join('') + '</table>';
  }

  const cmps = [['gross_margin','Gross margin','pct'],
    ['operating_margin','Operating margin','pct'],['fcf_margin','FCF margin','pct'],
    ['roic','Return on capital','pct'],['roe','Return on equity','pct'],
    ['revenue_growth','Revenue growth','pct'],
    ['net_debt_to_ebitda','Net debt / EBITDA','x']]
    .filter(([k]) => bench[k] && bench[k].median != null && r[k] != null);
  let peers = '';
  if (cmps.length) {
    peers += '<h3>Position within ' + esc(r.sector || 'sector') + '</h3><table class="mini">'
      + cmps.map(([k,label,kind]) => {
          const f = kind==='pct' ? fmt.pct : fmt.x;
          return '<tr><td>'+label+'</td><td class="r">'+f(r[k])+'</td>'
            + '<td class="g">'+deviation(r[k], bench[k], 120, k==='net_debt_to_ebitda')+'</td>'
            + '<td class="dim">median '+f(bench[k].median)
            + ' · '+coverage(bench[k])+'</td></tr>';
        }).join('') + '</table>';
  }

  if (cmps.length) peers += '<p class="dim">Bars are centred on the sector '
    + 'median; one interquartile range is a quarter of the track. '
    + '<b>Descriptive colours: neither a signal nor a recommendation.</b></p>';

  // The tab bar, to the approved layout. Two panes have no data source
  // and say so in the pane: quarterly figures need a parser that does not
  // exist and an events feed needs a provider that is not wired. Neither
  // gets invented rows to fill it.
  const panes = [
    ['Overview', ov],
    ['Analysis', peers || gap('No sector comparison available',
      'A benchmark is reported only where the sector has enough '
      + 'constituents carrying the metric; a median over three companies '
      + 'is noise.')],
    ['Earnings', gap('Quarterly figures are not parsed yet',
      'The pipeline reads annual 10-K periods only, so there is no quarter '
      + 'to report, no comparison against consensus and no '
      + 'trailing-twelve-month figure. The 10-Q data sits in the same EDGAR '
      + 'companyfacts payload already being fetched; what is missing is a '
      + 'quarterly period parser in statements.py and somewhere to store '
      + 'the rows.')],
    ['Financials', html || gap('No filed history stored',
      'This company has no annual history rows in the loaded dataset.')],
    ['Events', gap('No events source is connected',
      'Earnings dates, dividend and split dates and economic releases each '
      + 'come from a different feed, and none is wired into the schema. The '
      + 'derived filing windows on the screener\u2019s rail are the only '
      + 'dated rows this project can produce from filings alone.')],
    ['Health', healthPane]
  ];
  const bar = '<div class="cotabs" id="cotabs">' + panes.map((p, i) =>
    '<button type="button" data-pane="' + i + '"'
    + (i ? '' : ' aria-selected="true"') + '>' + p[0] + '</button>').join('')
    + '</div>';
  const body = panes.map((p, i) => '<div class="copane" data-pane="' + i
    + '"' + (i ? ' hidden' : '') + '>' + p[1] + '</div>').join('');

  document.getElementById('dbody').innerHTML = bar + body
    + '<p class="dim pad">This page reports what the filed figures show. '
    + 'It contains no buy, sell or hold recommendation, and none should be '
    + 'inferred.</p>';
  document.getElementById('dlg').showModal();
}

// A pane with no data source, saying so plainly.
function gap(title, body){
  return '<div class="co-gap"><h3>' + esc(title) + '</h3><p>' + esc(body)
    + '</p></div>';
}

// Ratio coverage: eight categories, each out of ten named ratios defined
// once in finmodel/web/ratios.py. The counts are COMPUTED at build time
// from the schema and the company's own row, and a category that is empty
// names WHY — a column this schema never had is a different problem from
// a licence gate, and both are different from a filer that did not report.
function ratioCoverage(cik){
  const got = (D.coverage || {})[String(cik)];
  if (!got) return '';
  const total = D.coverage_total, names = D.coverage_names || [];
  const cells = got.map((c, i) => {
    let segs = '';
    for (let j = 0; j < total; j++) segs += '<i class="' + (j < c[0] ? 'on' : '') + '"></i>';
    const note = (!c[0] && c[1])
      ? '<b> \u00b7 ' + esc((D.coverage_why || {})[c[1]] || c[1]) + '</b>' : '';
    return '<div class="rc"><div class="rc-n">' + esc(names[i] || '')
      + '</div><div class="rc-b">' + segs + '</div><div class="rc-c">'
      + c[0] + ' of ' + total + note + '</div></div>';
  }).join('');
  return '<div class="cp"><div class="cp-h" role="heading" aria-level="2">'
    + '<span>Ratio coverage</span><em>what this page can compute today</em>'
    + '</div><div class="rgrid">' + cells + '</div></div>';
}

// Switching panes is a class flip, not a rerender: the dialog's content is
// already built, and rebuilding it on a tab click would redraw every SVG.
document.addEventListener('click', ev => {
  const btn = ev.target.closest ? ev.target.closest('.cotabs [data-pane]') : null;
  if (!btn) return;
  const i = btn.getAttribute('data-pane');
  document.querySelectorAll('.cotabs [data-pane]').forEach(
    b => b.setAttribute('aria-selected', b === btn ? 'true' : 'false'));
  document.querySelectorAll('.copane[data-pane]').forEach(
    p => { p.hidden = p.getAttribute('data-pane') !== i; });
});

document.getElementById('csv').onclick = () => {
  const keys = curCols().map(c => c[0]);
  const esc = v => v == null ? '' :
    /[",\\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : v;
  const csv = [keys.join(',')].concat(
    filtered().map(r => keys.map(k => esc(r[k])).join(','))).join('\\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv'}));
  a.download = 'screen.csv'; a.click(); URL.revokeObjectURL(a.href);
};

document.getElementById('theme').onclick = () => {
  // Dark is the default, so an unset attribute means dark and the first
  // click must go to light. Reading the attribute alone and flipping to
  // 'dark' would make the first press appear to do nothing.
  const now = document.documentElement.getAttribute('data-theme');
  const next = now === 'light' ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', next);
  try { localStorage.setItem('theme', next); } catch (e) {}
};
try {
  const saved = localStorage.getItem('theme');
  if (saved) document.documentElement.setAttribute('data-theme', saved);
} catch (e) {}

// The ratio-set control. Choosing a set swaps the columns AND the sort:
// a leverage set sorts ascending because a smaller net debt is the better
// reading. `lower` flips the sort and nothing else — colour on this page
// marks direction, and overloading it with judgement is the thing
// research.py refuses to do.
const rsetEl = document.getElementById('rset');
rsetEl.innerHTML = Object.entries(RSETS.sets)
  .map(([k, v]) => `<option value="${k}">${v.l}</option>`).join('');
function applyRset(){
  const set = RSETS.sets[rset];
  if (defaultSort || rsetAuto){
    sortKey = set.sort;
    sortAsc = !!(RSETS.meta[set.sort] && RSETS.meta[set.sort].lower);
    defaultSort = true;
  }
  // Valuation needs market_data, which models every one of its columns
  // and holds no rows. Say so, rather than let a wall of blanks read as
  // "no company in the index has a P/E".
  const note = document.getElementById('rsnote');
  note.textContent = set.priced ? RSETS.note : '';
  note.hidden = !set.priced;
  header(); render();
}
let rsetAuto = true;
rsetEl.addEventListener('change', () => {
  rset = rsetEl.value; rsetAuto = true; applyRset(); rsetAuto = false;
});

const sectors = [...new Set(D.companies.map(r => r.sector).filter(Boolean))].sort();
document.getElementById('sector').innerHTML +=
  sectors.map(s => `<option>${s}</option>`).join('');
['q','sector','passing','minhealth'].forEach(id =>
  document.getElementById(id).addEventListener('input', render));

// One line. The build date stays because the figures are annual 10-K and
// can be a year behind trading, so "when was this true" is part of the
// datum rather than a footnote about it.
document.getElementById('vintage').textContent =
  'SEC EDGAR \u00b7 built ' + D.built.slice(0, 10) + ' \u00b7 ' + D.disclaimer;
// Kept, in one sentence rather than a paragraph. This is the project's
// licensing position, not decoration: SEC filings are US government work
// and republishable, vendor price data is not, which is why market cap
// and P/E are absent. test_web.py asserts it is on the page — deleting it
// as "unnecessary" and relaxing that assertion to match would be removing
// a safeguard to tidy up.
document.getElementById('licence').textContent = D.serves_market_data
  ? 'Includes price-derived fields.'
  : 'Price fields omitted: SEC filings are US government work and public ' +
    'domain, vendor price data is not redistributable.';
document.getElementById('disc').remove();

statCards(); applyRset(); rsetAuto = false;

// The right rail's browser store and renderer, from web/rail.py so the
// panels, columns and empty states are defined once for both surfaces. It
// uses `esc` and `health` from this page.
__RAILJS__

// A company is addressable. Opening one writes #c/TICKER, so a link can be
// sent to someone and lands on that company rather than the bare table;
// closing clears it, and the browser back button closes the page because
// the hash is what opened it. Without this the detail view existed only as
// a modal that no URL could reach.
function routeFromHash(){
  const m = (location.hash || '').match(/^#c[/]([A-Za-z0-9.-]+)$/);
  const dlg = document.getElementById('dlg');
  if (!m) { if (dlg.open) dlg.close(); return; }
  const r = D.companies.find(c => (c.ticker || '').toUpperCase() === m[1].toUpperCase());
  if (r) detail(r.cik); else if (dlg.open) dlg.close();
}
addEventListener('hashchange', routeFromHash);
document.getElementById('dlg').addEventListener('close', () => {
  if (location.hash.startsWith('#c/')) history.replaceState(null, '', location.pathname);
});
routeFromHash();
</script>
</body>
</html>
"""


def atlas_sections(db) -> tuple[str, str]:
    """(sector strip, market summary) as two separate blocks.

    They are rendered into different places: the strip spans the page and
    the summary is the first card of the left column, so the rail starts
    beside the summary rather than below it. One read serves both.

    Decoration over a screener that stands on its own, so a failure here
    costs the strip and not the build: `atlas.from_database` swallows the
    read and an empty series renders no markup rather than an empty frame.
    """
    from finmodel.web import atlas
    series = atlas.from_database(db)
    if not series:
        return "", ""
    strip = '<section class="atlas">%s</section>' % atlas.strip_html(series)
    summary = (
        '<section class="atlas">%s</section>'
        '<p class="atlas-note">Each card above is the median '
        'free-cash-flow margin across that sector’s filers, by '
        'fiscal year. A year counts only where at least %d constituents '
        'have filed it, so the span and the filer count differ between '
        'cards — fiscal years do not align. A dotted rule marks zero '
        'wherever a sector’s median goes negative.</p>'
        % (atlas.summary_html(atlas.summary_statements(series)),
           atlas.MIN_FILERS))
    return strip, summary


def rail_section(db) -> str:
    """The right rail, with Upcoming resolved at build time.

    The two list panels ship with empty tables: their tickers are in the
    visitor's browser, so there is nothing for a build to put in them. The
    Upcoming panel is the opposite — the filing windows are the same for
    every visitor and derived from a scan of the whole history table, so it
    is computed once here rather than shipped as rows and a reducer.

    Like the sector strip, this must fail as decoration: a bad read gives
    an empty panel that says what it is waiting on, and the screener beside
    it is untouched.
    """
    from finmodel.web import rail

    try:
        rows = db.filing_period_rows()
    except Exception:
        rows = []
    upcoming = rail.upcoming_html(rows, serve_market_data=SERVE_MARKET_DATA)
    return rail.rail_html(upcoming=upcoming, href_fmt="#c/{t}")


def build(db, title: str) -> str:
    from finmodel.web import (atlas as _atlas, detail as _detail,
                              rail as _rail, ratio_sets as _rsets,
                              ratios as _ratios)

    data = collect(db)
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False)
    # </script> inside the JSON would terminate the block early.
    payload = payload.replace("</", "<\\/")
    _strip, _summary = atlas_sections(db)
    return (TEMPLATE
            .replace("__TITLE__", title)
            .replace("__ATLASSTRIP__", _strip)
            .replace("__ATLASSUM__", _summary)
            .replace("__RAILJS__", _rail.rail_js())
            .replace("__RSETS__", _rsets.spec_json())
            .replace("__RAIL__", rail_section(db))
            .replace("__DATA__", payload)
            .replace("__LIGHT__", _tok.css_vars_compat(False))
            .replace("__DARK__", _tok.css_vars_compat(True))
            .replace("__ATLASCSS__", _atlas.CSS + _ATLAS_PAGE_CSS
                     + _rail.CSS + _ratios.CSS + _rsets.CSS + _detail.CSS
                     + _DETAIL_CSS)
            .replace("__GLYPHCSS__", _GLYPH_CSS))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default="site/index.html")
    # The page is the Market Atlas dashboard now: sector strip, market
    # summary, then the screener table. The title follows it.
    ap.add_argument("--title", default="Market Atlas \u00b7 S&P 500")
    args = ap.parse_args()

    from finmodel.web.store import Database

    db = Database()
    if (db.stats().get("companies") or 0) == 0:
        print("No data loaded. Run: python worker.py --sp500")
        return 1

    html = build(db, args.title)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print("wrote %s (%.1f MB)" % (out, out.stat().st_size / 1e6))
    if not SERVE_MARKET_DATA:
        print("price-derived fields omitted (SERVE_MARKET_DATA is not true)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
