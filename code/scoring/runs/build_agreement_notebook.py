"""Builds code/scoring/agreement-scoring.ipynb (the trade agreement origin scoring notebook).

Run: uv run python code/scoring/runs/build_agreement_notebook.py
"""
import json
from pathlib import Path

cells = []
md = lambda s: cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")})
code = lambda s: cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n")})

md(r"""
# Customs Risk Watchlist: trade agreement origin scoring

**What this notebook does.** Every import line that claims a trade agreement preference, and whose goods come from a foreign country, gets a score from 0 to 1 for how likely the claim is to be wrong, weighted by how much duty it saves.

**agreement score = suspicion × duty weight**

Suspicion combines three checks (each 0–1, each kept as a column):

| Check | Question | Example of what it catches |
|---|---|---|
| 1. Membership | Was the origin country in the claimed agreement **in that month**? | Irish goods under the UK agreement; UK goods under the EU code after the UK's own agreement took effect |
| 2. Shipped from outside | The origin is a member, but were the goods shipped from a country outside the agreement? | "Mexican" TVs shipped from China |
| 3. Unlikely origin | Does the shipment look like it came from the declared origin? A model learns what each origin's shipments look like (product, port, transport, vessel, value, weight) | Chinese goods relabeled as US-made: the paperwork says USA, but the shipment arrives like a Chinese one |

suspicion = 1 − (1 − check 1)(1 − check 2)(1 − check 3): two weak signs add up, one strong sign is enough.

**Duty weight:** the tariff points the claim saves against the **usual rate** (the median rate paid on the same product by foreign lines that claim nothing), full weight at 10 points. A claim that saves nothing has no reason to cheat. The saving in USD is its own column, for ranking by money at stake.

**Check 3's model** is a multinomial logistic regression (Spark MLlib), trained each year on a sample of the **previous 3 years'** imports (about 1.5 million lines, claimed or not), predicting the origin country from what a relabel doesn't change: product (HS4), customs office, transport mode, vessel flag, chapter × office, value and weight. It never sees the shipped-from or purchase country or the claimed agreement. Surprise = −ln P(declared origin); check 3 = 0 at 4 points, 0.5 at 7, 1 at 10 or more. Chosen over counting (how often the origin sent the HS6) and a random forest in a planted test: `code/scoring/agreement_origin_model_test.py`.

**Time:** each month is judged only with data from before it: the 12 months before for the usual rate and shipping paths, the 3 years before for check 3's model (bulk and one-off goods such as grain or bus fleets arrive in a few big lines, not every year). 2012 is history only, so scores run January 2013 – December 2025; the 2013–14 models learn from 1–2 years because the data start in 2012.

**Scope:** claims with a foreign origin (`agreement_inputs`, `origin_group = 'foreign'`). Claims whose origin is Colombia or a Colombian free zone are left out: membership can't be checked for them.

**Run modes** (environment variable `AGREEMENT_RUN`):
- `sample` (default): January–February 2020, plus a **planted-fakes test**. Writes nothing to the team bucket; small result CSVs go to `outputs/`.
- `full`: 2013–2025, written to `s3a://colombia-import-fraud-data/scores/agreement/`. Years can be run in chunks (`AGREEMENT_YEARS=2013,2014`); finished years are skipped.
""")

md("## 1. Setup")
code(r'''
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
from pyspark.ml import Pipeline
from pyspark.ml.classification import LogisticRegression
from pyspark.ml.feature import OneHotEncoder, StringIndexer, VectorAssembler
from pyspark.ml.functions import vector_to_array
from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

MASTER_IP = "172.31.44.217"      # this machine; the workers connect to it (see outputs/aws-spark-cluster-setup.md)
LOCAL = os.environ.get("AGREEMENT_MASTER") == "local"     # fallback without the cluster (sample run only)
builder = SparkSession.builder.appName("agreement-scoring")
if LOCAL:
    builder = builder.master("local[2]").config("spark.driver.memory", "4g")
else:
    builder = (builder.master(f"spark://{MASTER_IP}:7077")
               .config("spark.driver.host", MASTER_IP)
               .config("spark.driver.memory", "3g")
               .config("spark.executor.memory", "5g")
               .config("spark.executor.cores", "2"))
spark = (
    builder
    .config("spark.sql.shuffle.partitions", "16")
    .config("spark.jars.packages", "org.apache.hadoop:hadoop-aws:3.4.2")      # matches Spark's bundled Hadoop
    .config("spark.hadoop.fs.s3a.aws.credentials.provider",
            "org.apache.hadoop.fs.s3a.auth.IAMInstanceCredentialsProvider")    # EC2's IAM role, no keys
    .config("spark.hadoop.fs.s3a.endpoint.region", "us-east-1")
    .config("spark.sql.session.timeZone", "UTC")
    .config("spark.ui.showConsoleProgress", "false")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("ERROR")
pd.set_option("display.max_columns", 40)
pd.set_option("display.width", 220)
pd.set_option("display.max_colwidth", 140)

ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / "pyproject.toml").exists())
SOURCE = "s3a://colombia-import-fraud-data/"      # shared cleaned tables (read only)

# ---- Run settings ----
RUN = os.environ.get("AGREEMENT_RUN", "sample")
if RUN == "sample":
    YEARS, MONTHS = [2020], [1, 2]
    OUT = None                                      # a test run writes nothing to the bucket
else:
    YEARS, MONTHS = list(range(2013, 2026)), list(range(1, 13))
    OUT = SOURCE + "scores/agreement/"
if os.environ.get("AGREEMENT_YEARS"):               # a chunk of years, e.g. AGREEMENT_YEARS=2013,2014
    YEARS = [int(y) for y in os.environ["AGREEMENT_YEARS"].split(",")]
REBUILD = os.environ.get("AGREEMENT_REBUILD") == "1"   # redo scored years that are already written (history tables are kept)
if OUT:
    JPath = spark._jvm.org.apache.hadoop.fs.Path
    FS = JPath(OUT).getFileSystem(spark._jsc.hadoopConfiguration())
    done = lambda path: FS.exists(JPath(path + "/_SUCCESS"))

# ---- Scoring settings ----
WINDOW = 12              # months of history behind each scored month (usual rate, claim paths)
C3_WINDOW = 36           # check 3 looks further back: bulk and one-off goods (grain, buses) arrive in a few big lines, not every year
DOMESTIC = ["COL", "FZ"]  # Colombia and Colombian free zones: never "outside" an agreement
# check 1: membership
C1_TRANSITION = 0.2      # known changeover (UK under the EU code until its own agreement; Venezuela under the CAN code 2012-13)
C1_GRACE = 0.3           # within GRACE_MONTHS of a member joining or leaving (goods already on the way, paperwork lag)
GRACE_MONTHS = 3
# check 2: shipped from outside
PATH_COMMON_SHARE = 0.05  # a shipped-from country used by 5%+ of this origin's claims under this agreement is a "common path"
PATH_MIN_CLAIMS = 20     # ... judged only if the origin had 20+ claims under the agreement in the window
C2_COMMON = 0.5          # check 2 on a common path (e.g. Canadian goods shipped from the USA); 1 on a rare one
# check 3: unlikely origin (model)
ORIGIN_TRAIN_YEARS = 3   # the model for year Y learns from Y-3 .. Y-1
ORIGIN_TRAIN_LINES = 1_500_000   # random sample of those years' foreign-origin lines
TOP_CLASSES = 40         # origins predicted by name; the rest share one OTHER class
C3_ZERO_AT, C3_ONE_AT = 1.0, 3.0    # surprise points where check 3 is 0 and 1 (0.5 at 2: origin ~7x less likely than usual)
# duty weight
MIN_RATE_LINES = 20      # lines needed for a usual rate at HS6; else HS4, then HS2
FULL_WEIGHT_PTS = 10.0   # tariff points saved for full weight
UNKNOWN_RATE_WEIGHT = 0.5  # weight when no usual rate can be found

MI = F.col("year") * 12 + F.col("month") - 1      # month index, so "12 months before" is simple arithmetic
workers = spark.sparkContext._jsc.sc().getExecutorMemoryStatus().size() - 1
print(f"Spark {spark.version} | {'local' if LOCAL else f'{workers} workers'} | run = {RUN} | years {YEARS[0]}-{YEARS[-1]} | months {MONTHS}")
''')

