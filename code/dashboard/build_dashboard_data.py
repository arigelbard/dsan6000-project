"""Builds the dashboard's data: s3a://colombia-import-fraud-data/dashboard/ (the bucket's only public folder).

Reads the combined scores (scores/combined/combined_scores) and fact_imports, and writes, per month:

  dashboard/lines/year=Y/month=M/    lines that could be "worth a look" at SOME slider setting, with the four
                                     signal scores, the default combined score, importer, product, route, value,
                                     money at stake and reasons. A weight can only lower a signal's part, so a
                                     line that doesn't reach 0.5 with every weight at 1 can't reach it at all:
                                     the dashboard never needs the other lines one by one.
  dashboard/summary/year=Y/month=M/  counts over ALL lines of the month (lines, CIF value, lines each signal
                                     checked), overall and by origin, chapter, customs office and department:
                                     the denominators for the dashboard's rates.
  dashboard/manifest.json            the months available and when each was built.

Only the months asked for are replaced; other months stay as they are, so a new month can be added alone.

Run (this machine, no workers needed):
  uv run python code/dashboard/build_dashboard_data.py                  # every month in the combined scores
  DASH_YEARS=2025 DASH_MONTHS=12 uv run python code/dashboard/build_dashboard_data.py   # one month
  DASH_MASTER=cluster ...                                               # on the Spark cluster
"""
import json
import os
import time
from datetime import datetime, timezone

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

MASTER_IP = "172.31.44.217"
BUCKET = "s3a://colombia-import-fraud-data/"
COMBINED = BUCKET + "scores/combined/combined_scores"
OUT = BUCKET + "dashboard/"
FLAG_AT = 0.5

builder = SparkSession.builder.appName("dashboard-data")
if os.environ.get("DASH_MASTER") == "cluster":
    builder = (builder.master(f"spark://{MASTER_IP}:7077").config("spark.driver.host", MASTER_IP)
               .config("spark.driver.memory", "3g").config("spark.executor.memory", "5g")
               .config("spark.executor.cores", "2"))
else:
    builder = builder.master("local[2]").config("spark.driver.memory", "4g")
spark = (builder
         .config("spark.local.dir", os.path.expanduser("~/spark-local"))   # /tmp is a small in-memory disk here
         .config("spark.sql.shuffle.partitions", "16")
         .config("spark.sql.sources.partitionOverwriteMode", "dynamic")    # replace only the months written
         .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")
         .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                 "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")
         .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
         .config("spark.sql.session.timeZone", "UTC")
         .config("spark.ui.showConsoleProgress", "false")
         .getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
t0 = time.time()

combined = spark.read.parquet(COMBINED)
years = [int(y) for y in os.environ["DASH_YEARS"].split(",")] if os.environ.get("DASH_YEARS") else None
months = [int(m) for m in os.environ["DASH_MONTHS"].split(",")] if os.environ.get("DASH_MONTHS") else None
if years:
    combined = combined.where(F.col("year").isin(years))
if months:
    combined = combined.where(F.col("month").isin(months))

# ---- the highest score any slider setting can give (every weight at 1) ----
z = lambda c: F.coalesce(F.col(c), F.lit(0.0))
same_route = F.coalesce(F.col("agreement_shipped_outside"), F.lit(False)) & F.col("routing_score").isNotNull()
route_deal = F.when(same_route, F.greatest(z("routing_score"), z("agreement_score"))) \
              .otherwise(1 - (1 - z("routing_score")) * (1 - z("agreement_score")))
max_score = 1 - (1 - route_deal) * (1 - z("price_score")) * (1 - z("city_product_score"))

LINE_COLS = ["line_id", "combined_score", "routing_score", "agreement_score", "price_score", "city_product_score",
             "agreement_shipped_outside", "signals_checked", "n_strong_signals", "top_signal",
             "importer_id", "importer_name", "importer_city_code", "importer_department", "customs_office",
             "tariff_line", "hs2", "hs4", "origin", "shipped_from", "purchase", "trade_agreement", "cif_usd",
             "price_direction", "price_value_gap_usd", "price_extreme_ratio", "agreement_duty_saved_usd",
             "reasons", "year", "month"]

# ---- each signal's own details, for that signal's tab (only lines kept here; joined on line_id) ----
DETAILS = {
    "scores/routing/routing_scores": {
        "route_shape": "routing_route_shape", "b_invoice_risk": "routing_invoice_risk",
        "b_origin_disguise": "routing_origin_disguise", "b_contraband_product": "routing_contraband_product",
        "b_border": "routing_border_office", "dest_department": "routing_dest_department"},
    "scores/agreement/agreement_scores": {
        "agreement": "agreement_name", "check1_membership": "agreement_not_member",
        "check2_shipped_outside": "agreement_shipped_outside_score", "check3_unlikely_origin": "agreement_unlikely_origin",
        "rate_paid": "agreement_rate_paid", "usual_rate": "agreement_usual_rate"},
    "scores/price/price_scores": {
        "unit_value_usd_kg": "price_usd_kg", "expected_usd_kg": "price_expected_usd_kg", "price_ratio": "price_ratio",
        "net_weight_kg": "price_net_weight_kg", "official_importer": "price_official_importer"},
    "scores/city_product/city_product_scores": {
        "level": "city_product_level", "location": "city_product_location", "pair_prev": "city_product_rows_12m",
        "expected": "city_product_expected_12m"},
}

