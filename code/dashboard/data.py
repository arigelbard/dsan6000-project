"""Data access for the dashboard: reads the bucket's public dashboard/ folder with DuckDB.

Where the data comes from (environment variable or Streamlit secret DASH_SOURCE):
  public   (default, for Streamlit Community Cloud): anonymous reads of the public dashboard/ folder
  instance (on the project's EC2 machine): the machine's AWS role, before the folder is public

Speed: the lines of the chosen period (up to MAX_MEMORY_MONTHS months) are loaded once into an in-memory
DuckDB table, without the long reason text, so sliders and filters re-run in memory. Longer periods are
queried straight from the bucket. Reasons are fetched only for the rows on screen.
"""
import hashlib
import json
import os
import threading
from collections import OrderedDict
from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
LOOKUPS = ROOT / "code" / "lookups"
BASE = "s3://colombia-import-fraud-data/dashboard/"
SIGNALS = ["routing", "agreement", "price", "city_product"]
LABELS = {"routing": "Routing", "agreement": "Trade agreement", "price": "Price", "city_product": "City–product"}
DEFAULT_WEIGHTS = {"routing": 1.0, "agreement": 1.0, "price": 1.0, "city_product": 0.55}
MAX_MEMORY_MONTHS = 24
KEEP_TABLES = 3


def _source():
    if os.environ.get("DASH_SOURCE"):
        return os.environ["DASH_SOURCE"]
    try:
        return st.secrets.get("DASH_SOURCE", "public")
    except Exception:          # no secrets file
        return "public"


@st.cache_resource
def _db():
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    if _source() == "instance":
        con.execute("INSTALL aws; LOAD aws;")
        # 'instance' only: an old key file on the machine would otherwise win and has expired
        con.execute("CREATE SECRET dash (TYPE s3, PROVIDER credential_chain, CHAIN 'instance', REGION 'us-east-1')")
    else:
        con.execute("SET s3_region = 'us-east-1'")      # no key: anonymous requests to the public folder
    con.execute("SET enable_http_metadata_cache = true")
    return {"con": con, "tables": OrderedDict(), "lock": threading.Lock()}


def query(sql, params=None):
    return _db()["con"].cursor().execute(sql, params or []).df()


@st.cache_data(ttl=600, show_spinner=False)
def manifest():
    text = query(f"SELECT content FROM read_text('{BASE}manifest.json')")["content"][0]
    doc = json.loads(text)
    months = pd.DataFrame(doc["months"])
    months["label"] = months["year"].astype(str) + "-" + months["month"].astype(str).str.zfill(2)
    return doc, months


def files(kind, months):
    """Exact files for the chosen months, so only those months are read."""
    return "[" + ", ".join(f"'{BASE}{kind}/year={y}/month={m}/*.parquet'" for y, m in months) + "]"


def lines_source(months):
    """A relation over the chosen months' lines (no reason text): an in-memory table for short periods."""
    months = tuple(sorted(months))
    remote = f"(SELECT * EXCLUDE (reasons) FROM read_parquet({files('lines', months)}, hive_partitioning = true, union_by_name = true))"
    if len(months) > MAX_MEMORY_MONTHS:
        return remote
    db = _db()
    name = "p_" + hashlib.md5(repr(months).encode()).hexdigest()[:12]
    with db["lock"]:
        if name in db["tables"]:
            db["tables"].move_to_end(name)
            return name
        db["con"].cursor().execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM {remote}")
        db["tables"][name] = True
        while len(db["tables"]) > KEEP_TABLES:
            old, _ = db["tables"].popitem(last=False)
            db["con"].cursor().execute(f"DROP TABLE IF EXISTS {old}")
    return name


@st.cache_data(ttl=3600, show_spinner=False, max_entries=64)
def run(sql):
    return query(sql)


def reasons_for(rows):
    """Reason text for the given lines (DataFrame with line_id, year, month)."""
    if rows.empty:
        return pd.Series(dtype=str)
    months = sorted(set(zip(rows["year"].astype(int), rows["month"].astype(int))))
    ids = ", ".join(str(int(i)) for i in rows["line_id"])
    got = run(f"SELECT line_id, reasons FROM read_parquet({files('lines', months)}, hive_partitioning = true, "
              f"union_by_name = true) WHERE line_id IN ({ids})")
    return rows["line_id"].map(got.set_index("line_id")["reasons"])


def signal_reason(reasons, signal):
    """One signal's sentence out of the combined 'Routing: … | Price: …' text."""
    prefix = {"routing": "Routing: ", "agreement": "Trade agreement: ", "price": "Price: ",
              "city_product": "City-product: "}[signal]
    def pick(text):
        if not isinstance(text, str):
            return None
        for part in text.split(" | "):
            if part.startswith(prefix):
                return part[len(prefix):]
        return None
    return reasons.map(pick)