md(r"""
## 2. Agreement members, with dates

`code/lookups/agreement_member_dates.csv`: one row per agreement × member, with the month the member's part took effect, the month it ended, and a transition month for known changeovers. Blank = throughout our data. Sources and notes are in `code/lookups/README.md`.
""")
code(r'''
md_ = pd.read_csv(ROOT / "code/lookups/agreement_member_dates.csv", dtype=str).fillna("")
to_mi = lambda s: None if s == "" else int(s[:4]) * 12 + int(s[5:7]) - 1
# Built from literals inside Spark: the workers run a different Python version, so nothing may need Python on them
int_lit = lambda v: F.lit(v).cast("int")
members = spark.range(1).select(F.inline(F.array(*[
    F.struct(F.lit(r.agreement).alias("agreement"), F.lit(r.member_iso3).alias("member"), int_lit(to_mi(r.from_month)).alias("from_mi"),
             int_lit(to_mi(r.until_month)).alias("until_mi"), int_lit(to_mi(r.transition_until)).alias("trans_mi"))
    for r in md_.itertuples()]))).cache()
md_[(md_.from_month != "") | (md_.until_month != "")].groupby(["agreement", "from_month", "until_month", "transition_until"]).member_iso3.apply(", ".join).reset_index()
''')

md(r"""
## 3. History tables

Monthly counts that the 12-month windows are built from. In a full run they are written once to `scores/agreement/history/` and reused (and kept for the dashboard); a sample run keeps them in memory.

- `origin_hs6`: import lines by month, origin and HS6 product, **all** foreign-origin imports, claimed or not (check 3, 36-month window).
- `rates_hs6`: lines by month, HS6 and tariff rate paid, for foreign lines **without** a claim and rates of 0–100% (the usual rate).
- `claim_paths`: foreign claims by month, agreement, origin and shipped-from country (how common a path is, check 2).
""")
code(r'''
def build_history(years):
    f = (spark.read.parquet(SOURCE + "fact_imports").where(F.col("year").isin(years))
         .select("year", "month", F.col("origin_country_iso3").alias("origin"), "hs6", "tariff_rate_pct", "trade_agreement")
         .where(F.col("origin").isNotNull() & ~F.col("origin").isin(DOMESTIC)))
    origin_hs6 = f.groupBy("year", "month", "origin", "hs6").agg(F.count("*").alias("lines"))
    rates = (f.where(F.col("trade_agreement").isNull() & F.col("tariff_rate_pct").between(0, 100))
             .groupBy("year", "month", "hs6", "tariff_rate_pct").agg(F.count("*").alias("lines")))
    paths = (spark.read.parquet(SOURCE + "agreement_inputs").where(F.col("year").isin(years))
             .where("origin_group = 'foreign'")
             .groupBy("year", "month", "agreement", "origin", "shipped_from").agg(F.count("*").alias("lines")))
    return {"origin_hs6": origin_hs6, "rates_hs6": rates, "claim_paths": paths}


t0 = time.time()
hist_years = sorted({y for yr in YEARS for y in range(yr - 3, yr + 1) if y >= 2012})
if OUT:
    hist = {}
    for name, df in build_history(list(range(2012, 2026))).items():
        path = f"{OUT}history/{name}"
        if not done(path):
            df.repartition("year").write.partitionBy("year").mode("overwrite").parquet(path)
        hist[name] = spark.read.parquet(path).where(F.col("year").isin(hist_years)).cache()
else:
    hist = {k: v.cache() for k, v in build_history(hist_years).items()}
print({k: f"{v.count():,} rows" for k, v in hist.items()}, f"in {time.time() - t0:.0f}s")
''')

