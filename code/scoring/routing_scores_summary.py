"""Read-only summary of the full routing scoring run (all years), on the cluster.

Checks every month of routing_inputs (foreign routes) has the same number of lines in
routing_scores, then writes small yearly summaries to outputs/ for the report.

Run: uv run python -u code/scoring/routing_scores_summary.py
"""
import time
from pathlib import Path

from pyspark.sql import SparkSession, functions as F

MASTER_IP = "172.31.44.217"
SCORES = "s3a://colombia-import-fraud-data/scores/routing/routing_scores"
INPUTS = "s3a://colombia-import-fraud-data/routing_inputs"
OUT = Path(__file__).resolve().parents[2] / "outputs"

spark = (SparkSession.builder.appName("routing-scores-summary").master(f"spark://{MASTER_IP}:7077")
         .config("spark.driver.host", MASTER_IP).config("spark.driver.memory", "3g")
         .config("spark.executor.memory", "5g").config("spark.executor.cores", "2")
         .config("spark.sql.shuffle.partitions", "32")
         .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")
         .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                 "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")
         .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
         .config("spark.ui.showConsoleProgress", "false").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
t0 = time.time()

sc = spark.read.parquet(SCORES)
expected = (spark.read.parquet(INPUTS).where("route_group = 'foreign' and year >= 2013")
            .groupBy("year", "month").agg(F.count("*").alias("expected")))
got = sc.groupBy("year", "month").agg(F.count("*").alias("scored"), F.sum(F.expr("int(score is null)")).alias("null_scores"))
months = expected.join(got, ["year", "month"], "full").orderBy("year", "month").toPandas()
bad = months[(months.expected != months.scored) | (months.null_scores != 0) | months.isna().any(axis=1)]
print(f"months: {len(months)} | lines scored: {int(months.scored.sum()):,} | months with a problem: {len(bad)}")
if len(bad):
    print(bad.to_string(index=False))

yearly = (sc.groupBy("year").agg(
    F.count("*").alias("lines"),
    F.avg(F.expr("int(score > 0)")).alias("share_above_0"),
    F.avg(F.expr("int(score >= 0.5)")).alias("share_score_half_plus"),
    F.avg(F.expr("int(score = 1)")).alias("share_1"),
    F.sum(F.expr("int(score >= 0.5)")).alias("lines_score_half_plus"),
    F.sum(F.when(F.col("score") >= 0.5, F.col("cif_usd"))).alias("cif_usd_score_half_plus"),
    F.avg(F.expr("int(route_shape = 'triangle')")).alias("share_triangle"),
    *[F.avg(F.when(F.col("score") >= 0.5, F.col(b).cast("int"))).alias(f"{b}_share_of_high") for b in
      ["b_invoice_risk", "b_origin_disguise", "b_contraband_product", "b_border"]])
    .orderBy("year").toPandas())
yearly.round(4).to_csv(OUT / "routing_scores_by_year.csv", index=False)
print(yearly.round(4).to_string(index=False))

shapes = (sc.groupBy("route_shape").agg(F.count("*").alias("lines"), F.avg(F.expr("int(score >= 0.5)")).alias("share_score_half_plus"))
          .orderBy("share_score_half_plus").toPandas())
print(shapes.round(4).to_string(index=False))

routes = (sc.where("score >= 0.5").groupBy("origin", "shipped_from", "purchase", "route_shape")
          .agg(F.count("*").alias("lines"), F.round(F.sum("cif_usd") / 1e6, 2).alias("cif_usd_m"),
               F.countDistinct("year").alias("years"), F.round(F.avg("score"), 2).alias("avg_score"))
          .orderBy(F.desc("cif_usd_m")).limit(30).toPandas())
routes.to_csv(OUT / "routing_top_flagged_routes.csv", index=False)
print(routes.to_string(index=False))
print(f"done in {(time.time() - t0) / 60:.1f} min")
