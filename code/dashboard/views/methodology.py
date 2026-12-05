import streamlit as st

import ui
from data import LABELS, SIGNALS

ctx = ui.context()
months = ctx["months"]
ui.masthead("How it works", ctx["period"])
ui.headline("Method", "How a line ends up on the watchlist",
            "Four signals each score every import line they can check, from 0 (nothing unusual) to 1. The scores are "
            "combined into one. A score of 0.5 or more means worth a look. A flag is a lead for review, not proof of "
            "anything illegal: the data has no inspection results.")

st.markdown("## The four signals")
pattern = {"routing": "Goods routed or invoiced through third countries to hide where they come from, or where the money goes.",
           "agreement": "Goods relabelled as made in a trade-deal country to avoid duty.",
           "price": "Under-invoicing to pay less duty. Over- or under-invoicing to move money.",
           "city_product": "Front companies importing goods unrelated to their usual trade."}
cols = st.columns(4, gap="large")
for col, s in zip(cols, SIGNALS):
    team, what = ui.TEAMS[s]
    col.markdown(f'<div class="br-sec" style="--c:{ui.COLOR[s]}"><div class="n">{LABELS[s]}</div><div class="w">{ui.esc(team)}</div>'
                 f'<div class="t">{ui.esc(what)}</div><div class="t" style="margin-top:10px"><b>The pattern it targets.</b> '
                 f'{ui.esc(pattern[s])}</div></div>', unsafe_allow_html=True)

ui.rule()
st.markdown("## How the scores are combined")
box = lambda title, sub, color, w="100%": (f'<div style="border:1px solid {ui.RULE}; border-left:6px solid {color}; background:{ui.CARD}; '
                                           f'border-radius:14px; padding:12px 16px; width:{w}; box-sizing:border-box"><div style="font:700 16px {ui.HEAD}">{title}</div>'
                                           f'<div style="font:400 14px {ui.SANS}; color:{ui.INK2}; margin-top:2px">{sub}</div></div>')
arrow = f'<div style="text-align:center; font-size:22px; line-height:1.4; color:{ui.INK2}">&#8595;</div>'
diagram = f"""
<div style="max-width:900px; margin: 8px auto 0;">
  <div style="display:grid; grid-template-columns:1fr 1fr; gap:24px;">
    {box("Routing", "how unlikely the route is", ui.COLOR["routing"])}
    {box("Trade agreement", "how doubtful the claim is, times the duty it saves", ui.COLOR["agreement"])}
  </div>
  {arrow}
  {box("Route and deal", "If both point at goods shipped from outside the deal, count it once and keep the higher score. Otherwise both count.", ui.INK2)}
  {arrow}
  <div style="display:grid; grid-template-columns:1fr 1fr 1fr; gap:24px; align-items:center;">
    {box("Price", "how far the price is from normal", ui.COLOR["price"])}
    <div style="text-align:center; font:700 15px {ui.SANS}; color:{ui.INK}">combined with</div>
    {box("City–product", "how rare the product is for the city, at weight 0.55", ui.COLOR["city_product"])}
  </div>
  {arrow}
  {box("Combined score", "The chance that at least one warning is real. 0.5 or more: worth a look.", ui.ACCENT)}
</div>"""
st.markdown(diagram, unsafe_allow_html=True)
st.write("")
a, b = st.columns(2, gap="large")
with a:
    st.markdown("#### The formula")
    st.latex(r"\text{combined} = 1 - (1 - \text{route and deal})\,(1 - \text{price})\,(1 - 0.55 \times \text{city–product})")
    st.markdown("Read one minus a score as the chance that warning is a false alarm. Multiplying gives the chance that "
                "every warning is a false alarm, so one minus that is the chance at least one is real.")
with b:
    st.markdown("#### Why it adds up")
    st.markdown("One strong warning is enough on its own. Two medium warnings together cross the line where neither "
                "would alone: a route at 0.4 and a price at 0.4 give 0.64. That is how an analyst reads a shipment, where "
                "two independent oddities deserve a second look.")

ui.rule()
st.markdown("## Default weights")
rows = (f"<tr><td><b>Routing, trade agreement, price</b></td><td class='num'>1</td><td>Each was tuned so 0.5 means worth a look, "
        f"tested against planted fake frauds, and each flags about 1 to 2 percent of lines alone.</td></tr>"
        f"<tr><td><b>City–product</b></td><td class='num'>0.55</td><td>Its 0.5 is looser (half the national rate), so it counts as "
        f"supporting evidence. It flags a line alone only when the city imports the product at under a tenth of the national rate.</td></tr>")
st.markdown(f"<table class='br-ledger'><tr><th>Signal</th><th class='num'>Weight</th><th>Why</th></tr>{rows}</table>",
            unsafe_allow_html=True)
ui.note("Customs agencies refine weights like these from inspection results: which warnings led to seizures or fines. "
        "This data has none, so the defaults rest on what each score means. The combined watchlist lets you set your own.")

ui.rule()
st.markdown("## Risk levels")
rows = "".join(f"<tr><td><span class='br-badge' style='background:{c}'>{lo:.2f}</span></td><td><b>{n}</b></td>"
               f"<td>score of {lo:.2f} or more</td></tr>" for n, lo, c in ui.RISK_LEVELS)
st.markdown(f"<table class='br-ledger' style='max-width:560px'>{rows}<tr><td></td><td><b>Not flagged</b></td>"
            f"<td>below 0.50, no colour</td></tr></table>", unsafe_allow_html=True)

ui.rule()
st.markdown("## Data and pipeline")
st.markdown(f"""
The source is DANE's import microdata, {months['year'].min()} to {months['year'].max()}: {int(months['lines'].sum()):,} scored
import lines, with 2012 used only as history. The data was cleaned and scored with Apache Spark on an AWS cluster. Each
signal judges a month only with data from before it, so every month is scored as it would have been when it arrived.

This dashboard reads from the project's S3 bucket. It loads only the lines that could be flagged at some setting (a
weight can only lower a score), monthly totals over all lines, and the full declaration of a line when you open its
case file. New months appear as the pipeline adds them. The code and full methods are in `code/scoring/` in the
project repository.
""")
