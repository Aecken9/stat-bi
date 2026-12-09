# Brief: L-UI-A11Y — ui-qa and accessibility sweep, UI carry-overs
**Wave:** W7a · **Provider/model:** Claude / Sonnet 5.5 · **Role card:** `docs/workflow/roles/frontend-engineer.md` ·
**Branch:** `lane/L-UI-A11Y-sweep` · **Ports:** API 8024, Vite 5194 · Read `briefs/W7-COMMON.md` first.

## Goal
Make the whole app pass a visual and accessibility review: keyboard-reachable, screen-reader labelled, readable, no
broken layouts at 1440 / 1024 px, and close the UI items reviewers deferred in W5b/W6.

## You own (edit only these)
- `frontend/src/**` **except** `src/components/methods/**`, `src/methods/**`, `src/api/types.ts`, `src/mocks/**`
- `frontend/e2e/**` except `methods.spec.ts`; `frontend/package*.json` (devDep below only)
- `docs/img/w7-l-ui-a11y-*.png`

## Inputs (read, don't edit)
- `frontend/src/explain/LANGUAGE.md`, `frontend/src/theme.ts` · `docs/DESIGN.md` §6.1 (Workbench) · BOARD.md Handoff
  Logs of L-SQL-UI, L-VIZ, L-INSIGHTS, L-DID, L-W5-POLISH · `.claude/agents/ui-qa.md`

## Deliverables
1. **Carry-overs:**
   - `ModuleErrorBanner`: show the API's hint text and a consistent format.
   - `format.ts`: DiD / Event Impact labels (method names, units) read in plain language.
   - SQL Workbench: arrow-key navigation in the Data switcher listbox; keyboard-accessible column resizing;
     sweep 10–11 px badge/chip text up to the 13 px minimum; surface export-cap truncation when the streaming
     headers are absent.
   - Funnel chart: remove the empty area.
   - Show the new `sql_resource_limit` error (L-SQL-SANDBOX, merging in parallel) through the existing Workbench error
     path with a plain message; if the code isn't in `types.ts` yet, handle it as a string case so it compiles either way.
2. **Accessibility sweep (WCAG 2.2 AA):** landmarks and headings, every control has an accessible name, visible focus,
   focus trap + Esc + focus return in modals (Workbench, CSV upload, SQL drawer, tour), `aria-live` for async results
   and errors, contrast ≥ 4.5:1 for text (check `theme.ts` tokens; changing token **values** is allowed if
   contrast fails, keep names), charts have a text alternative (summary sentence or data table toggle), and
   `prefers-reduced-motion` respected.
3. **Automated checks:** add `@axe-core/playwright` (pre-approved devDependency) and an `a11y.spec.ts` that runs axe
   on Traditional, Lens, every Stat Lab studio, Explore, and the open Workbench; zero serious/critical violations.
4. **ui-qa sweep** at 1440 and 1024 px over every view (Traditional, Lens, Stat Lab ×5, Explore incl. What-changed
   and Root cause, Workbench, CSV flow, tour); fix what it finds inside your paths; list anything outside them.

## Definition of done
- [ ] Everything in W7-COMMON's DoD (all existing e2e specs stay green)
- [ ] `a11y.spec.ts` green with 0 serious/critical axe violations
- [ ] Before/after screenshots `docs/img/w7-l-ui-a11y-*.png` for each carry-over and the worst a11y fixes
- [ ] Handoff lists remaining a11y issues (if any) with severity

## Out of scope
- Backend changes; the Methods page (L-VALIDATE); new features or layout redesigns beyond fixing defects;
  changing the default view (Traditional stays default).

## Hints
- `L-VALIDATE` adds a `Methods` nav item to `App.tsx` in parallel; keep your `App.tsx` edits accessibility-only and
  local, so the rebase is easy. Axe will scan the Methods page after both merge (orchestrator).
