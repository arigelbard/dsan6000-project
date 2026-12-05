"""Design previews: three distinct visual directions on the same real data, to choose from with the team."""
import html
import math

import streamlit as st
import streamlit.components.v1 as components

import data
import ui
from data import LABELS, SIGNALS

ctx = ui.context()
sel, cutoff, w = ctx["sel"], ctx["cutoff"], ctx["weights"]
src = data.lines_source(sel)
summ = data.summary(sel)
lines_total = int(summ.loc[summ["dimension"] == "all", "lines"].sum())
flag = data.combined_sql(src, w, cutoff)
k = data.run(f"""SELECT count(*) AS n, sum(cif_usd) AS cif, count_if(score >= 0.8) AS high,
                        count_if(score >= 0.65 AND score < 0.8) AS med, count_if(score < 0.65) AS low,
                        sum(coalesce(agreement_duty_saved_usd, 0)) FILTER (WHERE agreement_score > 0) AS duty,
                        sum(-price_value_gap_usd) FILTER (WHERE price_direction = 'cheap' AND NOT coalesce(price_extreme_ratio, false)
                                                          AND price_score > 0) AS under
                 FROM ({flag})""").iloc[0]
sig = data.run(f"SELECT {', '.join(f'count_if({s}_score >= {cutoff!r}) AS {s}' for s in SIGNALS)} FROM {src}").iloc[0]
checked = summ[summ["dimension"] == "all"][[f"{s}_checked" for s in SIGNALS]].sum()
leads = data.run(f"""SELECT score, importer_name, hs2, origin, shipped_from, purchase, cif_usd, strongest, year, month
                     FROM ({flag}) WHERE NOT coalesce(price_extreme_ratio, false)
                     ORDER BY strong_signals DESC, score DESC, cif_usd DESC LIMIT 8""")
period = ui.period_text(ctx["period"])
n, high, med, low = int(k["n"]), int(k["high"]), int(k["med"]), int(k["low"])
stake = (k["duty"] or 0) + (k["under"] or 0)
one_in = round(lines_total / max(n, 1))
esc = lambda s: html.escape(str(s))
name = lambda r: esc((r["importer_name"] or "Importer not published")[:34]) if isinstance(r["importer_name"], str) else "Importer not published"
lvl = lambda s: ui.risk(s) or "Low"
RISK = {"High": "#d7261e", "Medium": "#e8a317", "Low": "#2f9e44"}

st.title("Design previews")
st.caption(f"Three directions, each on the real numbers for {period}. These are static mock-ups of the look; the chosen "
           "one gets applied to every page.")

# =============================================================== shared extras for A and B
extra = data.run(f"""SELECT count(DISTINCT importer_name) AS importers,
                            count(DISTINCT origin || shipped_from || purchase) AS routes,
                            count(DISTINCT origin) AS countries FROM ({flag})""").iloc[0]
hist = data.monthly_combined(ctx["all"], tuple(sorted(w.items())), cutoff) \
    .merge(ctx["months"][["year", "month", "label"]], on=["year", "month"]).sort_values(["year", "month"])
hist = hist[hist["label"] <= ctx["period"][1]].tail(24)
INTENT = {"High": "#cd4246", "Medium": "#c87619", "Low": "#238551"}
INTENT_D = {"High": "#e76a6e", "Medium": "#ec9a3c", "Low": "#32a467"}
SYS = "-apple-system, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"


def tag(s, dark):
    c = (INTENT_D if dark else INTENT)[lvl(s)]
    return (f'<span style="display:inline-flex;align-items:center;gap:6px;padding:1px 7px;border-radius:2px;font:600 12px {SYS};'
            f'color:{"#1c2127" if dark else "#fff"};background:{c}">{lvl(s).upper()} {s:.2f}</span>')


