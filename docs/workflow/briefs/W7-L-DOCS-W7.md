# Brief: L-DOCS-W7: release docs and screenshots
**Wave:** W7b · **Provider/model:** Claude Sonnet 5.5 · **Branch:** `lane/L-DOCS-W7-release` · **Ports:** API 8031, Vite 5198 ·
Read `briefs/W7-COMMON.md` first.

## Goal
Make the repo ready to share. The README should impress in 30 seconds and be accurate to the number. Methodology and
architecture should match what W5–W7 actually shipped. The live demo link will come from L-DEPLOY (HF Space): leave
`<!-- DEMO_URL -->` placeholders that the orchestrator fills in.

## You own
- `README.md`, `docs/methodology.md`, `docs/architecture.md`, `docs/img/**` (new `w7-*` screenshots; delete
  screenshots nothing references)
- CCR #28 (accepted): UI strings in `frontend/src/explain/concepts.ts` (~134) and
  `frontend/src/components/StatLab/StatLabWorkbench.tsx` (~48): mean comparisons show t intervals, medians keep
  bootstrap ranges. Contract wording in `docs/contracts/API.md` (~90) and the `Changepoint.magnitude`
  **description only** in `backend/app/schemas.py`: for a step on a trend, `magnitude` is the step net of the slope.
  Regenerate `types.ts` if the OpenAPI text changes. Wording only, no shape change.
- `docs/validation/README.md`: wording only, if the methodology cross-links need it

## Deliverables
1. **README:**
   - a tight hero: what it is, a one-line demo link placeholder, one hero GIF or screenshot;
   - the trap table re-verified against the live API on master (numbers must match, including the CCR #25 change:
     Stat Lab Q3 vs Q2 AOV now reads inconclusive);
   - a feature tour: Traditional ↔ Lens, Explore / What changed, Event Impact, Stat Lab, SQL Workbench, CSV upload,
     Methods / validation page with its pass/borderline/fail counts;
   - quick start (local dev, plus a link to `docs/deploy.md` for Docker), tech stack, how it was built (multi-agent
     lanes, a short paragraph linking `docs/workflow/`), honest limitations (validation strict xfails, DiD AR(1)
     "improved, target not met", STL AR(1)+trend 24% FA, SQL sandbox residual risks).
2. **`docs/methodology.md`:** one section per method as shipped:
   - Welch / cluster-robust t replacing BCa for means;
   - Wilson / Newcombe;
   - penalized-REML tau EB shrinkage;
   - Kitagawa;
   - DiD with Welch–Satterthwaite / G−2 df below 12 weeks and the AR(1) widening;
   - STL + CUSUM with the nested line+step test;
   - sup-t Explore scan, BH-FDR, economics floor.

   Each section links its validation rows.
3. **`docs/architecture.md`:**
   - current diagram (Mermaid): DuckDB, FastAPI routers and services, the SQL worker sandbox, React views;
   - the single-image deploy shape.
4. **Screenshots:** fresh 1440 px captures of every main view on master data, in Traditional and Lens, for the README.
   Use the e2e Playwright install via a small script on your ports. Keep the PNGs small (< 300 KB each, crop or
   quantize).

## Sequencing
L-STATS-FIX3 (PR #42) is about to merge. Before the final number check and screenshots, merge origin/master so the
README matches the shipped methods.

## Definition of done
- [ ] W7-COMMON DoD (backend tests only need to pass if you touched `schemas.py`; frontend lint/build/e2e for the string edits)
- [ ] Every number in the README checked against the live API on master; note in the handoff how you checked
- [ ] `cross-reviewer` pass; no broken relative links (`docs/**`, images)
