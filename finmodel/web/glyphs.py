"""Small SVG marks that encode a number, so a row can be read rather than
parsed.

Every function here returns a self-contained `<svg>` string with no
external dependency, sized to sit inline in a table cell. They are used by
the static builders and the Streamlit views alike, so a change to how a
metric reads happens once.

THE RULE THESE FOLLOW
---------------------
Colour carries DIRECTION. Length and position carry MAGNITUDE. The two are
never collapsed, because a mark whose only signal is hue is invisible to a
red-green colourblind reader and to anyone printing in greyscale.

So a threshold bar keeps its dashed tick at the threshold *and* turns
colour when it crosses; a leverage marker keeps its ring *and* turns
colour; a sparkline keeps its slope *and* turns colour. Remove the colour
from any mark here and it still answers the question, just more slowly.

A SECOND RULE, learned the hard way
-----------------------------------
A glyph must not borrow the grammar of its neighbour. The leverage column
was first drawn as a filled bar exactly like the ROIC bar beside it — but
for leverage more is worse, so UnitedHealth and Centene rendered as long
confident bars that read "strong" at a glance and meant the opposite. It
is a marker on a track now: a dot's position implies no direction, so the
threshold alone says which side is good.

Absent inputs render as a faint placeholder and never as a zero, because a
zero-length bar and an unknown value look identical and mean opposite
things.
"""
from __future__ import annotations

from typing import Iterable, Optional, Sequence

NA = '<span class="gl-na">·</span>'


def _vals(series: Iterable, key: Optional[str] = None) -> list[float]:
    """Usable numbers only.

    NaN is dropped alongside None. `float("nan")` converts without raising,
    so a NaN used to pass straight through to an SVG coordinate and emit
    `points="85.0,nan"` — which a browser parses as a broken path and draws
    as nothing at all. An absent value must render as the faint placeholder,
    never as a mark that happens to be invisible and never as a zero.
    pandas produces NaN for every missing cell, so this is the common case,
    not the exotic one.
    """
    out = []
    for item in series or ():
        v = item.get(key) if key else item
        if v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f != f:          # NaN
            continue
        out.append(f)
    return out


def trend_class(vs: Sequence[float]) -> str:
    """Direction over the whole window: last against first.

    Deliberately not the final step. A single down quarter at the end of a
    five-year climb is noise, and colouring the whole line by it would
    make the mark flicker between reports without the business changing.
    """
    if len(vs) < 2 or vs[0] == 0:
        return "gl-flat"
    return "gl-up" if vs[-1] > vs[0] else ("gl-down" if vs[-1] < vs[0] else "gl-flat")


