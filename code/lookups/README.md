# Lookup tables

| File | What it is | Source |
|---|---|---|
| `iso_countries.csv` | ISO 3166-1 countries: name, alpha-2, alpha-3, 3-digit numeric (249 rows) | https://www.iban.com/country-codes, fetched 2026-11-23 |
| `dian_to_iso_countries.csv` | DIAN's own country codes (used in the import files before the switch to ISO/M49) mapped to ISO | DIAN code list: Gerencie.com PDF "Códigos Países" (https://www.gerencie.com/wp-content/uploads/codigos-paises-dian.pdf), fetched 2026-11-23, 231 codes. The DIAN → ISO mapping was done by hand from the Spanish names |
| `hs2_chapters.csv` | Short English names of the Harmonized System chapters (2-digit product codes): 01–97 (77 is reserved) plus 98–99 | Written from the standard HS chapter titles, shortened for chart labels |
| `departments.csv` | Colombia's 33 first-level divisions (32 departments + Bogotá D.C.) by 2-digit DANE DIVIPOLA code | Written from DANE's DIVIPOLA department list |
| `acuerdo_codes_dian_2008.csv` | DIAN trade agreement codes (`ACUERDO`, box 67 of import declaration form 500) as of 2008, with partner countries (ISO alpha-3, `;`-separated) | DIAN, *Declaración de Importación: instrucciones de diligenciamiento* (2008), box 67: https://www.dian.gov.co/atencionciudadano/formulariosinstructivos/Formularios/2008/Cartilla_importacion_2008.pdf. Partner countries were added from the agreement names. **Predates** the agreements of 2009+ (USA, EU, Canada, EFTA, Korea, ...). DIAN's 2012 booklet (Tabla No. 8) repeats the same list and notes that the codes are internal to the customs IT system, so newer codes have to be inferred from the data |
| `transport_modes.csv` | Transport mode codes (`VIATRANS`, box 54 of form 500) | Same DIAN 2008 booklet, box 54 |
| `customs_offices.csv` | Customs office codes (`ADUA`): DIAN *Direcciones Seccionales* | DIAN, *Cartilla de diligenciamiento Declaración de Importación 2012*, Tabla No. 1 (source note in the table: "DIAN 2008"); copy found at https://www.col-rice.org/Docs/DIAN_Declaracion_de_Importacion.pdf |
| `agreement_members.csv` | Each trade agreement (as identified in section 5.6 of the trade agreement notebook): its DIAN `ACUERDO` codes and its member countries (ISO numeric, `;`-separated) | Codes: DIAN 2008/2012 booklets plus the data-driven decoding (first year + origin countries). Members: the agreements' official membership (EU-27 + UK, CARICOM 15, EFTA 4, Mercosur 4, ...). Membership is listed **without dates** (EDA scope); see the `note` column |
| `regime_prefixes.csv` | What the leading characters of a customs regime / modality code (`REGIMEN`, e.g. `C100`) mean | Same 2012 booklet, Tabla No. 7 (summarized and translated) |

## Notes on `dian_to_iso_countries.csv`
- **Checked against an official DIAN source:** the 226 country codes in Tabla No. 5 of DIAN's 2012 import declaration booklet match this file's codes and names exactly, apart from accents. The last five codes (880–897) weren't extracted from the booklet, so they weren't compared.
- `iso_numeric` is a 3-digit string; keep it as text so leading zeros survive.
- Two DIAN codes point to countries that no longer exist in ISO 3166-1. They get the old, withdrawn ISO numeric code and an empty `iso_name`:
  - 047 Antillas Holandesas → `ANT` / 530
  - 885 Yugoslavia → `YUG` / 891
- 897 "Zona Neutral Palestina" is mapped to Palestine (`PSE` / 275). This mapping is unconfirmed.
- The PDF list is older. It has no entries for Serbia, Montenegro, South Sudan, Curaçao, Sint Maarten or Bonaire, so DIAN codes for those may show up in the data without a match. The baseline EDA (section 5) checks which country codes in the data aren't matched.
- DANE says the trade data switched to the UN M49 standard (whose numeric codes match ISO 3166-1 numeric) starting with January 2025 data (Resolución DANE 2386 de 2023). Section 5 checks this against the data.

## Lookups added for the cleaning notebook (`code/cleaning/data-cleaning.ipynb`)

All five were built from the import data itself on 2026-11-29, so treat them as inferred, not official.

| File | What it is | How it was built |
|---|---|---|
| `free_zone_codes.csv` | Codes in the country columns that mean a Colombian free zone | 9xx codes where at least 70% of rows use regime `C2xx` (and at least 10 rows; 997–999 left out), plus 130, 631 and 633, whose exporter cities are Colombian and whose regimes are free-zone or processing ones |
| `dian_country_additions.csv` | DIAN codes missing from the 2012 DIAN list | From exporter cities: 200 is mostly Curaçao, 688 and 729 look like Serbia (729 is the least certain) |
| `city_codes.csv` | Importer city codes | Codes with at least 20 rows in 2013–2020 whose first two digits match the importer's department |
| `entry_places.csv` | One name per place-of-entry code | Most common name per code, uppercase and without accents, for codes with at least 20 rows |
| `tariff_lines_2022_2025.csv` | 10-digit tariff lines in use | All lines in 2022–2025 except August 2024, whose codes are partly corrupted. Used to repair that month |
