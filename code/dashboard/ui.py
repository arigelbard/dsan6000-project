"""Shared look and shared state for every dashboard page: dark slate (from the "Investigation" design preview).

Near-black page, slate cards, Plus Jakarta Sans headlines and figures, Inter text, blue accent. Risk uses stoplight
colours (red high, amber medium, green low); imports that aren't flagged get no colour. Each signal has its own
identity colour, chosen away from the stoplight colours so the two never get confused.
"""
import math
import html

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

import data
from data import DEFAULT_WEIGHTS, LABELS, SIGNALS

PAPER, CARD, RAISED, INK, INK2, RULE, ACCENT = "#111418", "#1c2127", "#252a31", "#f6f7f9", "#abb3bf", "#2f343c", "#4c90f0"
BODY = "#d3d8de"      # paragraph text on dark
HEAD = "'Plus Jakarta Sans', 'Inter', system-ui, sans-serif"
SANS = "'Inter', system-ui, -apple-system, 'Segoe UI', sans-serif"
COLOR = {"routing": "#5b8def", "agreement": "#a78bfa", "price": "#2ec4d6", "city_product": "#c8915e", "combined": INK}
RISK_LEVELS = [("High", 0.8, "#e76a6e"), ("Medium", 0.65, "#ec9a3c"), ("Low", 0.5, "#32a467")]
RISK_COLOR = {name: color for name, _, color in RISK_LEVELS}

TEAMS = {
    "routing": ("Smuggling and routing control",
                "Goods shipped from, or bought from, countries that are unusual for their origin and product."),
    "agreement": ("Origin verification",
                  "Trade-deal claims for lower duty where the declared origin looks wrong."),
    "price": ("Customs valuation",
              "Declared prices far from what the product normally costs."),
    "city_product": ("Importer risk profiling",
                     "Importers bringing in products their city rarely imports, the front-company pattern."),
}


def risk(score, cutoff=0.5):
    if score is None or pd.isna(score) or score < cutoff:
        return None
    for name, lo, _ in RISK_LEVELS:
        if score >= lo:
            return name
    return "Low"


