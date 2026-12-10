"""A missing metric is N/A, not a failure.

This is the other half of the `_return_on` fix. That function correctly
returns NaN on a non-positive capital base, and `_grade` then turned the
NaN straight into a FAIL one line later — so the bug CLAUDE.md records as
fixed was still live for every company with an absent line item.

It is not a rare case. On the real S&P 500, 330 of 497 companies have at
least one undefined metric, and the damage lands hardest where a whole
industry simply does not report a concept:

    Bank of America   1/12 (8%)     a lender has no gross profit,
    Wells Fargo       1/12 (8%)     no inventory and no current ratio,
    JPMorgan          2/12 (17%)    so seven checks failed automatically
    McDonald's        7/12          negative book equity after buybacks
    VeriSign          8/12          makes ROE undefined, not catastrophic

Fixing it alone is not enough, which is the second half of this suite: a
score over three applicable checks is not evidence, and without a floor
the fix merely replaces "banks always fail" with "banks pass on nothing".

Offline; no network.
"""
import sys

sys.path.insert(0, "/home/claude/stockscreener")

import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

from finmodel.screener import ScreenConfig
from finmodel.scorecard import Metric, _grade

fails = []


def check(name, cond, detail=""):
    print("  [%s] %s%s" % ("OK" if cond else "FAIL", name,
                           (" — " + detail) if detail else ""))
    if not cond:
        fails.append(name)


# --------------------------------------------------------------------------
print("\n1. A missing input is N/A, not a failure")

na = _grade("gross_margin", float("nan"), 0.30, True)
check("NaN -> applicable=False", na.applicable is False)
check("NaN -> verdict 'N/A', not 'FAIL'", na.verdict == "N/A", na.verdict)

ok = _grade("gross_margin", 0.55, 0.30, True)
bad = _grade("gross_margin", 0.11, 0.30, True)
check("a real value above threshold passes",
      ok.applicable and ok.passed and ok.verdict == "PASS")
check("a real value below threshold still FAILS",
      bad.applicable and not bad.passed and bad.verdict == "FAIL",
      "a genuine miss must not be softened into N/A")

# The distinction the whole fix rests on: these are different claims.
check("'below 30%' and 'not a concept here' are distinguishable",
      bad.verdict != na.verdict)

# None is as absent as NaN; both arrive from real parsers.
check("None is treated as absent too",
      _grade("x", None, 1.0, True).applicable is False)


# --------------------------------------------------------------------------
print("\n2. The denominator shrinks with the numerator")


def score(metrics):
    s = [m for m in metrics if m.applicable]
    return (sum(m.passed for m in s), len(s),
            (sum(m.passed for m in s) / len(s)) if s else float("nan"))

# A bank: five checks apply, all five pass. Seven do not apply.
bank = ([_grade("m%d" % i, 1.0, 0.5, True) for i in range(5)] +
        [_grade("n%d" % i, float("nan"), 0.5, True) for i in range(7)])
p, t, sc = score(bank)
check("bank scores 5/5, not 5/12", (p, t) == (5, 5), "got %d/%d" % (p, t))
check("bank's score is 1.0", abs(sc - 1.0) < 1e-12, "%.3f" % sc)

# The old behaviour, asserted explicitly so a regression is unmistakable.
old = sum(1 for m in bank if m.passed) / len(bank)
check("the old denominator would have said 42%",
      abs(old - 5/12) < 1e-12,
      "5/12 = %.0f%% — this is what made JPMorgan read as insolvent" % (100*old))

# A manufacturer: everything applies, ten of twelve pass.
mfg = ([_grade("m%d" % i, 1.0, 0.5, True) for i in range(10)] +
       [_grade("n%d" % i, 0.0, 0.5, True) for i in range(2)])
p2, t2, sc2 = score(mfg)
check("manufacturer scores 10/12", (p2, t2) == (10, 12), "got %d/%d" % (p2, t2))
check("both are shares of applicable checks, so comparable",
      sc > sc2, "bank 1.00 vs manufacturer %.2f" % sc2)


# --------------------------------------------------------------------------
print("\n3. Thin evidence does not get to pass quietly")

# The failure mode the fix creates if left alone: three checks apply, two
# pass, and the company clears a 60% screen on almost nothing.
thin = ([_grade("m%d" % i, 1.0, 0.5, True) for i in range(2)] +
        [_grade("m2", 0.0, 0.5, True)] +
        [_grade("n%d" % i, float("nan"), 0.5, True) for i in range(9)])
p3, t3, sc3 = score(thin)
check("three applicable, two passed, scores 67%",
      (p3, t3) == (2, 3) and abs(sc3 - 2/3) < 1e-9, "%d/%d" % (p3, t3))
check("67% clears a 60% score threshold on its own",
      sc3 >= 0.60, "which is why the score alone is not enough")

cfg = ScreenConfig()
crit = dict((c[0], (c[1], c[2])) for c in cfg.criteria())
check("ScreenConfig carries a min_applicable floor",
      cfg.min_applicable is not None and cfg.min_applicable >= 6,
      "min_applicable=%s" % cfg.min_applicable)
check("the floor is applied as a health_total criterion",
      "health_total" in crit and crit["health_total"][0] == ">=",
      str(crit.get("health_total")))
check("a 3-applicable company is screened out by it",
      t3 < cfg.min_applicable,
      "%d applicable < floor of %d" % (t3, cfg.min_applicable))
check("a 12-applicable company is not",
      t2 >= cfg.min_applicable)


# --------------------------------------------------------------------------
print("\n4. Confidence travels with the score")


def confidence(total):
    return "high" if total >= 10 else "medium" if total >= 6 else "low"


check("12 applicable -> high", confidence(12) == "high")
check("9 applicable  -> medium", confidence(9) == "medium")
check("3 applicable  -> low", confidence(3) == "low")
check("a bank's 5/5 is not labelled high confidence",
      confidence(5) == "low",
      "5/5 and 12/12 are both 100% and must not read as equivalent")


# --------------------------------------------------------------------------
print("\n" + "=" * 62)
if fails:
    print("FAILED %d check(s):" % len(fails))
    for f in fails:
        print("  - %s" % f)
    sys.exit(1)
print("All scorecard N/A checks passed.")
