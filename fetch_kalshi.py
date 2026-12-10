#!/usr/bin/env python3
"""Find Kalshi event contracts that refer to companies in the universe.

    python fetch_kalshi.py --probe            # what exists, print only
    python fetch_kalshi.py --out site/kalshi.json

Kalshi is a CFTC-regulated exchange for event contracts. Its public API
needs no key for reading markets.

WHAT THIS CAN AND CANNOT DO
---------------------------
There is no per-company market for the S&P 500. Kalshi's categories are
elections, politics, sports, culture, crypto, commodities, weather,
economics, finance, companies and tech — and the "companies" ones are
newsworthy one-offs ("will Tesla and SpaceX merge") concentrated in a
handful of mega-caps. Expect a few dozen names out of 497 to have
anything at all, and most of the index to have nothing, permanently. A
section that renders for 3% of companies is the realistic outcome, which
is why the page only draws it when there is something to draw.

MATCHING IS THE DANGEROUS PART
------------------------------
Kalshi market titles are free text. Matching them to tickers by substring
is how a page ends up showing a market about apple harvests on Apple
Inc's page, or any market containing the word "target" on Target's. A
wrong prediction on a company page is worse than no prediction: it looks
authoritative, it sits beside audited figures, and nothing on the page
tells the reader it was matched by a regex.

So matching here is deliberately strict and conservative:

  * the company's distinctive name token must appear as a WHOLE WORD,
  * single-word generic names (Target, Gap, Apple as a fruit) require the
    ticker itself to appear, or are skipped,
  * every match records the rule that produced it, so a bad one can be
    traced rather than guessed at.

Under-matching is the intended failure mode. A missing section costs
nothing; a wrong one is a correctness bug on a page of audited numbers.

LICENSING AND POSTURE — read before enabling this on a public site
------------------------------------------------------------------
Two things make this different from the rest of the page, and both are
the operator's call rather than a technical detail:

  * Kalshi quotes are vendor market data, the same category as the Yahoo
    prices this project withholds behind SERVE_MARKET_DATA. The output
    here is therefore gated the same way.
  * Kalshi contracts are tradeable regulated derivatives. A live contract
    price sitting under a health scorecard reads as a view even when
    neither element is one — and research.py has no buy/sell field
    precisely to avoid that reading. The rendering keeps the quote
    labelled as a third-party market and never mixes it into a score.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

API = "https://api.elections.kalshi.com/trade-api/v2/markets"
CI = os.environ.get("GITHUB_ACTIONS") == "true"

# Names too generic to match on their own: the word appears constantly in
# markets that have nothing to do with the company.
GENERIC = {
    "target", "gap", "apple", "visa", "match", "block", "centene", "corning",
    "general", "american", "united", "first", "public", "global", "nike",
    "amazon", "ball", "best", "host", "news", "paramount", "sphere",
}

STOP = {
    "inc", "corp", "corporation", "company", "co", "the", "plc", "ltd",
    "holdings", "holding", "group", "international", "incorporated", "sa",
    "nv", "ag", "class", "common", "stock", "and", "of", "new", "trust",
    "limited", "lp", "llc", "technologies", "technology", "systems",
    "industries", "enterprises", "services", "solutions", "partners",
    "motor", "motors", "energy", "financial", "bancorp", "bank", "brands",
    "communications", "resources", "properties", "pharmaceuticals", "labs",
    "laboratories", "materials", "products", "stores", "electric",
}


def say(line: str) -> None:
    print(("::notice::" if CI else "") + line, flush=True)


def name_tokens(name: str) -> list[str]:
    """Distinctive words in a filer name, longest first."""
    words = re.findall(r"[A-Za-z][A-Za-z'&.-]+", (name or "").lower())
    out = [w.strip(".-'&") for w in words]
    out = [w for w in out if len(w) > 2 and w not in STOP]
    return sorted(set(out), key=len, reverse=True)


def match_rule(ticker: str, name: str, text: str):
    """Return (matched, rule) for one market's text.

    Strict by construction: see the module docstring on why under-matching
    is the intended failure mode here.
    """
    t = text.lower()
    tk = (ticker or "").strip().upper()

    # 1. The ticker as a whole word, matched CASE-SENSITIVELY against the
    #    original text. Lowercasing first looks harmless and is not: a
    #    great many tickers are ordinary English words — ALL (Allstate),
    #    IT (Gartner), ON (ON Semiconductor), SO (Southern), CAT, KEY, NOW,
    #    WELL, LUV, EAT — and "Will all states legalise it?" then matches
    #    Allstate, Gartner and ON Semiconductor at once. Market titles
    #    write tickers in caps, so case is the signal that separates the
    #    ticker from the word.
    if tk and re.search(r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(tk), text):
        # An all-caps headline would match any ticker in it by accident,
        # so a title shouting in capitals cannot carry a ticker match.
        letters = [c for c in text if c.isalpha()]
        if letters and sum(c.isupper() for c in letters) / len(letters) < 0.6:
            return True, "ticker"

    toks = name_tokens(name)
    if not toks:
        return False, None

    # 2. Any distinctive name token as a whole word — not only the
    #    longest. Ranking by length picks "motor" over "ford" for Ford
    #    Motor Company and then misses every market that says Ford, so the
    #    descriptive half of a name has to be on STOP instead.
    #    Never a token on the generic list, which matches constantly by
    #    coincidence and is how a page ends up showing a market about
    #    fruit on Apple Inc's page.
    for tok in toks:
        if tok in GENERIC or len(tok) < 4:
            continue
        if re.search(r"\b%s\b" % re.escape(tok), t):
            return True, "name:%s" % tok
    return False, None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--db", default=os.environ.get("DATABASE_URL", ""))
    ap.add_argument("--pages", type=int, default=20, help="200 markets each")
    args = ap.parse_args()

    import requests
    from finmodel.web.store import Database

    db = Database(args.db) if args.db else Database()
    with db.connect() as conn:
        companies = [(r[0], r[1], r[2]) for r in conn.execute(
            "SELECT cik, ticker, name FROM companies WHERE ticker IS NOT NULL")]
    say("universe: %d companies" % len(companies))

    session = requests.Session()
    markets, cursor = [], None
    for _ in range(args.pages):
        params = {"limit": 200, "status": "open"}
        if cursor:
            params["cursor"] = cursor
        try:
            r = session.get(API, params=params, timeout=15)
            r.raise_for_status()
            payload = r.json()
        except Exception as exc:
            say("::warning::Kalshi request failed: %s" % str(exc)[:160])
            break
        batch = payload.get("markets") or []
        markets.extend(batch)
        cursor = payload.get("cursor")
        if not cursor or not batch:
            break
    say("fetched %d open markets" % len(markets))
    if not markets:
        say("no markets returned — nothing to match, and the company page "
            "simply omits the section")
        return 0

    hits: dict = {}
    for cik, ticker, name in companies:
        for m in markets:
            text = " ".join(str(m.get(k) or "") for k in
                            ("title", "subtitle", "yes_sub_title", "event_ticker"))
            ok, rule = match_rule(ticker, name, text)
            if not ok:
                continue
            hits.setdefault(str(cik), []).append({
                "ticker": m.get("ticker"),
                "title": m.get("title"),
                "subtitle": m.get("subtitle") or m.get("yes_sub_title"),
                # cents on a $1 contract: the market's implied probability
                "yes": m.get("yes_bid"), "no": m.get("no_bid"),
                "close": m.get("close_time"),
                "volume": m.get("volume"),
                "rule": rule,
                "url": "https://kalshi.com/markets/" + str(m.get("event_ticker") or ""),
            })

    say("matched %d of %d companies (%.1f%%)"
        % (len(hits), len(companies), 100 * len(hits) / max(len(companies), 1)))
    by_rule: dict = {}
    for v in hits.values():
        for h in v:
            by_rule[h["rule"].split(":")[0]] = by_rule.get(h["rule"].split(":")[0], 0) + 1
    for k, v in sorted(by_rule.items(), key=lambda kv: -kv[1]):
        say("  matched by %-8s %d" % (k, v))

    name_by_cik = {str(c): n for c, t, n in companies}
    for cik, v in list(hits.items())[:15]:
        say("  %-26s %s" % (name_by_cik.get(cik, cik)[:26], v[0]["title"][:70]))

    if args.out and not args.probe:
        Path(args.out).write_text(json.dumps(hits, indent=0))
        say("wrote %s (%d companies)" % (args.out, len(hits)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
