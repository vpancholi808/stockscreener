"""Matching Kalshi markets to companies, and refusing to when unsure.

A wrong prediction on a company page is worse than no prediction. It
looks authoritative, it sits beside audited figures, and nothing on the
page tells the reader it arrived by regex. So the false-positive cases
below matter more than the true positives, and under-matching is the
intended failure mode.

Offline; no network.
"""
import sys

sys.path.insert(0, "/home/claude/stockscreener")

from fetch_kalshi import match_rule, name_tokens

fails = []


def check(name, cond, detail=""):
    print("  [%s] %s%s" % ("OK" if cond else "FAIL", name,
                           (" — " + detail) if detail else ""))
    if not cond:
        fails.append(name)


# (ticker, filer name, market text, should_match)
CASES = [
    # --- must match ------------------------------------------------------
    ("NVDA", "NVIDIA CORP", "Will NVDA close above $200 this week?", True),
    ("TSLA", "Tesla, Inc.", "Will Tesla and SpaceX merge in 2026?", True),
    ("MSFT", "MICROSOFT CORPORATION", "Microsoft to announce layoffs?", True),
    ("BA", "The Boeing Company", "Boeing 737 deliveries in Q1?", True),
    ("XOM", "Exxon Mobil Corporation", "Exxon to exit Guyana?", True),
    # The descriptive half of a name must not outrank the distinctive half.
    # Ranking tokens by length picks "motor" over "ford" and then misses
    # every market that says Ford.
    ("F", "Ford Motor Company", "Will Ford recall more than 1M vehicles?", True),

    # --- must NOT match: the whole reason the rules are strict -----------
    ("AAPL", "Apple Inc.", "Apple harvest yields in Washington state", False),
    ("TGT", "Target Corporation", "Will the Fed hit its inflation target?", False),
    ("GPS", "Gap Inc.", "Will the wage gap narrow in 2027?", False),
    ("GE", "GENERAL ELECTRIC CO", "Will general electric prices rise?", False),
    ("UNH", "UnitedHealth Group", "Will United Airlines cancel flights?", False),
    ("V", "Visa Inc.", "Will the H-1B visa cap be raised?", False),
    ("BLK", "BlackRock, Inc.", "Will the block grant pass?", False),
    ("ALL", "The Allstate Corporation", "Will all states legalise it?", False),
]

print("\n1. Matching, in both directions")
for ticker, name, text, want in CASES:
    got, rule = match_rule(ticker, name, text)
    check("%-5s %-38s -> %s" % (ticker, text[:38], "match" if want else "no match"),
          got == want, ("got %s via %s" % (got, rule)) if got != want else (rule or ""))

print("\n2. The rules that make it strict")
check("an UPPERCASE ticker is matched as a whole word",
      match_rule("NVDA", "NVIDIA CORP", "NVDA rallies")[0])
# Case is the signal. A great many tickers are ordinary English words —
# ALL (Allstate), IT (Gartner), ON (ON Semiconductor), SO, CAT, KEY, NOW,
# WELL, LUV, EAT — so lowercasing before the ticker test makes "Will all
# states legalise it?" match Allstate, Gartner and ON Semiconductor at
# once. This suite caught exactly that.
check("a lowercase word that happens to be a ticker is not",
      not match_rule("ALL", "The Allstate Corporation",
                     "Will all states legalise it?")[0])
check("...and the real ticker still matches in caps",
      match_rule("ALL", "The Allstate Corporation",
                 "ALL to report Q4 above estimates?")[0])
for _tk, _nm, _txt in (("IT", "Gartner Inc", "Will it rain in Chicago?"),
                       ("ON", "ON Semiconductor", "Will the deal go on?"),
                       ("CAT", "Caterpillar Inc", "Will the cat meme trend?")):
    check("word-ticker %-3s is not matched by its lowercase word" % _tk,
          not match_rule(_tk, _nm, _txt)[0])
check("an ALL-CAPS headline cannot carry a ticker match",
      not match_rule("ALL", "The Allstate Corporation",
                     "WILL ALL STATES LEGALISE IT THIS YEAR?")[0],
      "every ticker in a shouting title would match by accident")
check("a ticker inside another word is not",
      not match_rule("F", "Ford Motor Company", "fortune 500 shuffle")[0],
      "substring matching on short tickers matches almost everything")
check("legal suffixes never carry a match",
      not match_rule("ZZZZ", "Example Holdings Inc", "holdings inc announce")[0],
      "'holdings', 'inc', 'corp' appear in hundreds of filer names")
check("a generic single word needs the ticker",
      not match_rule("AAPL", "Apple Inc.", "apple prices fall")[0]
      and match_rule("AAPL", "Apple Inc.", "AAPL above 300?")[0])

print("\n3. Tokenising a filer name")
toks = name_tokens("JPMORGAN CHASE & CO")
check("stop words are dropped", "co" not in toks, str(toks))
check("the distinctive token survives", "jpmorgan" in toks, str(toks))
check("an empty name yields nothing", name_tokens("") == [])
check("a name of only stop words yields nothing",
      name_tokens("The Company Inc Holdings") == [],
      str(name_tokens("The Company Inc Holdings")))

# Every match records the rule that produced it, so a bad one can be
# traced to the pattern rather than guessed at.
print("\n4. Provenance")
_, rule = match_rule("TSLA", "Tesla, Inc.", "Will Tesla merge with SpaceX?")
check("a name match names the token it used", rule and rule.startswith("name:"), rule)
_, rule2 = match_rule("NVDA", "NVIDIA CORP", "NVDA above 200?")
check("a ticker match says so", rule2 == "ticker", rule2)

print("\n" + "=" * 62)
if fails:
    print("FAILED %d check(s):" % len(fails))
    for f in fails:
        print("  - %s" % f)
    sys.exit(1)
print("All Kalshi matching checks passed.")
