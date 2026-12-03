# Playbook: verify planted traps

1. `cd backend && uv run python -m app.db.seed_novacart` (rebuilds `data/novacart.duckdb`).
2. `uv run pytest -q tests/test_traps.py -rA` and capture the measured values that each test prints.
3. For any failing trap: report the measured vs. the target range and which `plant_*` knob is the likely lever.
   Do **not** loosen the test thresholds; propose a CCR if a target is infeasible.
4. Re-run twice and confirm the values are identical (determinism check).
