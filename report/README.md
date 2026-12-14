# Report

A Quarto manuscript. `index.qmd` holds the title, authors and abstract, and pulls in one file per section from `sections/`. Each section starts with a hidden TODO note listing what to cover and where the material is. Delete the note once the section is written.

## Who writes what

A suggested split, based on who built each signal. Change it as needed.

| Person | Own signal | Shared sections |
|---|---|---|
| Ari | `_methods-city-product.qmd` | `_introduction.qmd`, `_background.qmd`, `_conclusion.qmd` |
| Fareeza | `_methods-routing.qmd`, `_methods-agreement.qmd` | `_methods-overview.qmd`, `_methods-combined.qmd`, `_results.qmd` |
| Pavlos | `_methods-price.qmd` | `_data.qmd`, `_dashboard.qmd`, `_discussion.qmd`, `_appendix.qmd` |
| Everyone | Own part of `_eda.qmd` and `_validation.qmd` | `_contributions.qmd`, abstract in `index.qmd` |

## Manuscript structure

The manuscript now groups the existing drafts into Introduction, Data and Methods, Results, Future Work / Next Steps, Data and Code Availability, References, and Appendix.
Background is nested under Introduction, and exploratory analysis is part of Data and Methods.
The evaluation summaries in `_validation.qmd` and the dashboard are under Results.
Detailed evaluation tables and checks are in `_validation-details.qmd` in the appendix.
Discussion and conclusion are under Future Work / Next Steps.
`_contributions.qmd` is retained but not included in the manuscript.

This reorganization preserves the existing prose. Before finalizing:

- Update the introduction's roadmap to describe the new grouping.
- Review repetition between the introduction, background, discussion, and conclusion after Results is drafted.
- Add access instructions for processed data and scoring outputs in `_availability.qmd`.
- Complete the remaining Results, routing/agreement EDA and evaluation, and abstract drafts.

## Preview

Install [Quarto](https://quarto.org/docs/get-started/), then run this from the project folder:

```bash
uv run quarto preview report
```

Without uv, use `quarto preview report` in any Python environment that has `jupyter` and `pandas`. You don't need Spark or AWS.

## Working together

1. Pull `main`, then make a branch for your section: `git switch -c report-data`.
2. Write one sentence per line. Changes are easier to review and conflicts are rarer.
3. Open a small pull request into `main`.

The rendered site (`_manuscript/`) is ignored by git, so it never causes conflicts.

## Adding things

- **Citation:** add the BibTeX entry to `references.bib`, then write `[@key]`.
- **Cross-reference:** `@sec-results`, `@tbl-flagged-by-year`, `@eq-combined`.
- **Numbers from a results file:** copy the example in `sections/_results.qmd`. Paths start from `report/`, so use `../outputs/...`.
- **Figure from a notebook:** embed the cell by its ID, with no need to rerun it. The ID is the cell's `"id"` in the `.ipynb` file.

  ```
  {{< embed ../code/eda/price-anomaly-eda.ipynb#b8c89cb9 >}}
  ```

## Publish to GitHub Pages

Do this once the report is finished. **The site is public, even if the repository is private.**

1. Check that GitHub Pages is available: the repository must be public, or its owner must have a paid plan such as GitHub Pro.
2. Pull the final `main`, then run this from the project folder:

   ```bash
   uv run quarto publish gh-pages report
   ```

   The first time, it asks you to confirm creating a `gh-pages` branch. It then renders the report and pushes the result there. `main` isn't touched.
3. If the site doesn't appear, go to **Settings > Pages** and choose **Deploy from a branch**, `gh-pages`, `/ (root)`.

The address will be <https://arigelbard.github.io/dsan6000-project/>. Run the same command again to update it.
