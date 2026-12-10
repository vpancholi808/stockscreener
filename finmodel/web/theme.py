"""Glass theme for the Streamlit app.

The static pages (build_site.py, build_frontier_page.py) own their own CSS.
Streamlit renders its own chrome, so matching them means injecting CSS over
that chrome rather than writing a stylesheet from scratch.

Three rules shape everything here:

  * **Target data-testid, not generated class names.** Streamlit's emotion
    classes change between releases; the testids are part of its public
    surface and survive upgrades. Where a testid does not exist the selector
    is written defensively so a miss degrades to default Streamlit rather
    than to a broken layout.
  * **The mesh has to sit behind the app, not inside it.** Streamlit owns
    <body>, so the backdrop is a fixed pseudo-element on the app container at
    a negative z-index, with the container itself made transparent. Painting
    the body instead leaves Streamlit's own opaque background on top of it.
  * **The palette follows Streamlit's configured base, never the viewer's
    prefers-color-scheme.** Streamlit resolves its text, widget and chart
    colours from that server-side setting, so a media query recolours the
    backdrop while Streamlit keeps painting the other theme's text over it.

Flip `base` in .streamlit/config.toml and both halves move together.
"""
from __future__ import annotations

import streamlit as st

from . import glyphs, tokens


def _vars(dark: bool) -> str:
    """The shared palette, plus the aliases this stylesheet already used.

    build_site.py and this file previously carried separate copies of the
    palette and drifted: a restyle of the static pages left Streamlit
    untouched, which looked exactly like the restyle not working. Both now
    resolve through tokens.py, and the few names below are kept as aliases
    so the existing selectors did not all have to be rewritten at once.
    """
    p = tokens.palette(dark)
    extra = {
        "glass": p["panel"],
        "glass-2": p["bg"],
        "border": p["line"],
        "muted": p["mute"],
        "edge": "transparent",
        "shadow": "none",
        "accent-soft": p["up_soft"],
    }
    return tokens.css_vars_compat(dark) + "".join(f"--{k}:{v};" for k, v in extra.items())


CSS = """
<style>
:root{__PALETTE__}

[data-testid="stAppViewContainer"]{
  background:var(--base);
  color:var(--ink);
  isolation:isolate;
}
/* No gradient mesh and no blur. A screener is read, not admired, and
   backdrop-filter on a long scrolling table is the most expensive thing
   a browser can be asked to do per frame. */
[data-testid="stHeader"]{background:transparent}
[data-testid="stMain"],[data-testid="stAppViewBlockContainer"]{
  background:transparent}

/* Sidebar as a frosted panel. */
[data-testid="stSidebar"]{
  background:var(--glass);
  border-right:1px solid var(--border);
}
[data-testid="stSidebarContent"]{background:transparent}

/* Metrics become the stat tiles from the static pages. */
[data-testid="stMetric"]{
  background:var(--glass);
  border:1px solid var(--border);border-radius:10px;
  padding:14px 16px;
}
[data-testid="stMetricLabel"]{
  color:var(--faint)!important;text-transform:uppercase;
  letter-spacing:.07em;font-size:10.5px!important;font-weight:600!important}
[data-testid="stMetricValue"]{
  font-variant-numeric:tabular-nums;letter-spacing:-.02em}
[data-testid="stMetricDelta"]{font-size:12px}

/* Any st.container(border=True), expander, dataframe, table or alert gets
   the same treatment, so a view written with plain Streamlit primitives
   comes out looking designed. */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid]),
[data-testid="stExpander"],
[data-testid="stDataFrame"],
[data-testid="stTable"],
[data-testid="stAlertContainer"],
[data-testid="stNotification"],
div[data-baseweb="notification"]{
  background:var(--glass);
  border:1px solid var(--border)!important;border-radius:10px!important;
}
[data-testid="stExpander"] details{background:transparent;border:0}
[data-testid="stExpander"] summary{color:var(--accent)}

/* Inputs and controls: rounded, translucent, accent focus. */
[data-testid="stTextInput"] input,
[data-testid="stNumberInput"] input,
[data-testid="stSelectbox"] div[data-baseweb="select"]>div,
[data-testid="stMultiSelect"] div[data-baseweb="select"]>div,
[data-testid="stTextArea"] textarea{
  background:var(--glass-2)!important;
  border:1px solid var(--border)!important;border-radius:10px!important;
  color:var(--ink)!important;
}
.stButton>button,.stDownloadButton>button,.stFormSubmitButton>button{
  background:var(--glass-2);border:1px solid var(--border);
  border-radius:10px;color:var(--ink);
}
.stButton>button:hover,.stDownloadButton>button:hover{
  border-color:var(--accent);color:var(--accent)}
[data-testid="stSlider"] [data-baseweb="slider"] div[role="slider"]{
  border-color:var(--accent)}

/* Radio and tabs read as segmented pills, which is how the profile chooser
   on the static page is shaped. */
[data-testid="stRadio"] [role="radiogroup"]{gap:6px;flex-wrap:wrap}
[data-testid="stRadio"] label{
  background:var(--glass-2);border:1px solid var(--border);
  border-radius:999px;padding:5px 12px;margin:0}
[data-testid="stRadio"] label:hover{border-color:var(--accent)}
[data-testid="stTabs"] button[role="tab"]{border-radius:10px 10px 0 0}

h1,h2,h3,h4{letter-spacing:-.015em}
hr{border-color:var(--border)}
a{color:var(--accent)}
@media (prefers-reduced-motion:reduce){*{animation:none!important;
  transition:none!important}}
__GLYPHS__
</style>
"""


def inject() -> None:
    """Paint the glass theme over Streamlit's chrome.

    The palette follows `theme.base` from .streamlit/config.toml rather than
    the viewer's `prefers-color-scheme`. That is not a shortcut, it is the
    only correct source: Streamlit resolves its own text, widget and chart
    colours from that server-side setting and writes them into the DOM, so a
    media query here recolours the backdrop while Streamlit keeps painting
    the other theme's text over it. The first version did exactly that and
    rendered dark text on a dark ground.

    `base` is "dark" in config.toml, because dark is this project's default
    (tokens.DEFAULT_DARK) and Streamlit cannot read that constant. The
    fallback below follows the constant rather than Streamlit's own
    default, so a deployment whose config file is missing still lands on
    the intended theme instead of painting light chrome under a dark
    palette. test_atlas.py asserts the two agree.

    Flip `base` in config.toml and both halves move together.

    Call once, from the entry point, after `st.set_page_config` and before
    navigation runs. Calling it per view would re-inject the same block on
    every rerun of every page for no benefit.
    """
    default = "dark" if tokens.DEFAULT_DARK else "light"
    try:
        base = str(st.get_option("theme.base") or default).strip().lower()
    except Exception:
        base = default
    st.markdown(
        CSS.replace("__PALETTE__", _vars(base == "dark"))
           .replace("__GLYPHS__", glyphs.CSS),
        unsafe_allow_html=True)
