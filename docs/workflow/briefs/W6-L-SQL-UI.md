# Brief: L-SQL-UI — SQL Workbench modal (CodeMirror 6 + schema browser + CSV results grid) (DRAFT)
**Wave:** W6b · **Provider/model:** TBD · **Role card:** `docs/workflow/roles/frontend-engineer.md` · **Branch:** `lane/L-SQL-UI-workbench`

**Read `docs/workflow/briefs/W6-COMMON.md` first.** Its rules, definition of done, and environment notes apply in full.

## Goal
Build the interactive SQL Workbench modal (`docs/DESIGN.md` §6.1) powered by CodeMirror 6 + `@codemirror/lang-sql`,
schema-aware autocomplete, a working-set column chip bar, a sortable/resizable CSV-style results grid, CSV download,
and one-click **"Open in SQL Workbench"** handoffs from every SQL Inspector drawer. Can develop against the Wave 6
mocks (`VITE_USE_MOCKS=1`) in parallel with `L-SQL-API`!

## You own (edit only these, plus shared-file additive rules in W6-COMMON)
- `frontend/src/components/SqlWorkbench/**` (modal shell, schema tree panel, working-set chip bar, CodeMirror 6 editor
  wrapper, results grid, dataset switcher, error banner)
- additive **SQL** button trigger in `frontend/src/components/HeaderBar.tsx`
- additive **"Open in SQL Workbench"** button in `frontend/src/components/SqlDrawer.tsx` (passing `{ dataset, sql,
  params }`)
- additive modal state/mount in `frontend/src/App.tsx`
- `frontend/package.json` & `frontend/package-lock.json` (CodeMirror 6 packages only; note exact versions in handoff)
- `docs/img/w6-sql-ui-*.png`

## Pins you fill (`docs/contracts/API.md` Wave 6 pins)
- **§4a & §4c** Consumes `GET /api/datasets`, `GET /api/sql/schema/{dataset}`, `POST /api/sql/query`, and
  `POST /api/sql/export` via generated types in `frontend/src/api/types.ts`.

## Deliverables (per `docs/DESIGN.md` §6.1)
1. **Dependencies (lazy-loaded!):** install `codemirror`, `@codemirror/lang-sql`, `@codemirror/autocomplete`,
   `@codemirror/view`, `@codemirror/state`, `@codemirror/commands` (keep CodeMirror in a lazy chunk so the main
   dashboard bundle does not bloat!).
2. **Three-part accessible modal (`<dialog>` or ARIA modal with Escape / focus restoration):**
   - **Header strip:** **Data** dataset switcher (`GET /api/datasets`, showing source tag & total row count), active
     dataset name and row count, **Run** button (`Ctrl+Enter` / `Cmd+Enter`), display row-cap selector (`1,000` default /
     `10,000` max), **Download CSV** button (`POST /api/sql/export` downloading `<dataset>_<yyyymmdd-hhmm>.csv`), and
     Close.
   - **Left schema panel:** `GET /api/sql/schema/{dataset}` listing governed `vw_*` views first, then base tables;
     expandable to columns with type icons (`numeric`, `categorical`, `date`, `boolean`, `id`) and row counts. Column
     search/filter box. Every column has a checkbox that adds/removes it from the **working set**; clicking a column or
     chip inserts its (quoted if needed) identifier at the CodeMirror cursor; **"Insert SELECT"** writes a
     `SELECT <working set> FROM <table>` skeleton.
   - **Center editor + working-set chip bar:** pinned working-set chips above the CodeMirror 6 SQL editor. Schema-aware
     `@codemirror/lang-sql` autocomplete offering active dataset tables/views after `FROM`/`JOIN`, working-set columns
     first then all columns after `SELECT`/`WHERE`/`GROUP BY`/`ORDER BY`/`table.`, plus SQL keywords and DuckDB
     functions. Bound `?` parameter chips shown cleanly when opened from SQL Inspector (with option to clear or inline).
   - **Bottom results grid:** CSV-style table with sticky header and per-column type icon; numbers right-aligned with
     tabular numerals and thousands separators; ISO dates; dim italic `NULL`; click header to sort displayed rows;
     resizable column widths; row numbers. Status bar shows row count, `truncated` badge when cap was hit, and
     `elapsed_ms`. Error banner renders `sql_forbidden`, `sql_timeout`, and `sql_syntax_error` (highlighting `line` and
     `column` in the editor when returned!).
3. **Entry points:**
   - **SQL** button in `HeaderBar` opens the workbench on the active global dataset.
   - **"Open in SQL Workbench"** button on each trace inside `SqlDrawer` closes the drawer and opens the workbench
     pre-loaded with that trace's `dataset`, `sql`, and `params`.

## Definition of done (in addition to W6-COMMON)
- [ ] `npm run lint`, `npm run build`, and `VITE_USE_MOCKS=1 npm run build` all pass; CodeMirror is code-split into its
      own lazy chunk (verify Vite build output; main chunk does not grow by > 25 kB).
- [ ] Mock-mode walkthrough verified (`VITE_USE_MOCKS=1`): opens from HeaderBar and from SqlDrawer, switches between
      `novacart` and `upload_7f3a9c`, checks columns into the working set, clicks **Insert SELECT**, runs query (`sql-query`
      fixture), sorts a column, and renders error states (`sql_forbidden`, `sql_syntax_error` with line/col).
- [ ] Live-mode walkthrough verified (once `L-SQL-API` is merged or against stub): Run executes `POST /api/sql/query`
      and Download CSV triggers file download from `POST /api/sql/export`.
- [ ] UI QA at 1440 px and 1024 px: zero console/page errors, zero horizontal page overflow, keyboard navigation
      (`Ctrl+Enter` runs query, `Escape` closes modal, focus returns to trigger button), screenshots in `docs/img/w6-sql-ui-*.png`.

## Decisions (orchestrator, 2026-12-08)
1. **Parameters from SQL Inspector:** keep `?` placeholders with editable parameter chips sent in
   `SqlQueryRequest.params` / `SqlExportRequest.params`, plus an **"Inline parameters"** secondary button for users who
   want to splice literals into the editor text.
2. **Download CSV in mock mode (`VITE_USE_MOCKS=1`):** generate a client-side CSV `Blob` from the displayed
   `sql-query.json` rows when `isUsingMocks()` is true.
3. **Results grid performance:** use simple client-side pagination or lightweight manual windowing for up to 10,000 rows
   — **no new dependencies beyond CodeMirror 6**.
4. **Query history:** out of scope for W6 (stick to `DESIGN.md §6.1`).
