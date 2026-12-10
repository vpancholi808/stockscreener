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
"""
from __future__ import annotations

# --------------------------------------------------------------- palettes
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
}

DARK = {
    "bg":      "#0c0f12",
    "panel":   "#13171b",
    "ink":     "#e8edf2",
    "mute":    "#98a2ad",
    "faint":   "#6b7681",
    "line":    "#232a31",
    "hair":    "#1a2026",
    "hover":   "#161b21",
    "up":      "#3fbf97",
    "up_soft": "rgba(63,191,151,.16)",
    "down":    "#e2795c",
    "down_soft": "rgba(226,121,92,.16)",
    "warn":    "#d9a44b",
    "accent":  "#6f9dff",
}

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
    """The palette as custom properties, for injection into any page."""
    p = DARK if dark else LIGHT
    return "".join(f"--{k.replace('_','-')}:{v};" for k, v in p.items())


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
