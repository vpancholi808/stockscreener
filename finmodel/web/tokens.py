"""One design token set, read by every surface.

The Streamlit theme and the two static builders previously each carried
their own copy of the palette. They drifted, and the drift was invisible
from inside either one: a restyle of the static pages left the Streamlit
app untouched, the app looked unchanged, and the obvious conclusion was
that the restyle had not worked. Everything visual now resolves here.

ON COLOUR
---------
Colour encodes direction, never magnitude, and never alone.

Red and green are the worst available pair: red-green deficiency affects
roughly 8% of men, and a screener that signals rising-versus-falling in
those two hues is unreadable to them. `UP` is therefore a teal-leaning
green and `DOWN` an orange-leaning red — the hue distance survives both
deuteranopia and protanopia, and the two stay distinct in greyscale.

Every coloured mark also carries a positional cue that works with the
colour removed: the threshold bars keep their dashed tick, the leverage
marker keeps the ring, the sparkline keeps its slope. Colour makes the
meaning faster to read; it is never the only channel carrying it.

DARK IS THE DEFAULT
-------------------
`DEFAULT_DARK` is true and every surface renders dark unless the viewer
asks for light. Light is not deleted — the toggle and the
`prefers-color-scheme: light` query still reach it — it is simply no
longer what you get by saying nothing.

Flipping the default is not a swap of two hex values. The opacities that
draw every glyph fill were calibrated against white, where a 10% wash of
a colour is a visible tint; against near-black the same 10% is almost the
background. So each palette carries its OWN opacities (`fill_op`,
`track_op`, `l1_op`, `off_op`, ...) and glyphs.py reads them as custom
properties rather than hard-coding one number for both themes. The same
goes for the hairlines: `line` on white is a step DOWN in luminance from
the page and on black a step UP, so the dark value is not the light one
inverted, it is chosen against its own ground.
"""
from __future__ import annotations

# --------------------------------------------------------------- palettes
# Keys ending in `_op` are opacities, not colours. They ride in the palette
# because they are theme-dependent for the same reason the colours are: a
# fill that reads as a tint on white disappears on black.
LIGHT = {
    "bg":      "#ffffff",
    "panel":   "#fcfcfd",
    "ink":     "#0f1115",
    "mute":    "#5f6670",
    "faint":   "#a3a9b1",
    "line":    "#e9eaec",
    "hair":    "#f3f4f6",
    "hover":   "#fafbfc",
    "up":      "#0e8a6a",   # teal-green
    "up_soft": "rgba(14,138,106,.13)",
    "down":    "#c4553d",   # orange-red
    "down_soft": "rgba(196,85,61,.13)",
    "warn":    "#b4802a",
    "accent":  "#1d4ed8",
    # The benchmark line on the growth chart. A third series needs a third
    # hue, and it must not be `up` or `down`: a benchmark is neither good
    # nor bad, and colouring it with either would make "the index" read as
    # a judgement. Violet sits far from both in hue AND in greyscale, so
    # the three lines stay separable with the colour removed — which the
    # dash pattern also carries, as the only channel that survives
    # printing.
    "bench":   "#5b4bc4",
    # glyph opacities (see module docstring)
    "fill_op":   ".10",
    "track_op":  ".13",
    "track2_op": ".15",
    "tick_op":   ".55",
    "l1_op":     ".16",
    "l2_op":     ".38",
    "l3_op":     ".88",
    "off_op":    ".14",
    "mono_pct":  "9%",
}

# Near-neutral black. The previous value (#0c0f12) carried a blue cast that
# reads as charcoal at full-screen scale rather than as black; the hue is
# gone and only a hair of warmth-free lift remains so that panels and
# hairlines have something to sit against.
DARK = {
    "bg":      "#0a0a0b",
    "panel":   "#121214",
    "ink":     "#e9e9ec",
    "mute":    "#9b9ba4",
    "faint":   "#6f6f79",
    "line":    "#2b2b31",   # a step UP from the page, not down
    "hair":    "#1c1c20",
    "hover":   "#17171a",
    "up":      "#45c99f",   # lifted for luminance against black
    "up_soft": "rgba(69,201,159,.18)",
    "down":    "#eb8468",   # hue distance from `up` preserved
    "down_soft": "rgba(235,132,104,.18)",
    "warn":    "#e0ae55",
    "accent":  "#7ba6ff",
    "bench":   "#9b8cf0",   # lifted for luminance against black
    # Every fill is roughly doubled: 10% of a colour over white is a tint,
    # 10% over black is the background.
    "fill_op":   ".20",
    "track_op":  ".22",
    "track2_op": ".26",
    "tick_op":   ".65",
    "l1_op":     ".24",
    "l2_op":     ".46",
    "l3_op":     ".92",
    "off_op":    ".22",
    "mono_pct":  "16%",
}

# Which palette a surface paints when the viewer has expressed no
# preference. Read by the static builders and by the Streamlit theme.
DEFAULT_DARK = True

# ------------------------------------------------------------ type + scale
TYPE = {
    "sans": ('ui-sans-serif,-apple-system,"Segoe UI",Roboto,'
             '"Helvetica Neue",Arial,sans-serif'),
    "serif": 'ui-serif,Georgia,"Times New Roman",serif',
    "body": "13px",
    "row_h": "32px",          # the screener's density lives here
    "label": "9.5px",
    "track": ".085em",
}

# Health score bands. A healthy score returns "" so it renders in plain
# ink: colour is reserved for what needs attention, because a column where
# every row is green carries no information at all.
HEALTH_BANDS = ((0.80, ""), (0.50, "warn"), (0.0, "down"))


def band(score: float | None) -> str:
    """Token name for a 0-1 health score; "" means no colour."""
    if score is None:
        return "faint"
    for floor, name in HEALTH_BANDS:
        if score >= floor:
            return name
    return "down"


def css_vars(dark: bool = False) -> str:
    """The palette as custom properties, for injection into any page.

    Carries `color-scheme` with it, so the browser paints scrollbars, form
    controls and the canvas behind the page to match. Without it a dark
    page keeps a white scrollbar and a white flash before first paint.
    """
    p = DARK if dark else LIGHT
    out = "".join(f"--{k.replace('_','-')}:{v};" for k, v in p.items())
    return out + ("color-scheme:dark;" if dark else "color-scheme:light;")


def palette(dark: bool = False) -> dict:
    return dict(DARK if dark else LIGHT)


# Names the earlier stylesheets used. Both the static builders and the
# Streamlit theme were written against a glass-over-gradient palette whose
# variables no longer exist; mapping them here rather than rewriting every
# selector keeps one source of truth and means a missed reference degrades
# to a sensible colour instead of to `transparent` — which is exactly how
# the flat rewrite first shipped, with an invisible page body.
_ALIASES = {
    "base": "bg", "glass": "panel", "glass-2": "bg", "border": "line",
    "muted": "mute", "accent-soft": "up_soft",
}
_FLAT = {"edge": "transparent", "shadow": "none",
         "m1": "transparent", "m2": "transparent",
         "m3": "transparent", "m4": "transparent"}


def css_vars_compat(dark: bool = False) -> str:
    """css_vars plus the legacy aliases. Prefer css_vars in new code."""
    p = palette(dark)
    out = css_vars(dark)
    out += "".join(f"--{k}:{p[v]};" for k, v in _ALIASES.items())
    out += "".join(f"--{k}:{v};" for k, v in _FLAT.items())
    return out