def sparkline(series, key=None, w=58, h=16, fill=True) -> str:
    """A 5-year shape, coloured by its direction over the window."""
    vs = _vals(series, key)
    if len(vs) < 2:
        return NA
    lo, hi = min(vs), max(vs)
    rng = (hi - lo) or 1.0
    step = w / (len(vs) - 1)
    pts = [(i * step, h - 1.5 - (v - lo) / rng * (h - 3)) for i, v in enumerate(vs)]
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    cls = trend_class(vs)
    area = ""
    if fill:
        poly = f"{pts[0][0]:.1f},{h} " + d + f" {pts[-1][0]:.1f},{h}"
        area = f'<polygon points="{poly}" class="gl-fill"/>'
    lx, ly = pts[-1]
    return (f'<svg class="gl gl-sp {cls}" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}" aria-hidden="true">{area}'
            f'<polyline points="{d}" fill="none" stroke="currentColor" '
            f'stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round"/>'
            f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="1.9" fill="currentColor"/></svg>')


def area_spark(values: Sequence[float], w: int = 170, h: int = 42,
               zero_line: bool = True) -> str:
    """A card-sized area sparkline that bleeds to its container's edges.

    The table sparkline above is 58px of cell and is read as a shape. This
    one anchors a sector card, where the headline number carries the level
    and the area carries the path that got there, so it is drawn with
    `preserveAspectRatio="none"` and stretched to the card's full width.

    THE ZERO BASELINE. A series that goes anywhere near zero is unreadable
    without one: a sector whose median free-cash-flow margin is -9% draws
    exactly the same shape as one at +9%, because the window is scaled to
    its own minimum and maximum. So whenever any value is negative the
    y-domain is widened to include zero and a dotted rule is drawn there.
    That covers the persistently-negative case as well as the crossing one
    — Utilities never crosses zero and is the card that needs the line
    most, because without it a reader sees a healthy-looking climb.

    Colour still carries direction only (first value against last, as
    everywhere else); the baseline carries the sign.
    """
    vs = _vals(values)
    if len(vs) < 2:
        return NA
    lo, hi = min(vs), max(vs)
    if lo < 0:
        hi = max(hi, 0.0)       # zero enters the frame, so the rule shows
    rng = (hi - lo) or 1.0
    pad = 3.0
    span = h - pad * 2
    step = w / (len(vs) - 1)
    y = lambda v: h - pad - (v - lo) / rng * span
    pts = [(i * step, y(v)) for i, v in enumerate(vs)]
    d = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
    # The fill references ZERO when zero is in frame, and the card's bottom
    # edge otherwise. An area measured from the bottom of an all-negative
    # card paints the gap between a deficit and the frame, which is an
    # artefact of the viewport; measured from zero it paints the deficit
    # itself, hanging below the rule.
    zero = ""
    base = float(h)
    if lo < 0:
        base = y(0.0)
        if zero_line:
            zero = (f'<line x1="0" y1="{base:.1f}" x2="{w}" y2="{base:.1f}" '
                    f'class="gl-zero"/>')
    cls = trend_class(vs)
    return (f'<svg class="gl gl-area {cls}" width="100%" height="{h}" '
            f'viewBox="0 0 {w} {h}" preserveAspectRatio="none" '
            f'aria-hidden="true">'
            f'<polygon points="0,{base:.1f} {d} {w},{base:.1f}" '
            f'class="gl-fill"/>{zero}'
            f'<polyline points="{d}" fill="none" stroke="currentColor" '
            f'stroke-width="1.6" stroke-linejoin="round"/></svg>')


def health(passed: Optional[int], total: Optional[int], band: str = "") -> str:
    # `band` is passed through from tokens.band(); callers hand in "" for a
    # healthy score so only the weak ones carry colour.
    """One segment per applicable check, coloured by the score band.

    The total is the APPLICABLE count, not a fixed twelve, so a bank shows
    five segments and a manufacturer twelve. Padding a bank out to twelve
    empty slots would redraw the bug this project just removed: it would
    look like seven failures.
    """
    if not total:
        return NA
    p = passed or 0
    segs = "".join(
        f'<i class="{"on" if i < p else "off"}"></i>' for i in range(int(total)))
    return (f'<span class="gl-health gl-{band}" title="{p} of {total} applicable '
            f'checks passed">{segs}</span>')


def margin_bullet(gross, operating, fcf, w=60, fcf_ok=None) -> str:
    """Gross, operating and FCF margin as nested same-origin bars.

    One glyph for the whole waterfall. The distance between the outer and
    inner edges IS the cost structure, which three number columns make you
    compute. Software reads as a thick dark block, a distributor as a
    hairline.
    """
    if gross is None:
        return NA
    bw = lambda v: 0.0 if v is None else max(0.0, min(1.0, v)) * w
    parts = [f'<rect width="{bw(gross):.1f}" height="9" rx="1" class="gl-l1"/>']
    if operating is not None and operating > 0:
        parts.append(f'<rect width="{bw(operating):.1f}" height="9" rx="1" class="gl-l2"/>')
    if fcf is not None and fcf > 0:
        cls = "gl-l3" + (" gl-down" if fcf_ok is False else "")
        parts.append(f'<rect width="{bw(fcf):.1f}" height="9" rx="1" class="{cls}"/>')
    return (f'<svg class="gl gl-bul" width="{w}" height="9" viewBox="0 0 {w} 9" '
            f'aria-hidden="true">{"".join(parts)}</svg>')


def threshold_bar(v, lo, hi, mark, w=52, higher_is_better=True) -> str:
    """A filled bar with a dashed tick at the scorecard threshold.

    For metrics where longer genuinely is better. The tick makes pass/fail
    positional; the colour makes it instant. Either one alone is enough.
    """
    if v is None:
        return NA
    pos = lambda x: max(0.0, min(1.0, (x - lo) / (hi - lo))) * w
    # Passing is the DEFAULT state and stays neutral; only a miss takes
    # colour. Colouring both sides put four green marks on every row, and a
    # page that is 90% green has no signal left in green — the eye has
    # nothing to catch on. Marking only the exceptions means a scan down
    # the column finds the problems, which is what a screener is for.
    ok = (v >= mark) if higher_is_better else (v <= mark)
    cls = "" if ok else "gl-down"
    return (f'<svg class="gl gl-tb {cls}" width="{w}" height="11" '
            f'viewBox="0 0 {w} 11" aria-hidden="true">'
            f'<line x1="0" y1="9.5" x2="{w}" y2="9.5" class="gl-track"/>'
            f'<rect y="4" width="{pos(v):.1f}" height="5" rx="1" fill="currentColor"/>'
            f'<line x1="{pos(mark):.1f}" y1="1.5" x2="{pos(mark):.1f}" y2="10.5" '
            f'class="gl-tick"/></svg>')


def marker(v, lo, hi, mark=None, w=52, lower_is_better=True) -> str:
    """A dot on a track — for metrics where a filled bar would mislead.

    See the module docstring: leverage drawn as a growing bar reads as
    strength because the column beside it uses length for quality.
    """
    if v is None:
        return NA
    pos = lambda x: max(0.0, min(1.0, (x - lo) / (hi - lo))) * w
    bad = None
    if mark is not None:
        bad = (v > mark) if lower_is_better else (v < mark)
    cls = "gl-down" if bad else ""      # exceptions only, as above
    tick = ("" if mark is None else
            f'<line x1="{pos(mark):.1f}" y1="1" x2="{pos(mark):.1f}" y2="10" '
            f'class="gl-tick"/>')
    ring = ("" if not bad else
            f'<circle cx="{pos(v):.1f}" cy="5.5" r="4.6" fill="none" '
            f'stroke="currentColor" stroke-width="1" opacity=".5"/>')
    return (f'<svg class="gl gl-mk {cls}" width="{w}" height="11" '
            f'viewBox="0 0 {w} 11" aria-hidden="true">'
            f'<line x1="0" y1="5.5" x2="{w}" y2="5.5" class="gl-track2"/>{tick}'
            f'<circle cx="{pos(v):.1f}" cy="5.5" r="3" fill="currentColor"/>{ring}</svg>')


def percentile(p, w=42) -> str:
    """Rank within sector. Neutral by design — a percentile is a position,
    not a verdict, and colouring it would assert that high is good for
    every metric it is ever applied to."""
    if p is None:
        return NA
    x = max(0.0, min(1.0, p)) * w
    return (f'<svg class="gl gl-pc" width="{w}" height="11" viewBox="0 0 {w} 11" '
            f'aria-hidden="true"><line x1="0" y1="5.5" x2="{w}" y2="5.5" '
            f'class="gl-track2"/>'
            f'<circle cx="{x:.1f}" cy="5.5" r="2.8" fill="currentColor"/></svg>')


def deviation(v, median, p25=None, p75=None, w=120, lower_is_better=False) -> str:
    """Distance from the sector median, signed, centred on the median.

    Replaces a percentile dot for the question "is this company cheap or
    expensive relative to its peers". A percentile answers *where in the
    queue* and nothing else: the 20th percentile looks the same whether
    the company is a hair below the median or half of it. This shows the
    SIZE of the gap and its direction, which is what someone comparing
    peers is actually asking.

    Scaled so the interquartile range fills half the track. A company
    outside it runs to the end and is capped with a caret, because the
    alternative — rescaling the track to the outlier — would squash every
    normal company into an indistinguishable cluster at the centre.
    """
    if v is None or median is None:
        return NA
    half = w / 2.0
    # The IQR sets the scale. Falling back to the median's own magnitude
    # keeps a sane track when a sector has too few values for quartiles.
    span = None
    if p25 is not None and p75 is not None and p75 > p25:
        span = (p75 - p25)
    if not span:
        span = abs(median) or 1.0
    frac = (v - median) / span          # 1.0 == one IQR from the median
    capped = max(-2.0, min(2.0, frac))
    x = half + capped / 2.0 * half      # one IQR = a quarter of the track
    good = (v <= median) if lower_is_better else (v >= median)
    cls = "" if good else "gl-down"
    bar = (f'<rect x="{min(half, x):.1f}" y="4" '
           f'width="{abs(x - half):.1f}" height="5" rx="1" fill="currentColor"/>')
    cap = ("" if abs(frac) <= 2.0 else
           f'<circle cx="{x:.1f}" cy="6.5" r="2.4" fill="currentColor"/>')
    return (f'<svg class="gl gl-dev {cls}" width="{w}" height="13" '
            f'viewBox="0 0 {w} 13" aria-hidden="true">'
            f'<line x1="0" y1="6.5" x2="{w}" y2="6.5" class="gl-track"/>{bar}'
            f'<line x1="{half:.1f}" y1="1" x2="{half:.1f}" y2="12" '
            f'class="gl-median"/>{cap}</svg>')


def coverage(count, n_companies) -> str:
    """"68 of 75 peers" — the sample behind a median, and the gap.

    A median over 68 of 75 and one over 12 of 75 are different grades of
    evidence, and nothing on the page could previously tell them apart.
    Both numbers are already in sector_benchmarks and neither was shown.
    """
    if not n_companies:
        return ""
    if count and count < n_companies:
        return f"{count} of {n_companies} peers"
    return f"{n_companies} peers"


def spread(v, p25, p50, p75, w=150) -> str:
    """Company against its sector: p25-p75 as a band, median as a tick."""
    if v is None or p25 is None or p75 is None:
        return NA
    lo, hi = min(p25, v), max(p75, v)
    rng = (hi - lo) or 1.0
    lo -= rng * .15
    hi += rng * .15
    rng = hi - lo
    pos = lambda x: (x - lo) / rng * w
    med = ("" if p50 is None else
           f'<line x1="{pos(p50):.1f}" y1="2" x2="{pos(p50):.1f}" y2="11" class="gl-tick"/>')
    cls = "gl-up" if (p50 is not None and v >= p50) else "gl-down"
    return (f'<svg class="gl gl-spr {cls}" width="{w}" height="13" '
            f'viewBox="0 0 {w} 13" aria-hidden="true">'
            f'<line x1="0" y1="6.5" x2="{w}" y2="6.5" class="gl-track"/>'
            f'<rect x="{pos(p25):.1f}" y="3.5" width="{max(pos(p75)-pos(p25),1):.1f}" '
            f'height="6" rx="1" class="gl-l1"/>{med}'
            f'<circle cx="{pos(v):.1f}" cy="6.5" r="3.2" fill="currentColor"/></svg>')


def monogram(ticker: str, name: str = "") -> str:
    """A ticker tile standing in for a company logo.

    Real logos are keyed on a DOMAIN — logo.clearbit.com/apple.com, and
    every equivalent service the same way — and this project has no domain
    for anything. SEC filings do not carry a company website, so there is
    nothing to look one up with. Yahoo's profile payload does have
    `website`, which is the route to real marks, but it needs a field
    added to attach_profiles and a live worker pass before a single logo
    can render.

    Hotlinking such a service is also not free once it works: it is one
    request per row, 497 on a full page, and it reports every visitor to
    that vendor on every page load. For a site that withholds price data
    over licensing, quietly handing a third party its traffic log is the
    larger concession of the two.

    So this is monochrome and local: first two characters of the ticker in
    a tinted tile. It gives the eye something to catch when scanning a
    long list, and it never fails to load.
    """
    t = (ticker or "?").strip().upper()
    # BRK-B and similar: take the part before the separator.
    base = t.split("-")[0].split(".")[0] or t
    label = base[:2] if len(base) > 1 else base[:1]
    return (f'<span class="gl-mono" title="{name or t}" aria-hidden="true">'
            f'{label}</span>')


def dual_chart(series, w=760, h=170, pad=22, bars="revenue", line="fcf") -> str:
    """Revenue as bars with free cash flow over it — the company page's
    anchor visual.

    Not a price chart: this project does not serve prices, and for a
    fundamentals tool the gap between what a company books and what it
    actually converts to cash is the more useful anchor anyway.
    """
    rows = [r for r in (series or ()) if r.get(bars) is not None]
    if len(rows) < 2:
        return NA
    b = [float(r.get(bars) or 0) for r in rows]
    l = [float(r.get(line) or 0) for r in rows]
    hi = max(max(b), max(l)) or 1.0
    ih = h - 32
    step = (w - pad * 2) / len(b)
    bw = step * 0.46
    rects, pts = [], []
    for i, v in enumerate(b):
        cx = pad + step * i + step / 2
        bh = v / hi * ih
        rects.append(f'<rect x="{cx-bw/2:.1f}" y="{ih-bh+6:.1f}" '
                     f'width="{bw:.1f}" height="{bh:.1f}" rx="1.5" class="gl-l1"/>')
        pts.append((cx, ih - l[i] / hi * ih + 6))
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" '
                   f'fill="currentColor"/>' for x, y in pts)
    labs = "".join(
        f'<text x="{pad+step*i+step/2:.1f}" y="{h-6}" text-anchor="middle" '
        f'class="gl-ax">FY{str(r.get("fiscal_year",""))[2:]}</text>'
        for i, r in enumerate(rows))
    return (f'<svg class="gl gl-hero" viewBox="0 0 {w} {h}" width="100%" '
            f'height="{h}">{"".join(rects)}'
            f'<polyline points="{poly}" fill="none" stroke="currentColor" '
            f'stroke-width="1.8" stroke-linejoin="round"/>{dots}{labs}</svg>')


