#!/usr/bin/env python3
"""Fetch company logos once, at build time, into site/logos/.

    python fetch_logos.py --out site/logos            # all tickers in the DB
    python fetch_logos.py --out site/logos --limit 20 # smoke test

WHY THIS EXISTS RATHER THAN AN <img src="https://some-vendor/NVDA.png">
----------------------------------------------------------------------
Hotlinking a logo service is one line of HTML and three real costs:

  * **Every visitor is reported to the vendor.** 497 rows is 497 requests
    per page load, each carrying the viewer's IP and referrer. This
    project withholds price data because redistributing it is not ours to
    do; handing a third party a traffic log of everyone who reads the
    site is the larger concession of the two, and it would be made
    silently.
  * **The page breaks when they change their mind.** Free logo endpoints
    get rate limits, keys, or retired. The failure is 497 broken images
    at once, on a page nobody is watching.
  * **It is slow.** Several hundred cross-origin image requests compete
    with the page's own rendering.

Fetched once and committed, the site serves them from its own origin:
no third-party call at view time, no runtime dependency, and the images
are in version control where a bad one can be seen and removed.

The logos remain the trademarks of their owners. They are used here to
identify the company whose filings are being shown, which is what
nominative use covers — the same basis on which every financial site
displays them. They are deliberately small, unmodified, and never
presented as endorsement.

SOURCES
-------
Keyed on TICKER, because this project has no domain for any company —
SEC filings do not carry a website, so the domain-keyed services
(Clearbit and friends) have nothing to look up. Sources are tried in
order and the first that returns a plausible image wins; the report says
which one answered, because a source that quietly starts returning a
1x1 placeholder for everything looks identical to success otherwise.
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Tried in order. The company's OWN domain comes first and the vendors are
# the fallback, because a company serving its own mark is the one source
# with no redistribution question attached to it at all.
DOMAIN_SOURCES = [
    ("own-site", "https://{d}/apple-touch-icon.png"),
    ("own-site", "https://{d}/apple-touch-icon-precomposed.png"),
    ("own-site", "https://www.{d}/apple-touch-icon.png"),
    ("google-s2", "https://www.google.com/s2/favicons?domain={d}&sz=64"),
]
TICKER_SOURCES = [
    ("parqet", "https://assets.parqet.com/logos/symbol/{t}?format=png&size=96"),
    ("fmp", "https://financialmodelingprep.com/image-stock/{t}.png"),
    ("eodhd", "https://eodhd.com/img/logos/US/{t}.png"),
]

SIZE = 48          # rendered at 19-24 CSS px; 48 covers 2x displays
MIN_BYTES = 256    # anything smaller is a placeholder or an error page
CI = os.environ.get("GITHUB_ACTIONS") == "true"


def say(line: str) -> None:
    print(("::notice::" if CI else "") + line, flush=True)


def _norm(ticker: str) -> str:
    """BRK-B is BRK.B at some vendors and BRK-B at others; try as given."""
    return ticker.strip().upper()


def domain_of(website: str | None) -> str | None:
    """Bare host from a Yahoo `website` value."""
    if not website:
        return None
    d = str(website).strip().lower()
    for pre in ("https://", "http://"):
        if d.startswith(pre):
            d = d[len(pre):]
    d = d.split("/")[0].split("?")[0]
    if d.startswith("www."):
        d = d[4:]
    return d or None


def _ok(content, Image):
    """A 200 is not an image. Vendors serve HTML error pages and 1x1 GIFs
    with a 200 and the right content-type, which count as success on every
    check except actually decoding them."""
    if len(content) < MIN_BYTES:
        return None
    try:
        im = Image.open(io.BytesIO(content))
        im.load()
    except Exception:
        return None
    return im if min(im.size) >= 16 else None


def fetch_one(session, ticker: str, website: str | None = None,
              timeout: float = 8.0):
    """Return (source_name, png_bytes) or (None, None)."""
    from PIL import Image

    attempts = []
    d = domain_of(website)
    if d:
        attempts += [(n, u.format(d=d)) for n, u in DOMAIN_SOURCES]
    attempts += [(n, u.format(t=v))
                 for n, u in TICKER_SOURCES
                 for v in dict.fromkeys([_norm(ticker),
                                         _norm(ticker).replace("-", ".")])]

    for name, url in attempts:
        if True:
            try:
                r = session.get(url, timeout=timeout)
            except Exception:
                continue
            if r.status_code != 200:
                continue
            im = _ok(r.content, Image)
            if im is None:
                continue
            im = im.convert("RGBA")
            im.thumbnail((SIZE, SIZE), Image.LANCZOS)
            # Square canvas so every tile aligns regardless of aspect.
            canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
            canvas.paste(im, ((SIZE - im.size[0]) // 2,
                              (SIZE - im.size[1]) // 2), im)
            buf = io.BytesIO()
            canvas.save(buf, format="PNG", optimize=True)
            return name, buf.getvalue()
    return None, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="site/logos")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--db", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--force", action="store_true",
                    help="refetch tickers already on disk")
    args = ap.parse_args()

    import requests
    from finmodel.web.store import Database

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    store = Database(args.db) if args.db else Database()
    with store.connect() as conn:
        try:
            rows = list(conn.execute(
                "SELECT c.ticker, m.website FROM companies c "
                "LEFT JOIN market_data m ON m.cik = c.cik "
                "WHERE c.ticker IS NOT NULL ORDER BY c.ticker"))
        except Exception:
            # market_data has no website column yet (database predates the
            # profile pass that collects it) — fall back to tickers alone.
            rows = [(r[0], None) for r in conn.execute(
                "SELECT ticker FROM companies WHERE ticker IS NOT NULL "
                "ORDER BY ticker")]
    tickers = [r[0] for r in rows]
    sites = {r[0]: r[1] for r in rows}
    if args.limit:
        tickers = tickers[:args.limit]
    have_sites = sum(1 for v in sites.values() if v)
    say("logos: %d tickers, %d with a website on file, output %s"
        % (len(tickers), have_sites, out))
    if not have_sites:
        say("  no websites on file — the company's own domain cannot be "
            "tried, so this falls back to the ticker vendors. Run the "
            "Yahoo profile pass first to collect them.")

    session = requests.Session()
    session.headers["User-Agent"] = os.environ.get(
        "EDGAR_USER_AGENT", "stockscreener logo fetch")

    got, missing, cached, by_source = 0, [], 0, {}
    for i, t in enumerate(tickers, 1):
        dest = out / ("%s.png" % _norm(t))
        if dest.exists() and not args.force:
            cached += 1
            got += 1
            continue
        src, data = fetch_one(session, t, sites.get(t))
        if data:
            dest.write_bytes(data)
            got += 1
            by_source[src] = by_source.get(src, 0) + 1
        else:
            missing.append(t)
        if i % 50 == 0:
            say("  %d/%d  found %d  missing %d" % (i, len(tickers), got, len(missing)))
        time.sleep(0.05)           # courtesy, not a rate limit we were given

    say("logos: %d of %d (%d already cached)" % (got, len(tickers), cached))
    for k, v in sorted(by_source.items(), key=lambda kv: -kv[1]):
        say("  source %-8s %d" % (k, v))
    if missing:
        say("  missing (%d): %s" % (len(missing), " ".join(missing[:40])))
        say("  these fall back to the ticker monogram, which is why the "
            "page does not depend on this step succeeding")

    # A source that silently starts returning one placeholder for every
    # ticker looks exactly like success from the counts alone, so check
    # that the images are actually different from one another.
    sizes = {p.stat().st_size for p in out.glob("*.png")}
    if len(sizes) < max(3, got // 20) and got > 10:
        say("::warning::logo files are suspiciously uniform (%d distinct "
            "sizes across %d files) — a source may be serving a "
            "placeholder" % (len(sizes), got))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
