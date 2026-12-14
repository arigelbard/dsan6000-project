"""Pieces shared by the watchlist pages: filter row, ranked table with risk squares, and the case file for a line."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data
import ui
from data import LABELS, SIGNALS


def _q(s):
    return "'" + str(s).replace("'", "''") + "'"


def filters(ctx, key):
    """One filter row above the table. Returns a SQL condition."""
    summ = data.summary(ctx["sel"])
    opts = lambda dim: sorted(summ.loc[summ["dimension"] == dim, "key"].dropna().unique())
    c1, c2, c3, c4 = st.columns(4)
    f_origin = c1.multiselect("Made in", sorted(opts("origin"), key=ui.country), format_func=ui.country, key=f"{key}_o",
                              placeholder="Any country")
    f_ch = c2.multiselect("Product chapter", opts("hs2"), format_func=lambda c: f"{c} {ui.chapter(c)[:40]}",
                          key=f"{key}_c", placeholder="Any chapter")
    f_off = c3.multiselect("Customs office", sorted(opts("customs_office"), key=ui.office), format_func=ui.office,
                           key=f"{key}_f", placeholder="Any office")
    f_name = c4.text_input("Importer name", key=f"{key}_n", placeholder="Search",
                           help="Importer names are published until November 2022")
    conds = ["TRUE"]
    if f_origin:
        conds.append(f"origin IN ({', '.join(map(_q, f_origin))})")
    if f_ch:
        conds.append(f"hs2 IN ({', '.join(map(_q, f_ch))})")
    if f_off:
        conds.append(f"customs_office IN ({', '.join(map(_q, f_off))})")
    if f_name.strip():
        conds.append(f"importer_name ILIKE {_q('%' + f_name.strip() + '%')}")
    return " AND ".join(conds)


def base_columns(df):
    return {
        "Month": df["year"].astype(str) + "-" + df["month"].astype(str).str.zfill(2),
        "Importer": df["importer_name"].fillna("Not published"),
        "Product": df["hs2"].map(ui.chapter).str.slice(0, 32) + " (" + df["tariff_line"] + ")",
    }


def table(show, height=460, extra_config=None):
    """Ranked table with the score as a coloured square; returns the clicked row's position (or None)."""
    config = {"Value": ui.MONEY, **(extra_config or {})}
    ev = st.dataframe(ui.risk_style(show), hide_index=True, width="stretch", height=height, on_select="rerun",
                      selection_mode="single-row", column_config=config)
    rows = ev.selection.rows if ev and ev.selection else []
    return rows[0] if rows else None


def caption(n, what="imports"):
    st.caption(f"Top {n:,} {what}, highest risk first. Red is high risk, amber medium, green low. "
               "Click a row to open its case file.")


# ---------------- case file ----------------
FIELD_GROUPS = {
    "Importer": [("importer_name", "Name"), ("importer_tax_id", "Tax ID"), ("tax_id_check_digit", "Check digit"),
                 ("importer_class", "Class"), ("importer_city_code", "City code"), ("importer_department", "Department"),
                 ("economic_activity", "Economic activity")],
    "Goods": [("tariff_line", "Tariff line"), ("hs2", "Chapter"), ("quantity", "Quantity"), ("unit_code", "Unit"),
              ("net_weight_kg", "Net weight, kg"), ("gross_weight_kg", "Gross weight, kg"),
              ("unit_value_usd_kg", "Value per kg, USD")],
    "Route": [("origin_country_iso3", "Made in"), ("shipped_from_country_iso3", "Shipped from"),
              ("purchase_country_iso3", "Bought from"), ("exporter_country_iso3", "Exporter's country"),
              ("exporter_city", "Exporter's city"), ("transport_mode", "Transport mode"), ("vessel_flag_iso3", "Vessel flag"),
              ("entry_place_name", "Place of entry"), ("customs_office", "Customs office"), ("dest_department", "Destination department")],
    "Values and duties": [("fob_usd", "FOB, USD"), ("freight_usd", "Freight, USD"), ("insurance_usd", "Insurance, USD"),
                          ("other_expenses_usd", "Other costs, USD"), ("cif_usd", "CIF, USD"), ("customs_value_usd", "Customs value, USD"),
                          ("tariff_rate_pct", "Tariff rate, %"), ("tariff_duties_cop", "Tariff duties, COP"), ("vat_cop", "VAT, COP"),
                          ("cif_cop", "CIF, COP")],
    "Paperwork": [("customs_regime", "Customs regime"), ("import_type", "Import type"), ("trade_agreement", "Trade agreement code"),
                  ("process_yymm", "Processed (YYMM)"), ("dq_warnings", "Data warnings"), ("line_id", "Line ID")],
}
TRANSPORT = {"1": "Sea", "2": "Rail", "3": "Road", "4": "Air", "5": "Mail", "7": "Pipeline or cable", "8": "Inland waterway", "9": "Other"}