md(r"""
## 4. Twelve-month windows

For scored month *t*, each history row from months *t* − 12 … *t* − 1 counts (*t* − 36 … *t* − 1 for check 3's origin counts). Each history row is copied to the months it informs (`explode`), so one Spark job builds the windows for a whole year of target months.

- **Usual rate:** median rate paid (weighted by lines) for the HS6 product; HS4 or HS2 if the HS6 has fewer than 20 lines.
- **Origin counts (36 months):** lines from this origin in this HS6 and HS4.
- **Claim paths:** claims under this agreement from this origin, and how many used this shipped-from country.
""")
code(r'''
def window_features(year, months):
    ts = [year * 12 + m - 1 for m in months]
    lo, hi = min(ts), max(ts)

    def roll(df, window=WINDOW):
        h = df.withColumn("h", MI).where((F.col("h") >= lo - window) & (F.col("h") <= hi - 1))
        return (h.withColumn("t", F.explode(F.sequence(F.col("h") + 1, F.col("h") + window)))
                .where(F.col("t").isin(ts)).drop("year", "month", "h"))

    o = roll(hist["origin_hs6"], C3_WINDOW)
    n6 = o.groupBy("t", "origin", "hs6").agg(F.sum("lines").alias("n_origin_hs6_36m"))
    n4 = (o.withColumn("hs4", F.substring("hs6", 1, 4))
          .groupBy("t", "origin", "hs4").agg(F.sum("lines").alias("n_origin_hs4_36m")))
    r = roll(hist["rates_hs6"])
    usual = {}
    for lvl, n in [("hs6", 6), ("hs4", 4), ("hs2", 2)]:
        x = (r.withColumn(lvl, F.substring("hs6", 1, n))
             .groupBy("t", lvl, "tariff_rate_pct").agg(F.sum("lines").alias("lines")))
        w = Window.partitionBy("t", lvl)
        usual[lvl] = (x.withColumn("cum", F.sum("lines").over(w.orderBy("tariff_rate_pct").rowsBetween(Window.unboundedPreceding, 0)))
                      .withColumn("tot", F.sum("lines").over(w))
                      .where(F.col("cum") >= F.col("tot") / 2)
                      .groupBy("t", lvl).agg(F.min("tariff_rate_pct").alias(f"usual_{lvl}"), F.max("tot").alias(f"lines_{lvl}")))
    p = roll(hist["claim_paths"])
    path = p.groupBy("t", "agreement", "origin", "shipped_from").agg(F.sum("lines").alias("n_path"))
    agr_origin = p.groupBy("t", "agreement", "origin").agg(F.sum("lines").alias("n_agr_origin"))
    return {"n6": n6, "n4": n4, "usual": usual, "path": path, "agr_origin": agr_origin}
''')

md(r"""
## 5. Check 3's origin model

For each scored year, a multinomial logistic regression is trained on a random sample of the previous 3 years' foreign-origin import lines (claimed or not). It predicts the origin from the shipment's physical side only. Categories are one-hot encoded; the 40 most common origins are classes of their own and the rest share OTHER.

The surprise is **adjusted for how common the origin is**: surprise = ln(class share in training ÷ P(class | shipment)), floored at 0. It measures how much less likely the declared origin is for this shipment than for an average one, so a small supplier isn't flagged just for being small. In a full run the fitted model, its input pipeline and the class shares are saved to `OUT/models/year=…/origin/`.
""")
code(r'''
CATS = ["hs4", "customs_office", "transport_mode", "flag", "hs2_office"]


def physical(df):
    """Shipment features a relabel doesn't change."""
    return (df.withColumn("flag", F.coalesce("vessel_flag_iso3", F.lit("none")))
            .withColumn("hs2_office", F.concat_ws("_", "hs2", "customs_office"))
            .withColumn("log_cif", F.log1p("cif_usd"))
            .withColumn("log_kg", F.log1p(F.greatest(F.coalesce("net_weight_kg", F.lit(0.0)), F.lit(0.0)))))


def fit_origin_model(year):
    years = [y for y in range(year - ORIGIN_TRAIN_YEARS, year) if y >= 2012]
    f = (spark.read.parquet(SOURCE + "fact_imports").where(F.col("year").isin(years))
         .select("hs2", "hs4", "customs_office", "transport_mode", "vessel_flag_iso3", "cif_usd", "net_weight_kg",
                 F.col("origin_country_iso3").alias("origin"))
         .where(F.col("origin").isNotNull() & ~F.col("origin").isin(DOMESTIC)))
    t0 = time.time()
    frac = min(1.0, ORIGIN_TRAIN_LINES / f.count())
    train = physical(f.sample(fraction=frac, seed=year)).localCheckpoint()
    n_train = train.count()
    top = [r[0] for r in train.groupBy("origin").count().orderBy(F.desc("count")).limit(TOP_CLASSES).collect()]
    lab = F.when(F.col("origin").isin(top), F.col("origin")).otherwise("OTHER")
    stages = [StringIndexer(inputCol=c, outputCol=c + "_i", handleInvalid="keep") for c in CATS]
    stages += [OneHotEncoder(inputCols=[c + "_i" for c in CATS], outputCols=[c + "_v" for c in CATS], handleInvalid="keep"),
               StringIndexer(inputCol="y_cat", outputCol="label", handleInvalid="keep"),
               VectorAssembler(inputCols=[c + "_v" for c in CATS] + ["log_cif", "log_kg"], outputCol="features")]
    tr0 = train.withColumn("y_cat", lab)
    class_share = {r[0]: r[1] / n_train for r in tr0.groupBy("y_cat").count().collect()}
    prep = Pipeline(stages=stages).fit(tr0)
    model = LogisticRegression(maxIter=50, regParam=0.001, family="multinomial").fit(prep.transform(tr0).select("label", "features"))
    train.unpersist()
    return {"year": year, "years": f"{years[0]}-{years[-1]}", "lab": lab, "prep": prep, "model": model, "class_share": class_share,
            "n_train": n_train, "inputs": len(model.coefficientMatrix.toArray()[0]), "fit_min": (time.time() - t0) / 60}


def class_share_table(m):
    """The training share of each class, as a small Spark table (built inside Spark: no Python on the workers)."""
    return spark.range(1).select(F.inline(F.array(*[F.struct(F.lit(k).alias("y_cat"), F.lit(float(v)).alias("class_share"))
                                                    for k, v in sorted(m["class_share"].items())])))


def origin_surprise(df, m, adjust=True):
    """Adds origin_surprise = ln(class share / P(declared class | shipment)), floored at 0.
    How much less likely the declared origin is for this shipment than for an average shipment.
    adjust=False gives the unadjusted -ln P(class | shipment), for the method comparison in the sample run."""
    p_cls = F.element_at(vector_to_array("probability"), F.col("label").cast("int") + 1)
    share = F.element_at(F.create_map(*[x for k, v in m["class_share"].items() for x in (F.lit(k), F.lit(float(v)))]), F.col("y_cat"))
    keep = df.columns
    out = (m["model"].transform(m["prep"].transform(physical(df).withColumn("y_cat", m["lab"])))
           .withColumn("origin_surprise", F.greatest(F.lit(0.0), (F.log(share) if adjust else F.lit(0.0)) - F.log(F.greatest(p_cls, F.lit(1e-9))))))
    return out.select(*keep, "origin_surprise")
''')

