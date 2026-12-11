"""Known-answer tests for the Treasury par yield curve parser.

Offline. The network call lives in `fetch` and is exercised in CI; the
parsing, the unit conversion and the gap handling are all here, because a
module that can only be tested live is a module that is not tested.
"""
from __future__ import annotations

import sys
from datetime import date

from finmodel.data import rates

PASS = FAIL = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {label}")
    else:
        FAIL += 1
        print(f"  FAIL {label}" + (f"  -- {detail}" if detail else ""))


def raises(label: str, fn, exc=ValueError, needle: str = "") -> None:
    global PASS, FAIL
    try:
        fn()
    except exc as e:
        if needle and needle.lower() not in str(e).lower():
            FAIL += 1
            print(f"  FAIL {label}  -- raised but message lacked {needle!r}: {e}")
            return
        PASS += 1
        print(f"  ok   {label}")
    except Exception as e:                                  # noqa: BLE001
        FAIL += 1
        print(f"  FAIL {label}  -- wrong exception {type(e).__name__}: {e}")
    else:
        FAIL += 1
        print(f"  FAIL {label}  -- did not raise")


# Treasury's modern header spelling.
MODERN = """\
Date,1 Mo,3 Mo,6 Mo,1 Yr,2 Yr,5 Yr,7 Yr,10 Yr,20 Yr,30 Yr
12/09/2026,4.55,4.48,4.39,4.26,4.05,4.02,4.12,4.21,4.58,4.49
12/08/2026,4.56,4.50,4.41,4.28,4.08,4.05,4.15,4.24,4.60,4.52
12/05/2026,4.57,4.51,4.43,4.31,4.12,4.09,4.19,4.28,4.63,4.55
"""

# The older spelling, which the parser must also accept.
LEGACY = """\
Date,1 Month,3 Month,1 Year,10 Year,30 Year
01/03/2011,0.14,0.15,0.29,3.36,4.39
"""


def main() -> int:
    print("Treasury par yield curve")

    # ---- parsing and ordering -------------------------------------------
    cs = rates.parse_csv(MODERN)
    check("three curves parsed", len(cs) == 3, f"got {len(cs)}")
    check("newest first", [c.as_of for c in cs] ==
          [date(2026, 12, 9), date(2026, 12, 8), date(2026, 12, 5)],
          str([c.as_of for c in cs]))

    # ---- the unit conversion, which is the likeliest bug ----------------
    top = cs[0]
    check("10y is a FRACTION not a percent", abs(top.rate("10y") - 0.0421) < 1e-12,
          f"got {top.rate('10y')!r}")
    check("3m parsed", abs(top.rate("3m") - 0.0448) < 1e-12, f"{top.rate('3m')!r}")
    check("30y parsed", abs(top.rate("30y") - 0.0449) < 1e-12, f"{top.rate('30y')!r}")
    check("every tenor is below 25%",
          all(0.0 <= v <= 0.25 for v in top.yields.values()))

    # ---- header variants -------------------------------------------------
    legacy = rates.parse_csv(LEGACY)
    check("legacy '10 Year' header accepted",
          len(legacy) == 1 and abs(legacy[0].rate("10y") - 0.0336) < 1e-12,
          str(legacy and legacy[0].yields))
    check("legacy '1 Month' maps to 1m",
          legacy and abs(legacy[0].rate("1m") - 0.0014) < 1e-12)

    # ---- the rejection that keeps a 421% risk-free rate out -------------
    already_fraction = "Date,10 Yr\n12/09/2026,421.0\n"
    raises("a percent-of-a-percent is rejected",
           lambda: rates.parse_csv(already_fraction), ValueError, "outside")
    raises("a negative yield is rejected",
           lambda: rates.parse_csv("Date,10 Yr\n12/09/2026,-3.0\n"),
           ValueError, "outside")
    raises("unrecognised headers raise rather than return nothing",
           lambda: rates.parse_csv("Date,Ten Year\n12/09/2026,4.21\n"),
           ValueError, "tenor columns")

    # ---- missing cells ---------------------------------------------------
    holes = "Date,1 Mo,10 Yr,30 Yr\n12/09/2026,4.55,N/A,\n"
    c = rates.parse_csv(holes)[0]
    check("N/A cell is absent, not zero", c.rate("10y") is None, repr(c.rate("10y")))
    check("empty cell is absent, not zero", c.rate("30y") is None)
    check("the row still yields what it has", abs(c.rate("1m") - 0.0455) < 1e-12)

    # ---- gaps: walk back, never interpolate -----------------------------
    # 2026-12-06 and -07 are a weekend: no observation exists at all.
    rate, when = rates.risk_free_rate(cs, "10y", on_or_before=date(2026, 12, 7))
    check("a weekend walks back to Friday", when == date(2026, 12, 5), str(when))
    check("and returns Friday's rate, not an average",
          abs(rate - 0.0428) < 1e-12, repr(rate))

    rate2, when2 = rates.risk_free_rate(cs, "10y")
    check("with no date it takes the newest", when2 == date(2026, 12, 9))

    none_rate, none_when = rates.risk_free_rate(cs, "10y",
                                                on_or_before=date(2020, 1, 1))
    check("before any observation returns None, not a guess",
          none_rate is None and none_when is None)

    missing, _ = rates.risk_free_rate(cs, "4m")
    check("a tenor Treasury did not publish returns None", missing is None)

    # ---- the vintage comes back with the rate ---------------------------
    check("risk_free_rate returns the date it used, not just a number",
          isinstance(when2, date))

    # ---- sorting of the human-readable form ------------------------------
    check("str() orders short to long",
          str(top).index("3m") < str(top).index("2y") < str(top).index("10y"),
          str(top))

    check("empty input is empty, not an error", rates.parse_csv("") == [])

    print(f"\n{PASS} passed, {FAIL} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