lines = (combined.withColumn("hs2", F.substring("tariff_line", 1, 2))
         .where(max_score >= FLAG_AT)
         .select(LINE_COLS))
for table, cols in DETAILS.items():
    detail = spark.read.parquet(BUCKET + table)
    if years:
        detail = detail.where(F.col("year").isin(years))
    if months:
        detail = detail.where(F.col("month").isin(months))
    lines = lines.join(detail.select("line_id", *[F.col(c).alias(a) for c, a in cols.items()]), "line_id", "left")
(lines.repartition("year", "month")          # one file per month
      .sortWithinPartitions(F.desc("combined_score"))
      .write.mode("overwrite").partitionBy("year", "month").parquet(OUT + "lines"))
print(f"lines written ({time.time() - t0:.0f} s)")

# ---- monthly denominators over ALL lines ----
base = combined.withColumn("hs2", F.substring("tariff_line", 1, 2)).select(
    "year", "month", "origin", "hs2", "customs_office", "importer_department", "cif_usd",
    *[F.col(f"{s}_score").isNotNull().cast("int").alias(f"{s}_checked")
      for s in ["routing", "agreement", "price", "city_product"]])
measures = [F.count("*").alias("lines"), F.sum("cif_usd").alias("cif_usd"),
            *[F.sum(f"{s}_checked").alias(f"{s}_checked") for s in ["routing", "agreement", "price", "city_product"]]]
parts = [base.groupBy("year", "month").agg(*measures).withColumn("dimension", F.lit("all")).withColumn("key", F.lit("all"))]
for dim in ["origin", "hs2", "customs_office", "importer_department"]:
    parts.append(base.groupBy("year", "month", dim).agg(*measures)
                 .withColumn("dimension", F.lit(dim)).withColumnRenamed(dim, "key"))
summary = parts[0]
for p in parts[1:]:
    summary = summary.unionByName(p)
(summary.select("dimension", "key", "lines", "cif_usd", "routing_checked", "agreement_checked", "price_checked",
                "city_product_checked", "year", "month")
        .repartition("year", "month")
        .write.mode("overwrite").partitionBy("year", "month").parquet(OUT + "summary"))
print(f"summary written ({time.time() - t0:.0f} s)")

# ---- manifest: every month now in dashboard/lines, with line counts ----
JPath = spark._jvm.org.apache.hadoop.fs.Path
fs = JPath(OUT).getFileSystem(spark._jsc.hadoopConfiguration())
manifest_path = JPath(OUT + "manifest.json")
old = {}
if fs.exists(manifest_path):
    stream = fs.open(manifest_path)
    old = {(m["year"], m["month"]): m for m in json.loads(spark._jvm.org.apache.commons.io.IOUtils.toString(stream, "UTF-8"))["months"]}
    stream.close()
built = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
counts = (spark.read.parquet(OUT + "lines")
          .join(spark.read.parquet(OUT + "summary").where("dimension = 'all'").select("year", "month", F.col("lines").alias("all_lines")),
                ["year", "month"])
          .groupBy("year", "month", "all_lines")
          .agg(F.count("*").alias("possible_flags"), F.sum((F.col("combined_score") >= FLAG_AT).cast("int")).alias("default_flags"))
          .collect())
new_months = {(r["year"], r["month"]) for r in lines.select("year", "month").distinct().collect()}
months_out = []
for r in sorted(counts, key=lambda r: (r["year"], r["month"])):
    key = (r["year"], r["month"])
    months_out.append({"year": r["year"], "month": r["month"], "lines": r["all_lines"],
                       "possible_flags": r["possible_flags"], "default_flags": r["default_flags"],
                       "built": built if key in new_months else old.get(key, {}).get("built", built)})
doc = json.dumps({"updated": built, "flag_at": FLAG_AT,
                  "default_weights": {"routing": 1.0, "agreement": 1.0, "price": 1.0, "city_product": 0.55},
                  "months": months_out}, indent=1)
stream = fs.create(manifest_path, True)
stream.write(bytearray(doc.encode("utf-8")))
stream.close()
print(f"manifest: {len(months_out)} months, {sum(m['possible_flags'] for m in months_out):,} possible-flag lines, "
      f"{sum(m['default_flags'] for m in months_out):,} flagged with default weights | {time.time() - t0:.0f} s")
spark.stop()
