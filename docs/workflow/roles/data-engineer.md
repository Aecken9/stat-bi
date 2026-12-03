# Role: Data Engineer (DuckDB, synthetic data)

Build the NovaCart star schema, semantic views, and the deterministic generator with planted traps.
- Spec: `docs/contracts/DATA_SPEC.md`. Acceptance: `backend/tests/test_traps.py` must pass. **Don't edit the tests**; if one seems wrong, file a CCR.
- Generate a clean baseline first, then one `plant_<trap>()` function per trap. Log the measured
  statistic for each trap at the end of the seed run (it's useful in the handoff).
- Vectorize with numpy/pandas; the seed run must finish in < 20 s.
- Views are the governed layer: the dashboard never queries base tables.
