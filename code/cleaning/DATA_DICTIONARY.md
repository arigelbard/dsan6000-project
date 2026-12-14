# Data dictionary: cleaned Colombian import tables

Colombian import declarations (DANE microdata), 2012–2025, cleaned in two steps:

1. `code/cleaning/data-cleaning.ipynb`: shared cleaning of the raw files
2. `code/cleaning/signal-cleaning.ipynb`: extra cleaning for each risk signal

All tables are Parquet in `s3a://colombia-import-fraud-data/`, in `year=…/month=…` folders.

| Table | Rows | Use it for |
|---|---|---|
| [`fact_imports`](#fact_imports) | 45,341,304 | The full cleaned data |
| [`signal_eligibility`](#signal_eligibility) | 45,341,304 | Which signal can use each row, and why not |
| [`quarantine`](#quarantine) | 32 | Rows no signal can use |
| [`qa_summary`](#qa_summary) | 168 | Monthly checks |
| [`routing_inputs`](#routing_inputs) | 45,339,647 | Routing mismatch |
| [`agreement_inputs`](#agreement_inputs) | 6,572,215 | Trade agreement origin |
| [`price_inputs`](#price_inputs) | 38,866,911 | Price anomaly |
| [`sector_inputs`](#sector_inputs) | 45,269,057 | Sector–product mismatch |

**Score tables** (one per signal, written by `code/scoring/`), in `s3a://colombia-import-fraud-data/scores/<signal>/`:

| Table | Rows | Use it for |
|---|---|---|
| [`scores/routing/routing_scores`](#routing_scores) | 41,591,049 | Routing mismatch score (0–1) and reason for every foreign-route line, 2013–2025 |
| [`scores/agreement/agreement_scores`](#agreement_scores) | 6,162,838 | Trade agreement origin score (0–1) and reason for every foreign-origin claim, 2013–2025 |
| [`scores/price/price_scores`](#price_scores) | 36,297,576 | Price anomaly score (0–1) and reason for every `price_inputs` line, 2013–2025 |

**How to read this**

- **Types:** `string`, `double` (decimal number), `int`/`bigint` (whole number), `boolean` (true/false), `array<string>` (a list).
- **Missing** is the share of rows where the column is empty (null), measured on the files in the bucket on 2026-11-30.
- **`FZ`** in a country column means a Colombian free zone.
- **Where meanings come from:** DANE's variable list for the raw columns. Unit, class and agreement meanings marked *inferred* or *probably* are ours.

## fact_imports

One row per import declaration line, 2012–2025. Holds DANE's 44 columns under English names (the DANE code is in brackets), repaired values, derived columns and warnings. No usable row is dropped for one signal's sake.

45,341,304 rows, 64 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Unique row ID. Hash of the source file name and the row's original text, plus a counter for identical rows. **Join key for every signal table.** Same on every rerun |
| `quarter` | int | 0 | Calendar quarter, 1–4 |
| `process_yymm` | string | <0.01 (1 rows) | Processing date as `YYMM` (`2503` = March 2025) [FECH] |
| `importer_city_code` | string | 6.74 | Importer's city, 5-digit DANE code; repaired where possible. Empty for all of 2012 [CUIDAIMP] |
| `customs_office` | string | 0 | Customs office, 2 digits; names in `code/lookups/customs_offices.csv` [ADUA] |
| `exporter_city` | string | 0.09 | Exporter's city, free text [CUIDAEXP] |
| `origin_country` | string | 0 | Country where the goods were made. Original code: DIAN codes until Dec 2024, ISO numeric from Jan 2025. Use `origin_country_iso3` [PAISGEN] |
| `economic_activity` | string | 94.42 | Importer's economic activity. Filled in only 11 scattered months, so mostly empty [ACTECON] |
| `shipped_from_country` | string | 0 | Country the goods were shipped from, original code [PAISPRO] |
| `customs_admin_code` | string | 0 | Customs administration office, 2 digits [CODADAD] |
| `purchase_country` | string | 0 | Country of the seller, original code [PAISCOM] |
| `customs_value_usd` | double | 0 | Value used as the basis for customs duties, USD [VADUA] |
| `dest_department` | string | 0.42 | Colombian department the goods go to, 2 digits [DEPTODES] |
| `value_adjustment_usd` | double | 0 | Adjustment to the declared value, USD [VRAJUS] |
| `transport_mode` | string | 0 | 1 sea, 2 rail, 3 road, 4 air, 5 mail, 7 fixed installations (pipeline/cable), 8 inland waterway, 9 other. Code 6 (about 1,500 rows) isn't in our code list [VIATRANS] |
| `vat_base_cop` | double | 0 | Amount VAT is calculated on, COP [BASEIVA] |
| `vessel_flag` | string | 0 | Flag of the transport vehicle, original code. Meaningful for sea only [BANDERA] |
| `other_charges_pct` | double | 0 | Rate for other charges, % [OTROSP] |
| `customs_regime` | string | 0 | Customs regime, e.g. `C100`. The first characters carry the meaning; see `code/lookups/regime_prefixes.csv`. `C2…` = from a free trade zone [REGIMEN] |
| `other_charges_base` | double | 0 | Amount other charges are calculated on [OTROSBASE] |
| `trade_agreement` | string | 85.48 | Trade agreement code claimed, 3 digits. Empty = no claim (`000` and `N/A` count as no claim) [ACUERDO] |
| `total_vat_and_other_cop` | double | 0 | Total VAT and other charges, COP [TOTALIVAYO] |
| `gross_weight_kg` | double | 0 | Weight with packaging, kg [PBK] |
| `insurance_usd` | double | 0 | Insurance, USD [SEGUROS] |
| `net_weight_kg` | double | 0 | Weight without packaging, kg [PNK] |
| `other_expenses_usd` | double | 0 | Other costs, USD [OTROSG]. CIF = FOB + freight + insurance + other expenses |
| `quantity` | double | 0 | Number of units, in `unit_code` [CANU]. Zero or rounded in some months of 2024–25 |
| `entry_place` | string | 0.26 | Place of entry as written [LUIN] |
| `unit_code` | string | 0 | Unit of `quantity` (`U`, `KG`, `M2`, `2U`, `M3`, `L`, …) [CODA] |
| `entry_place_code` | string | <0.01 (19 rows) | Place of entry code, e.g. `BOG` [CODLUIN] |
| `tariff_line` | string | 0 | Product code, 10 digits. Repaired for Jul 2023 and Aug 2024 [NABAN] |
| `importer_department` | string | 0.32 | Importer's department, 2 digits; filled from the city when missing [DEPIM] |
| `fob_usd` | double | 0 | Value before freight and insurance, USD [VAFODO] |
| `exporter_country` | string | 0.01 | Exporter's country, original code [COPAEX] |
| `freight_usd` | double | 0 | Freight, USD [FLETE] |
| `import_type` | string | 0 | Import type `1`–`9`, `99`; rare junk values become `other` [TIPOIM] |
| `cif_usd` | double | 0 | Value with freight and insurance, USD [VACID] |
| `tariff_rate_pct` | double | 0 | Tariff rate, % [PORARA] |
| `cif_cop` | double | 0 | CIF value in Colombian pesos [VACIP] |
| `tariff_duties_cop` | double | 0 | Tariff duties, COP. **February 2023 is rebuilt** as total VAT and other charges minus VAT [DEREL] |
| `vat_cop` | double | 0 | VAT on the import, COP [IMP1] |
| `importer_tax_id` | string | 24.31 | Importer's tax ID, leading zeros removed. Published only until Nov 2022. **About 3,800 rows in Jan–Jun 2017 still have extra zeros at the end; use `sector_inputs.importer_id`** [NIT] |
| `other_duties` | double | 0 | Duties other than the tariff [OTDER]. DANE doesn't state the unit |
| `tax_id_check_digit` | string | 24.31 | Check digit of the tax ID, until Nov 2022 [DIGV] |
| `importer_class` | string | <0.01 (27 rows) | `P` (probably private), `M` (mixed), `O` (official), or `1`, `2`, `3`; rare values become `other`. The meaning is inferred, not documented [CLASE] |
| `importer_name` | string | 24.31 | Importer's name, until Nov 2022 [RZIMPO] |
| `hs2` | string | 0 | First 2 digits of `tariff_line` (chapter) |
| `hs4` | string | 0 | First 4 digits |
| `hs6` | string | 0 | First 6 digits |
| `entry_place_name` | string | <0.01 (49 rows) | One clean name per `entry_place_code` |
| `origin_country_iso3` | string | <0.01 (484 rows) | Origin as an ISO3 country; `FZ` = Colombian free zone; empty = code not matched |
| `shipped_from_country_iso3` | string | <0.01 (1,316 rows) | Shipped-from country, same coding |
| `purchase_country_iso3` | string | <0.01 (576 rows) | Purchase country, same coding |
| `exporter_country_iso3` | string | 0.01 | Exporter's country, same coding |
| `vessel_flag_iso3` | string | 0.03 | Vessel flag, same coding. `000` becomes empty |
| `unit_value_usd_kg` | double | <0.01 (120 rows) | `cif_usd` ÷ `net_weight_kg`. Empty if the weight is zero |
| `net_gross_ratio` | double | <0.01 (119 rows) | `net_weight_kg` ÷ `gross_weight_kg` |
| `freight_share` | double | <0.01 (28 rows) | `freight_usd` ÷ `cif_usd` |
| `n_route_countries` | int | <0.01 (1,657 rows) | How many different countries among origin, shipped-from and purchase (1–3). Empty if any is unknown |
| `agreement_claimed` | boolean | 0 | True if `trade_agreement` is filled in |
| `dq_warnings` | array<string> | 0 | List of warnings on the row (see the table below) |
| `source_file` | string | 0 | Raw file the row came from |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## signal_eligibility

One row per row of `fact_imports`: can each signal use it, and if not, why. A **note** marks usable rows that need separate treatment. Join on `line_id`.

45,341,304 rows, 16 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key |
| `price_usable` | boolean | 0 | Price signal can use the row |
| `price_reason` | string | 85.72 | Why not: `cif_not_positive`, `weight_not_positive`, `net_above_gross`, `under_1kg` |
| `sector_firm_usable` | boolean | 0 | Firm version can use the row, by the shared cleaning only. `sector_inputs.firm_usable` also drops malformed IDs |
| `sector_firm_reason` | string | 75.69 | Why not: `no_importer_id` |
| `sector_city_usable` | boolean | 0 | City version can use the row |
| `sector_city_reason` | string | 93.26 | Why not: `no_importer_city` |
| `agreement_usable` | boolean | 0 | Trade agreement signal can use the row |
| `agreement_reason` | string | 14.49 | Why not: `no_claim`, `agreement_code_unclear`, `origin_unknown` |
| `routing_usable` | boolean | 0 | Routing signal can use the row |
| `routing_reason` | string | 100 | Why not: `country_unknown` |
| `price_notes` | array<string> | 0 | List: `colombian_or_free_zone_origin`, `one_kg_high_value`, `net_weight_estimated` |
| `agreement_notes` | array<string> | 0 | List: `colombian_or_free_zone_origin`, `venezuela_andean_transition`, `tariff_above_100` |
| `routing_notes` | array<string> | 0 | List: `colombian_or_free_zone`, `el_salvador_panama_exporter` |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## quarantine

The 32 rows no signal can use.

32 rows, 5 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `source_file` | string | 0 | Raw file |
| `reason` | string | 0 | `malformed_line` (28 rows) or `blank_row` (4 rows) |
| `raw_line` | string | 0 | Original text (for blank rows, the parsed columns as JSON) |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## qa_summary

One row per month: counts and checks from the cleaning run.

168 rows, 18 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `cif_usd` | double | 0 | Total CIF, USD |
| `distinct_ids` | bigint | 0 | Distinct `line_id` values (should equal `fact_rows`) |
| `duty_identity` | double | 0 | Share of rows where duties = rate × CIF, within 1% or 1,000 COP |
| `encoding` | string | 0 | Encoding of the raw file |
| `fact_rows` | bigint | 0 | Rows kept |
| `fx_median` | double | 0 | Median pesos per dollar (CIF COP ÷ CIF USD, rows over USD 100) |
| `n_cols` | bigint | 0 | Columns in the raw file (44, then 41) |
| `net_weight_kg` | double | 0 | Total net weight, kg |
| `quarantined` | bigint | 0 | Rows quarantined |
| `raw_lines` | bigint | 0 | Rows in the raw file (= kept + quarantined) |
| `seconds` | double | 0 | Processing time |
| `sep` | string | 0 | Separator in the raw file |
| `share_ch01_09` | double | 0 | Share of rows in chapters 01–09 (catches lost zeros) |
| `style_conflicts` | string | 0 | Columns with mixed number styles; empty = none |
| `tax_identity` | double | 0 | Share of rows where VAT + duties = total VAT and other charges |
| `warnings` | string | 0 | Count of each warning, as JSON text |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## routing_inputs

**Routing mismatch.** Every row with known origin, shipped-from and purchase countries.

45,339,647 rows, 18 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key to `fact_imports` |
| `hs2` | string | 0 | Product chapter |
| `hs4` | string | 0 | Product heading |
| `cif_usd` | double | 0 | CIF value, USD |
| `origin` | string | 0 | Origin, ISO3 (`FZ` = free zone) |
| `shipped_from` | string | 0 | Shipped-from country, ISO3 |
| `purchase` | string | 0 | Purchase country, ISO3 |
| `exporter` | string | 0.01 | Exporter's country, ISO3; can be empty |
| `n_route_countries` | int | 0 | Different countries among origin, shipped-from and purchase (1–3) |
| `route_group` | string | 0 | `free_zone_or_colombia` if origin or shipped-from is Colombia or a free zone; otherwise `foreign`. Score separately |
| `shipped_from_doubtful` | boolean | 0 | Shipped from El Salvador but exporter's city is in Panama. The cause is unknown |
| `transport_mode` | string | 0 | See `fact_imports` |
| `customs_office` | string | 0 | See `fact_imports` |
| `entry_type` | string | 0 | `land_border` (border office **and** road), `road_inland` (other road), `sea`, `air`, `other` |
| `vessel_flag` | string | 53.41 | Flag, ISO3, sea only. Empty if not sea, unknown or a free zone (about half of rows aren't sea) |
| `vessel_flag_reliable` | boolean | 0 | False if there is no flag or it's Colombia (11–29% of sea rows a year) |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## agreement_inputs

**Trade agreement origin.** Only rows that claim an agreement we can name, with a known origin. No membership dates: whether a claim is valid is scoring.

6,572,215 rows, 23 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key to `fact_imports` |
| `hs2` | string | 0 | Product chapter |
| `hs4` | string | 0 | Product heading |
| `hs6` | string | 0 | Product subheading |
| `tariff_line` | string | 0 | 10-digit product code |
| `cif_usd` | double | 0 | CIF value, USD |
| `cif_cop` | double | 0 | CIF value, COP |
| `agreement_code` | string | 0 | Claimed code |
| `agreement` | string | 0 | Name of the agreement; several codes can mean the same one |
| `origin` | string | 0 | Origin, ISO3 |
| `shipped_from` | string | <0.01 (54 rows) | Shipped-from country, ISO3 |
| `purchase` | string | <0.01 (137 rows) | Purchase country, ISO3 |
| `exporter` | string | <0.01 (187 rows) | Exporter's country, ISO3 |
| `customs_regime` | string | 0 | See `fact_imports` |
| `origin_group` | string | 0 | `colombia_or_free_zone` or `foreign`. Score separately |
| `venezuela_transition` | boolean | 0 | Venezuelan goods under the Andean code, 2012–13 |
| `tariff_rate_pct` | double | 0 | Tariff rate, % |
| `duties_cop` | double | 0 | Tariff duties, COP (February 2023 rebuilt) |
| `tariff_above_100` | boolean | 0 | Rate above 100%; leave out of usual rates |
| `duty_not_rate_x_cif` | boolean | 0 | Duties differ from rate × CIF by more than 1% and 1,000 COP |
| `duties_rebuilt` | boolean | 0 | True for the February 2023 rows |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## price_inputs

**Price anomaly.** Rows with a positive CIF and weight, net weight not above gross, and net weight of at least 1 kg.

38,866,911 rows, 27 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key to `fact_imports` |
| `tariff_line` | string | 0 | 10-digit product code |
| `hs2` | string | 0 | Product chapter |
| `hs4` | string | 0 | Product heading |
| `hs6` | string | 0 | Product subheading |
| `origin` | string | <0.01 (440 rows) | Origin, ISO3; can be empty |
| `origin_group` | string | 0 | `colombia_or_free_zone` or `foreign`. Score separately |
| `shipped_from_country_iso3` | string | <0.01 (1,259 rows) | Shipped-from country, ISO3 |
| `transport_mode` | string | 0 | See `fact_imports` |
| `customs_office` | string | 0 | See `fact_imports` |
| `cif_usd` | double | 0 | CIF value, USD |
| `fob_usd` | double | 0 | FOB value, USD |
| `freight_share` | double | 0 | Freight ÷ CIF |
| `net_weight_kg` | double | 0 | Net weight, kg |
| `net_gross_ratio` | double | 0 | Net ÷ gross weight |
| `unit_value_usd_kg` | double | 0 | **CIF USD per net kg, the price measure** |
| `quantity` | double | <0.01 (1,475 rows) | Units; emptied when zero |
| `unit_code` | string | 0 | Unit of `quantity` |
| `quantity_reliable` | boolean | 0 | False if quantity is zero or the month has rounded quantities (Mar–Apr 2024; Jan, Jul, Dec 2025) |
| `net_weight_estimated` | boolean | 0 | Net weight is exactly 90% of gross (32% of rows). Compare results with and without these |
| `one_kg_high_value` | boolean | 0 | Exactly 1 kg and over USD 10,000: likely a placeholder weight |
| `weight_not_meaningful` | boolean | 0 | Electricity (HS4 2716): price per kg means nothing |
| `fx_outlier` | boolean | 0 | See warnings below |
| `tariff_line_ambiguous` | boolean | 0 | See warnings below |
| `dup_line` | boolean | 0 | See warnings below |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## sector_inputs

**Sector–product mismatch.** Two versions are under discussion, so one table serves both; it doesn't choose between them.

45,269,057 rows, 20 columns.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key to `fact_imports` |
| `hs2` | string | 0 | Product chapter |
| `hs4` | string | 0 | Product heading |
| `hs6` | string | 0 | Product subheading |
| `tariff_line` | string | 0 | 10-digit product code |
| `cif_usd` | double | 0 | CIF value, USD |
| `importer_class` | string | <0.01 (26 rows) | See `fact_imports` |
| `importer_id` | string | 24.19 | Importer's tax ID, cleaned; until Nov 2022 |
| `importer_id_repaired` | boolean | 0 | Extra zeros were removed from the end (Jan–Jun 2017) |
| `firm_usable` | boolean | 0 | Firm version can use the row |
| `firm_reason` | string | 75.81 | Why not: `no_importer_id`, `importer_id_malformed` (over 10 digits) |
| `importer_city_code` | string | 6.6 | Importer's city, 5 digits; from 2013 |
| `importer_department` | string | 0.2 | Importer's department, 2 digits |
| `city_usable` | boolean | 0 | City version can use the row |
| `city_reason` | string | 93.4 | Why not: `no_importer_city` |
| `city_repaired` | boolean | 0 | City code was repaired |
| `city_department_mismatch` | boolean | 0 | City and department disagree |
| `tariff_line_ambiguous` | boolean | 0 | See warnings below |
| `year` | int | 0 | Year (folder) |
| `month` | int | 0 | Month (folder) |

## routing_scores

**Routing mismatch score.** One row per scored line: every `routing_inputs` row with `route_group = 'foreign'`, January 2013 to December 2025. Made by `code/scoring/routing-scoring.ipynb`; how the score works is in [`code/scoring/routing-methodology.md`](../scoring/routing-methodology.md).

Path: `s3a://colombia-import-fraud-data/scores/routing/routing_scores/year=…/month=…`. 41,591,049 rows, 25 columns. Missing % measured on 2026-12-03.

**Not in this table:** 2012 (it trains the 2013 models), and lines made in or shipped from Colombia or a Colombian free zone (`route_group = 'free_zone_or_colombia'`). For those, routing doesn't apply: a combined score should treat them as "no routing score", not as 0.

For a combined score, only `line_id`, `score` and `reason` are needed. The other columns are for the dashboard map and analysis.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key to `fact_imports` and every other table |
| `origin` | string | 0 | Origin, ISO3 |
| `shipped_from` | string | 0 | Shipped-from country, ISO3 |
| `purchase` | string | 0 | Purchase (seller's) country, ISO3 |
| `route_shape` | string | 0 | `direct` (all three the same), `distributor` (made elsewhere, bought and shipped from one country), `invoiced_elsewhere` (shipped from the origin, invoiced by a third country), `transit` (bought from the origin, shipped via another country), `triangle` (all three differ) |
| `n_route_countries` | int | 0 | Different countries among origin, shipped-from and purchase (1–3) |
| `hs2` | string | 0 | Product chapter |
| `hs4` | string | 0 | Product heading |
| `entry_type` | string | 0 | See `routing_inputs` |
| `customs_office` | string | 0 | Customs office, 2 digits (`code/lookups/customs_offices.csv`) |
| `dest_department` | string | 0.45 | Department the goods go to, 2 digits (`code/lookups/departments.csv`) |
| `cif_usd` | double | 0 | CIF value, USD |
| `sf_surprise` | double | 0 | How unexpected the shipped-from country is, given the rest of the line: −ln P from the year's shipped-from model. 0 = fully expected; each point ≈ 2.7 times less likely. Floor at P = 10⁻⁹ (20.7 points) |
| `pur_surprise` | double | 0 | Same for the purchase country, given the rest of the line **and** the shipped-from country |
| `route_surprise` | double | 0 | `sf_surprise + pur_surprise` = −ln P(whole route) |
| `b_invoice_risk` | boolean | 0 | Purchase country is on `code/lookups/invoicing_risk_jurisdictions.csv` (list in force that month) and differs from both origin and shipped-from |
| `b_contraband_product` | boolean | 0 | Chapter 22, 24 or 50–64, or heading 8471, 8517, 8518 or 8528 |
| `b_border` | boolean | 0 | Cleared at a border office: Arauca, Ipiales, Leticia, Maicao, Puerto Carreño, Inírida, Puerto Asís or Cúcuta |
| `b_origin_disguise` | boolean | 0 | Origin isn't China but shipped-from or purchase is, for chapters 50–64 or 72–73 |
| `boost_points` | double | 0 | Points added for the boosts that apply: invoice risk 3, origin disguise 2, contraband product 1, border 1 |
| `adjusted_surprise` | double | 0 | `route_surprise + boost_points` |
| `score` | double | 0 | **The routing score, 0–1.** 0 at 4 adjusted points or less, rising in a straight line to 0.5 at 10 and 1 at 16 or more. Same scale every month. 0 = checked, looks normal; 0.5 or more = worth a look (about 1.5% of lines) |
| `reason` | string | 86.52 (score is 0) | Why the line scored: route shape and countries, which side is unusual (a part counts from 4 points), and the boosts. Empty when `score` is 0 |
| `year`, `month` | int | 0 | From the folders |

The same folder also holds `routing_surprise` (the same rows before the boosts and score; the models' raw output) and `models/year=…/` (the two fitted models and their input pipelines for each scored year, so a month can be re-scored or replayed).

## agreement_scores

**Trade agreement origin score.** One row per scored claim: every `agreement_inputs` row with `origin_group = 'foreign'`, January 2013 to December 2025. Made by `code/scoring/agreement-scoring.ipynb`; how the score works is in [`code/scoring/agreement-methodology.md`](../scoring/agreement-methodology.md).

Path: `s3a://colombia-import-fraud-data/scores/agreement/agreement_scores/year=…/month=…`. 6,162,838 rows, 31 columns. Missing % measured on 2026-12-03.

**Not in this table:** 2012 (history only), lines with no claim, and claims whose origin is Colombia or a Colombian free zone (`origin_group = 'colombia_or_free_zone'`). For those, the signal doesn't apply: a combined score should treat them as "no agreement score", not as 0.

For a combined score, only `line_id`, `score` and `reason` are needed. **Overlap with routing:** `check2_shipped_outside` and the routing score can fire on the same route, so a combined score should count that fact once.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key to `fact_imports` and every other table |
| `agreement` | string | 0 | Name of the claimed agreement |
| `agreement_code` | string | 0 | Claimed code (DIAN `ACUERDO`) |
| `origin` | string | 0 | Origin, ISO3 |
| `shipped_from` | string | <0.01 (52 rows) | Shipped-from country, ISO3 |
| `purchase` | string | <0.01 | Purchase (seller's) country, ISO3 |
| `hs2`, `hs4`, `hs6` | string | 0 | Product chapter, heading, subheading |
| `customs_office` | string | 0 | Customs office, 2 digits (`code/lookups/customs_offices.csv`) |
| `cif_usd` | double | 0 | CIF value, USD |
| `origin_status` | string | 0 | Origin against the claimed agreement **in that month** (`code/lookups/agreement_member_dates.csv`): `member`, `transition` (known changeover: UK under the EU code Jan 2021–Jun 2022, Venezuela under the Andean code 2012–13), `grace` (within 3 months of joining or leaving), `outside` |
| `shipped_from_status` | string | 0 | Same for the shipped-from country, plus `colombia` (Colombia or a free zone) and `unknown` (missing) |
| `invoiced_outside` | boolean | 0 | The purchase country is outside the agreement. Usually allowed (third-country invoicing); **not scored**, for analysis |
| `check1_membership` | double | 0 | Check 1: 0 member, 0.2 transition, 0.3 grace, 1 outside |
| `check2_shipped_outside` | double | 0 | Check 2: origin is a member but shipped from outside the agreement. 1 on a rare path, 0.5 on a common one (`path_share_12m` ≥ 5% with 20+ claims), else 0 |
| `check3_unlikely_origin` | double | 0 | Check 3 from `origin_surprise`: 0 at 1 point or less, rising in a straight line to 0.5 at 2 and 1 at 3 or more |
| `origin_surprise` | double | 0 | How much less likely the declared origin is for this shipment than for an average one: ln(origin's share in training ÷ P(origin \| shipment)), floored at 0. P is from the year's origin model (logistic regression on product, customs office, transport mode, vessel flag, chapter × office, value, weight; trained on the 3 years before; the 40 biggest origins by name, the rest as one "other" class). 0 = at least as likely as usual; each point ≈ 2.7 times less likely |
| `n_origin_hs6_36m` | bigint | 0 | Import lines (all, claimed or not) of this HS6 from this origin in the 36 months before (fewer in 2013–14: the data start in 2012). Context for the reason text; not part of the score |
| `n_origin_hs4_36m` | bigint | 0 | Same for the HS4 heading |
| `path_share_12m` | double | 0.06 | Share of this origin's claims under this agreement in the 12 months before that used this shipped-from country. Empty if there were none |
| `suspicion` | double | 0 | 1 − (1 − check 1)(1 − check 2)(1 − check 3) |
| `rate_paid` | double | 0 | Tariff rate paid on the line, % |
| `usual_rate` | double | 0 | Median rate paid on the same product in the 12 months before by foreign lines with no claim, % |
| `usual_rate_level` | string | 0 | Product level of `usual_rate`: `hs6`, `hs4`, `hs2` (20+ lines), or `…_few` (fewer lines, the only one available) |
| `points_saved` | double | 0 | max(0, `usual_rate` − `rate_paid`) |
| `duty_weight` | double | 0 | `points_saved` ÷ 10, capped at 1 (0.5 if no usual rate) |
| `duty_saved_usd` | double | 0 | `points_saved` × `cif_usd` ÷ 100: estimated duty saved by the claim. Use it to rank flagged claims by money at stake |
| `score` | double | 0 | **The agreement score, 0–1** = `suspicion` × `duty_weight`. 0 = checked, looks normal (or saves nothing); 0.5 or more = worth a look (2.0% of claims) |
| `reason` | string | 94.97 (score is 0) | Why the claim scored: which checks fired, and the duty saved. Empty when `score` is 0 |
| `year`, `month` | int | 0 | From the folders |

The same folder also holds `models/year=…/origin/` (each year's fitted origin model, input pipeline and class shares in `class_share`, so a month can be re-scored) and `history/` (`origin_hs6`, `rates_hs6`, `claim_paths`): the monthly counts the windows are built from, by `year=…`.

## price_scores

**Price anomaly score.** One row per `price_inputs` line, January 2013 to December 2025, scored or not. Made by `code/scoring/price-scoring.ipynb`, which also explains the method (from `code/eda/price-anomaly-eda.ipynb`). Each line's log price per kg is compared with what the same product from the same origin group cost the year before, adjusted for shipment size and for how the product's market moved this year.

Path: `s3a://colombia-import-fraud-data/scores/price/price_scores/year=…/month=…`. 36,297,576 rows, 30 columns. Missing % worked out from the full run's yearly summary (`outputs/price_scores_by_year.csv`), 2026-12-05.

**Not in this table:** 2012, which serves only as the 2013 baseline. **Unscored lines are in the table** with `scorable` false, an `unscored_reason` and no score (3.8% of lines). A combined score should treat them as "no price score", not as 0. Both origin groups are scored, each against its own baselines.

For a combined score, only `line_id`, `score` and `reason` are needed. To rank the price watchlist, use `value_gap_usd` and `direction`, leaving out `extreme_ratio` lines. To leave government purchases off the watchlist, use `official_importer`.

| Column | Type | Missing % | Meaning |
|---|---|---|---|
| `line_id` | bigint | 0 | Join key to `fact_imports` and every other table |
| `origin_group` | string | 0 | `colombia_or_free_zone` or `foreign`; baselines are kept apart |
| `origin` | string | <0.01 | Origin, ISO3 |
| `tariff_line` | string | 0 | 10-digit product code |
| `hs4` | string | 0 | Product heading |
| `cif_usd` | double | 0 | CIF value, USD |
| `net_weight_kg` | double | 0 | Net weight, kg |
| `unit_value_usd_kg` | double | 0 | Declared CIF USD per net kg |
| `net_weight_estimated` | boolean | 0 | Net weight is exactly 90% of gross (see `price_inputs`) |
| `scorable` | boolean | 0 | The line got a score |
| `unscored_reason` | string | 96.23 (scored) | Why not: `electricity` (HS4 2716), `placeholder_weight` (1 kg, over USD 10,000), `duplicate`, `fx_outlier`, `fuel` (crude, fuel oils and gas: 2709, 271012, 2710191, 2710192, 2711; lubricants are scored), `no_baseline` (no product level had 500+ lines last year) |
| `level` | string | 3.77 (unscored) | Product level of the baseline: `tariff_line`, `hs6` or `hs4`, the most specific with 500+ lines last year in the same origin group |
| `baseline_code` | string | 3.77 | The code at that level |
| `baseline_lines` | bigint | 3.77 | Lines in that baseline last year |
| `size_slope` | double | 3.77 | The group's size slope: change in log10 price per log10 kg (−1 to 0) |
| `spread` | double | 3.77 | Robust spread of last year's log10 prices around the size-adjusted median (1.4826 × MAD) |
| `spread_at_floor` | boolean | 3.77 | `spread` was at or below the 0.05 floor (very uniform prices) |
| `market_shift` | double | 3.77 | How much this year's prices for the group moved from last year's, as a ratio (1.6 = 60% higher), shrunk for small groups and kept within 0.4–2.5. Already part of `expected_usd_kg` |
| `expected_usd_kg` | double | 3.77 | Expected USD per kg for this product, origin group and shipment size |
| `z` | double | 3.77 | (log10 declared − log10 expected) ÷ max(`spread`, 0.05) |
| `score` | double | 3.77 | **The price score, 0–1.** 0 at \|z\| ≤ 2, rising in a straight line to 0.5 at 4 and 1 at 6 or more; halved for `hs4`-level lines. 0 = checked, looks normal; 0.5 or more = worth a look (0.74% of scored lines) |
| `direction` | string | 3.77 | `cheap` (possible under-invoicing) or `expensive` (possible over-invoicing, or a data error) |
| `price_ratio` | double | 3.77 | Declared ÷ expected price per kg |
| `expected_cif_usd` | double | 3.77 | `expected_usd_kg` × `net_weight_kg` |
| `value_gap_usd` | double | 3.77 | `cif_usd` − `expected_cif_usd`; negative = declared below expected. Value at stake if the baseline is right, not an estimate of fraud |
| `extreme_ratio` | boolean | 3.77 | Price 100× or more above or below expected (12.6% of lines scoring 0.5 or more). Usually a data error, software or licences on a physical item, or a product unlike the rest of its code; leave out of dollar totals |
| `official_importer` | boolean | 0 | `fact_imports.importer_class` is `O` or `3` (official; meaning inferred). Misses some government buyers (Policía Nacional, Fiscalía General). Doesn't change the score |
| `reason` | string | 92.09 (score is 0 or unscored) | Why the line scored: declared vs expected price, baseline used, fold difference, z, value gap, and notes (extreme ratio, HS4 halving, market move, official importer, uniform prices, estimated weight). Empty when `score` is 0 |
| `year`, `month` | int | 0 | From the folders |

## Warnings in `dq_warnings`

Nothing is dropped because of a warning.

| Warning | Meaning |
|---|---|
| `unparsed_number` | A number could not be read |
| `tariff_line_bad` | Product code isn't 10 digits |
| `tariff_line_repaired` | August 2024 code repaired |
| `tariff_line_ambiguous` | August 2024 code is real either way; kept as written |
| `duties_rebuilt` | February 2023 duties rebuilt |
| `city_repaired` | City code rebuilt from the department |
| `city_invalid` | City code not recognized, so emptied |
| `department_invalid` | Department code not recognized, so emptied unless the city gave it |
| `department_from_city` | Department filled in from the city |
| `city_department_mismatch` | City and department disagree |
| `unmapped_country` | Origin, shipped-from, purchase or exporter country code not matched |
| `agreement_code_unclear` | Claimed code we can't name |
| `weight_not_positive` | Net or gross weight is zero or less |
| `net_above_gross` | Net weight above gross by more than 0.1% |
| `cif_not_positive` | CIF is zero or less |
| `fob_above_cif` | FOB above CIF |
| `tariff_above_100` | Tariff rate above 100% |
| `quantity_zero` | Quantity is zero or less |
| `net_weight_estimated` | Net weight is exactly 90% of gross, so probably estimated |
| `fx_outlier` | Exchange rate more than 25% from the month's median |
| `cif_parts_mismatch` | CIF isn't FOB + freight + insurance + other expenses, within 1% |
| `date_mismatch` | Processing date doesn't match the file's month |
| `dup_line` | Exact duplicate of another row (every copy but one is marked) |

## Example: score routing with the shared data

```python
r = spark.read.parquet("s3a://colombia-import-fraud-data/routing_inputs")
f = spark.read.parquet("s3a://colombia-import-fraud-data/fact_imports").select("line_id", "importer_department")
r.join(f, "line_id")
```
