import streamlit as st

import data
import pagekit
import ui
from data import LABELS, SIGNALS

ctx = ui.context()
sel, cutoff, w, months = ctx["sel"], ctx["cutoff"], ctx["weights"], ctx["months"]
src = data.lines_source(sel)
summ = data.summary(sel)
lines_total = int(summ.loc[summ["dimension"] == "all", "lines"].sum())
flag = data.combined_sql(src, w, cutoff)
k = data.run(f"""SELECT count(*) AS n, sum(cif_usd) AS cif, count_if(strong_signals = 0) AS only_combined,
                        count_if(score >= 0.8) AS high, count_if(score >= 0.65 AND score < 0.8) AS med, count_if(score < 0.65) AS low,
                        sum(coalesce(agreement_duty_saved_usd, 0)) FILTER (WHERE agreement_score > 0) AS duty,
                        sum(-price_value_gap_usd) FILTER (WHERE price_direction = 'cheap' AND NOT coalesce(price_extreme_ratio, false)
                                                          AND price_score > 0) AS under
                 FROM ({flag})""").iloc[0]
lead = data.run(f"SELECT strongest, count(*) AS n FROM ({flag}) GROUP BY ALL ORDER BY n DESC LIMIT 1")

ui.masthead(ctx["period"])
top_signal = lead["strongest"].iloc[0].lower() if len(lead) else "routing"
ui.headline(
    "The period in review",
    f"{pagekit.one_in(k['n'], lines_total).capitalize()} imports was flagged",
    f"{int(k['n']):,} of {lines_total:,} imports were flagged across the four risk signals. The {top_signal} signal is the "
    f"strongest warning on most of them, and {k['high'] / max(k['n'], 1):.0%} are high risk.")

ui.figures([
    ("Value flagged", ui.usd(k["cif"]), "goods at customs value"),
    ("Money at stake", ui.usd((k["duty"] or 0) + (k["under"] or 0)), "duty saved by doubtful claims and value missing on under-priced goods"),
    ("High risk", ui.num(k["high"]), "imports scoring 0.8 or more"),
    ("Found only by combining", ui.num(k["only_combined"]), "no single signal was strong enough alone"),
])
st.markdown("#### Flagged imports by risk")
ui.risk_mix(k["high"], k["med"], k["low"])

ui.rule()
st.markdown("## The four signal watchlists")
st.caption("Each signal is a watchlist for the team that investigates that kind of risk.")
counts = data.run(f"SELECT {', '.join(f'count_if({s}_score >= {cutoff!r}) AS {s}' for s in SIGNALS)} FROM {src}").iloc[0]
checked = summ[summ["dimension"] == "all"][[f"{s}_checked" for s in SIGNALS]].sum()
page = {"routing": "views/routing.py", "agreement": "views/agreement.py", "price": "views/price.py",
        "city_product": "views/city_product.py"}
cols = st.columns(4, gap="large")
for col, s in zip(cols, SIGNALS):
    team, what = ui.TEAMS[s]
    with col:
        st.markdown(f'<div class="br-sec" style="--c:{ui.COLOR[s]}"><div class="n">{LABELS[s]}</div><div class="w">{ui.esc(team)}</div>'
                    f'<div class="t">{ui.esc(what)}</div><div class="v">{ui.num(counts[s])}</div>'
                    f'<div class="s">flagged, {pagekit.one_in(counts[s], checked[f"{s}_checked"])} imports checked</div></div>',
                    unsafe_allow_html=True)
        st.page_link(page[s], label="Open watchlist", icon=":material/arrow_forward:")

ui.rule()
st.markdown("## Over time")
ms = data.monthly_signals(ctx["all"], cutoff).merge(months[["year", "month", "label"]], on=["year", "month"])
mc = data.monthly_combined(ctx["all"], tuple(sorted(w.items())), cutoff)
ms = ms.merge(mc, on=["year", "month"], how="left").fillna({"combined": 0})
ms["combined_share"] = ms["combined"] / ms["lines"]
ui.chart(ui.trend(ms, "combined_share", ui.INK, "Share of all imports flagged, each month", ctx["period"]), height=320)
cols = st.columns(4, gap="medium")
for col, s in zip(cols, SIGNALS):
    ms[f"{s}_share"] = ms[s] / ms[f"{s}_checked"].where(ms[f"{s}_checked"] > 0)
    with col:
        fig = ui.trend(ms, f"{s}_share", ui.COLOR[s], LABELS[s], ctx["period"])
        fig.update_layout(title=dict(font=dict(size=16)), margin=dict(l=4, r=48, t=48, b=4), xaxis=dict(nticks=4))
        ui.chart(fig, height=220)
st.caption("The small charts show the share of checked imports each signal flags by itself. The shaded band is the chosen period.")

ui.rule()
st.markdown("## Where the flags concentrate")


def by(dim, name):
    got = data.run(f"SELECT {dim} AS key, count(*) AS flagged FROM ({flag}) GROUP BY ALL")
    tot = summ[summ["dimension"] == dim].groupby("key", as_index=False)["lines"].sum()
    t = got.merge(tot, on="key", how="left")
    t["rate"] = t["flagged"] / t["lines"]
    t["name"] = t["key"].map(name)
    t["label"] = t.apply(lambda r: f"{r['flagged']:,}   ({r['rate']:.0%} of its imports)", axis=1)
    t = t.sort_values("flagged", ascending=False).head(10)
    t["color"] = ui.shade(t["rate"])
    return t


a, b = st.columns(2, gap="large")
with a:
    ui.chart(ui.hbar(by("origin", ui.country), "name", "flagged", "Country of manufacture", text="label", color_col="color"), height=430)
with b:
    ui.chart(ui.hbar(by("customs_office", ui.office), "name", "flagged", "Customs office", text="label", color_col="color"), height=430)
st.caption("Bar length is the number of flagged imports. Brighter bars have a larger share of their imports flagged.")