def histogram(dark, h=90):
    if hist.empty:
        return ""
    mx = max(hist["combined"].max(), 1)
    bw = 100 / len(hist)
    bars = "".join(f'<rect x="{i * bw + bw * .15:.2f}%" y="{h - 16 - (v / mx) * (h - 26):.1f}" width="{bw * .7:.2f}%" height="{(v / mx) * (h - 26):.1f}" '
                   f'fill="{"#4c90f0" if lab >= ctx["period"][0] else ("#404854" if dark else "#c5cbd3")}"><title>{lab}: {v:,}</title></rect>'
                   for i, (v, lab) in enumerate(zip(hist["combined"], hist["label"])))
    labels = "".join(f'<text x="{i * bw + bw / 2:.2f}%" y="{h - 2}" text-anchor="middle" font-size="10" fill="{"#8f99a8" if dark else "#5f6b7c"}">{lab[2:]}</text>'
                     for i, lab in enumerate(hist["label"]) if i % 3 == 0)
    return f'<svg width="100%" height="{h}">{bars}{labels}</svg>'


def link_graph(dark, W=640, H=380):
    """Top importers (left) linked to the countries on their routes (right), Colombia at the far right."""
    top = leads.head(5).reset_index(drop=True)
    countries = []
    for _, r in top.iterrows():
        for c in (r["origin"], r["shipped_from"], r["purchase"]):
            if isinstance(c, str) and c not in countries:
                countries.append(c)
    countries = countries[:9]
    ink, ink2, edge = ("#f6f7f9", "#abb3bf", "#404854") if dark else ("#1c2127", "#5f6b7c", "#c5cbd3")
    node_bg = "#252a31" if dark else "#ffffff"
    iy = lambda i: 40 + i * (H - 80) / max(len(top) - 1, 1)
    cy = lambda j: 30 + j * (H - 60) / max(len(countries) - 1, 1)
    IX, CX, COLX = 150, 450, 590
    out = []
    for i, r in top.iterrows():
        for kind, c, dash in (("made in", r["origin"], ""), ("shipped from", r["shipped_from"], "5,4"), ("bought from", r["purchase"], "1,4")):
            if c in countries:
                j = countries.index(c)
                out.append(f'<path d="M{IX + 10},{iy(i):.0f} C{IX + 140},{iy(i):.0f} {CX - 140},{cy(j):.0f} {CX - 10},{cy(j):.0f}" '
                           f'fill="none" stroke="{(INTENT_D if dark else INTENT)[lvl(r["score"])]}" stroke-opacity=".75" stroke-width="1.6" stroke-dasharray="{dash}"/>')
    for j, c in enumerate(countries):
        out.append(f'<path d="M{CX + 10},{cy(j):.0f} L{COLX - 10},{H / 2:.0f}" stroke="{edge}" stroke-width="1"/>')
    for i, r in top.iterrows():
        col = (INTENT_D if dark else INTENT)[lvl(r["score"])]
        out.append(f'<rect x="{IX - 140}" y="{iy(i) - 15:.0f}" width="150" height="30" rx="3" fill="{node_bg}" stroke="{col}" stroke-width="1.5"/>'
                   f'<rect x="{IX - 140}" y="{iy(i) - 15:.0f}" width="4" height="30" fill="{col}"/>'
                   f'<text x="{IX - 128}" y="{iy(i) + 4:.0f}" font-size="11.5" fill="{ink}" font-family="{SYS}">{esc((r["importer_name"] or "Not published")[:21]) if isinstance(r["importer_name"], str) else "Not published"}</text>')
    for j, c in enumerate(countries):
        out.append(f'<circle cx="{CX}" cy="{cy(j):.0f}" r="9" fill="{node_bg}" stroke="{ink2}" stroke-width="1.5"/>'
                   f'<text x="{CX + 16}" y="{cy(j) + 4:.0f}" font-size="11.5" fill="{ink}" font-family="{SYS}">{esc(ui.country(c)[:16])}</text>')
    out.append(f'<circle cx="{COLX}" cy="{H / 2:.0f}" r="13" fill="#2d72d2"/><text x="{COLX}" y="{H / 2 + 30:.0f}" text-anchor="middle" '
               f'font-size="12" font-weight="600" fill="{ink}" font-family="{SYS}">Colombia</text>')
    legend = (f'<text x="0" y="{H - 2}" font-size="11" fill="{ink2}" font-family="{SYS}">solid: made in   dashed: shipped from   dotted: bought from</text>')
    return f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}">{"".join(out)}{legend}</svg>'