pio.templates["slate"] = go.layout.Template(layout=dict(
    font=dict(family=SANS, size=14, color=INK),
    title=dict(font=dict(family=HEAD, size=16, color=INK, weight=700), x=0.01, xanchor="left", y=0.95),
    paper_bgcolor=CARD, plot_bgcolor=CARD,
    xaxis=dict(showgrid=False, linecolor=RULE, ticks="", tickfont=dict(color=INK2), title=dict(font=dict(color=INK2))),
    yaxis=dict(gridcolor=RULE, gridwidth=1, zeroline=False, linecolor=RULE, tickfont=dict(color=INK2),
               title=dict(font=dict(color=INK2))),
    legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(color=INK2), title=None),
    hoverlabel=dict(bgcolor=RAISED, bordercolor=RULE, font=dict(family=SANS, color=INK, size=13)),
    margin=dict(l=14, r=14, t=60, b=14), bargap=0.35, barcornerradius=5,
))
pio.templates.default = "slate"

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@600;700;800&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@600&display=swap');
/* room for Streamlit's top bar, which now holds the page menu */
.block-container {{padding-top: 4.75rem; padding-bottom: 4rem; max-width: 1320px;}}
h1, h2, h3, h4 {{font-family: {HEAD} !important; letter-spacing: -0.02em;}}
h2 {{font-size: 1.45rem !important; font-weight: 700 !important; margin-top: .4rem !important;}}
h4 {{font-size: 1.05rem !important;}}
/* period line and headline */
.br-period {{font: 500 14px {SANS}; color:{INK2}; margin: 0 0 14px;}}
.br-period b {{color:{INK}; font-weight:600;}}
.br-kicker {{display:inline-block; font: 600 13px {SANS}; color:{ACCENT}; background:rgba(76,144,240,.14); border-radius:999px; padding:4px 12px; margin:0 0 12px;}}
.br-headline {{font: 800 2.35rem/1.12 {HEAD}; letter-spacing:-0.03em; color:{INK}; margin: 0 0 12px; max-width: 980px;}}
.br-deck {{font: 400 1.08rem/1.6 {SANS}; color:{BODY}; max-width: 860px; margin: 0 0 18px;}}
.br-team {{display:inline-flex; align-items:center; gap:9px; font: 500 14px {SANS}; color:{INK2}; margin-bottom:20px;}}
.br-swatch {{width:12px; height:12px; display:inline-block; border-radius:4px;}}
/* figure cards */
.br-figs {{display:grid; gap:14px; margin: 6px 0 18px;}}
.br-fig {{background:{CARD}; border:1px solid {RULE}; border-radius:16px; padding:18px 20px;}}
.br-fig .l {{font: 500 14px {SANS}; color:{INK2};}}
.br-fig .v {{font: 800 2.1rem/1.15 {HEAD}; letter-spacing:-0.02em; color:{INK}; margin-top:6px;}}
.br-fig .s {{font: 400 13.5px/1.4 {SANS}; color:{INK2}; margin-top:4px;}}
/* section cards (teams, checks) */
.br-sec {{background:{CARD}; border:1px solid {RULE}; border-radius:16px; padding:18px 20px; height:100%; position:relative; overflow:hidden;}}
.br-sec::before {{content:""; position:absolute; left:0; top:0; right:0; height:5px; background:var(--c);}}
.br-sec .n {{font: 700 1.15rem {HEAD}; color:{INK}; margin-top:4px;}}
.br-sec .w {{font: 500 13.5px {SANS}; color:{INK2}; margin:2px 0 10px;}}
.br-sec .t {{font: 400 14.5px/1.5 {SANS}; color:{BODY}; min-height:64px;}}
.br-sec .v {{font: 800 1.9rem {HEAD}; letter-spacing:-0.02em; color:{INK}; margin-top:10px;}}
.br-sec .s {{font: 400 13.5px {SANS}; color:{INK2};}}
/* "how this score works" box on each signal page */
.br-method {{background:rgba(255,255,255,.025); border:1px solid #262b32; border-radius:12px; padding:12px 16px; margin: 14px 0 8px; max-width: 980px;}}
.br-method .h {{font: 600 12.5px {SANS}; letter-spacing:.04em; text-transform:uppercase; color:#8f99a8; margin-bottom:6px;}}
.br-method ol {{margin:0; padding-left: 1.2rem; font: 400 13.5px/1.55 {SANS}; color:#8f99a8;}}
.br-method li {{margin-bottom:3px;}} .br-method li b {{color:{INK2}; font-weight:600;}}
.br-method .f {{font: 400 13px/1.5 {SANS}; color:#738091; margin-top:6px;}}
/* risk mix bar */
.br-mix {{display:flex; gap:3px; height:14px; margin:6px 0 10px;}}
.br-mix div {{border-radius:999px;}}
.br-mixlegend {{display:flex; gap:24px; font: 400 14px {SANS}; color:{INK2}; align-items:center;}}
.br-mixlegend b {{color:{INK}; font-weight:600;}}
.br-badge {{display:inline-block; min-width:46px; text-align:center; color:{PAPER}; font: 600 14px 'JetBrains Mono', monospace; padding:3px 8px; border-radius:7px; vertical-align:middle;}}
/* notes and spacing */
.br-note {{font: 400 14.5px/1.55 {SANS}; color:{BODY}; background:{CARD}; border:1px solid {RULE}; border-radius:12px; padding: 12px 16px; margin: 8px 0 18px;}}
.br-rule {{height: 1px; background:{RULE}; margin: 34px 0 18px;}}
.br-reason {{background:{CARD}; border:1px solid {RULE}; border-left:5px solid var(--c); border-radius:12px; padding: 10px 14px; margin: 10px 0; font: 400 15px/1.55 {SANS}; color:{BODY};}}
.br-reason b {{display:block; font: 600 13.5px {SANS}; color:{INK}; margin-bottom:2px;}}
/* tables */
.br-ledger {{width:100%; border-collapse:separate; border-spacing:0; font: 400 14.5px {SANS}; color:{BODY}; background:{CARD}; border:1px solid {RULE}; border-radius:14px; overflow:hidden;}}
.br-ledger th {{text-align:left; font: 500 13px {SANS}; color:{INK2}; padding:11px 14px; border-bottom:1px solid {RULE}; background:{RAISED};}}
.br-ledger td {{padding:11px 14px; border-bottom:1px solid #262b32; vertical-align:top;}}
.br-ledger td b {{color:{INK};}}
.br-ledger tr:last-child td {{border-bottom:none;}}
.br-ledger .num {{text-align:right; font-weight:600; color:{INK}; font-variant-numeric: tabular-nums;}}
/* charts and tables as cards */
div[data-testid="stPlotlyChart"] {{background:{CARD}; border:1px solid {RULE}; border-radius:16px; overflow:hidden;}}
div[data-testid="stDataFrame"] {{border-radius:14px; overflow:hidden;}}
/* the combined page's control panel */
.st-key-weights {{background:{RAISED}; border:1px solid {RULE}; padding: 18px 22px 10px; border-radius: 16px;}}
section[data-testid="stSidebar"] .br-side {{font: 800 1.2rem {HEAD}; letter-spacing:-0.02em; color:{INK}; margin:0;}}
section[data-testid="stSidebar"] .br-side-s {{font: 400 13.5px {SANS}; color:{INK2}; margin:2px 0 16px;}}
section[data-testid="stSidebar"] .br-side-note {{font: 400 13px/1.5 {SANS}; color:{INK2}; background:{RAISED}; border:1px solid {RULE}; border-radius:10px; padding:10px 12px; margin:6px 0 12px;}}
section[data-testid="stSidebar"] .br-side-note b {{color:{INK}; font-weight:600;}}
</style>
"""


def setup():
    st.markdown(CSS, unsafe_allow_html=True)


names = data.lookups()
country = lambda c: names["country"].get(c, c) if isinstance(c, str) and c else "unknown"
chapter = lambda c: names["chapter"].get(c, "") if isinstance(c, str) else ""
office = lambda c: names["office"].get(c, c) if isinstance(c, str) else "unknown"
department = lambda c: names["department"].get(c, c) if isinstance(c, str) else "unknown"


def usd(v):
    if v is None or pd.isna(v):
        return "n/a"
    a = abs(v)
    return f"${v / 1e9:,.2f}B" if a >= 1e9 else f"${v / 1e6:,.1f}M" if a >= 1e6 else f"${v / 1e3:,.0f}K" if a >= 1e4 else f"${v:,.0f}"


def num(v):
    if v is None or pd.isna(v):
        return "n/a"
    a = abs(v)
    return f"{v / 1e6:,.1f}M" if a >= 1e6 else f"{v:,.0f}"


def esc(s):
    return html.escape(str(s))


def text_or(v, default):
    return v if isinstance(v, str) and v.strip() else default


def month_name(label):
    y, m = label.split("-")
    return pd.Timestamp(int(y), int(m), 1).strftime("%B %Y")


def period_text(period):
    a, b = month_name(period[0]), month_name(period[1])
    return a if a == b else f"{a} to {b}"


# ---------------- shared state ----------------
def context():
    doc, months = data.manifest()
    labels = months["label"].tolist()
    period = st.session_state.get("period") or (labels[max(0, len(labels) - 12)], labels[-1])
    chosen = months[(months["label"] >= period[0]) & (months["label"] <= period[1])]
    weights = {k: (st.session_state.get(f"w_{k}", DEFAULT_WEIGHTS[k]) if st.session_state.get(f"on_{k}", True) else 0.0)
               for k in SIGNALS}
    return {"doc": doc, "months": months, "period": period, "sel": tuple(zip(chosen["year"], chosen["month"])),
            "all": tuple(zip(months["year"], months["month"])), "cutoff": st.session_state.get("cutoff", 0.5),
            "weights": weights}


# ---------------- components ----------------
def masthead(period):
    """The chosen period, above the headline (the page menu at the top already says which page this is)."""
    st.markdown(f'<div class="br-period">Showing <b>{esc(period_text(period))}</b></div>', unsafe_allow_html=True)


def method(signal, steps, footnote=None):
    """'How this score works' box for one signal: numbered steps (HTML allowed), about that signal only."""
    items = "".join(f"<li>{s}</li>" for s in steps)
    st.markdown(f'<div class="br-method" style="--c:{COLOR[signal]}"><div class="h">How the {esc(LABELS[signal].lower())} score works</div>'
                f'<ol>{items}</ol>' + (f'<div class="f">{footnote}</div>' if footnote else "") + '</div>', unsafe_allow_html=True)


def headline(kicker, title, deck=None, signal=None):
    st.markdown(f'<p class="br-kicker">{esc(kicker)}</p><div class="br-headline">{esc(title)}</div>'
                + (f'<div class="br-deck">{esc(deck)}</div>' if deck else ""), unsafe_allow_html=True)


def figures(items):
    """A row of big figures between rules. items: list of (label, value, sub)."""
    cells = "".join(f'<div class="br-fig"><div class="l">{esc(l)}</div><div class="v">{esc(v)}</div>'
                    f'<div class="s">{esc(s or "")}</div></div>' for l, v, s in items)
    st.markdown(f'<div class="br-figs" style="grid-template-columns:repeat({len(items)},1fr)">{cells}</div>',
                unsafe_allow_html=True)


def risk_mix(high, med, low):
    total = max(high + med + low, 1)
    segs = "".join(f'<div style="width:{v / total * 100:.2f}%; background:{RISK_COLOR[n]}"></div>'
                   for n, v in [("High", high), ("Medium", med), ("Low", low)] if v)
    legend = "".join(f'<span><span class="br-swatch" style="background:{RISK_COLOR[n]}"></span> {n} risk <b>{v:,.0f}</b> '
                     f'({v / total:.0%})</span>' for n, v in [("High", high), ("Medium", med), ("Low", low)])
    st.markdown(f'<div class="br-mix">{segs}</div><div class="br-mixlegend">{legend}</div>', unsafe_allow_html=True)


def note(text):
    st.markdown(f'<div class="br-note">{text}</div>', unsafe_allow_html=True)


def rule():
    st.markdown('<div class="br-rule"></div>', unsafe_allow_html=True)


def chart(fig, height=360):
    fig.update_layout(height=height)
    st.plotly_chart(fig, width="stretch", config={"displaylogo": False, "displayModeBar": False})


def trend(df, y, color, title, period, fmt=".1%"):
    """Monthly line, chosen period shaded, last value labelled."""
    fig = go.Figure(go.Scatter(x=df["label"], y=df[y], mode="lines", line=dict(color=color, width=2.2),
                               hovertemplate="%{x}: %{y:" + fmt + "}<extra></extra>"))
    last = df.dropna(subset=[y]).iloc[-1]
    fig.add_trace(go.Scatter(x=[last["label"]], y=[last[y]], mode="markers+text", marker=dict(color=color, size=8),
                             text=[f"{last[y]:{fmt}}"], textposition="middle right", textfont=dict(color=INK, size=13),
                             hoverinfo="skip"))
    fig.add_vrect(x0=period[0], x1=period[1], fillcolor=INK, opacity=0.06, line_width=0)
    fig.update_layout(title=title, showlegend=False, yaxis=dict(tickformat=fmt, rangemode="tozero"),
                      xaxis=dict(nticks=10), hovermode="x", margin=dict(l=10, r=50, t=64, b=10))
    return fig


def hbar(df, y, x, title, color=ACCENT, text=None, hover=None, color_col=None):
    """Ranked horizontal bars, value at the tip. hover: list of (column, label). color_col: a colour per bar."""
    df = df.iloc[::-1]
    fig = go.Figure(go.Bar(y=df[y], x=df[x], orientation="h", marker=dict(color=df[color_col] if color_col else color),
                           text=df[text] if text is not None else df[x].map(lambda v: f"{v:,.0f}"),
                           textposition="outside", textfont=dict(color=INK, size=13), cliponaxis=False,
                           customdata=df[[c for c, _ in hover]] if hover else None,
                           hovertemplate=("%{y}<br>" + "<br>".join(f"{lab}: %{{customdata[{i}]}}" for i, (_, lab) in enumerate(hover))
                                          + "<extra></extra>") if hover else "%{y}: %{x:,}<extra></extra>"))
    fig.update_layout(title=title, xaxis=dict(visible=False), yaxis=dict(gridcolor=CARD, ticksuffix="   ", linecolor=CARD),
                      margin=dict(l=14, r=90, t=60, b=14), bargap=0.4)
    return fig


def risk_style(df, col="Score"):
    """Pandas Styler: the score cell becomes a red / amber / green square with the number in it."""
    def cell(v):
        r = risk(v)
        return f"background-color:{RISK_COLOR[r]}; color:{PAPER}; font-weight:600; text-align:center" if r else f"color:{INK2}"
    return df.style.map(cell, subset=[col]).format({col: "{:.2f}"})


MONEY = st.column_config.NumberColumn(format="$%,.0f")
SCALE = [[0, "#1f3a5f"], [0.5, "#2d72d2"], [1, "#a8cbff"]]     # sequential blue for "share" colours (dark to bright)


def shade(values):
    """A colour per value on SCALE, brighter for larger values."""
    from plotly.colors import sample_colorscale
    v = pd.Series(values, dtype=float)
    lo, hi = v.min(), v.max()
    t = ((v - lo) / (hi - lo) if hi > lo else v * 0 + 1).fillna(0).clip(0, 1)
    return sample_colorscale(SCALE, list(0.25 + 0.75 * t))