def _fmt(col, v):
    if col == "dq_warnings":
        return ", ".join(v) if v is not None and len(v) else "none"
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "n/a"
    if col.endswith("_iso3"):
        return ui.country(v)
    if col == "customs_office":
        return ui.office(v)
    if col in ("importer_department", "dest_department"):
        return ui.department(v)
    if col == "hs2":
        return f"{v} {ui.chapter(v)}"
    if col == "transport_mode":
        return TRANSPORT.get(str(v), str(v))
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)


def detail(r, ctx, focus=None):
    """The case file for one import. On a signal page (focus = that signal) it shows only that signal's score and
    reason; on the combined page it shows all four."""
    score = r["combined_score"] if focus is None else r["score"]
    lvl = ui.risk(score)
    badge = f' <span class="br-badge" style="background:{ui.RISK_COLOR[lvl]}">{score:.2f}</span>' if lvl else ""
    name = ui.text_or(r["importer_name"], "Importer not published")
    when = ui.month_name(f"{int(r['year'])}-{int(r['month']):02d}")
    st.markdown(f'<p class="br-kicker">Case file, {when}</p>'
                f'<div class="br-headline" style="font-size:2rem">{ui.esc(name)}{badge}</div>'
                f'<div class="br-deck" style="font-size:1.1rem">{ui.esc(ui.chapter(r["hs2"]))}, tariff line {r["tariff_line"]}. '
                f'Made in {ui.country(r["origin"])}, shipped from {ui.country(r["shipped_from"])}, bought from '
                f'{ui.country(r["purchase"])}. Declared value {ui.usd(r["cif_usd"])}, cleared at {ui.office(r["customs_office"])}.</div>',
                unsafe_allow_html=True)
    reasons = data.reasons_for(pd.DataFrame([r]))
    if focus:
        st.markdown("#### Why it was flagged")
        text = data.signal_reason(reasons, focus).iloc[0]
        st.markdown(f'<div class="br-reason" style="--c:{ui.COLOR[focus]}"><b>{LABELS[focus]} score {score:.2f}</b>'
                    f'{ui.esc(text or "No reason text for this import.")}</div>', unsafe_allow_html=True)
        st.caption(f"Only the {LABELS[focus].lower()} signal is shown here. The Combined page shows this import's other scores.")
        _record(r)
        return
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown("#### Why it was flagged")
        found = False
        for k in SIGNALS:
            text = data.signal_reason(reasons, k).iloc[0]
            if text:
                found = True
                st.markdown(f'<div class="br-reason" style="--c:{ui.COLOR[k]}"><b>{LABELS[k]}</b>{ui.esc(text)}</div>',
                            unsafe_allow_html=True)
        if not found:
            st.caption("No reason text for this import.")
    with right:
        own = [r[f"{k}_score"] for k in SIGNALS]
        cols = [ui.RISK_COLOR[ui.risk(v)] if ui.risk(v) else ui.RULE for v in own]
        fig = go.Figure(go.Bar(y=[LABELS[k] for k in SIGNALS], x=[0 if pd.isna(v) else v for v in own], orientation="h",
                               marker=dict(color=cols), text=["not checked" if pd.isna(v) else f"{v:.2f}" for v in own],
                               textposition="outside", textfont=dict(color=ui.INK, size=13), cliponaxis=False,
                               hovertemplate="%{y}: %{x:.2f}<extra></extra>"))
        fig.add_vline(x=ctx["cutoff"], line_color=ui.INK, line_width=1)
        fig.update_layout(title="Each signal's score", xaxis=dict(range=[0, 1.2], visible=False),
                          yaxis=dict(autorange="reversed", gridcolor=ui.CARD, ticksuffix="   ", linecolor=ui.CARD),
                          showlegend=False, margin=dict(l=10, r=40, t=56, b=10))
        ui.chart(fig, height=250)
        st.caption(f"The vertical line is the cut-off, {ctx['cutoff']:.2f}.")
    _record(r)


def _record(r):
    record = data.details_for(r)
    with st.expander("Full declaration record", expanded=False, icon=":material/description:"):
        if record is None:
            st.caption("The full record for this month isn't in the dashboard data yet.")
        else:
            cols = st.columns(len(FIELD_GROUPS))
            for col, (group, fields) in zip(cols, FIELD_GROUPS.items()):
                rows = "".join(f"<tr><td>{label}</td><td>{ui.esc(_fmt(c, record.get(c)))}</td></tr>" for c, label in fields)
                col.markdown(f"**{group}**<table class='br-ledger' style='font-size:14px'>{rows}</table>", unsafe_allow_html=True)


