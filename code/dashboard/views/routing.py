import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data
import pagekit
import ui

S = "routing"
SHAPES = {"direct": "Direct", "distributor": "Through a distributor", "invoiced_elsewhere": "Invoiced by a third country",
          "transit": "Shipped via another country", "triangle": "Three different countries"}
FLAGS = {"routing_invoice_risk": "Secrecy jurisdiction", "routing_origin_disguise": "Possible Chinese origin",
         "routing_contraband_product": "Contraband-prone goods", "routing_border_office": "Border office"}
shape_name = lambda s: SHAPES.get(s, s) if isinstance(s, str) else "unknown"

ctx = ui.context()
b = pagekit.signal_base(S, ctx)
src, flag, k = b["src"], b["flag"], b["k"]
x = data.run(f"""SELECT count_if(routing_invoice_risk) AS inv, count_if(routing_route_shape = 'triangle') AS tri,
                        count_if(routing_origin_disguise) AS dis FROM ({flag})""").iloc[0]

ui.masthead(ctx["period"])
ui.headline("Unusual routes and invoicing paths",
            f"{int(k['n']):,} imports took a route that doesn't fit their origin",
            "Goods routed or invoiced through third countries can hide where they really come from, or where the "
            "money goes. This page ranks imports by the routing score alone.", signal=S)
ui.figures([
    ("Imports checked", ui.num(b["checked"]), "every import with a foreign route"),
    ("Flagged", ui.num(k["n"]), f"{pagekit.one_in(k['n'], b['checked'])} imports checked"),
    ("Invoiced via secrecy jurisdictions", ui.num(x["inv"]), "among flagged imports"),
    ("Value flagged", ui.usd(k["cif"]), "goods at customs value"),
])
ui.risk_mix(k["high"], k["med"], k["low"])
ui.method(S, [
    "<b>Learn what's normal.</b> Models trained on the year before predict, for each origin and product, which country "
    "the goods usually ship from and which country usually sells them.",
    "<b>Measure the surprise.</b> The less likely the declared route, the more points it gets.",
    "<b>Add context.</b> Extra points when the seller is in a secrecy jurisdiction, the route hints at hidden Chinese "
    "origin, the goods are often smuggled (spirits, tobacco, clothing, electronics), or they cleared at a land-border office.",
    "<b>Turn points into a score.</b> 4 points or less scores 0, 10 points scores 0.5 (flagged), 16 or more scores 1.",
], "Only imports with a foreign route are checked. Each month is judged only with data from before it.")

ui.rule()
st.markdown("## Where flagged goods travel")
routes = data.run(f"""SELECT origin, shipped_from, purchase, count(*) AS n, sum(cif_usd) AS cif
                      FROM ({flag}) WHERE NOT (origin = shipped_from AND origin = purchase)
                      GROUP BY ALL ORDER BY n DESC LIMIT 300""")
n_routes = st.slider("Routes on the map", 5, 60, 25, 5, key="rt_routes")
top = routes.head(n_routes)
fig = go.Figure()
mx = max(top["n"].max(), 1) if len(top) else 1
for _, r in top.iterrows():
    pts = [r["origin"], r["shipped_from"], "COL"] if r["shipped_from"] != r["origin"] else [r["origin"], "COL"]
    hover = (f"<b>{ui.country(r['origin'])} to {ui.country(r['shipped_from'])} to Colombia</b><br>"
             f"Bought from {ui.country(r['purchase'])}<br>{r['n']:,} flagged imports, {ui.usd(r['cif'])}")
    fig.add_trace(go.Scattergeo(locations=pts, locationmode="ISO-3", mode="lines", hoverinfo="text", hovertext=hover,
                                line=dict(width=0.8 + 6 * r["n"] / mx, color=ui.COLOR[S]), opacity=0.7, showlegend=False))
