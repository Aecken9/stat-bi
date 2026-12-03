@AGENTS.md

## Notes for the Google agent (Antigravity via T3 Code)
**Read `AGENTS.md` first. It holds all project rules.** (If the import line above isn't expanded, open it yourself.)

- Workspace skills live in `.agents/skills/`: `statlens-dispatch`, `statlens-handoff`, `statlens-verify-traps`, `statlens-review-pr`.
- Use your large context deliberately. For **review** and **integration audit** tasks, read the whole diff plus the related contracts in one pass.
- Model choice: see the provider key in `docs/workflow/BOARD.md` (Neon for heavy coding and reviews, Hydrogen for lighter tasks).
- Prefer the context7 MCP docs (if configured) over memory for Plotly, DuckDB, FastAPI, Tailwind, and Vite APIs.