md(r"""
## 6. Scoring

`with_status` labels a country on a claim against the claimed agreement in that month: `member`, `transition`, `grace` (within 3 months of joining or leaving), `colombia` (Colombia or a free zone), `outside`, or `unknown` (missing).
""")
code(r'''
def load_claims(year, months):
    a = (spark.read.parquet(SOURCE + "agreement_inputs")
         .where((F.col("year") == year) & F.col("month").isin(months)).where("origin_group = 'foreign'"))
    f = (spark.read.parquet(SOURCE + "fact_imports")
         .where((F.col("year") == year) & F.col("month").isin(months)).select("line_id", "customs_office", "transport_mode", "vessel_flag_iso3", "net_weight_kg"))
    return a.join(f, "line_id", "left").select(
        "line_id", "year", "month", "agreement", "agreement_code", "origin", "shipped_from", "purchase",
        "hs2", "hs4", "hs6", "customs_office", "transport_mode", "vessel_flag_iso3", "net_weight_kg", "cif_usd",
        F.col("tariff_rate_pct").alias("rate_paid"), "venezuela_transition")


def with_status(df, col, out):
    m = members.select("agreement", F.col("member").alias(col), F.lit(True).alias("_listed"),
                       F.col("from_mi").alias("_from"), F.col("until_mi").alias("_until"), F.col("trans_mi").alias("_trans"))
    df = df.join(F.broadcast(m), ["agreement", col], "left")
    listed = F.coalesce(F.col("_listed"), F.lit(False))
    fr, un, tr, t = F.col("_from"), F.col("_until"), F.col("_trans"), F.col("t")
    in_force = listed & (fr.isNull() | (t >= fr)) & (un.isNull() | (t <= un))
    transition = listed & tr.isNotNull() & (t <= tr)
    grace = listed & ((fr.isNotNull() & (t < fr) & (t >= fr - GRACE_MONTHS))
                      | (un.isNotNull() & (t > un) & (t <= un + GRACE_MONTHS))
                      | (tr.isNotNull() & (t > tr) & (t <= tr + GRACE_MONTHS)))
    status = (F.when(F.col(col).isNull(), "unknown").when(F.col(col).isin(DOMESTIC), "colombia")
              .when(in_force, "member").when(transition, "transition").when(grace, "grace").otherwise("outside"))
    return df.withColumn(out, status).drop("_listed", "_from", "_until", "_trans")


def score(claims, feats):
    d = claims.withColumn("t", MI)
    d = with_status(d, "origin", "origin_status")
    d = d.withColumn("origin_status", F.when(F.col("venezuela_transition") & (F.col("origin_status") == "outside"), "transition")
                     .otherwise(F.col("origin_status")))
    d = with_status(d, "shipped_from", "shipped_from_status")
    d = with_status(d, "purchase", "purchase_status")
    u = feats["usual"]
    d = (d.join(feats["n6"], ["t", "origin", "hs6"], "left").join(feats["n4"], ["t", "origin", "hs4"], "left")
         .join(u["hs6"], ["t", "hs6"], "left").join(u["hs4"], ["t", "hs4"], "left").join(u["hs2"], ["t", "hs2"], "left")
         .join(feats["path"], ["t", "agreement", "origin", "shipped_from"], "left")
         .join(feats["agr_origin"], ["t", "agreement", "origin"], "left"))

    c1 = (F.when(F.col("origin_status") == "member", 0.0).when(F.col("origin_status") == "transition", C1_TRANSITION)
          .when(F.col("origin_status") == "grace", C1_GRACE).otherwise(1.0))
    share = F.coalesce(F.col("n_path"), F.lit(0)) / F.col("n_agr_origin")
    common = (F.col("n_agr_origin") >= PATH_MIN_CLAIMS) & (share >= PATH_COMMON_SHARE)
    c2 = F.when((F.col("check1_membership") < 1) & (F.col("shipped_from_status") == "outside"),
                F.when(common, C2_COMMON).otherwise(1.0)).otherwise(0.0)
    c3 = F.least(F.lit(1.0), F.greatest(F.lit(0.0), (F.col("origin_surprise") - C3_ZERO_AT) / (C3_ONE_AT - C3_ZERO_AT)))
    enough = lambda lvl: F.coalesce(F.col(f"lines_{lvl}"), F.lit(0)) >= MIN_RATE_LINES
    usual = (F.when(enough("hs6"), F.col("usual_hs6")).when(enough("hs4"), F.col("usual_hs4")).when(enough("hs2"), F.col("usual_hs2"))
             .otherwise(F.coalesce("usual_hs6", "usual_hs4", "usual_hs2")))
    level = (F.when(enough("hs6"), "hs6").when(enough("hs4"), "hs4").when(enough("hs2"), "hs2")
             .when(F.col("usual_hs6").isNotNull(), "hs6_few").when(F.col("usual_hs4").isNotNull(), "hs4_few")
             .when(F.col("usual_hs2").isNotNull(), "hs2_few"))
    d = (d.withColumn("check1_membership", c1)
         .withColumn("path_share_12m", F.when(F.col("n_agr_origin") > 0, share))
         .withColumn("check2_shipped_outside", c2)
         .withColumn("check3_unlikely_origin", c3)
         .withColumn("n_origin_hs6_36m", F.coalesce("n_origin_hs6_36m", F.lit(0)))
         .withColumn("n_origin_hs4_36m", F.coalesce("n_origin_hs4_36m", F.lit(0)))
         .withColumn("invoiced_outside", F.col("purchase_status") == "outside")
         .withColumn("suspicion", 1 - (1 - F.col("check1_membership")) * (1 - F.col("check2_shipped_outside")) * (1 - F.col("check3_unlikely_origin")))
         .withColumn("usual_rate", usual).withColumn("usual_rate_level", level)
         .withColumn("points_saved", F.greatest(F.lit(0.0), F.col("usual_rate") - F.col("rate_paid")))
         .withColumn("duty_weight", F.when(F.col("usual_rate").isNull(), UNKNOWN_RATE_WEIGHT)
                     .otherwise(F.least(F.lit(1.0), F.col("points_saved") / FULL_WEIGHT_PTS)))
         .withColumn("duty_saved_usd", F.coalesce("points_saved", F.lit(0.0)) / 100 * F.col("cif_usd"))
         .withColumn("score", F.col("suspicion") * F.col("duty_weight")))

    why1 = (F.when(F.col("origin_status") == "outside", F.format_string("origin %s not in %s that month", "origin", "agreement"))
            .when(F.col("origin_status") == "transition", F.format_string("origin %s: transition period for %s", "origin", "agreement"))
            .when(F.col("origin_status") == "grace", F.format_string("origin %s within %d months of joining or leaving %s", F.col("origin"), F.lit(GRACE_MONTHS), F.col("agreement"))))
    why2 = F.when(F.col("check2_shipped_outside") > 0, F.format_string(
        "shipped from %s, outside the agreement (%s)", F.col("shipped_from"),
        F.when(common, F.format_string("common path, %.0f%% of claims", F.col("path_share_12m") * 100)).otherwise(F.lit("rare path"))))
    why3 = F.when(F.col("check3_unlikely_origin") > 0, F.format_string(
        "shipment unusual for origin %s (%.1f points; %s sent %d lines of HS6 %s in the past 36 months)", F.col("origin"),
        F.col("origin_surprise"), F.col("origin"), F.col("n_origin_hs6_36m").cast("int"), F.col("hs6")))
    why4 = F.when(F.col("usual_rate").isNull(), F.lit("usual rate unknown")).otherwise(F.format_string(
        "saves %.0f tariff points (about USD %,.0f)", F.col("points_saved"), F.col("duty_saved_usd")))
    return d.withColumn("reason", F.when(F.col("score") > 0, F.concat_ws("; ", why1, why2, why3, why4)))


COLS = ["line_id", "agreement", "agreement_code", "origin", "shipped_from", "purchase", "hs2", "hs4", "hs6", "customs_office", "cif_usd",
        "origin_status", "shipped_from_status", "invoiced_outside",
        "check1_membership", "check2_shipped_outside", "check3_unlikely_origin", "origin_surprise", "n_origin_hs6_36m", "n_origin_hs4_36m", "path_share_12m",
        "suspicion", "rate_paid", "usual_rate", "usual_rate_level", "points_saved", "duty_weight", "duty_saved_usd", "score", "reason",
        "year", "month"]
''')

