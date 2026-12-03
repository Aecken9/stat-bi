---
name: verify-traps
description: Rebuild the NovaCart DuckDB and check all planted statistical traps (T1–T6) against DATA_SPEC. Use after any change to sql/, backend/app/db/, or test_traps.py.
---
Follow docs/workflow/playbooks/verify-traps.md exactly. Use the `test-runner` subagent for the pytest run to keep the logs out of context.
Report a table: trap | target | measured | pass/fail | suggested knob (for failures).
