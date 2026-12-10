# Brief: L-STATS-FIX3: review follow-ups from PR #41
**Wave:** W7a · **Provider/model:** Claude Sonnet 5.5 (main sub) · **Role card:** `docs/workflow/roles/stats-engineer.md` ·
**Branch:** `lane/L-STATS-FIX3-followups` · **Ports:** API 8025, Vite 5195 · Read `briefs/W7-COMMON.md` first.
**Budget is tight:** small seeded sims (R ≤ 1000 for development; the harness `--full` once at the end).

## Goal
The independent Opus review of PR #41 (in the BOARD Handoff Log after L-STATS-FIX2) approved the PR but found two
claims weaker than stated, plus open CCRs #26 and #27. Close them.

## You own (edit only these)
- `backend/app/services/{inference,hypothesis,did,timeseries,kpi_stats}.py` and the matching router handlers
- their tests, plus `backend/app/validation/**` (new checks, labels, `KNOWN_FAILING`, `--full` results; commit both JSON files)
- CCR #26 label files: `frontend/src/components/StatLab/{HypothesisModule.tsx,vocabulary.ts}` (labels and strings
  only), `docs/validation/README.md`, `docs/contracts/API.md` §6 `welch_bca` wording (pre-authorized: wording only,
  no field or enum changes), and API.md Wave 6 pin 3 DiD wording if item 2 changes the numbers
- mock values (`frontend/src/mocks/*.json`, values only)

## Deliverables (one commit each, with a test asserting the number)
1. **STL level-shift power on trending series.** The step-vs-line margin (`timeseries.py` ~432–445) is not nested.
   Detection of a 1.5 SD step on a 2 SD trend fell from 70.7% to 57.3% (3 SD on 4 SD: 87.3% → 79.3%). Replace it with
   a nested test: line + step vs line (F-test or BIC), or CUSUM on the detrended series. Targets:
   - no-break trend false alarms ≤ 6%;
   - step-on-trend detection ≥ the old rule (≥ 70% / ≥ 87% in those two scenarios);
   - flat-series detection no worse than now.

   Add step-on-trend detection checks to the harness.
2. **DiD with AR(1) weeks.** `did-null-ar1-fpr` passes only within the simulation-error allowance (6.45%; 6.9% at
   20k replicates). Try reducing the t df for the estimated rho (e.g. an effective-G df). If that brings FPR ≤ 6%
   without dropping the φ = 0 rows out of band, ship it. Otherwise, relabel the check honestly as "improved, target
   not met" in the harness, results and Methods page, and say in the API.md prose that the widening is partial
   (G < 12 gets no correction: 15.9% at 4 + 4, φ 0.5).
3. **Welch with unbalanced skewed groups.** FPR is 9.4% at lognormal 40/400 and 11.8% at Pareto 50/1000. Add
   harness rows for unbalanced groups. Add a caution to the interpretation prose when the groups are very unequal
   and skewed (an existing caveat field, no new schema field); a skewness-corrected t (e.g. Johnson/Hall) is welcome
   if it fixes size. Soften the docstrings to "with similar group sizes". Rows that still fail stay strict xfails
   and are disclosed.
4. **CCR #26:** replace the stale "BCa" labels with "Welch t (cluster-robust t when clustered)"; the histogram is a
   plain (cluster) bootstrap. Locations are listed in BOARD CCR #26.
5. **CCR #27:** move the AOV KPI tile in `kpi_stats.py` (~309) off `bca_mean_difference` and onto the Welch /
   cluster-robust t. Report any card number that moves.
6. **Nits:**
   - silence or guard the overflow RuntimeWarning in `_clustered_variance` (inference.py ~534);
   - make sure the `git_sha` in the results JSON comes from a committed tree.

## Definition of done
- [ ] Everything in W7-COMMON's DoD; `verify-traps` green (T1–T6 unchanged, else stop and add a CCR)
- [ ] `--full` rerun committed; no previously passing row regresses; new rows pass or are strict xfails explained in the handoff
- [ ] `stats-verifier` re-derives items 1–3; handoff lists every changed card number (before → after)
