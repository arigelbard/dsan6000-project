"""Summarize default combined flags from the public dashboard, 2013–2025.

Run from the repository root with uv run python code/scoring/combined_concentrations_summary.py.
Only aggregate counts are saved; no importer identifiers are selected.
"""
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BASE = "s3://colombia-import-fraud-data/dashboard/"

con = duckdb.connect()
con.execute("INSTALL httpfs; LOAD httpfs;")
con.execute("SET s3_region='us-east-1'; SET threads=8;")
con.execute(f"""
    CREATE TEMP TABLE flagged AS
    SELECT origin, hs2, customs_office
    FROM read_parquet('{BASE}lines/year=*/month=*/*.parquet',
                      hive_partitioning=true, union_by_name=true)
    WHERE year BETWEEN 2013 AND 2025 AND combined_score >= 0.5
""")

flag_count = con.sql("SELECT count(*) FROM flagged").fetchall()[0][0]
expected = int(pd.read_csv(ROOT / "outputs/combined_scores_by_year.csv").flagged.sum())
assert flag_count == expected, (
    f"Dashboard flags {flag_count} differ from saved results {expected}"
)
print("Flagged lines:", flag_count, flush=True)

con.execute(f"""
    CREATE TEMP TABLE totals AS
    SELECT dimension, key, sum(lines) AS lines
    FROM read_parquet('{BASE}summary/year=*/month=*/*.parquet',
                      hive_partitioning=true, union_by_name=true)
    WHERE year BETWEEN 2013 AND 2025
    GROUP BY dimension, key
""")

results = []
for dimension in ["origin", "hs2", "customs_office"]:
    counts = con.sql(f"""
        SELECT '{dimension}' AS dimension, f.key, f.flagged, t.lines,
               f.flagged / t.lines AS flag_rate
        FROM (
            SELECT {dimension} AS key, count(*) AS flagged
            FROM flagged
            GROUP BY {dimension}
        ) f
        LEFT JOIN totals t ON t.dimension = '{dimension}'
                          AND f.key IS NOT DISTINCT FROM t.key
        ORDER BY flagged DESC
    """).df()
    assert counts.lines.notna().all(), f"Missing denominators for {dimension}"
    print(counts.head(5).to_string(index=False), flush=True)
    results.append(counts)

pd.concat(results).to_csv(ROOT / "outputs/combined_flag_concentrations.csv", index=False)
con.close()