md(r"""
## 7. Score

**Full run:** one year at a time: train check 3's model on the 3 years before, then score and write to `OUT/agreement_scores/year=…/month=…`. Finished years are skipped, so the run can stop and resume.

**Sample run:** January–February 2020 scored in memory, together with planted fakes (section 9). Nothing is written to the bucket.
""")
code(r'''
t_all = time.time()
if OUT:
    for year in YEARS:
        path = f"{OUT}agreement_scores/year={year}"
        if not REBUILD and done(path):
            print(f"{year}: already written")
            continue
        t0 = time.time()
        m = fit_origin_model(year)
        m["model"].write().overwrite().save(f"{OUT}models/year={year}/origin/model")
        m["prep"].write().overwrite().save(f"{OUT}models/year={year}/origin/prep")
        class_share_table(m).coalesce(1).write.mode("overwrite").parquet(f"{OUT}models/year={year}/origin/class_share")
        claims = origin_surprise(load_claims(year, MONTHS), m)
        sc_y = score(claims, window_features(year, MONTHS)).select(*COLS).drop("year")
        sc_y.repartition("month").write.partitionBy("month").mode("overwrite").parquet(path)
        print(f"{year}: model on {m['years']} ({m['n_train']:,} lines, {m['inputs']} inputs, {m['fit_min']:.1f} min); "
              f"scored and written in {(time.time() - t0) / 60:.1f} min")
    in_run = F.col("year").isin(YEARS) & F.col("month").isin(MONTHS)
    sc = spark.read.parquet(OUT + "agreement_scores").where(in_run).cache()
else:
    feats = window_features(YEARS[0], MONTHS)
    for k in ["n6", "n4", "path", "agr_origin"]:
        feats[k] = feats[k].cache()
    feats["usual"] = {k: v.cache() for k, v in feats["usual"].items()}
    m = fit_origin_model(YEARS[0])
    print(f"origin model on {m['years']}: {m['n_train']:,} lines, {m['inputs']} inputs, {m['fit_min']:.1f} min")
    real = origin_surprise(load_claims(YEARS[0], MONTHS), m).cache()
    sc = score(real, feats).select(*COLS).cache()
    # diagnostic: the surprise among real claims, and check 3 for big vs small origins
    qs = [0.5, 0.88, 0.95, 0.984, 0.99, 0.999]
    print("real claims' surprise at", qs, ":", [round(x, 2) for x in real.approxQuantile("origin_surprise", qs, 0.001)])
    big = F.col("origin").isin([k for k in m["class_share"] if k != "OTHER"])
    display(sc.withColumn("origin_class", F.when(big, "top 40").otherwise("OTHER"))
            .groupBy("origin_class").agg(F.count("*").alias("claims"),
                                         F.avg(F.expr("double(check3_unlikely_origin >= 0.5)")).alias("check3_0.5_plus"),
                                         F.avg(F.expr("double(score >= 0.5)")).alias("score_0.5_plus"),
                                         F.percentile_approx("origin_surprise", 0.5).alias("median_surprise")).toPandas())
print(f"{sc.count():,} lines scored in {(time.time() - t_all) / 60:.1f} min")
''')