ends = pd.concat([top["origin"], top["shipped_from"]]).value_counts()
fig.add_trace(go.Scattergeo(locations=list(ends.index), locationmode="ISO-3", mode="markers",
                            marker=dict(size=7, color=ui.INK, line=dict(color=ui.CARD, width=1.5)),
                            hovertext=[ui.country(c) for c in ends.index], hoverinfo="text", showlegend=False))
fig.add_trace(go.Scattergeo(locations=["COL"], locationmode="ISO-3", mode="markers+text", text=["Colombia"],
                            textposition="bottom center", textfont=dict(family=ui.HEAD, size=14, color=ui.INK),
                            marker=dict(size=12, color=ui.ACCENT, symbol="circle"), hoverinfo="skip", showlegend=False))
fig.update_geos(projection_type="natural earth", showcountries=True, countrycolor=ui.RULE, showland=True,
                landcolor=ui.RAISED, showocean=True, oceancolor=ui.CARD, showframe=False, coastlinecolor=ui.RULE, bgcolor=ui.CARD,
                showlakes=False)
fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor=ui.CARD)
ui.chart(fig, height=520)
st.caption("Each line runs from the country of manufacture to the country the goods were shipped from, then to "
           "Colombia. Thicker lines carry more flagged shipments.")

left, right = st.columns([2, 3], gap="large")
with left:
    t = data.run(f"SELECT routing_route_shape AS shape, count(*) AS n FROM ({flag}) GROUP BY ALL ORDER BY n DESC")
    t["name"] = t["shape"].map(shape_name)
    ui.chart(ui.hbar(t, "name", "n", "Flagged imports by kind of route", color=ui.COLOR[S]), height=330)
with right:
    rows = "".join(f"<tr><td>{ui.country(r['origin'])}</td><td>{ui.country(r['shipped_from'])}</td><td>{ui.country(r['purchase'])}</td>"
                   f"<td class='num'>{r['n']:,}</td><td class='num'>{ui.usd(r['cif'])}</td></tr>" for _, r in routes.head(8).iterrows())
    st.markdown("#### The busiest flagged routes")
    st.markdown(f"<table class='br-ledger'><tr><th>Made in</th><th>Shipped from</th><th>Bought from</th><th class='num'>Imports</th>"
                f"<th class='num'>Value</th></tr>{rows}</table>", unsafe_allow_html=True)

ui.rule()
pagekit.link_analysis(flag)

ui.rule()
st.markdown("## The ranked list")
where = pagekit.filters(ctx, "rt")
f_flags = st.pills("Only imports with these warnings", list(FLAGS), format_func=FLAGS.get, selection_mode="multi", key="rt_flags")
where_all = where + "".join(f" AND {f}" for f in (f_flags or []))
wl = data.run(f"{data.signal_sql(src, S, ctx['cutoff'], where_all)} ORDER BY score DESC, cif_usd DESC LIMIT 500")
if wl.empty:
    st.info("No flagged imports match these filters.")
    st.stop()
wl["why"] = data.signal_reason(data.reasons_for(wl), S)
show = pd.DataFrame({"Score": wl["score"], **pagekit.base_columns(wl),
                     "Made in": wl["origin"].map(ui.country), "Shipped from": wl["shipped_from"].map(ui.country),
                     "Bought from": wl["purchase"].map(ui.country),
                     "Kind of route": wl["routing_route_shape"].map(shape_name),
                     "Warnings": wl.apply(lambda r: ", ".join(FLAGS[f] for f in FLAGS if pd.notna(r.get(f)) and bool(r.get(f))), axis=1),
                     "Value": wl["cif_usd"], "Why": wl["why"]})
pagekit.caption(len(wl))
pick = pagekit.table(show, extra_config={"Why": st.column_config.TextColumn(width="large")})
pagekit.download(wl, "routing_watchlist")
if pick is not None:
    ui.rule()
    pagekit.detail(wl.iloc[pick], ctx, focus=S)
