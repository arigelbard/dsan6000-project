import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data
import pagekit
import ui
from data import DEFAULT_WEIGHTS, LABELS, SIGNALS

ss = st.session_state


def reset():
    for k in SIGNALS:
        ss[f"on_{k}"] = ss[f"_on_{k}"] = True
        ss[f"w_{k}"] = ss[f"_w_{k}"] = DEFAULT_WEIGHTS[k]


ctx0 = ui.context()
ui.masthead(ctx0["period"])
ui.headline("All four signals together", "One ranked list, weighted your way",
            "A single strong warning is enough to flag an import, and two medium warnings add up. Switch a signal off or "
            "lower its weight to see how the list changes.")

with st.container(key="weights"):
    head, btn = st.columns([5, 1])
    head.markdown("**Signals and weights**")
    btn.button("Reset", on_click=reset, width="stretch", icon=":material/restart_alt:")
    cols = st.columns(4, gap="large")
    for col, k in zip(cols, SIGNALS):
        ss.setdefault(f"on_{k}", True)
        ss.setdefault(f"w_{k}", DEFAULT_WEIGHTS[k])
        ss.setdefault(f"_on_{k}", ss[f"on_{k}"])     # widget keys (prefix _) copy into the stored settings
        ss.setdefault(f"_w_{k}", ss[f"w_{k}"])
        with col:
            on = st.toggle(LABELS[k], key=f"_on_{k}", help=ui.TEAMS[k][1],
                           on_change=lambda k=k: ss.update({f"on_{k}": ss[f"_on_{k}"]}))
            st.slider("Weight", 0.0, 1.0, step=0.05, key=f"_w_{k}", disabled=not on, label_visibility="collapsed",
                      on_change=lambda k=k: ss.update({f"w_{k}": ss[f"_w_{k}"]}))

ctx = ui.context()
sel, cutoff, w = ctx["sel"], ctx["cutoff"], ctx["weights"]
if sum(w.values()) == 0:
    st.warning("All signals are switched off. Turn at least one on.")
    st.stop()

src = data.lines_source(sel)
summ = data.summary(sel)
lines_total = int(summ.loc[summ["dimension"] == "all", "lines"].sum())
flag = data.combined_sql(src, w, cutoff)
k = data.run(f"""SELECT count(*) AS n, sum(cif_usd) AS cif, count_if(strong_signals = 0) AS only_combined,
                        count_if(strong_signals >= 2) AS multi, count_if(score >= 0.8) AS high,
                        count_if(score >= 0.65 AND score < 0.8) AS med, count_if(score < 0.65) AS low FROM ({flag})""").iloc[0]
st.write("")
ui.figures([
    ("Imports flagged", ui.num(k["n"]), f"{pagekit.one_in(k['n'], lines_total)} imports"),
    ("Value flagged", ui.usd(k["cif"]), "goods at customs value"),
    ("Two or more strong signals", ui.num(k["multi"]), "the strongest leads"),
    ("Found only by combining", ui.num(k["only_combined"]), "no single signal strong enough alone"),
])
ui.risk_mix(k["high"], k["med"], k["low"])

ui.rule()
left, right = st.columns([3, 2], gap="large")
with left:
    # heat map: share of checked imports each signal flags, by month (up to 24 months ending with the period)
    ms = data.monthly_signals(ctx["all"], cutoff).merge(ctx["months"][["year", "month", "label"]], on=["year", "month"])
    ms = ms[ms["label"] <= ctx["period"][1]].tail(24)
    z = [(ms[s] / ms[f"{s}_checked"].where(ms[f"{s}_checked"] > 0)).tolist() for s in SIGNALS]
    fig = go.Figure(go.Heatmap(z=z, x=ms["label"], y=[LABELS[s] for s in SIGNALS], xgap=3, ygap=3,
                               colorscale=[[0, "#1f2a38"], [0.5, "#2d72d2"], [1, "#a8cbff"]],
                               hovertemplate="%{y}, %{x}: %{z:.1%} of checked imports flagged<extra></extra>",
                               colorbar=dict(tickformat=".0%", thickness=10, outlinewidth=0)))
    fig.update_layout(title="How much each signal flags, month by month", yaxis=dict(autorange="reversed", gridcolor=ui.CARD,
                      ticksuffix="  "), xaxis=dict(nticks=8, linecolor=ui.CARD, tickangle=0), margin=dict(l=14, r=24, t=60, b=44))
    ui.chart(fig, height=330)
with right:
    d = data.run(f"SELECT strongest, count(*) AS n FROM ({flag}) GROUP BY ALL ORDER BY n DESC")
    d["label"] = d["n"].map(lambda v: f"{v:,}   ({v / max(k['n'], 1):.0%})")
    by_label = {LABELS[s]: ui.COLOR[s] for s in SIGNALS}
    d["color"] = d["strongest"].map(by_label).fillna(ui.INK2)
    ui.chart(ui.hbar(d, "strongest", "n", "Strongest warning on each flagged import", text="label", color_col="color"),
             height=330)

ui.rule()
pagekit.link_analysis(flag)

ui.rule()
st.markdown("## The ranked list")
where = pagekit.filters(ctx, "comb")
c1, c2 = st.columns([1, 2])
strong_only = c1.toggle("Only imports with two or more strong signals", key="comb_strong")
sort = c2.segmented_control("Sort by", ["Risk", "Value", "Money at stake"], default="Risk", key="comb_sort")
stake = ("(coalesce(agreement_duty_saved_usd, 0) + CASE WHEN price_direction = 'cheap' AND NOT coalesce(price_extreme_ratio, false) "
         "THEN -coalesce(price_value_gap_usd, 0) ELSE 0 END)")
order_by = {"Value": "cif_usd DESC", "Money at stake": f"{stake} DESC"}.get(sort, "score DESC, cif_usd DESC")
wl = data.run(f"""SELECT *, {stake} AS stake FROM ({data.combined_sql(src, w, cutoff, where)})
                  {'WHERE strong_signals >= 2' if strong_only else ''} ORDER BY {order_by} LIMIT 500""")
if wl.empty:
    st.info("No flagged imports match these filters.")
    st.stop()
show = pd.DataFrame({"Score": wl["score"], **pagekit.base_columns(wl),
                     "Made in": wl["origin"].map(ui.country), "Shipped from": wl["shipped_from"].map(ui.country),
                     "Value": wl["cif_usd"], "Money at stake": wl["stake"], "Strongest warning": wl["strongest"],
                     **{LABELS[s]: wl[f"{s}_score"] for s in SIGNALS}})
pagekit.caption(len(wl))
pick = pagekit.table(show, extra_config={"Money at stake": ui.MONEY,
                                         **{LABELS[s]: st.column_config.NumberColumn(format="%.2f", width="small") for s in SIGNALS}})
pagekit.download(wl, "combined_watchlist")
if pick is not None:
    ui.rule()
    r = wl.iloc[pick].copy()
    r["combined_score"] = r["score"]
    pagekit.detail(r, ctx)