md("## 8. Checks")
code(r'''
expected = (spark.read.parquet(SOURCE + "agreement_inputs").where("origin_group = 'foreign'")
            .where(F.col("year").isin(YEARS) & F.col("month").isin(MONTHS))
            .groupBy("year", "month").count().withColumnRenamed("count", "expected"))
got = sc.groupBy("year", "month").agg(F.count("*").alias("scored"),
                                      F.sum(F.expr("int(score is null)")).alias("null_scores"),
                                      F.sum(F.expr("int(score < 0 or score > 1)")).alias("out_of_range"))
ids = sc.groupBy("year", "month", "line_id").count().where("count > 1").groupBy("year", "month").count().withColumnRenamed("count", "dup_ids")
check = expected.join(got, ["year", "month"], "left").join(ids, ["year", "month"], "left").fillna(0, ["dup_ids"]).orderBy("year", "month").toPandas()
assert (check.expected == check.scored).all() and (check.null_scores == 0).all() and (check.out_of_range == 0).all() and (check.dup_ids == 0).all()
check
''')

md(r"""
**Score levels.** Share of claims at each level. 0 = checked, looks normal; 0.5 or more = worth a look.
""")
code(r'''
n_all = sc.count()
band = (F.when(F.col("score") == 0, "0").when(F.col("score") < 0.25, "0–0.25").when(F.col("score") < 0.5, "0.25–0.5")
        .when(F.col("score") < 1, "0.5–1").otherwise("1"))
levels = sc.withColumn("band", band).groupBy("band").count().withColumn("share", F.col("count") / n_all).orderBy("band").toPandas().round(4)
share_hi = sc.where("score >= 0.5").count() / n_all
print(f"share scoring 0.5 or more: {share_hi:.2%}  (stop rule: above 10% means the settings need another look before a full run)")
levels
''')

md(r"""
**What drives the scores.** How often each check fires, and its share among lines scoring 0.5 or more. Also the usual-rate level used, and the duty weight.
""")
code(r'''
hi = sc.where("score >= 0.5")
n_hi = max(hi.count(), 1)
fires = {"check 1 > 0 (membership)": "check1_membership > 0", "check 1 = 1 (outside)": "check1_membership = 1",
         "check 2 > 0 (shipped outside)": "check2_shipped_outside > 0", "check 3 >= 0.5 (unlikely origin)": "check3_unlikely_origin >= 0.5",
         "invoiced outside (not scored)": "invoiced_outside", "no saving (weight 0)": "duty_weight = 0", "usual rate unknown": "usual_rate is null"}
drivers = pd.DataFrame([{"condition": k, "share_all": sc.where(v).count() / n_all, "share_of_0.5_plus": hi.where(v).count() / n_hi}
                        for k, v in fires.items()]).round(4)
display(drivers)
sc.groupBy("usual_rate_level").count().withColumn("share", F.round(F.col("count") / n_all, 4)).orderBy(F.desc("count")).toPandas()
''')

md("**By agreement:** claims, share scoring 0.5 or more, and estimated duty saved on those lines.")
code(r'''
by_agr = (sc.groupBy("agreement").agg(F.count("*").alias("claims"),
                                      F.avg(F.expr("double(score >= 0.5)")).alias("share_0.5_plus"),
                                      F.sum(F.when(F.col("score") >= 0.5, F.col("duty_saved_usd"))).alias("duty_saved_usd_0.5_plus"))
          .orderBy(F.desc("claims")).toPandas())
by_agr.round(4)
''')

md(r"""
**Top lines** by score, then duty saved, with the importer (names are published until November 2022) and the exporter's city, which helps spot data-entry errors.
""")
code(r'''
names = (spark.read.parquet(SOURCE + "fact_imports").where(F.col("year").isin(YEARS) & F.col("month").isin(MONTHS))
         .select("line_id", "importer_name", "exporter_city"))
top = (sc.orderBy(F.desc("score"), F.desc("duty_saved_usd")).limit(25).join(names, "line_id", "left")
       .orderBy(F.desc("score"), F.desc("duty_saved_usd"))
       .select("year", "month", F.round("score", 2).alias("score"), "agreement", "origin", "shipped_from", "hs6",
               F.round("cif_usd", 0).alias("cif_usd"), F.round("duty_saved_usd", 0).alias("saved_usd"), "importer_name", "exporter_city", "reason")
       .toPandas())
top
''')

