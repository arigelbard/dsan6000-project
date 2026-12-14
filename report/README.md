# Report

A Quarto manuscript. `index.qmd` holds the title, authors and abstract, and pulls in one file per section from `sections/`.

## Preview

Install [Quarto](https://quarto.org/docs/get-started/), then run this from the project folder:

```bash
uv run quarto preview report
```

Without uv, use `quarto preview report` in any Python environment that has `jupyter`, `pandas` and `matplotlib`. You don't need Spark or AWS.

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
