# Brief: L-CSV-UI — upload modal, dataset overview, Stat Lab on uploads
**Wave:** W3 · **Provider/model:** Gemini 4 Hydrogen (Antigravity) · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-CSV-UI-overview`

## Goal
The frontend half of bring-your-own CSV (DESIGN.md §4 Workflow C): drag and drop a CSV, see a profiled overview with
Statistical Lens checks, and run the Stat Lab on it. L-CSV-API builds the backend in parallel; you build against the fixtures.

## You own (edit only these)
- `frontend/src/components/CsvUploadModal.tsx`, `frontend/src/components/DatasetOverview/**` (new)
- `frontend/src/App.tsx`, `frontend/src/components/HeaderBar.tsx`, `frontend/src/state/**`
- `frontend/src/components/StatLab/**`
- `docs/img/w3-csv-*.png`

## Inputs (read, don't edit)
`AGENTS.md` · `docs/contracts/API.md` ("Wave 3 pins") · `frontend/src/api/{types,client}.ts` (types already include
`DatasetOverviewResponse`, `StatLabOptionsResponse`) · `frontend/src/mocks/{datasets,datasets-upload,datasets-upload_7f3a9c-overview,statlab-options-novacart,statlab-options-upload_7f3a9c}.json` ·
`frontend/src/theme.ts` · `frontend/src/charts/**`, `DashboardGrid.tsx`, `KpiStrip.tsx`, `SqlDrawer.tsx` (read only; reuse them).

## Deliverables
1. **Upload modal:** drag and drop or file picker, client-side checks (`.csv`, ≤ 50 MB), progress, error messages from
   `upload_invalid`, and on success switch the global dataset to the new id.
2. **Dataset overview** (shown instead of the NovaCart dashboard when the dataset is an upload): a card per column
   (histogram for numeric, top-values bar for categorical, count-over-time line for the date column), and in
   Statistical Lens the `checks` as badges/callouts on their column's card with **Investigate in Stat Lab →**.
   View SQL works.
3. **Header:** an Upload button; for uploads, show only the filters listed in the options `filters` (date only),
   and no NovaCart-only filters.
4. **Stat Lab:** fetch `GET /api/statlab/options/{dataset}` and drive every module form from it (replace the hard-coded
   NovaCart vocabulary; keep NovaCart behaviour identical, including promo only for per-order metrics, which the
   options express through `grains`).
5. Keep the W2 behaviour intact: URL sync, presets, Back/Forward, Lens toggle.
6. Add stable `data-testid`s for the tour and E2E: the upload button, modal drop zone and file input, each overview
   card (`overview-card-<column>`), each check badge, the lens toggle buttons and each filter control in the header
   (if missing).

## Definition of done
- [ ] `cd frontend && npm ci && npm run lint && npm run build` and `VITE_USE_MOCKS=1 npm run build` green
- [ ] With mocks: upload flow (the mock returns `upload_7f3a9c`), overview in both lens modes, an Investigate handoff,
      and each Stat Lab module on the upload; screenshots `docs/img/w3-csv-*.png`; no console errors
- [ ] NovaCart dashboard and Stat Lab unchanged (check all 7 blindspot handoffs still work)
- [ ] Handoff per `playbooks/lane-handoff.md`

## Out of scope
Backend. `DashboardGrid`/`KpiStrip`/`charts/**` changes (CCR if needed). The guided tour (L-TOUR, which reads your testids). New npm deps without a CCR.

## Hints
- With mocks, `client.ts` maps `/api/datasets/upload_7f3a9c/overview` to `datasets-upload_7f3a9c-overview.json` and
  `/api/statlab/options/novacart` to `statlab-options-novacart.json`; Stat Lab results for uploads come from the
  NovaCart fixtures in mock mode, which is fine.
- If `npm ci` fails with EPERM, stop your own dev or preview server first.
