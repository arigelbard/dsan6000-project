# dsan6000-project

## Folders

| Folder or file | What's in it |
|---|---|
| `code/cleaning/` | The two cleaning notebooks and the data dictionary |
| `code/eda/` | Exploratory notebooks, one per signal; rendered HTML in `code/eda/rendered/` |
| `code/lookups/` | Small reference tables (countries, cities, customs offices, agreements, ...), described in its own [README](code/lookups/README.md) |
| `outputs/` | Outputs to share |
| `report/` | The report, a Quarto manuscript. How to write and publish it is in its [README](report/README.md) |
| `Pipeline and schema.html` | Pipeline and schema design |
| `pyproject.toml`, `uv.lock` | Python environment |
| `data/` | Local data, created by the notebooks. Not in git |

## How to run the cleaning notebooks

You need an EC2 machine with Java 21, [uv](https://docs.astral.sh/uv/), and an IAM role that can read the S3 buckets. From the project folder:

```bash
uv sync
```

Then open a notebook with the project's `.venv` as the kernel, or run it from the command line:

```bash
cd code/cleaning
uv run jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 <notebook>.ipynb
```

**1. [`data-cleaning.ipynb`](code/cleaning/data-cleaning.ipynb): shared cleaning**
- Reads the raw import files from the course bucket (read only) and writes four tables to `data/clean/final/`.
- Took 109 minutes of processing time on a 2-core machine. Finished months are skipped, so a stopped run picks up where it left off.
- The tables are already in the team bucket, so you only need to run this to rebuild them.
- Settings are in the first code cells of section 1: `REBUILD = True` redoes finished months, and `UPLOAD = True` copies the tables to the team bucket, **replacing** the months already there.

**2. [`signal-cleaning.ipynb`](code/cleaning/signal-cleaning.ipynb): extra cleaning for each signal**
- Reads the shared tables from the team bucket and writes one table per signal to `data/clean/final/`. It doesn't upload them.
- Building all four tables took about 30 minutes in total, reading local copies; reading from S3 may be slower. Finished months are skipped here too.

## What's in the bucket

`s3a://colombia-import-fraud-data/` (us-east-1). All tables are Parquet, in `year=.../month=...` folders, and cover January 2012 to December 2025.

| Table | Rows | Use it for |
|---|---|---|
| `fact_imports` | 45,341,304 | The full cleaned data, one row per declaration line |
| `signal_eligibility` | 45,341,304 | Which signal can use each row, and why not |
| `quarantine` | 32 | Rows no signal can use (malformed or blank) |
| `qa_summary` | 168 | Row counts and checks for each month |
| `routing_inputs` | 45,339,647 | Routing mismatch |
| `agreement_inputs` | 6,572,215 | Trade agreement origin (rows that claim an agreement) |
| `price_inputs` | 38,866,911 | Price anomaly (no rows under 1 kg) |
| `sector_inputs` | 45,269,057 | Sector-product mismatch (firm and city versions) |

`line_id` joins `fact_imports`, `signal_eligibility` and the four signal tables.

## Data dictionary

[`code/cleaning/DATA_DICTIONARY.md`](code/cleaning/DATA_DICTIONARY.md) explains every column in all eight tables: type, how often it's empty, and what it means.
