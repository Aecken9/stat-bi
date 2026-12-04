# Brief: L-STATS-CP — accurate changepoint dates (CCR #8)
**Wave:** W3 · **Provider/model:** Claude Sonnet · **Role card:** `roles/stats-engineer.md` · **Branch:** `lane/L-STATS-CP-dating`

## Goal
When a date range ends soon after a level shift, or a cohort is small, `analyze_timeseries` can date the shift far
too early (the mobile latency step of 2026-08-12 read as 08-01). L-API hides such steps from the dashboard; the Stat
Lab still shows them. Fix the dating in the engine so both surfaces report the right date (BOARD.md CCR #8).

## You own (edit only these)
- `backend/app/services/timeseries.py`, `backend/app/services/blindspots.py`
- `backend/tests/test_stats_timeseries*.py`, `backend/tests/test_api_story.py`

## Inputs (read, don't edit)
`AGENTS.md` · BOARD.md CCR #8 and the L-API handoff (its dating sweep) · `docs/contracts/DATA_SPEC.md` T6 ·
`docs/contracts/API.md` (changepoint conventions: `date` = first day of the new level, `magnitude` = after − before) ·
`backend/tests/test_traps.py` (T6 must stay green; don't edit it).

## Deliverables
1. Refine each accepted changepoint's date inside its segment (e.g. a least-squares two-mean split on the
   deseasonalized series between the neighbouring changepoints), keeping detection and p-values as they are.
2. Re-run L-API's sweep (cohorts × range end dates near 2026-08-12) and report: share dated exactly, within 3 days,
   within 7, and any worse. Target: no shown step more than 3 days off.
3. In `blindspots.py`, relax the "hide steps whose first week shows less than half the shift" workaround only as far
   as the new dating justifies; keep the dashboard card and the trend overlay consistent (the trend overlay calls
   `blindspots.py`).
4. Tests asserting the numbers: single synthetic step at known dates with seeded noise (start, middle, near the range
   end), two steps, no step (no false positive), and the NovaCart mobile series for a few range ends.

## Definition of done
- [ ] `cd backend && uv run pytest -q` green, none skipped (traps included); `ruff check` and `ruff format --check` clean
- [ ] Run the `stats-verifier` subagent on the final code; fix its blockers
- [ ] Handoff with the before/after sweep table

## Out of scope
Routers (L-CSV-API owns them this wave), the frontend, contracts. Change the public signatures of `timeseries.py`
or `blindspots.py` only additively.
