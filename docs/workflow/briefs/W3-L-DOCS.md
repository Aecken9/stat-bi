# Brief: L-DOCS — portfolio README, methodology, architecture
**Wave:** W3 · **Provider/model:** Gemini 4 Hydrogen (Antigravity) · **Role card:** `roles/tech-writer.md` · **Branch:** `lane/L-DOCS-readme`

## Goal
A recruiter or engineer understands in two minutes what StatLens BI does, why it matters, how to run it, and that the
statistics are sound. The README is the project's front door.

## You own (edit only these)
- `README.md`, `docs/methodology.md`, `docs/architecture.md`
- `docs/img/readme-*.png`

## Inputs (read, don't edit)
`docs/DESIGN.md` · `docs/contracts/{API,DATA_SPEC}.md` · `AGENTS.md` · BOARD.md Handoff Log (the measured numbers) ·
the code under `backend/` and `frontend/src/` · existing screenshots in `docs/img/`.

## Deliverables
1. `README.md`: one-paragraph pitch; a "What traditional BI misses" table with the six NovaCart stories and their
   **measured** numbers (from the handoffs; verify them against the running API); screenshots (Traditional vs Lens,
   Stat Lab); quick start (backend and frontend commands from AGENTS.md, Windows note: `uv run python -m uvicorn
   app.main:app`); tech stack; project structure; a short "How it was built" section on the multi-agent workflow
   (lanes, contracts, cross-provider review) that links `docs/workflow/WORKFLOW.md`.
2. `docs/methodology.md`: for each statistical method in use (two-proportion z / Welch / Mann-Whitney with the selection
   rule, Wilson CIs, bootstrap CIs, power/MDE, BH-FDR, beta-binomial EB shrinkage, Kitagawa decomposition, OLS/logit
   with HC3 SEs and VIF, STL + CUSUM, ETS forecast, skew and trimming): what it answers, the formula or reference, the
   assumptions, and where it lives in the code. Accurate to the code; read `backend/app/services/*.py`.
3. `docs/architecture.md`: components and data flow (DuckDB → semantic views → `bi_queries` → services → routers →
   React), the SQL Inspector trace, determinism (seed), and a Mermaid diagram.
4. Fresh screenshots against the real API (`readme-*.png`): start the backend and `npm run dev` without mocks.

## Definition of done
- [ ] Every number in the README matches the running API with default filters (list how you checked)
- [ ] Every command in the quick start works from a fresh clone on this machine
- [ ] Links resolve; Mermaid renders on GitHub; handoff per `playbooks/lane-handoff.md`

## Out of scope
Code changes. The guided tour and CSV upload screenshots (they land later in this wave; leave a clearly marked
placeholder section for them, filled in Wave 4).
