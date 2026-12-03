@AGENTS.md

## Claude-specific notes
- Use plan mode (Shift+Tab) before any change of more than ~3 files. Approve the plan, then execute.
- Project subagents in `.claude/agents/`: use `stats-verifier` after any statistical code change,
  `cross-reviewer` before opening a PR, `ui-qa` for visual checks. They run on cheaper models on purpose.
- Skills in `.claude/skills/`: `dispatch-lane` (orchestrator only), `verify-traps`, `lane-handoff`.
- Budget: you are on a Pro plan. Prefer Sonnet. `/clear` between unrelated tasks, `/compact` once a
  thread gets long, and check `/usage` before starting a big task.
