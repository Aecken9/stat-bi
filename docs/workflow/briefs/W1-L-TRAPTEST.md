# Brief: L-TRAPTEST — acceptance tests for the planted traps (test-first)
**Wave:** W1 (first, ~1 hour) · **Provider/model:** Claude / Sonnet · **Role card:** `roles/stats-engineer.md` · **Branch:** `lane/L-TRAPTEST`

## Goal
Encode DATA_SPEC's T1–T6 acceptance table as pytest assertions. **Claude writes the tests; Gemini (L-DATA)
writes the generator that must pass them.** Splitting spec-holder and implementer across providers stops
either model from "grading its own homework".

## You own
`backend/tests/test_traps.py`, `backend/tests/conftest.py`

## Deliverables
- A session-scoped fixture that builds the DB via `app.db.seed_novacart.build(path)` (call it by that name;
  L-DATA implements it) into a tmp dir, and opens a read-only DuckDB connection.
- One test per trap (T1–T6). Compute each statistic **independently** in the test (scipy/statsmodels), from the
  semantic views named in DATA_SPEC. Print the measured values (`-rA` shows them).
- A determinism test: build twice → identical table checksums.
- Mark everything `@pytest.mark.traps`. Tests are expected to fail (ImportError) until L-DATA lands; that's fine.

## Definition of done
- [ ] `uv run pytest --collect-only -q tests/test_traps.py` collects 7+ tests
- [ ] Each test's docstring quotes its DATA_SPEC row
- [ ] Handoff written → the orchestrator then flips L-DATA to `ready`