# =============================================================== A. INVESTIGATION (dark)
def investigation():
    top = leads.iloc[0]
    rows = "".join(f"""<tr><td>{tag(r['score'], True)}</td><td class="b">{name(r)}</td><td>{esc(ui.chapter(r['hs2'])[:30])}</td>
        <td>{esc(ui.country(r['origin']))}</td><td>{esc(ui.country(r['shipped_from']))}</td><td class="r">{esc(ui.usd(r['cif_usd']))}</td>
        <td>{esc(r['strongest'])}</td></tr>""" for _, r in leads.head(6).iterrows())
    props = [("Risk", tag(top["score"], True)), ("Importer", name(top)), ("Product", esc(ui.chapter(top["hs2"])[:34])),
             ("Made in", esc(ui.country(top["origin"]))), ("Shipped from", esc(ui.country(top["shipped_from"]))),
             ("Bought from", esc(ui.country(top["purchase"]))), ("Value", esc(ui.usd(top["cif_usd"]))),
             ("Strongest signal", esc(top["strongest"])), ("Month", f"{int(top['year'])}-{int(top['month']):02d}")]
    proplist = "".join(f'<div class="pr"><span>{k_}</span><span>{v_}</span></div>' for k_, v_ in props)
    rail = "".join(f'<div class="ri"><span>{lab}</span><b>{val:,}</b></div>' for lab, val in
                   [("Flagged lines", n), ("Importers", int(extra["importers"])), ("Routes", int(extra["routes"])),
                    ("Countries of origin", int(extra["countries"]))])
    riskrail = "".join(f'<div class="ri"><span><i style="background:{INTENT_D[l]}"></i>{l}</span><b>{v:,}</b></div>'
                       for l, v in [("High", high), ("Medium", med), ("Low", low)])
    sigrail = "".join(f'<div class="ri"><span>{LABELS[s]}</span><b>{int(sig[s]):,}</b></div>' for s in SIGNALS)
    return f"""
<style>
.g {{background:#111418; color:#f6f7f9; font:14px {SYS}; min-height:980px;}}
.g .nav {{display:flex; align-items:center; gap:4px; height:50px; padding:0 14px; background:#1c2127; border-bottom:1px solid #111418; box-shadow:0 1px 0 #2f343c;}}
.g .app {{font-weight:700; font-size:15px; letter-spacing:.02em; margin-right:18px; display:flex; align-items:center; gap:8px;}}
.g .app i {{width:18px; height:18px; background:#2d72d2; display:inline-block; transform:rotate(45deg); border-radius:2px;}}
.g .tab {{padding:7px 12px; border-radius:2px; color:#abb3bf; font-size:14px;}} .g .tab.on {{background:#2f343c; color:#fff;}}
.g .search {{margin-left:auto; width:340px; background:#111418; border:1px solid #404854; border-radius:2px; padding:7px 10px; color:#738091; font-size:13.5px;}}
.g .body {{display:grid; grid-template-columns:230px 1fr 300px; gap:1px; background:#111418;}}
.g .col {{background:#1c2127; padding:14px 16px;}}
.g .h {{font-size:12px; font-weight:600; color:#8f99a8; letter-spacing:.06em; text-transform:uppercase; margin:6px 0 8px;}}
.g .ri {{display:flex; justify-content:space-between; padding:7px 8px; border-radius:2px; color:#d3d8de; font-size:14px;}}
.g .ri:hover {{background:#2f343c;}} .g .ri b {{color:#fff; font-weight:600;}}
.g .ri i {{display:inline-block; width:9px; height:9px; border-radius:1px; margin-right:8px;}}
.g .sep {{height:1px; background:#2f343c; margin:12px 0;}}
.g .panel {{background:#252a31; border:1px solid #2f343c; border-radius:3px; margin-bottom:12px;}}
.g .ph {{display:flex; justify-content:space-between; align-items:center; padding:9px 12px; border-bottom:1px solid #2f343c; font-weight:600; font-size:14px;}}
.g .ph span {{color:#8f99a8; font-weight:400; font-size:13px;}}
.g .pb {{padding:12px;}}
.g .stats {{display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:12px;}}
.g .stat {{background:#252a31; border:1px solid #2f343c; border-radius:3px; padding:12px 14px;}}
.g .stat label {{display:block; color:#8f99a8; font-size:13px;}} .g .stat b {{font-size:26px; font-weight:600;}}
.g .pr {{display:flex; justify-content:space-between; gap:12px; padding:8px 0; border-bottom:1px solid #2f343c; font-size:13.5px;}}
.g .pr span:first-child {{color:#8f99a8;}} .g .pr span:last-child {{text-align:right;}}
.g table {{width:100%; border-collapse:collapse; font-size:13.5px;}}
.g th {{text-align:left; color:#8f99a8; font-weight:600; font-size:12.5px; padding:7px 8px; border-bottom:1px solid #404854;}}
.g td {{padding:8px; border-bottom:1px solid #2f343c; color:#d3d8de;}} .g td.b {{color:#fff; font-weight:600;}} .g .r {{text-align:right;}}
.g tr:nth-child(even) td {{background:#21262d;}}
.g .btn {{display:inline-block; padding:5px 10px; background:#2d72d2; color:#fff; border-radius:2px; font-size:13px; font-weight:600;}}
.g .btn.ghost {{background:#383e47; color:#f6f7f9;}}
</style>
<div class="g">
  <div class="nav"><div class="app"><i></i>Watchlist</div><span class="tab on">Overview</span><span class="tab">Combined</span><span class="tab">Routing</span>
    <span class="tab">Agreements</span><span class="tab">Price</span><span class="tab">City–product</span>
    <div class="search">Search importers, routes, tariff lines</div></div>
  <div class="body">
    <div class="col"><div class="h">Objects</div>{rail}<div class="sep"></div><div class="h">Risk level</div>{riskrail}
      <div class="sep"></div><div class="h">Signals</div>{sigrail}<div class="sep"></div><div class="h">Period</div>
      <div class="ri"><span>{esc(period)}</span></div></div>
    <div class="col">
      <div class="stats"><div class="stat"><label>Lines scored</label><b>{lines_total:,}</b></div><div class="stat"><label>Flagged</label><b>{n:,}</b></div>
        <div class="stat"><label>Value flagged</label><b>{esc(ui.usd(k['cif']))}</b></div><div class="stat"><label>At stake</label><b>{esc(ui.usd(stake))}</b></div></div>
      <div class="panel"><div class="ph">Link analysis <span>top 5 leads and the countries on their routes</span></div><div class="pb">{link_graph(True)}</div></div>
      <div class="panel"><div class="ph">Leads <span><span class="btn ghost">Filter</span> <span class="btn">Export</span></span></div><div class="pb" style="padding:0">
        <table><tr><th>Risk</th><th>Importer</th><th>Product</th><th>Made in</th><th>Shipped from</th><th class="r">Value</th><th>Strongest</th></tr>{rows}</table></div></div>
      <div class="panel"><div class="ph">Flagged lines per month <span>last 24 months, chosen period in blue</span></div><div class="pb">{histogram(True)}</div></div>
    </div>
    <div class="col"><div class="h">Selected object</div>
      <div style="font-size:17px; font-weight:700; margin:4px 0 2px">{name(top)}</div><div style="color:#8f99a8; font-size:13px; margin-bottom:10px">Shipment line</div>
      {proplist}<div style="margin-top:14px; display:flex; gap:8px"><span class="btn">Open case file</span><span class="btn ghost">Add to case</span></div></div>
  </div>
</div>"""


