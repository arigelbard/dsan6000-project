import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data
import pagekit
import ui

S = "price"
DIR = {"cheap": "Under-priced", "expensive": "Over-priced"}
UNDER, OVER = "#4c90f0", "#d4699e"

ctx = ui.context()
b = pagekit.signal_base(S, ctx)
src, flag, k = b["src"], b["flag"], b["k"]
x = data.run(f"""SELECT count_if(price_direction = 'cheap') AS cheap, count_if(price_direction = 'expensive') AS dear,
                        sum(-price_value_gap_usd) FILTER (WHERE price_direction = 'cheap' AND NOT coalesce(price_extreme_ratio, false)) AS gap
                 FROM ({flag})""").iloc[0]

ui.masthead(ctx["period"])
ui.headline("Prices far from normal",
            f"{ui.usd(x['gap'])} of value may be missing from under-priced goods",
            "Under-pricing can mean paying less duty. Over-pricing can mean moving money abroad, or a data error. "
            "This page ranks imports by the price score alone.", signal=S)
ui.figures([
    ("Imports checked", ui.num(b["checked"]), "imports with a usable price"),
    ("Flagged", ui.num(k["n"]), f"{pagekit.one_in(k['n'], b['checked'])} imports checked"),
    ("Under-priced", ui.num(x["cheap"]), "possible under-invoicing"),
    ("Over-priced", ui.num(x["dear"]), "possible over-invoicing or data error"),
])
ui.risk_mix(k["high"], k["med"], k["low"])
ui.method(S, [
    "<b>Compare like with like.</b> Each import's price per kilogram is compared with the same product, from the "
    "same kind of origin, in the year before. It uses the most detailed product code with enough history.",
    "<b>Allow for shipment size.</b> Bigger shipments cost less per kilogram, so the expected price is adjusted for "
    "weight, and for how prices moved this year.",
    "<b>Measure the distance.</b> How far the declared price sits from the expected one, counted in that product's "
    "usual spread of prices.",
    "<b>Turn it into a score.</b> Within 2 spreads scores 0, 4 spreads scores 0.5 (flagged), 6 or more scores 1. Too "
    "cheap and too expensive both count.",
])

ui.rule()
st.markdown("## Declared against expected price")
pts = data.run(f"""SELECT price_usd_kg AS declared, price_expected_usd_kg AS expected, score, importer_name, hs2, origin, cif_usd
                   FROM ({flag}) WHERE price_usd_kg > 0 AND price_expected_usd_kg > 0 AND NOT coalesce(price_extreme_ratio, false)
                   USING SAMPLE 4000 ROWS""")
if len(pts):
    pts["risk"] = pts["score"].map(ui.risk)
    fig = go.Figure()
    lo = float(np.nanmin([pts["declared"].min(), pts["expected"].min()]))
    hi = float(np.nanmax([pts["declared"].max(), pts["expected"].max()]))
    fig.add_trace(go.Scatter(x=[lo, hi], y=[lo, hi], mode="lines", line=dict(color=ui.INK, width=1),
                             hoverinfo="skip", showlegend=False))
    for lvl in ["Low", "Medium", "High"]:
        p = pts[pts["risk"] == lvl]
        fig.add_trace(go.Scattergl(x=p["expected"], y=p["declared"], mode="markers", name=f"{lvl} risk",
                                   marker=dict(color=ui.RISK_COLOR[lvl], size=6, opacity=0.65),
                                   customdata=np.stack([p["importer_name"].fillna("Not published"), p["hs2"].map(ui.chapter),
                                                        p["origin"].map(ui.country)], axis=-1),
                                   hovertemplate="%{customdata[0]}<br>%{customdata[1]}, made in %{customdata[2]}<br>"
                                                 "Declared $%{y:,.2f}/kg, expected $%{x:,.2f}/kg<extra></extra>"))
    fig.add_annotation(x=np.log10(hi), y=np.log10(lo), xref="x", yref="y", text="Below the line: declared cheaper than expected",
                       showarrow=False, xanchor="right", yanchor="bottom", font=dict(color=ui.INK2, size=13))
    fig.update_layout(xaxis=dict(type="log", title="Expected price, USD per kg", showgrid=True, gridcolor=ui.RULE),
                      yaxis=dict(type="log", title="Declared price, USD per kg"), legend=dict(y=1.04),
                      margin=dict(l=10, r=10, t=40, b=10))
    ui.chart(fig, height=520)
    st.caption("A sample of up to 4,000 flagged imports, on log scales. Imports on the diagonal are priced as expected; the "
               "further from it, the stranger the price. Prices 100 times off are left out (usually data errors).")

