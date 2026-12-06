# Customs Risk Watchlist dashboard

A Streamlit app over the risk scores, built around the idea that each signal serves a different team. The menu runs
across the top: Overview, Combined, Watchlists (one page per signal) and About. Dark slate theme.

| Page | For | Shows |
|---|---|---|
| **Overview** | everyone | totals for the period, one card per team, monthly trends, where combined flags concentrate |
| **Combined** | risk management, inspection planning | one ranked list; switch signals on/off and set each weight (defaults 1, 1, 1, 0.55); link analysis |
| **Routing** | smuggling & routing control | unusual shipped-from / bought-from countries, route types, a route map, link analysis, warnings (invoicing-risk jurisdictions, origin disguise, contraband-prone products, border offices) |
| **Trade agreements** | origin verification | claims that look wrong, which check fired, duty saved, by agreement |
| **Price** | customs valuation | declared vs expected price per kg, under- vs over-priced, value gap |
| **City–product** | importer risk profiling | products unusual for the importer's city (front-company pattern) |
| **Data and methods** (About) | everyone | the signals, the combining formula, the default weights and the data, in plain words |

Every signal page uses that signal's own score only (no weights). It has a short "How the score works" box, the same
filter row (origin, chapter, customs office, importer name), a ranked table, a CSV download, and a case file (click a
row) with that signal's reason. The Combined page's case file shows all four scores. The side panel sets the period and
the "Flag imports" cut-off for all pages.

Link analysis (Combined and Routing): the 10 importers with the most flagged imports, linked to the countries on their
routes and then to Colombia. Importer names aren't published after November 2022, so for later periods it links
product chapters instead.

Files: `app.py` (navigation and sidebar), `views/` (one file per page), `pagekit.py` (filters, table, detail panel),
`ui.py` (colours, chart style, tiles), `data.py` (DuckDB queries and the combined-score formula), theme in
`/.streamlit/config.toml` at the repo root. Colours follow the dataviz reference palette in its colour-vision-checked
order; each signal keeps its colour on every page.

## Where the data comes from

The app reads `s3://colombia-import-fraud-data/dashboard/`, the only public folder of the team bucket, with DuckDB. Nothing is stored in git.

| Path | What |
|---|---|
| `dashboard/lines/year=…/month=…/` | Lines that could be flagged at some slider setting: combined score 0.5 or more with every weight at 1. A weight can only lower a signal's part, so no other line can ever be flagged (and every line a single signal flags is included). About 7% of lines, ~2–3 MB a month. Includes each signal's detail columns (`routing_*`, `agreement_*`, `price_*`, `city_product_*`) for its page |
| `dashboard/summary/year=…/month=…/` | Monthly totals over **all** lines (lines, CIF, lines each signal checked), overall and by origin, chapter, customs office and department: the denominators for rates |
| `dashboard/manifest.json` | The months available, with line counts and when each was built |

Built by `build_dashboard_data.py` (Spark) from `scores/combined/combined_scores`. It replaces only the months it is given, so a new month is added on its own:

```bash
uv run python code/dashboard/build_dashboard_data.py                                  # every month
DASH_YEARS=2025 DASH_MONTHS=12 uv run python code/dashboard/build_dashboard_data.py   # one month
```

## Run it

From the repo root, on the project's EC2 machine (reads the bucket with the machine's AWS role):

```bash
DASH_SOURCE=instance uv run streamlit run code/dashboard/app.py
```

In VS Code, open the forwarded port 8501 in your browser.

Anywhere else, once `dashboard/` is public (no AWS login needed):

```bash
uv run streamlit run code/dashboard/app.py
```

## Deploy on Streamlit Community Cloud

1. share.streamlit.io → sign in with GitHub → **Create app** → this repo, branch `main`, main file `code/dashboard/app.py`.
2. It installs `code/dashboard/requirements.txt` (no PySpark needed).
3. The repo is private, so the app is private: add viewers by email under the app's **Share** settings.

No secrets are needed: `DASH_SOURCE` defaults to `public`.