# =============================================================== B. WORKSPACE (light)
def workspace():
    rows = "".join(f"""<tr><td>{tag(r['score'], False)}</td><td class="b">{name(r)}</td><td>{esc(ui.chapter(r['hs2'])[:30])}</td>
        <td>{esc(ui.country(r['origin']))} → {esc(ui.country(r['shipped_from']))}</td><td class="r">{esc(ui.usd(r['cif_usd']))}</td>
        <td>{esc(r['strongest'])}</td></tr>""" for _, r in leads.head(8).iterrows())
    sigbars = "".join(f"""<div class="sb"><span>{LABELS[s]}</span><div><i style="width:{sig[s] / max(sig.max(), 1) * 100:.0f}%"></i></div>
        <b>{int(sig[s]):,}</b></div>""" for s in SIGNALS)
    top = leads.iloc[0]
    linked = "".join(f"""<div class="lk"><span class="ic">▣</span><div><div class="b">{esc(ui.chapter(r['hs2'])[:30])}</div>
        <div class="m">{int(r['year'])}-{int(r['month']):02d}, {esc(ui.country(r['origin']))} via {esc(ui.country(r['shipped_from']))}</div></div>
        <div style="margin-left:auto">{tag(r['score'], False)}</div></div>""" for _, r in leads.head(4).iterrows())
    return f"""
<style>
.f {{background:#f6f7f9; color:#1c2127; font:14px {SYS}; min-height:960px;}}
.f .nav {{display:flex; align-items:center; gap:6px; height:50px; padding:0 18px; background:#fff; box-shadow:0 1px 0 #dce0e5;}}
.f .app {{font-weight:700; font-size:15px; display:flex; align-items:center; gap:8px; margin-right:16px;}}
.f .app i {{width:18px; height:18px; background:#2d72d2; display:inline-block; transform:rotate(45deg); border-radius:2px;}}
.f .tab {{padding:7px 12px; border-radius:2px; color:#5f6b7c;}} .f .tab.on {{background:#e5e8eb; color:#1c2127; font-weight:600;}}
.f .search {{margin-left:auto; width:320px; background:#f6f7f9; border:1px solid #c5cbd3; border-radius:2px; padding:7px 10px; color:#8f99a8; font-size:13.5px;}}
.f .crumbs {{padding:14px 22px 0; color:#5f6b7c; font-size:13.5px;}} .f .crumbs b {{color:#1c2127;}}
.f .titlebar {{display:flex; align-items:center; padding:6px 22px 14px;}}
.f .titlebar h1 {{font-size:22px; font-weight:700; margin:0;}}
.f .tools {{margin-left:auto; display:flex; gap:8px;}}
.f .btn {{padding:6px 12px; border:1px solid #c5cbd3; background:#fff; border-radius:2px; font-size:13.5px; font-weight:600; color:#1c2127;}}
.f .btn.p {{background:#2d72d2; border-color:#2d72d2; color:#fff;}}
.f .grid {{display:grid; grid-template-columns: 1fr 340px; gap:16px; padding:0 22px;}}
.f .card {{background:#fff; border:1px solid #dce0e5; border-radius:3px; margin-bottom:16px;}}
.f .ch {{display:flex; justify-content:space-between; padding:11px 14px; border-bottom:1px solid #e5e8eb; font-weight:600;}}
.f .ch span {{color:#5f6b7c; font-weight:400; font-size:13px;}}
.f .cb {{padding:14px;}}
.f .stats {{display:grid; grid-template-columns:repeat(4,1fr); gap:16px; margin-bottom:16px;}}
.f .stat {{background:#fff; border:1px solid #dce0e5; border-radius:3px; padding:14px 16px; border-top:3px solid #2d72d2;}}
.f .stat label {{display:block; color:#5f6b7c; font-size:13px;}} .f .stat b {{font-size:28px; font-weight:700;}}
.f .stat small {{display:block; color:#5f6b7c; font-size:12.5px; margin-top:2px;}}
.f table {{width:100%; border-collapse:collapse; font-size:13.5px;}}
.f th {{text-align:left; color:#5f6b7c; font-weight:600; font-size:12.5px; padding:8px 12px; border-bottom:1px solid #dce0e5; background:#f6f7f9;}}
.f td {{padding:9px 12px; border-bottom:1px solid #edeff2;}} .f td.b {{font-weight:600;}} .f .r {{text-align:right;}}
.f .sb {{display:grid; grid-template-columns:120px 1fr 60px; gap:10px; align-items:center; margin:9px 0; font-size:13.5px;}}
.f .sb div {{background:#edeff2; height:10px; border-radius:1px;}} .f .sb i {{display:block; height:10px; background:#2d72d2; border-radius:1px;}}
.f .sb b {{text-align:right;}}
.f .mix {{display:flex; height:10px; gap:2px; margin:6px 0 10px;}}
.f .ml {{display:flex; gap:16px; font-size:13px; color:#5f6b7c;}} .f .ml b {{color:#1c2127;}}
.f .prof .nm {{font-size:17px; font-weight:700;}} .f .prof .ty {{color:#5f6b7c; font-size:13px; margin-bottom:10px;}}
.f .pr {{display:flex; justify-content:space-between; padding:7px 0; border-bottom:1px solid #edeff2; font-size:13.5px;}}
.f .pr span:first-child {{color:#5f6b7c;}}
.f .lk {{display:flex; align-items:center; gap:10px; padding:9px 0; border-bottom:1px solid #edeff2;}}
.f .lk .ic {{color:#2d72d2;}} .f .lk .b {{font-weight:600; font-size:13.5px;}} .f .lk .m {{color:#5f6b7c; font-size:12.5px;}}
</style>
<div class="f">
  <div class="nav"><div class="app"><i></i>Watchlist</div><span class="tab on">Overview</span><span class="tab">Combined</span><span class="tab">Routing</span>
    <span class="tab">Agreements</span><span class="tab">Price</span><span class="tab">City–product</span><div class="search">Search importers, routes, tariff lines</div></div>
  <div class="crumbs">Customs / Watchlists / <b>Overview</b></div>
  <div class="titlebar"><h1>Overview, {esc(period)}</h1><div class="tools"><span class="btn">Share</span><span class="btn">Export</span><span class="btn p">New case</span></div></div>
  <div class="grid">
    <div>
      <div class="stats">
        <div class="stat"><label>Lines scored</label><b>{lines_total:,}</b><small>every import line in the period</small></div>
        <div class="stat"><label>Flagged</label><b>{n:,}</b><small>1 in {one_in} lines</small></div>
        <div class="stat"><label>Value flagged</label><b>{esc(ui.usd(k['cif']))}</b><small>customs value</small></div>
        <div class="stat"><label>At stake</label><b>{esc(ui.usd(stake))}</b><small>duty and missing value</small></div></div>
      <div class="card"><div class="ch">Leads <span>sorted by risk</span></div>
        <table><tr><th>Risk</th><th>Importer</th><th>Product</th><th>Route</th><th class="r">Value</th><th>Strongest signal</th></tr>{rows}</table></div>
      <div class="card"><div class="ch">Link analysis <span>top 5 leads and the countries on their routes</span></div><div class="cb">{link_graph(False)}</div></div>
    </div>
    <div>
      <div class="card"><div class="ch">Risk mix</div><div class="cb">
        <div class="mix"><div style="flex:{high};background:{INTENT['High']}"></div><div style="flex:{med};background:{INTENT['Medium']}"></div><div style="flex:{low};background:{INTENT['Low']}"></div></div>
        <div class="ml"><span>High <b>{high:,}</b></span><span>Medium <b>{med:,}</b></span><span>Low <b>{low:,}</b></span></div></div></div>
      <div class="card"><div class="ch">Flags by signal</div><div class="cb">{sigbars}</div></div>
      <div class="card"><div class="ch">Flagged per month <span>last 24 months</span></div><div class="cb">{histogram(False)}</div></div>
      <div class="card prof"><div class="ch">Importer profile <span>top lead</span></div><div class="cb">
        <div class="nm">{name(top)}</div><div class="ty">Importer, {esc(ui.country(top['origin']))} goods</div>
        <div class="pr"><span>Highest score</span><span>{tag(top['score'], False)}</span></div>
        <div class="pr"><span>Strongest signal</span><span>{esc(top['strongest'])}</span></div>
        <div class="pr"><span>Value</span><span>{esc(ui.usd(top['cif_usd']))}</span></div>
        <div style="margin:12px 0 4px; font-weight:600; font-size:13.5px">Linked shipments</div>{linked}</div></div>
    </div>
  </div>
</div>"""


