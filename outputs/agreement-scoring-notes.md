# Trade agreement scoring: run notes (2026-12-03)

How the score works and the results: `code/scoring/agreement-methodology.md`. Plan: `outputs/agreement-scoring-plan.md`.

## What ran

| Run | Where | Result |
|---|---|---|
| Test, Jan–Feb 2020 + planted fakes | Cluster (an earlier copy ran on the master alone) | 81,062 claims, all checks pass, 2.6% score 0.5 or more. Nothing written to the bucket |
| Full, 2013–2016 | Cluster | 5 min |
| Full, 2017–2020 | Cluster | 5 min |
| Full, 2021–2025 | Cluster | 6 min |
| Final pass, all years (checks + summary) | Cluster | 6,162,838 claims, 156 months, counts match, no empty scores |
| Rerun of all years with check 3 at 36 months (+ final pass) | Cluster | 21 min; same checks pass; 1.9% score 0.5 or more |
| Origin-model test (MLlib logistic regression vs counting for check 3) | Cluster | 2 min; results `outputs/agreement_origin_model_test_results.csv` |
| Random forest test (same features) | Cluster | 8 min; worse than the logistic regression on every measure |
| Full run, check 3 = logistic regression trained on the previous 3 years | Cluster | 18:38–19:44 UTC; 1.8% score 0.5 or more, but small origins over-flagged (2.8% of claims, 30% of flags) |
| Test of the size-adjusted surprise, Jan–Feb 2020 + fakes | Cluster | relabel fakes caught 28% → 51% (posing as US goods 11% → 53%); real claims 1.7%; `outputs/agreement_sample_surprise_adjustment.csv` |
| **Final: full rerun with the size-adjusted surprise** (+ final pass) | Cluster | 21:46–22:49 UTC; 6,162,838 claims, all checks pass; 2.0% score 0.5 or more; small origins 8% of flags |

Executed notebooks: `code/scoring/runs/agreement-*.ipynb`.

## Written to the team bucket

`s3a://colombia-import-fraud-data/scores/agreement/`:
- `agreement_scores/year=…/month=…`
- `models/year=…/origin/` (`model`, `prep`, `class_share`)
- `history/` (`origin_hs6`, `rates_hs6`, `claim_paths`)

Nothing else was written.

## Problems hit

- **Python versions differ between the master and the workers** (3.11 vs 3.14). Anything that runs Python on the workers fails. Building small tables from Python lists did that, so the notebook now builds them inside Spark. The routing notebook never needed this.
- **The first full run was started on the master alone by mistake**, before the cluster was up, and stopped after 5 minutes.
- **The first model version over-flagged small origins** (Luxembourg, Paraguay, El Salvador ~60% of claims): −ln P includes how rare the origin is. Fixed by comparing with the origin's training share.
- **The lab timer ran short during the final rerun**; the user restarted it mid-run without interrupting anything.

## Open questions

1. **Check 3 and bulk or one-off goods:** DONE. Check 3 now looks back 36 months (user's decision); rerun 17:04–17:25 UTC overwrote `agreement_scores`. Share scoring 0.5 or more: 2.9% → 1.9%.
2. **Colombian and free-zone origin claims:** ANSWERED (read-only breakdown on the cluster, 2026-12-03). 138,983 claims in 2013–2025 (159,620 with 2012), all under the Andean code at 0%. 92% are vehicles and parts leaving the assembly program (regimes C46/C48; GM Colmotores, SOFASA-Renault, Hino, Superpolo, parts makers; 90% HS chapter 87), 7% leave a free zone (C20). Only 338 are ordinary imports (C10), USD 0.9M. Left unscored; explained in the methodology's Limits.
3. **Combined score:** check 2 and routing can fire on the same route; count it once.
4. **Bolivian soy** (2,325 flagged claims, about USD 327M saved; flagged by check 2) is the strongest lead. It might be worth a slide.
