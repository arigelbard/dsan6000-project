import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data
import pagekit
import ui

S = "city_product"

ctx = ui.context()
b = pagekit.signal_base(S, ctx)
src, flag, k = b["src"], b["flag"], b["k"]
x = data.run(f"""SELECT count(DISTINCT city_product_location) AS places, count_if(city_product_rows_12m = 0) AS never
                 FROM ({flag})""").iloc[0]

ui.masthead(ctx["period"])
ui.headline("Products unusual for the importer's city",
            f"{int(x['never']):,} imports went to cities that had not imported that product in a year",
            "A company suddenly importing goods its city never takes fits the front-company pattern. This page ranks "
            "imports by the city–product score alone.", signal=S)
ui.figures([
    ("Imports checked", ui.num(b["checked"]), "imports with a known city or department"),
    ("Flagged", ui.num(k["n"]), f"{pagekit.one_in(k['n'], b['checked'])} imports checked"),
    ("Never imported there before", ui.num(x["never"]), "in the previous twelve months"),
    ("Places involved", ui.num(x["places"]), "cities or departments"),
])
ui.risk_mix(k["high"], k["med"], k["low"])
ui.method(S, [
    "<b>Count what the city imported.</b> How many times the importer's city brought in this product (4-digit "
    "heading) in the previous 12 months.",
    "<b>Compare with the rest of Colombia.</b> How many it would have had if it imported like the rest of the country.",
    "<b>Score the gap.</b> The score is the share of those expected imports that are missing: 0 means the product is as "
    "common there as nationally, 0.5 means half are missing (flagged), 0.9 means 90% are missing.",
    "<b>Go easy on small places.</b> In small cities, or for products that are rare everywhere, the score is pulled "
    "toward 0, because a gap there is weak evidence.",
], "On its own this is supporting evidence: a new, legitimate business looks the same.")

ui.rule()
st.markdown("## What turns up where it shouldn't")
NEVER, RARE = ui.COLOR[S], "#6e5a48"
t = data.run(f"""SELECT hs2, count_if(city_product_rows_12m = 0) AS never, count_if(city_product_rows_12m > 0) AS rare,
                        count(*) AS n, count(DISTINCT city_product_location) AS places
                 FROM ({flag}) GROUP BY ALL ORDER BY n DESC LIMIT 12""")
if len(t):
    t["name"] = t["hs2"] + " " + t["hs2"].map(ui.chapter).str.slice(0, 38)
    t = t.iloc[::-1]
    hover = "%{y}<br>%{customdata[0]:,} flagged imports in %{customdata[1]:,} places<extra></extra>"
    cd = t[["n", "places"]].to_numpy()
    fig = go.Figure([
        go.Bar(y=t["name"], x=t["never"], orientation="h", name="City never imported it in the past year",
               marker_color=NEVER, customdata=cd, hovertemplate=hover),
        go.Bar(y=t["name"], x=t["rare"], orientation="h", name="City imported it, but far less than expected",
               marker_color=RARE, customdata=cd, hovertemplate=hover, text=t["n"].map(lambda v: f"{v:,}"),
               textposition="outside", textfont=dict(color=ui.INK, size=13), cliponaxis=False)])
    fig.update_layout(title="Product chapters most often flagged as unusual for the importer's city", barmode="stack",
                      xaxis=dict(visible=False), yaxis=dict(gridcolor=ui.CARD, ticksuffix="   ", linecolor=ui.CARD),
                      legend=dict(y=1.0, yanchor="bottom"), margin=dict(l=14, r=70, t=90, b=14))
    ui.chart(fig, height=500)
    st.caption("Each bar is one product chapter. The number at the end is its total flagged imports. The darker part "
               "is imports whose product the city had not imported at all in the previous twelve months.")

left, right = st.columns(2, gap="large")
with left:
    t = data.run(f"SELECT importer_department AS d, count(*) AS n FROM ({flag}) GROUP BY ALL ORDER BY n DESC LIMIT 10")
    t["name"] = t["d"].map(ui.department)
    ui.chart(ui.hbar(t, "name", "n", "Importer's department", color=ui.COLOR[S]), height=400)
with right:
    t = data.run(f"""SELECT city_product_location AS place, city_product_level AS level, count(*) AS n,
                            count(DISTINCT hs4) AS products FROM ({flag}) GROUP BY ALL ORDER BY n DESC LIMIT 10""")
    t["name"] = t.apply(lambda r: f"City {r['place']}" if r["level"] == "city" else ui.department(r["place"]), axis=1)
    t["label"] = t.apply(lambda r: f"{r['n']:,}   ({r['products']:,} products)", axis=1)
    ui.chart(ui.hbar(t, "name", "n", "Cities with the most unusual imports", color=ui.COLOR[S], text="label"), height=400)
    st.caption("City codes are DANE's five-digit municipality codes.")

ui.rule()
st.markdown("## The ranked list")
where = pagekit.filters(ctx, "cp")
c1, c2 = st.columns([1, 2])
never = c1.toggle("Only products the city never imported", key="cp_never")
sort = c2.segmented_control("Sort by", ["Risk", "Value"], default="Risk", key="cp_sort")
if never:
    where += " AND city_product_rows_12m = 0"
order = "cif_usd DESC" if sort == "Value" else "score DESC, city_product_expected_12m DESC"
wl = data.run(f"{data.signal_sql(src, S, ctx['cutoff'], where)} ORDER BY {order} LIMIT 500")
if wl.empty:
    st.info("No flagged imports match these filters.")
    st.stop()
wl["why"] = data.signal_reason(data.reasons_for(wl), S)
show = pd.DataFrame({"Score": wl["score"], **pagekit.base_columns(wl),
                     "Place": wl.apply(lambda r: f"City {r['city_product_location']}" if r["city_product_level"] == "city"
                                       else ui.department(r["city_product_location"]), axis=1),
                     "Department": wl["importer_department"].map(ui.department),
                     "Imports there in the last year": wl["city_product_rows_12m"],
                     "Expected at the national rate": wl["city_product_expected_12m"],
                     "Value": wl["cif_usd"], "Why": wl["why"]})
pagekit.caption(len(wl))
pick = pagekit.table(show, extra_config={"Expected at the national rate": st.column_config.NumberColumn(format="%.0f"),
                                         "Why": st.column_config.TextColumn(width="large")})
pagekit.download(wl, "city_product_watchlist")
if pick is not None:
    ui.rule()
    pagekit.detail(wl.iloc[pick], ctx, focus=S)