# ---- the combined score with the user's weights (same formula as code/scoring/combined-scoring.ipynb) ----
def _w(w, k):
    return f"(coalesce({k}_score, 0) * {float(w[k])!r})"


def score_sql(w):
    s = {k: _w(w, k) for k in SIGNALS}
    same_route = "(coalesce(agreement_shipped_outside, false) AND routing_score IS NOT NULL)"
    route_deal = f"(CASE WHEN {same_route} THEN greatest({s['routing']}, {s['agreement']}) " \
                 f"ELSE 1 - (1 - {s['routing']}) * (1 - {s['agreement']}) END)"
    return f"(1 - (1 - {route_deal}) * (1 - {s['price']}) * (1 - {s['city_product']}))"


def strongest_sql(w):
    s = {k: _w(w, k) for k in SIGNALS}
    best = f"greatest({', '.join(s.values())})"
    cases = " ".join(f"WHEN {s[k]} = {best} THEN '{LABELS[k]}'" for k in SIGNALS)
    return f"(CASE WHEN {best} = 0 THEN NULL {cases} END)"


def n_strong_sql(w, cutoff):
    return " + ".join(f"CAST({_w(w, k)} >= {float(cutoff)!r} AS INT)" for k in SIGNALS)


def combined_sql(source, w, cutoff, where="TRUE"):
    """Lines worth a look with the user's weights, with score, strongest signal and number of strong signals."""
    return f"""SELECT *, {score_sql(w)} AS score, {strongest_sql(w)} AS strongest, {n_strong_sql(w, cutoff)} AS strong_signals
               FROM {source} WHERE {score_sql(w)} >= {float(cutoff)!r} AND ({where})"""


def signal_sql(source, signal, cutoff, where="TRUE"):
    """Lines one signal flags by itself (its own score, no weight)."""
    return f"SELECT *, {signal}_score AS score FROM {source} WHERE {signal}_score >= {float(cutoff)!r} AND ({where})"


# ---- monthly series over every month (for the trend charts) ----
@st.cache_data(ttl=3600, show_spinner=False)
def monthly_signals(all_months, cutoff):
    flagged = query(f"""
        SELECT year, month,
               {', '.join(f'count_if({k}_score >= {float(cutoff)!r}) AS {k}' for k in SIGNALS)}
        FROM read_parquet({files('lines', all_months)}, hive_partitioning = true, union_by_name = true)
        GROUP BY ALL""")
    checked = query(f"""
        SELECT year, month, lines, {', '.join(f'{k}_checked' for k in SIGNALS)}
        FROM read_parquet({files('summary', all_months)}, hive_partitioning = true) WHERE dimension = 'all'""")
    return checked.merge(flagged, on=["year", "month"], how="left").fillna(0).sort_values(["year", "month"])


@st.cache_data(ttl=3600, show_spinner=False)
def monthly_combined(all_months, w_items, cutoff):
    w = dict(w_items)
    return query(f"""
        SELECT year, month, count(*) AS combined
        FROM read_parquet({files('lines', all_months)}, hive_partitioning = true, union_by_name = true)
        WHERE {score_sql(w)} >= {float(cutoff)!r} GROUP BY ALL""")


@st.cache_data(ttl=3600, show_spinner=False)
def summary(months):
    return query(f"SELECT * FROM read_parquet({files('summary', months)}, hive_partitioning = true)")


# ---- names for codes ----
@st.cache_data
def lookups():
    rd = lambda f: pd.read_csv(LOOKUPS / f, dtype=str)
    countries = rd("iso_countries.csv").set_index("alpha3")["country"].to_dict()
    countries.update({"FZ": "Colombian free zone", "TWN": "Taiwan", "KOR": "South Korea", "USA": "United States",
                      "GBR": "United Kingdom", "RUS": "Russia", "VNM": "Vietnam", "BOL": "Bolivia", "VEN": "Venezuela",
                      "IRN": "Iran", "TZA": "Tanzania", "MDA": "Moldova", "SYR": "Syria", "LAO": "Laos",
                      "PRK": "North Korea", "CZE": "Czechia", "NLD": "Netherlands"})
    return {
        "country": countries,
        "chapter": rd("hs2_chapters.csv").set_index("hs2")["chapter"].to_dict(),
        "office": rd("customs_offices.csv").set_index("office_code")["office"].to_dict(),
        "department": rd("departments.csv").set_index("dept_code")["department"].to_dict(),
    }


def details_for(r):
    """The full fact_imports row for one line, from dashboard/details (None if that month isn't built yet)."""
    try:
        got = query(f"SELECT * FROM read_parquet('{BASE}details/year={int(r['year'])}/month={int(r['month'])}/*.parquet') "
                    f"WHERE line_id = {int(r['line_id'])}")
    except Exception:
        return None
    return None if got.empty else got.iloc[0].to_dict()