md("**Random examples** of lines scoring 0.5 or more (not just the extremes).")
code(r'''
(sc.where("score >= 0.5").orderBy(F.rand(3)).limit(15)
   .select("year", "month", F.round("score", 2).alias("score"), "agreement", "hs6", F.round("cif_usd", 0).alias("cif_usd"), "reason")
   .toPandas().style.hide(axis="index"))
''')

md(r"""
## 9. Planted-fakes test (sample run only)

Each fake copies a real January–February 2020 line and changes it to match a known preference-fraud pattern, then is scored with the real claims:

| Fake | Built from | Changed to | Check meant to catch it |
|---|---|---|---|
| **Relabeled origin** | a Chinese line with no claim | origin, shipped-from and purchase = a member country; claims that agreement; pays 0% | 3 (the paperwork is otherwise clean) |
| **Lazy relabel** | a Chinese line with no claim | origin = a member country, still shipped and sold from China; claims that agreement; pays 0% | 2 and 3 |
| **Wrong agreement** | a real foreign claim | claims a different agreement that its origin country isn't in | 1 |

The member country and agreement are drawn in proportion to real claims, so most fakes pretend to be from the USA or the EU, as real fraud hiding in big flows would. Source lines come only from products whose usual rate is at least 5 points: nobody fakes an origin to save nothing. (That also suits a duty-weighted score, so the catch rates describe fraud that pays, not all fakes.)

**Caught** = score of 0.5 or more, or in the month's top 1% of real claims' scores.
""")
code(r'''
N_FAKE = 1500
if RUN == "sample":
    # Built entirely in Spark (no pandas round trip): the workers' Python differs from the driver's.
    y = YEARS[0]
    u6 = feats["usual"]["hs6"].where(F.col("lines_hs6") >= MIN_RATE_LINES)
    n_real = real.count()
    # member country + agreement drawn in proportion to real claims: cumulative shares, then a random number per fake
    tg = (real.groupBy("agreement", "origin").count()
          .withColumn("hi", F.sum("count").over(Window.orderBy("agreement", "origin").rowsBetween(Window.unboundedPreceding, 0)) / n_real)
          .select("agreement", F.col("origin").alias("member"), (F.col("hi") - F.col("count") / n_real).alias("lo"), "hi"))
    pool = (spark.read.parquet(SOURCE + "fact_imports").where((F.col("year") == y) & F.col("month").isin(MONTHS))
            .where(F.col("trade_agreement").isNull() & (F.col("origin_country_iso3") == "CHN"))
            .select("line_id", "year", "month", "hs2", "hs4", "hs6", "customs_office", "transport_mode", "vessel_flag_iso3",
                    "net_weight_kg", "cif_usd")
            .withColumn("t", MI).join(u6, ["t", "hs6"]).where("usual_hs6 >= 5")
            .withColumn("k", F.rand(1)).orderBy("k").limit(2 * N_FAKE)
            .withColumn("rn", F.row_number().over(Window.orderBy("k")))
            .withColumn("u", F.rand(11) * 0.999999)
            .localCheckpoint())
    pool = pool.join(F.broadcast(tg), (F.col("u") >= F.col("lo")) & (F.col("u") < F.col("hi")))
    base = ["year", "month", "agreement", "hs2", "hs4", "hs6", "customs_office", "transport_mode", "vessel_flag_iso3", "net_weight_kg", "cif_usd"]
    relabel = pool.where(F.col("rn") <= N_FAKE).select(
        (-F.col("line_id")).alias("line_id"), *base, F.col("member").alias("origin"), F.col("member").alias("shipped_from"),
        F.col("member").alias("purchase"), F.lit("relabeled origin").alias("fake_type"))
    lazy = pool.where(F.col("rn") > N_FAKE).select(
        (-F.col("line_id")).alias("line_id"), *base, F.col("member").alias("origin"), F.lit("CHN").alias("shipped_from"),
        F.lit("CHN").alias("purchase"), F.lit("lazy relabel").alias("fake_type"))
    # wrong agreement: a real claim switched to an agreement its origin was never listed in, drawn in proportion to claims
    listed = members.select("agreement", F.col("member").alias("origin")).distinct()
    agr_w = real.groupBy("agreement").agg(F.count("*").alias("w"))
    src = (real.withColumn("t", MI).join(u6, ["t", "hs6"]).where("usual_hs6 - rate_paid >= 5")
           .withColumn("k", F.rand(2)).orderBy("k").limit(N_FAKE).localCheckpoint())
    wrong = (src.drop("agreement").crossJoin(F.broadcast(agr_w))
             .join(F.broadcast(listed), ["agreement", "origin"], "left_anti")
             .withColumn("key", -F.log(F.rand(3)) / F.col("w"))           # weighted random pick: smallest key wins
             .withColumn("r", F.row_number().over(Window.partitionBy("line_id").orderBy("key"))).where("r = 1")
             .select((-F.col("line_id")).alias("line_id"), *base, "origin", "shipped_from", "purchase",
                     F.lit("wrong agreement").alias("fake_type")))
    fakes_df = (relabel.unionByName(lazy).unionByName(wrong)
                .withColumn("agreement_code", F.lit("fake")).withColumn("rate_paid", F.lit(0.0))
                .withColumn("venezuela_transition", F.lit(False)))
    fsc = score(origin_surprise(fakes_df, m), feats).select(*COLS, "fake_type").cache()

    p99 = {r.month: r.p99 for r in sc.groupBy("month").agg(F.percentile_approx("score", 0.99).alias("p99")).collect()}
    p99_col = F.element_at(F.create_map(*[x for m, v in p99.items() for x in (F.lit(m), F.lit(v))]), F.col("month"))
    res = (fsc.groupBy("fake_type").agg(
                F.count("*").alias("fakes"),
                F.avg(F.expr("double(score >= 0.5)")).alias("caught_0.5"),
                F.avg((F.col("score") > p99_col).cast("double")).alias("caught_top1pct"),
                F.percentile_approx("score", 0.5).alias("median_score"),
                F.avg(F.expr("double(check1_membership > 0)")).alias("check1_fires"),
                F.avg(F.expr("double(check2_shipped_outside > 0)")).alias("check2_fires"),
                F.avg(F.expr("double(check3_unlikely_origin >= 0.5)")).alias("check3_0.5"),
                F.avg("duty_weight").alias("mean_weight"))
           .toPandas())
    real_row = {"fake_type": "(real claims)", "fakes": n_all, "caught_0.5": share_hi,
                "caught_top1pct": sum(sc.where((F.col("month") == m) & (F.col("score") > v)).count() for m, v in p99.items()) / n_all}
    res = pd.concat([res, pd.DataFrame([real_row])], ignore_index=True)
    print("top 1% cut-off by month:", {m: round(v, 3) for m, v in p99.items()})
    res.to_csv(ROOT / "outputs/agreement_sample_fakes_results.csv", index=False)
    display(res.round(3))

    # method comparison: share of relabel fakes above the real claims' top 1/3/5% on the surprise alone, adjusted vs not
    rel = fakes_df.where("fake_type = 'relabeled origin'")
    rows = []
    for name, adj in [("adjusted for origin size", True), ("unadjusted", False)]:
        r_s = real if adj else origin_surprise(load_claims(YEARS[0], MONTHS), m, adjust=False)
        f_s = origin_surprise(rel, m, adjust=adj)
        cuts = r_s.approxQuantile("origin_surprise", [0.99, 0.97, 0.95], 0.001)
        row = {"surprise": name}
        for lab_, c in zip(["top_1pct", "top_3pct", "top_5pct"], cuts):
            row[lab_] = f_s.where(F.col("origin_surprise") > c).count() / 1500
            row[lab_ + "_usa"] = f_s.where((F.col("origin") == "USA") & (F.col("origin_surprise") > c)).count() / max(1, f_s.where("origin = 'USA'").count())
        big = F.col("origin").isin([k for k in m["class_share"] if k != "OTHER"])
        row["real_top_1pct_small_origins"] = r_s.where(~big & (F.col("origin_surprise") > cuts[0])).count() / max(1, r_s.where(~big).count())
        rows.append(row)
    cmp_ = pd.DataFrame(rows)
    cmp_.to_csv(ROOT / "outputs/agreement_sample_surprise_adjustment.csv", index=False)
    display(cmp_.round(3))
''')

