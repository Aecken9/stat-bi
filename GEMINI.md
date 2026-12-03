## Gemini-specific notes
(AGENTS.md is loaded first; this file adds Gemini-only guidance.)

- Use your large context deliberately. For **review** and **integration audit** tasks, read the
  whole diff plus the related contracts in one pass rather than file by file.
- Custom commands in `.gemini/commands/`: `/handoff`, `/verify-traps`, `/review-pr`.
- Model choice: **Flash** for UI components, styling, fixtures, and docs; **Pro** for the data
  generator calibration, SQL semantic layer, and cross-reviews.
- Prefer `context7` MCP docs over memory for Plotly, DuckDB, FastAPI, Tailwind, and Vite APIs.