left, right = st.columns(2, gap="large")
with left:
    t = data.run(f"""SELECT hs2, count_if(price_direction = 'cheap') AS cheap, count_if(price_direction = 'expensive') AS dear
                     FROM ({flag}) GROUP BY ALL ORDER BY cheap + dear DESC LIMIT 10""")
    t["name"] = t["hs2"].map(ui.chapter).str.slice(0, 30)
    t = t.iloc[::-1]
    fig = go.Figure([go.Bar(y=t["name"], x=-t["cheap"], orientation="h", name="Under-priced", marker_color=UNDER,
                            customdata=t["cheap"], hovertemplate="%{y}<br>Under-priced: %{customdata:,}<extra></extra>"),
                     go.Bar(y=t["name"], x=t["dear"], orientation="h", name="Over-priced", marker_color=OVER,
                            hovertemplate="%{y}<br>Over-priced: %{x:,}<extra></extra>")])
    m = max(t["cheap"].max(), t["dear"].max(), 1) if len(t) else 1
    fig.update_layout(title="Under-priced and over-priced, by chapter", barmode="relative",
                      xaxis=dict(range=[-m * 1.1, m * 1.1], tickvals=[-m, 0, m], ticktext=[f"{m:,.0f}", "0", f"{m:,.0f}"],
                                 showgrid=True, gridcolor=ui.RULE),
                      yaxis=dict(gridcolor=ui.CARD, ticksuffix="   ", linecolor=ui.CARD))
    ui.chart(fig, height=400)
with right:
    t = data.run(f"""SELECT origin, sum(-price_value_gap_usd) AS gap, count(*) AS n FROM ({flag})
                     WHERE price_direction = 'cheap' AND NOT coalesce(price_extreme_ratio, false)
                     GROUP BY ALL ORDER BY gap DESC LIMIT 10""")
    t["name"] = t["origin"].map(ui.country)
    t["label"] = t["gap"].map(ui.usd)
    ui.chart(ui.hbar(t, "name", "gap", "Value missing on under-priced goods, by origin", color=UNDER, text="label"), height=400)

ui.rule()
st.markdown("## The ranked list")
where = pagekit.filters(ctx, "pr")
c1, c2, c3 = st.columns([2, 1, 2])
direction = c1.segmented_control("Direction", ["Both", "Under-priced", "Over-priced"], default="Both", key="pr_dir")
hide_extreme = c2.toggle("Hide prices 100× off", value=True, key="pr_ext", help="Usually data errors, not fraud")
sort = c3.segmented_control("Sort by", ["Risk", "Value gap"], default="Risk", key="pr_sort")
if direction in ("Under-priced", "Over-priced"):
    where += f" AND price_direction = '{'cheap' if direction == 'Under-priced' else 'expensive'}'"
if hide_extreme:
    where += " AND NOT coalesce(price_extreme_ratio, false)"
order = "abs(price_value_gap_usd) DESC NULLS LAST" if sort == "Value gap" else "score DESC, abs(price_value_gap_usd) DESC"
wl = data.run(f"{data.signal_sql(src, S, ctx['cutoff'], where)} ORDER BY {order} LIMIT 500")
if wl.empty:
    st.info("No flagged imports match these filters.")
    st.stop()
wl["why"] = data.signal_reason(data.reasons_for(wl), S)
show = pd.DataFrame({"Score": wl["score"], **pagekit.base_columns(wl),
                     "Made in": wl["origin"].map(ui.country), "Direction": wl["price_direction"].map(DIR),
                     "Declared per kg": wl["price_usd_kg"], "Expected per kg": wl["price_expected_usd_kg"],
                     "Times expected": wl["price_ratio"], "Value gap": wl["price_value_gap_usd"], "Value": wl["cif_usd"],
                     "Government buyer": wl["price_official_importer"].map({True: "Yes", False: ""}), "Why": wl["why"]})
pagekit.caption(len(wl))
pick = pagekit.table(show, extra_config={
    "Declared per kg": st.column_config.NumberColumn(format="$%.2f"), "Expected per kg": st.column_config.NumberColumn(format="$%.2f"),
    "Times expected": st.column_config.NumberColumn(format="%.2f×"), "Value gap": ui.MONEY,
    "Why": st.column_config.TextColumn(width="large")})
st.caption("Value gap is the declared value minus the expected value. Negative means declared below expected.")
pagekit.download(wl, "price_watchlist")
if pick is not None:
    ui.rule()
    pagekit.detail(wl.iloc[pick], ctx, focus=S)
