# Brief: L-TRAPTEST — acceptance tests for the planted traps (test-first)
**Wave:** W1 (first, ~1 hour) · **Provider/model:** Claude / Sonnet · **Role card:** `roles/stats-engineer.md` · **Branch:** `lane/L-TRAPTEST-traps`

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
- Mark everything `@pytest.mark.traps` (the marker is already registered in `backend/pyproject.toml`).
- Keep CI green before L-DATA lands: **skip** the trap tests, with a clear reason, only when the module
  `app.db.seed_novacart` does not exist (the check must not raise while `app.db` is missing). Once it exists,
  any import error or failed assertion must fail.
- Follow DATA_SPEC exactly for T3 (exact binomial vs. the pooled rate of the 18 campaigns) and T6
  (non-robust STL). `backend/tests/test_schemas.py` checks the same targets on the mocks; read it, but
  compute from the database views.

## Definition of done
- [ ] `uv run pytest --collect-only -q tests/test_traps.py` collects 7+ tests
- [ ] Each test's docstring quotes its DATA_SPEC row
- [ ] `uv run pytest -q` is green (trap tests skipped) and CI passes on the PR
- [ ] Handoff written → the orchestrator then flips L-DATA to `ready`

## Verification commands
```bash
cd backend && uv sync && uv run ruff check . && uv run pytest -q -rs
cd backend && uv run pytest --collect-only -q tests/test_traps.py
```
