"""Summarize price and city-product flags (signal score 0.5 or more) from the public dashboard, 2013–2025.

Run from the repository root with uv run python code/scoring/price_city_product_summary.py.
The dashboard keeps every line that any single signal scores at 0.5 or more, so these counts are complete.
Only aggregate counts are saved; no importer identifiers are selected.
"""
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "outputs"
BASE = "s3://colombia-import-fraud-data/dashboard/"

con = duckdb.connect()
con.execute("INSTALL httpfs; LOAD httpfs;")
con.execute("SET s3_region='us-east-1'; SET threads=8;")
con.execute(f"""
    CREATE TEMP TABLE flagged AS
    SELECT year, hs2, hs4, price_score, price_direction, price_value_gap_usd, price_extreme_ratio,
           city_product_score, city_product_level, city_product_location,
           city_product_rows_12m, city_product_expected_12m
    FROM read_parquet('{BASE}lines/year=*/month=*/*.parquet',
                      hive_partitioning=true, union_by_name=true)
    WHERE year BETWEEN 2013 AND 2025 AND (price_score >= 0.5 OR city_product_score >= 0.5)
""")
con.execute(f"""
    CREATE TEMP TABLE scored AS
    SELECT year, sum(price_checked)::BIGINT AS price, sum(city_product_checked)::BIGINT AS city_product
    FROM read_parquet('{BASE}summary/year=*/month=*/*.parquet',
                      hive_partitioning=true, union_by_name=true)
    WHERE year BETWEEN 2013 AND 2025 AND dimension = 'all'
    GROUP BY year
""")

# Price flags by product chapter; dollar gaps leave out prices 100 times or more off (extreme_ratio)
price = con.sql("""
    SELECT hs2, count(*) AS flagged,
           count(*) FILTER (price_direction = 'cheap') AS flagged_cheap,
           count(*) FILTER (price_direction = 'expensive') AS flagged_expensive,
           count(*) FILTER (price_extreme_ratio) AS flagged_extreme_ratio,
           round(coalesce(sum(price_value_gap_usd) FILTER (price_direction = 'cheap' AND NOT price_extreme_ratio), 0)) AS gap_usd_cheap,
           round(coalesce(sum(price_value_gap_usd) FILTER (price_direction = 'expensive' AND NOT price_extreme_ratio), 0)) AS gap_usd_expensive
    FROM flagged WHERE price_score >= 0.5
    GROUP BY hs2 ORDER BY flagged DESC, hs2
""").df()
expected = int(pd.read_csv(OUT / "price_scores_by_year.csv").lines_half_plus.sum())
assert price.flagged.sum() == expected, f"Dashboard price flags {price.flagged.sum()} differ from saved results {expected}"
price.to_csv(OUT / "price_flags_by_chapter.csv", index=False)

# City-product flags by year
by_year = con.sql("""
    SELECT f.year, s.city_product AS lines_scored, f.flagged, f.flagged / s.city_product AS share_flagged,
           f.flagged_0_9_plus, f.flagged_never_imported
    FROM (SELECT year, count(*) AS flagged,
                 count(*) FILTER (city_product_score >= 0.9) AS flagged_0_9_plus,
                 count(*) FILTER (city_product_rows_12m = 0) AS flagged_never_imported
          FROM flagged WHERE city_product_score >= 0.5 GROUP BY year) f
    JOIN scored s USING (year) ORDER BY year
""").df()
by_year.to_csv(OUT / "city_product_scores_by_year.csv", index=False)

# City-product flags by location and product: every pair with 100 or more flagged lines
pairs = con.sql("""
    SELECT city_product_level AS level, city_product_location AS location, hs4, count(*) AS flagged,
           count(*) FILTER (city_product_score >= 0.9) AS flagged_0_9_plus,
           min(year) FILTER (city_product_score >= 0.9) AS first_year_0_9_plus,
           max(year) FILTER (city_product_score >= 0.9) AS last_year_0_9_plus,
           median(city_product_rows_12m) AS median_rows_12m,
           round(median(city_product_expected_12m), 1) AS median_expected_12m
    FROM flagged WHERE city_product_score >= 0.5
    GROUP BY ALL HAVING count(*) >= 100 ORDER BY flagged DESC, level, location, hs4
""").df()
pairs.to_csv(OUT / "city_product_flagged_pairs.csv", index=False)
con.sql("SELECT hs4, count(*) AS flagged FROM flagged WHERE city_product_score >= 0.5 GROUP BY hs4 ORDER BY 2 DESC LIMIT 5").show()

scored_price = con.sql("SELECT sum(price) FROM scored").fetchall()[0][0]
print(f"Price: {expected:,} of {scored_price:,} scored lines flagged ({expected / scored_price:.2%})")
print(f"City-product: {by_year.flagged.sum():,} of {by_year.lines_scored.sum():,} ({by_year.flagged.sum() / by_year.lines_scored.sum():.2%})")
con.close()
