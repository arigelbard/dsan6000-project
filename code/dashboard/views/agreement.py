import pandas as pd
import streamlit as st

import data
import pagekit
import ui

S = "agreement"
CHECKS = {"agreement_not_member": ("Not in the deal", "The declared origin wasn't a member of the agreement that month"),
          "agreement_shipped_outside_score": ("Shipped from outside", "The goods were shipped from a country outside the agreement"),
          "agreement_unlikely_origin": ("Unlikely origin", "The shipment doesn't look like goods from the declared origin")}

ctx = ui.context()
b = pagekit.signal_base(S, ctx)
src, flag, k = b["src"], b["flag"], b["k"]
x = data.run(f"SELECT sum(agreement_duty_saved_usd) AS duty, "
             f"{', '.join(f'count_if({c} >= 0.5) AS {c}' for c in CHECKS)} FROM ({flag})").iloc[0]

ui.masthead(ctx["period"])
ui.headline("Trade-deal claims that look wrong",
            f"{ui.usd(x['duty'])} in duty rests on {int(k['n']):,} doubtful claims",
            "Importers claiming lower duty under a trade agreement must show the goods come from a member country. "
            "This page ranks claims by the trade agreement score alone.", signal=S)
ui.figures([
    ("Claims checked", ui.num(b["checked"]), "imports claiming a trade agreement"),
    ("Flagged", ui.num(k["n"]), f"{pagekit.one_in(k['n'], b['checked'])} claims checked"),
    ("Duty saved by flagged claims", ui.usd(x["duty"]), "what is at stake if the claims are wrong"),
    ("Value flagged", ui.usd(k["cif"]), "goods at customs value"),
])
ui.risk_mix(k["high"], k["med"], k["low"])
ui.method(S, [
    "<b>Check only trade-deal claims.</b> Imports that claim a lower tariff under one of Colombia's trade agreements.",
    "<b>Run three checks.</b> Was the declared origin in the deal that month? Were the goods shipped from a country "
    "outside the deal? Does the shipment look like goods from the declared origin? (A model trained on the year "
    "before answers the last one.) One strong sign is enough, and two weak signs add up.",
    "<b>Weigh by the duty saved.</b> The doubt is multiplied by the tariff points the claim saves, divided by 10 and "
    "capped at 1. A claim that saves nothing scores 0, since there is no reason to cheat.",
    "<b>Read the score.</b> 0.5 or more is flagged. 1 is a strong sign on a claim saving 10 or more tariff points.",
])

ui.rule()
st.markdown("## What the checks found")
cols = st.columns(3, gap="large")
for col, (c, (name, text)) in zip(cols, CHECKS.items()):
    col.markdown(f'<div class="br-sec" style="--c:{ui.COLOR[S]}"><div class="n">{name}</div>'
                 f'<div class="t">{ui.esc(text)}.</div><div class="v">{int(x[c]):,}</div>'
                 f'<div class="s">flagged claims</div></div>', unsafe_allow_html=True)
st.caption("A claim can fail more than one check.")

ui.rule()
st.markdown("## The ledger, by agreement")
t = data.run(f"""SELECT agreement_name AS name, count(*) AS n, sum(agreement_duty_saved_usd) AS duty,
                        mode(origin) AS origin, mode(hs2) AS hs2
                 FROM ({flag}) GROUP BY ALL ORDER BY duty DESC NULLS LAST LIMIT 12""")
mx = max(t["duty"].max(), 1) if len(t) else 1
rows = "".join(f"<tr><td><b>{ui.esc(r['name'])}</b></td><td class='num'>{r['n']:,}</td>"
               f"<td class='num'>{ui.usd(r['duty'])}</td>"
               f"<td style='width:24%'><div style='background:{ui.COLOR[S]}; height:12px; width:{r['duty'] / mx * 100:.0f}%'></div></td>"
               f"<td>{ui.country(r['origin'])}</td><td>{ui.esc(ui.chapter(r['hs2'])[:40])}</td></tr>" for _, r in t.iterrows())
st.markdown(f"<table class='br-ledger'><tr><th>Agreement</th><th class='num'>Flagged claims</th><th class='num'>Duty saved</th>"
            f"<th></th><th>Most common origin</th><th>Most common goods</th></tr>{rows}</table>", unsafe_allow_html=True)

ui.rule()
st.markdown("## The ranked list")
where = pagekit.filters(ctx, "ag")
sort = st.segmented_control("Sort by", ["Risk", "Duty saved"], default="Risk", key="ag_sort")
order = "agreement_duty_saved_usd DESC NULLS LAST" if sort == "Duty saved" else "score DESC, agreement_duty_saved_usd DESC"
wl = data.run(f"{data.signal_sql(src, S, ctx['cutoff'], where)} ORDER BY {order} LIMIT 500")
if wl.empty:
    st.info("No flagged claims match these filters.")
    st.stop()
wl["why"] = data.signal_reason(data.reasons_for(wl), S)
show = pd.DataFrame({"Score": wl["score"], **pagekit.base_columns(wl),
                     "Agreement": wl["agreement_name"],
                     "Made in": wl["origin"].map(ui.country), "Shipped from": wl["shipped_from"].map(ui.country),
                     "Rate paid": wl["agreement_rate_paid"], "Usual rate": wl["agreement_usual_rate"],
                     "Duty saved": wl["agreement_duty_saved_usd"],
                     "Failed checks": wl.apply(lambda r: ", ".join(CHECKS[c][0] for c in CHECKS if pd.notna(r[c]) and r[c] >= 0.5), axis=1),
                     "Value": wl["cif_usd"], "Why": wl["why"]})
pagekit.caption(len(wl), "claims")
pick = pagekit.table(show, extra_config={"Duty saved": ui.MONEY, "Rate paid": st.column_config.NumberColumn(format="%.0f%%"),
                                         "Usual rate": st.column_config.NumberColumn(format="%.0f%%"),
                                         "Why": st.column_config.TextColumn(width="large")})
pagekit.download(wl, "trade_agreement_watchlist")
if pick is not None:
    ui.rule()
    pagekit.detail(wl.iloc[pick], ctx, focus=S)
