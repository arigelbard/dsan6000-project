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


def caption(n, what="lines"):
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
    """The case file for one line: headline, each signal's reason, its four scores, and the full declaration."""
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
    left, right = st.columns([3, 2], gap="large")
    reasons = data.reasons_for(pd.DataFrame([r]))
    with left:
        st.markdown("#### Why it was flagged")
        order = [focus] + [k for k in SIGNALS if k != focus] if focus else SIGNALS
        found = False
        for k in order:
            text = data.signal_reason(reasons, k).iloc[0]
            if text:
                found = True
                st.markdown(f'<div class="br-reason" style="--c:{ui.COLOR[k]}"><b>{LABELS[k]}</b>{ui.esc(text)}</div>',
                            unsafe_allow_html=True)
        if not found:
            st.caption("No reason text for this line.")
    with right:
        own = [r[f"{k}_score"] for k in SIGNALS]
        cols = [ui.RISK_COLOR[ui.risk(v)] if ui.risk(v) else "#d6d3cb" for v in own]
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
    """Data every team page starts from: source, flagged SQL, summary, monthly series, counts and risk mix."""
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