md("**Relabeled origin, by the member country it pretends to be from:** check 3's model looks at the shipment, so it can catch some relabels even to big producers.")
code(r'''
if RUN == "sample":
    by_member = (fsc.where("fake_type = 'relabeled origin'").groupBy("origin")
                 .agg(F.count("*").alias("fakes"), F.avg(F.expr("double(score >= 0.5)")).alias("caught_0.5"),
                      F.percentile_approx("n_origin_hs6_36m", 0.5).alias("median_hs6_lines_36m"),
                      F.percentile_approx("origin_surprise", 0.5).alias("median_surprise"))
                 .orderBy(F.desc("fakes")).limit(12).toPandas())
    by_member.to_csv(ROOT / "outputs/agreement_sample_fakes_by_member.csv", index=False)
    display(by_member.round(3))
''')

md(r"""
## 10. Summary tables (full run only)

Saved to `outputs/`: by year, by agreement, and the flagged lines (score 0.5 or more) with the most duty saved.
""")
code(r'''
if OUT:
    by_year = (sc.groupBy("year").agg(
        F.count("*").alias("claims"),
        F.avg(F.expr("double(score >= 0.5)")).alias("share_0.5_plus"),
        F.avg(F.expr("double(check1_membership = 1)")).alias("share_origin_outside"),
        F.avg(F.expr("double(check2_shipped_outside > 0)")).alias("share_shipped_outside"),
        F.avg(F.expr("double(check3_unlikely_origin >= 0.5)")).alias("share_unlikely_origin"),
        F.sum("duty_saved_usd").alias("duty_saved_usd_all"),
        F.sum(F.when(F.col("score") >= 0.5, F.col("duty_saved_usd"))).alias("duty_saved_usd_0.5_plus"))
        .orderBy("year").toPandas())
    by_year.to_csv(ROOT / "outputs/agreement_scores_by_year.csv", index=False)
    by_agr.to_csv(ROOT / "outputs/agreement_scores_by_agreement.csv", index=False)
    flagged = (sc.where("score >= 0.5").orderBy(F.desc("duty_saved_usd")).limit(50).join(names, "line_id", "left")
               .orderBy(F.desc("duty_saved_usd"))
               .select("year", "month", F.round("score", 2).alias("score"), "agreement", "origin", "shipped_from", "purchase", "hs6",
                       F.round("cif_usd", 0).alias("cif_usd"), F.round("duty_saved_usd", 0).alias("duty_saved_usd"),
                       "importer_name", "exporter_city", "reason")
               .toPandas())
    flagged.to_csv(ROOT / "outputs/agreement_top_flagged.csv", index=False)
    display(by_year.round(4))
''')

nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                   "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
out = Path(__file__).resolve().parents[1] / "agreement-scoring.ipynb"
out.write_text(json.dumps(nb, indent=1, ensure_ascii=False))
print("wrote", out)
