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

ui.masthead("City–product watchlist", ctx["period"])
ui.headline("Products unusual for the importer's city",
            f"{int(x['never']):,} shipments went to cities that had not imported that product in a year",
            "For each line, the signal compares how often the importer's city brought in this product over the "
            "previous twelve months with the rest of Colombia. A company suddenly importing goods its city never "
            "takes fits the front-company pattern. On its own this is supporting evidence: a new legitimate business "
            "looks the same. It matters most next to a price or route warning.", signal=S)
ui.figures([
    ("Lines checked", ui.num(b["checked"]), "lines with a known city or department"),
    ("Flagged", ui.num(k["n"]), f"{pagekit.one_in(k['n'], b['checked'])} lines checked"),
    ("Never imported there before", ui.num(x["never"]), "in the previous twelve months"),
    ("Places involved", ui.num(x["places"]), "cities or departments"),
])
ui.risk_mix(k["high"], k["med"], k["low"])

ui.rule()
st.markdown("## What turns up where it shouldn't")
t = data.run(f"""SELECT hs2, hs4, count(*) AS n, sum(cif_usd) AS cif FROM ({flag}) GROUP BY ALL""")
if len(t):
    t["chapter"] = t["hs2"] + " " + t["hs2"].map(ui.chapter).str.slice(0, 34)
    top_ch = t.groupby("chapter")["n"].sum().nlargest(14).index
    t = t[t["chapter"].isin(top_ch)]
    t = t.sort_values("n", ascending=False).groupby("chapter").head(6)
    ids = ["root"] + list(top_ch) + [f"{c}/{h}" for c, h in zip(t["chapter"], t["hs4"])]
    labels = ["All flagged lines"] + list(top_ch) + [f"Heading {h}" for h in t["hs4"]]
    parents = [""] + ["root"] * len(top_ch) + list(t["chapter"])
    values = [0] + [0] * len(top_ch) + list(t["n"])
    fig = go.Figure(go.Treemap(ids=ids, labels=labels, parents=parents, values=values, branchvalues="remainder",
                               marker=dict(colors=[ui.CARD] + ["#f0e4d7"] * len(top_ch) + ["#a16b3f"] * len(t),
                                           line=dict(color=ui.CARD, width=2)),
                               textfont=dict(family=ui.SANS, size=14), root_color=ui.CARD,
                               hovertemplate="%{label}<br>%{value:,} flagged lines<extra></extra>", pathbar=dict(visible=False)))
    fig.update_layout(margin=dict(l=0, r=0, t=10, b=0))
    ui.chart(fig, height=480)
    st.caption("Box size is the number of flagged lines. The largest product chapters, split into their headings. "
               "Click a chapter to zoom in.")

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
    st.info("No flagged lines match these filters.")
    st.stop()
wl["why"] = data.signal_reason(data.reasons_for(wl), S)
show = pd.DataFrame({"Score": wl["score"], **pagekit.base_columns(wl),
                     "Place": wl.apply(lambda r: f"City {r['city_product_location']}" if r["city_product_level"] == "city"
                                       else ui.department(r["city_product_location"]), axis=1),
                     "Department": wl["importer_department"].map(ui.department),
                     "Lines there in the last year": wl["city_product_rows_12m"],
                     "Expected at the national rate": wl["city_product_expected_12m"],
                     "Value": wl["cif_usd"], "Why": wl["why"]})
pagekit.caption(len(wl))
pick = pagekit.table(show, extra_config={"Expected at the national rate": st.column_config.NumberColumn(format="%.0f"),
                                         "Why": st.column_config.TextColumn(width="large")})
pagekit.download(wl, "city_product_watchlist")
if pick is not None:
    ui.rule()
    pagekit.detail(wl.iloc[pick], ctx, focus=S)