# Every opacity here reads a custom property with the light-mode value as
# its fallback. The numbers are theme-dependent, not decorative: a 10% wash
# of a colour is a visible tint on white and is the background on black, so
# tokens.py ships one set per palette and a surface that defines neither
# still renders exactly as it did before.
CSS = """
.gl{vertical-align:middle;color:var(--ink)}
.gl-na{color:var(--faint)}
.gl-up{color:var(--up)}
.gl-down{color:var(--down)}
.gl-warn{color:var(--warn)}
.gl-flat{color:var(--mute)}
.gl-fill{fill:currentColor;opacity:var(--fill-op,.10)}
.gl-track{stroke:currentColor;opacity:var(--track-op,.13);stroke-width:1}
.gl-track2{stroke:currentColor;opacity:var(--track2-op,.15);stroke-width:3;
  stroke-linecap:round}
.gl-tick{stroke:currentColor;opacity:var(--tick-op,.55);stroke-width:1;
  stroke-dasharray:1.5 1.5}
.gl-zero{stroke:currentColor;opacity:var(--tick-op,.55);stroke-width:1;
  stroke-dasharray:2 3;vector-effect:non-scaling-stroke}
.gl-area{display:block}
.gl-l1{fill:currentColor;opacity:var(--l1-op,.16)}
.gl-l2{fill:currentColor;opacity:var(--l2-op,.38)}
.gl-l3{fill:currentColor;opacity:var(--l3-op,.88)}
.gl-health{display:inline-flex;gap:1.5px;color:var(--ink)}
.gl-health.gl-up{color:var(--up)}
.gl-health.gl-warn{color:var(--warn)}
.gl-health.gl-down{color:var(--down)}
.gl-health i{width:3.5px;height:10px;border-radius:.5px;background:currentColor}
.gl-health i.on{opacity:.85}
.gl-health i.off{opacity:var(--off-op,.14)}
.gl-median{stroke:currentColor;opacity:.45;stroke-width:1}
.gl-hero{color:var(--ink);display:block}
.gl-ax{font-size:9.5px;fill:var(--faint);letter-spacing:.06em}
.gl-mono{display:inline-flex;align-items:center;justify-content:center;
  width:19px;height:19px;border-radius:5px;flex:0 0 19px;
  background:color-mix(in srgb, currentColor var(--mono-pct,9%), transparent);
  color:var(--mute);font-size:8.5px;font-weight:700;letter-spacing:.02em;
  vertical-align:middle;margin-right:8px;font-variant-numeric:normal;
  user-select:none}
@supports not (background: color-mix(in srgb, red 9%, transparent)){
  .gl-mono{background:rgba(128,128,128,.12)}
}
"""
