# Brief: L-DATA — NovaCart star schema, views, deterministic generator
**Wave:** W1 · **Provider/model:** Gemini 4 Neon (Antigravity) · **Role card:** `roles/data-engineer.md` · **Branch:** `lane/L-DATA-novacart`

## Goal
The data that makes the whole demo work: realistic, deterministic, and carrying the 6 planted statistical stories.

## You own
`sql/**`, `backend/app/db/**`

## Inputs
`docs/contracts/DATA_SPEC.md` (the spec) · `backend/tests/test_traps.py` (the acceptance tests; don't edit them)

## Deliverables
1. `sql/01_schema.sql`, `sql/02_semantic_views.sql` per DATA_SPEC.
2. `backend/app/db/seed_novacart.py` exposing `build(path: Path) -> dict[str, float]` (returns the measured trap stats) and a `__main__` that writes `backend/data/novacart.duckdb`.
3. `backend/app/db/database.py`: `get_conn(dataset="novacart", read_only=True)` and `load_csv(path, table)`.

## Definition of done
- [ ] `uv run pytest -q -m traps -rs` → all green, **none skipped** (run `playbooks/verify-traps.md`)
- [ ] The seed run takes < 20 s and is deterministic
- [ ] Handoff includes the measured value for each trap

## Hints
Tune the traps in order T2 → T1 → T3 → T4 → T5 → T6 (see the DATA_SPEC note). T3 needs a campaign with
~18 sessions and ~5 conversions; the pooled rate is ~12.5%.
Not every session in a paid, email or referral channel needs a `campaign_id`: keep campaign sizes bounded,
or low-converting channels (Paid Social after T2) make their campaigns significant and break T3.
T6 is checked on the residuals of a non-robust STL.
Read DATA_SPEC "Columns the acceptance tests read" and "How the tests read the table" before designing views.
The tests also check the DATA_SPEC dataset sizes (±5%).
- T3: keep campaigns mildly more spread than binomial, so the fitted κ = α + β stays well inside its bounds
  (aim for κ < 1e4).
- T6: keep daily mean latency noise at about 4% or less, with no large one-day spikes.
- The PR #7 review comment reports that a prototype generator passed all 8 trap tests at once (partial
  campaign attribution, about 2.5% daily latency noise).