def download(df, name):
    st.download_button("Download this list", df.to_csv(index=False), f"{name}.csv", "text/csv",
                       icon=":material/download:")


def signal_base(signal, ctx):
    """Data every signal page starts from (that signal's own score only, no weights): source, flagged SQL, summary, monthly series, counts and risk mix."""
    sel, cutoff = ctx["sel"], ctx["cutoff"]
    src = data.lines_source(sel)
    summ = data.summary(sel)
    checked = int(summ.loc[summ["dimension"] == "all", f"{signal}_checked"].sum())
    flag = data.signal_sql(src, signal, cutoff)
    k = data.run(f"""SELECT count(*) AS n, sum(cif_usd) AS cif, count_if(score >= 0.8) AS high,
                            count_if(score >= 0.65 AND score < 0.8) AS med, count_if(score < 0.65) AS low FROM ({flag})""").iloc[0]
    ms = data.monthly_signals(ctx["all"], cutoff).merge(ctx["months"][["year", "month", "label"]], on=["year", "month"])
    ms["share"] = ms[signal] / ms[f"{signal}_checked"].where(ms[f"{signal}_checked"] > 0)
    return {"src": src, "flag": flag, "summ": summ, "checked": checked, "k": k, "ms": ms}


def one_in(n, total):
    """'one in 34' style wording for a share."""
    if not n:
        return "none"
    return f"one in {round(total / n):,}"


# ---------------- link analysis ----------------
ROLES = [("origin", "made in"), ("shipped_from", "shipped from"), ("purchase", "bought from")]


