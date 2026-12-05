"""Builds dashboard/details/: the full fact_imports row (all 64 columns) for every line in dashboard/lines,
so the dashboard can show a complete profile of a flagged line. The app reads it only for the line clicked.

Run after build_dashboard_data.py (it takes the line list from dashboard/lines):
  uv run python code/dashboard/build_dashboard_details.py                   # every year in dashboard/lines
  DASH_YEARS=2025 DASH_MONTHS=12 uv run python code/dashboard/build_dashboard_details.py
"""
import os
import time

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

BUCKET = "s3a://colombia-import-fraud-data/"
OUT = BUCKET + "dashboard/details"

spark = (SparkSession.builder.appName("dashboard-details").master("local[2]")
         .config("spark.driver.memory", "4g")
         .config("spark.local.dir", os.path.expanduser("~/spark-local"))   # /tmp is a small in-memory disk here
         .config("spark.sql.shuffle.partitions", "16")
         .config("spark.sql.sources.partitionOverwriteMode", "dynamic")    # replace only the months written
         .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")
         .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                 "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")
         .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
         .config("spark.ui.showConsoleProgress", "false")
         .getOrCreate())
spark.sparkContext.setLogLevel("ERROR")

years = [int(y) for y in os.environ["DASH_YEARS"].split(",")] if os.environ.get("DASH_YEARS") else list(range(2013, 2026))
months = [int(m) for m in os.environ["DASH_MONTHS"].split(",")] if os.environ.get("DASH_MONTHS") else None
for year in years:
    t0 = time.time()
    ids = spark.read.parquet(BUCKET + "dashboard/lines").where(F.col("year") == year).select("line_id", "month")
    fact = spark.read.parquet(BUCKET + "fact_imports").where(F.col("year") == year)
    if months:
        ids, fact = ids.where(F.col("month").isin(months)), fact.where(F.col("month").isin(months))
    rows = fact.join(ids.drop("month"), "line_id", "left_semi")
    (rows.repartition("year", "month").write.mode("overwrite").partitionBy("year", "month").parquet(OUT))
    print(f"{year}: details written ({time.time() - t0:.0f} s)", flush=True)
spark.stop()