# =============================================================== C. INSTRUMENT PANEL
def instrument():
    def gauge(s, i):
        frac = sig[s] / max(checked[f"{s}_checked"], 1)
        pct = min(frac / 0.05, 1)      # full scale at 5% of checked lines flagged
        r, cx, cy = 62, 80, 80
        a0, a1 = math.radians(135), math.radians(135 + 270 * pct)
        x0, y0 = cx + r * math.cos(a0), cy + r * math.sin(a0)
        x1, y1 = cx + r * math.cos(a1), cy + r * math.sin(a1)
        large = 1 if 270 * pct > 180 else 0
        xe, ye = cx + r * math.cos(math.radians(45)), cy + r * math.sin(math.radians(45))
        col = "#ffb000"
        ticks = "".join(f'<line x1="{cx + 70 * math.cos(math.radians(135 + 27 * t)):.1f}" y1="{cy + 70 * math.sin(math.radians(135 + 27 * t)):.1f}" '
                        f'x2="{cx + 76 * math.cos(math.radians(135 + 27 * t)):.1f}" y2="{cy + 76 * math.sin(math.radians(135 + 27 * t)):.1f}" stroke="#4a5a52" stroke-width="2"/>'
                        for t in range(11))
        return f"""<div class="g"><svg viewBox="0 0 160 150" width="100%">{ticks}
          <path d="M{x0:.1f},{y0:.1f} A{r},{r} 0 1 1 {xe:.1f},{ye:.1f}" fill="none" stroke="#1d2a24" stroke-width="10" stroke-linecap="round"/>
          <path d="M{x0:.1f},{y0:.1f} A{r},{r} 0 {large} 1 {x1:.1f},{y1:.1f}" fill="none" stroke="{col}" stroke-width="10" stroke-linecap="round"/>
          <text x="80" y="80" text-anchor="middle" class="gv">{frac:.1%}</text><text x="80" y="100" text-anchor="middle" class="gs">{int(sig[s]):,} FLAGGED</text></svg>
          <div class="gl">{LABELS[s].upper()}</div></div>"""
    gauges = "".join(gauge(s, i) for i, s in enumerate(SIGNALS))
    dots = ""
    for i, (_, r) in enumerate(leads.iterrows()):
        ang = math.radians(i * 360 / max(len(leads), 1) + 20)
        rad = 20 + (1 - min(r["score"], 1)) * 260 + 20
        x, y = 160 + rad * 0.5 * math.cos(ang), 160 + rad * 0.5 * math.sin(ang)
        dots += f'<circle cx="{x:.0f}" cy="{y:.0f}" r="6" fill="{RISK[lvl(r["score"])]}"/><text x="{x + 10:.0f}" y="{y + 4:.0f}" class="rt">{esc(ui.country(r["origin"])[:12].upper())}</text>'
    ticker = "   ///   ".join(f"{r['score']:.2f} {name(r).upper()} {ui.country(r['origin']).upper()} VIA {ui.country(r['shipped_from']).upper()} {ui.usd(r['cif_usd'])}"
                               for _, r in leads.iterrows())
    return f"""
<link href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap" rel="stylesheet">
<style>
.c {{background:#0a0f0d; color:#d7e4dc; font-family:'IBM Plex Mono',monospace; padding:22px 28px 32px; min-height:900px;}}
.c .hd {{display:flex; align-items:center; gap:18px; border-bottom:1px solid #1d2a24; padding-bottom:14px;}}
.c .hd b {{font:700 20px 'Chakra Petch'; letter-spacing:.18em; color:#ffb000;}}
.c .hd .m {{color:#6d8277; font-size:13px;}} .c .hd .rec {{margin-left:auto; color:#0a0f0d; background:#ffb000; font-weight:600; font-size:12px; padding:3px 10px;}}
.c .nav {{display:flex; gap:26px; font:600 13px 'Chakra Petch'; letter-spacing:.14em; color:#6d8277; padding:12px 0 18px;}}
.c .nav .on {{color:#ffb000; border-bottom:2px solid #ffb000; padding-bottom:4px;}}
.c .row1 {{display:grid; grid-template-columns: 1.1fr 1fr; gap:24px;}}
.c .panel {{border:1px solid #1d2a24; padding:16px 18px; background:#0d1411;}}
.c .pt {{font:600 12px 'Chakra Petch'; letter-spacing:.2em; color:#6d8277; margin-bottom:10px;}}
.c .read {{display:grid; grid-template-columns:1fr 1fr; gap:0;}}
.c .read div {{padding:12px 0; border-bottom:1px solid #1d2a24;}}
.c .read label {{display:block; font-size:12px; color:#6d8277; letter-spacing:.12em;}}
.c .read span {{font:700 40px 'Chakra Petch'; color:#ffb000;}}
.c .read span.w {{color:#d7e4dc;}}
.c .mix {{display:flex; height:10px; margin-top:16px; gap:2px;}}
.c .gs4 {{display:grid; grid-template-columns:repeat(4,1fr); gap:18px; margin-top:24px;}}
.c .g {{border:1px solid #1d2a24; padding:10px 8px 14px; background:#0d1411; text-align:center;}}
.c .gv {{font:700 24px 'Chakra Petch'; fill:#ffb000;}} .c .gs {{font:500 10px 'IBM Plex Mono'; fill:#6d8277; letter-spacing:.1em;}}
.c .gl {{font:600 13px 'Chakra Petch'; letter-spacing:.16em; color:#d7e4dc;}}
.c .rt {{font:500 10px 'IBM Plex Mono'; fill:#9fb4a8;}}
.c .sweep {{transform-origin:160px 160px; animation: spin 6s linear infinite;}}
@keyframes spin {{ to {{ transform: rotate(360deg); }} }}
.c .tick {{margin-top:24px; border-top:1px solid #1d2a24; border-bottom:1px solid #1d2a24; overflow:hidden; white-space:nowrap; padding:10px 0;}}
.c .tick span {{display:inline-block; padding-left:100%; animation: tk 60s linear infinite; color:#ffb000; font-size:14px;}}
@keyframes tk {{ to {{ transform: translateX(-100%); }} }}
</style>
<div class="c">
  <div class="hd"><b>CRW // RISK CONSOLE</b><span class="m">{esc(period.upper())}</span><span class="m">{lines_total:,} LINES SCANNED</span><span class="rec">● LIVE</span></div>
  <div class="nav"><span class="on">OVERVIEW</span><span>COMBINED</span><span>ROUTING</span><span>AGREEMENTS</span><span>PRICE</span><span>CITY–PRODUCT</span></div>
  <div class="row1">
    <div class="panel"><div class="pt">STATUS</div>
      <div class="read"><div><label>FLAGGED</label><span>{n:,}</span></div><div><label>HIGH RISK</label><span style="color:{RISK['High']}">{high:,}</span></div>
        <div><label>VALUE FLAGGED</label><span class="w">{esc(ui.usd(k['cif']))}</span></div><div><label>AT STAKE</label><span class="w">{esc(ui.usd(stake))}</span></div></div>
      <div class="mix"><div style="flex:{high};background:{RISK['High']}"></div><div style="flex:{med};background:{RISK['Medium']}"></div><div style="flex:{low};background:{RISK['Low']}"></div></div>
      <div class="pt" style="margin-top:8px">HIGH {high:,} / MEDIUM {med:,} / LOW {low:,}</div></div>
    <div class="panel"><div class="pt">RADAR: TOP LEADS, CLOSER TO CENTRE = HIGHER SCORE</div>
      <svg viewBox="0 0 320 320" width="100%" height="320">
        <circle cx="160" cy="160" r="150" fill="none" stroke="#1d2a24"/><circle cx="160" cy="160" r="100" fill="none" stroke="#1d2a24"/>
        <circle cx="160" cy="160" r="50" fill="none" stroke="#1d2a24"/><line x1="10" y1="160" x2="310" y2="160" stroke="#1d2a24"/><line x1="160" y1="10" x2="160" y2="310" stroke="#1d2a24"/>
        <g class="sweep"><path d="M160,160 L310,160 A150,150 0 0 0 266,54 Z" fill="#ffb000" opacity=".10"/></g>{dots}</svg></div>
  </div>
  <div class="gs4">{gauges}</div>
  <div class="tick"><span>{esc(ticker)}</span></div>
</div>"""


a, b, c = st.tabs(["A. Investigation (dark)", "B. Workspace (light)", "C. Instrument panel"])
with a:
    st.caption("Analysis-software style on slate grey: a filter rail, link analysis of the top leads, a properties panel "
               "for the selected lead, dense tables with status tags, and a monthly histogram.")
    components.html(investigation(), height=1240, scrolling=True)
with b:
    st.caption("The same professional style on light grey: breadcrumbs, a toolbar, metric cards, a dense lead table, "
               "link analysis and an importer profile with linked shipments.")
    components.html(workspace(), height=1220, scrolling=True)
with c:
    st.caption("A dark instrument panel: amber readouts, a gauge per signal, a radar of the top leads and a scrolling ticker.")
    components.html(instrument(), height=1000, scrolling=True)