def link_analysis(flag, n_left=10, n_countries=12):
    """Graph of the top flagged importers (or products, when names aren't published) linked to the countries on their
    routes, then to Colombia. Line width = flagged imports; colour = risk; solid = made in, dashed = shipped from,
    dotted = bought from."""
    named = data.run(f"SELECT count(importer_name) / greatest(count(*), 1) AS s FROM ({flag})")["s"].iloc[0]
    by_importer = named >= 0.5
    key = "importer_name" if by_importer else "hs2"
    rows = data.run(f"""WITH top AS (SELECT {key} AS node, count(*) AS n FROM ({flag}) WHERE {key} IS NOT NULL
                                     GROUP BY ALL ORDER BY n DESC LIMIT {n_left})
                        SELECT f.{key} AS node, origin, shipped_from, purchase, count(*) AS n, avg(score) AS score
                        FROM ({flag}) f JOIN top ON f.{key} = top.node GROUP BY ALL""")
    what = "importers" if by_importer else "products"
    st.markdown("## Link analysis")
    st.caption(f"The {n_left} {what} with the most flagged imports, linked to the countries on their routes."
               + ("" if by_importer else " Importer names aren't published after November 2022, so this period links "
                  "products (by chapter) instead."))
    if rows.empty:
        st.info("Nothing flagged in this period.")
        return
    # one edge per (node, country), remembering which roles the country plays
    edges = {}
    for _, r in rows.iterrows():
        for col, role in ROLES:
            c = r[col]
            if not isinstance(c, str) or c == "COL":
                continue
            e = edges.setdefault((r["node"], c), {"n": 0, "roles": {}, "wsum": 0.0})
            e["roles"][role] = e["roles"].get(role, 0) + int(r["n"])
        for c in {r[col] for col, _ in ROLES if isinstance(r[col], str) and r[col] != "COL"}:
            e = edges[(r["node"], c)]
            e["n"] += int(r["n"])
            e["wsum"] += float(r["score"]) * int(r["n"])
    nodes = rows.groupby("node").apply(lambda g: pd.Series({"n": g["n"].sum(), "score": (g["score"] * g["n"]).sum() / g["n"].sum()}),
                                       include_groups=False).sort_values("n", ascending=False)
    ctot = pd.Series({}, dtype=float)
    for (_, c), e in edges.items():
        ctot[c] = ctot.get(c, 0) + e["n"]
    countries = list(ctot.sort_values(ascending=False).head(n_countries).index)

    # Drawn with Plotly: Streamlit strips raw SVG out of st.html / st.markdown in the browser.
    label = (lambda v: ui.text_or(v, "Not published")) if by_importer else (lambda v: f"{v} {ui.chapter(v)}")
    LX, CX, COLX = 0.0, 1.0, 1.55
    ly = {nd: -i for i, nd in enumerate(nodes.index)}
    span = max(len(nodes) - 1, 1)
    cy = {c: -j * span / max(len(countries) - 1, 1) for j, c in enumerate(countries)}
    mid = -span / 2
    mx = max(e["n"] for (nd, c), e in edges.items() if c in cy)
    # S-shaped link: straight across in x, eased in y
    curve = lambda x0, y0, x1, y1: ([x0 + (x1 - x0) * t for t in _T], [y0 + (y1 - y0) * (3 * t ** 2 - 2 * t ** 3) for t in _T])
    fig = go.Figure()
    tips_x, tips_y, tips = [], [], []
    for (nd, c), e in sorted(edges.items(), key=lambda kv: kv[1]["n"]):
        if c not in cy:
            continue
        lvl = ui.risk(e["wsum"] / e["n"]) or "Low"
        dash = "solid" if "made in" in e["roles"] else "dash" if "shipped from" in e["roles"] else "dot"
        xs, ys = curve(LX, ly[nd], CX, cy[c])
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", hoverinfo="skip", showlegend=False, opacity=0.75,
                                 line=dict(color=ui.RISK_COLOR[lvl], width=1.2 + 6 * e["n"] / mx, dash=dash)))
        tips_x.append(xs[len(xs) // 2]); tips_y.append(ys[len(ys) // 2])
        tips.append(f"<b>{ui.esc(label(nd))}</b> and <b>{ui.esc(ui.country(c))}</b><br>"
                    + "<br>".join(f"{role}: {k:,} flagged imports" for role, k in e["roles"].items()))
    cmx = max(ctot[c] for c in countries)
    for c in countries:
        xs, ys = curve(CX, cy[c], COLX, mid)
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", hoverinfo="skip", showlegend=False,
                                 line=dict(color=ui.INK2, width=1 + 4 * ctot[c] / cmx), opacity=0.3))
    # hover points in the middle of each link
    fig.add_trace(go.Scatter(x=tips_x, y=tips_y, mode="markers", marker=dict(size=10, color="rgba(0,0,0,0)"),
                             hovertext=tips, hoverinfo="text", showlegend=False))
    nd_col = [ui.RISK_COLOR[ui.risk(v) or "Low"] for v in nodes["score"]]
    fig.add_trace(go.Scatter(
        x=[LX] * len(nodes), y=[ly[nd] for nd in nodes.index], mode="markers+text", showlegend=False,
        marker=dict(symbol="square", size=14, color=nd_col, line=dict(color=ui.CARD, width=2)),
        text=[f"{ui.esc(label(nd)[:30])}  <span style='color:{ui.INK2}'>{int(r['n']):,}</span>   " for nd, r in nodes.iterrows()],
        textposition="middle left", textfont=dict(size=13, color=ui.INK),
        hovertext=[f"<b>{ui.esc(label(nd))}</b><br>{int(r['n']):,} flagged imports<br>average score {r['score']:.2f}"
                   for nd, r in nodes.iterrows()], hoverinfo="text"))
    fig.add_trace(go.Scatter(
        x=[CX] * len(countries), y=[cy[c] for c in countries], mode="markers+text", showlegend=False,
        marker=dict(size=13, color=ui.RAISED, line=dict(color=ui.INK2, width=1.5)),
        text=[f"   {ui.esc(ui.country(c)[:22])}" for c in countries], textposition="middle right",
        textfont=dict(size=13, color=ui.INK),
        hovertext=[f"<b>{ui.esc(ui.country(c))}</b><br>on the routes of {int(ctot[c]):,} flagged imports" for c in countries],
        hoverinfo="text"))
    fig.add_trace(go.Scatter(x=[COLX], y=[mid], mode="markers+text", text=["Colombia"], textposition="bottom center",
                             textfont=dict(size=14, color=ui.INK, family=ui.HEAD), hoverinfo="skip", showlegend=False,
                             marker=dict(size=26, color=ui.ACCENT)))
    fig.update_layout(xaxis=dict(visible=False, range=[-1.05, 1.75]), yaxis=dict(visible=False, range=[-span - 0.7, 0.7]),
                      margin=dict(l=4, r=4, t=8, b=8), hovermode="closest")
    ui.chart(fig, height=max(len(nodes), len(countries)) * 40 + 60)
    st.caption("Line width: number of flagged imports. Colour: average risk (red high, amber medium, green low). "
               "Solid: made in. Dashed: shipped from. Dotted: bought from. Hover over a line or a name for the numbers.")


_T = [i / 24 for i in range(25)]
