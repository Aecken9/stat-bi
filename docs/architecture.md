# Architecture

StatLens BI is a single-repo analytical platform uniting an **in-process DuckDB SQL semantic layer**, a **FastAPI + SciPy/Statsmodels statistical engine**, and a **React + TypeScript + Plotly frontend** synchronized by a contract-first OpenAPI schema.

---

## 1. End-to-End Data Flow

```mermaid
flowchart LR
  subgraph Data["DuckDB Storage & Semantic Layer"]
    Seed["seed_novacart.py<br/>SEED = 20261203"] -->|builds atomically| DB[("novacart.duckdb<br/>5 star-schema tables")]
    DB --> Views["sql/02_semantic_views.sql<br/>9 governed vw_* views"]
  end

  subgraph Backend["FastAPI Backend (Python 3.12)"]
    Views -->|read_only + enable_external_access=False| BIQ["services/bi_queries.py<br/>+ sql/03_audit_queries.sql"]
    BIQ -->|"QueryResult(frame, trace)"| Services["Statistical Engines<br/>hypothesis · modeling · timeseries · distributions · blindspots"]
    BIQ --> Routers["FastAPI Routers<br/>kpis · charts · dashboard · statlab · datasets"]
    Services --> Routers
    Routers -->|"{payload, sql: SqlTrace}"| Schemas["schemas.py<br/>Pydantic contract"]
  end

  subgraph Frontend["React + TypeScript + Plotly"]
    Schemas -->|"openapi-typescript"| Types["src/api/types.ts"]
    Routers -->|"/api/* JSON"| Client["src/api/client.ts"]
    Client --> Store["Zustand Store + URL Sync<br/>lens · filters · statLabPreset"]
    Store --> Dash["Executive Dashboard<br/>Traditional ↔ Statistical Lens"]
    Store --> Lab["Integrated Stat Lab<br/>4 Modeling Studios"]
    Client -->|"SqlTrace"| Drawer["SqlDrawer.tsx<br/>Live SQL Inspector"]
  end
```

---

## 2. Layer-by-Layer Components

### A. DuckDB Storage & Governed Semantic Views (`sql/`, `backend/app/db/`)
- **Star schema (`sql/01_schema.sql`):** `dim_customers`, `dim_campaigns`, `dim_products`, `fact_sessions`, and `fact_orders` with primary/foreign/unique constraints.
- **Governed views (`sql/02_semantic_views.sql`):** 9 views in schema `main`:
  - `vw_daily_kpis` — daily sessions, orders, conversion, revenue, AOV, net margin
  - `vw_monthly_kpis` — monthly KPI aggregates (`month` as `DATE`)
  - `vw_channel_funnel` — complete `channel × month` grid with non-fan-out `spend` aggregation matching `vw_monthly_kpis` totals
  - `vw_campaign_performance` — campaign-level sessions, orders, conversion, spend, revenue, ROI
  - `vw_order_values` — order grain joined to customer tier/wholesale, session channel/device/region, and product category
  - `vw_customer_ltv` — customer grain with `tenure_days` anchored to `DATE '2026-11-30'` (never `CURRENT_DATE`)
  - `vw_mobile_latency_daily` — daily mean `checkout_latency_ms` by device across all 365 days
  - `vw_sessions` — session-grain mart enabling arbitrary multi-filter (`date`, `channel`, `region`, `device`, `tier`) queries without ever touching base tables directly
  - `vw_dataset_row_counts` — view exposing base table counts through the semantic layer
- **Connection management (`backend/app/db/database.py`):**
  - `db_session()` opens **one read-only connection per HTTP request** (`read_only=True`) with `config={"enable_external_access": False}`, blocking DuckDB file I/O (`read_csv_auto`, `COPY TO`) from user-facing queries.
  - `load_csv()` validates UTF-8, rejects empty/binary/header-only inputs, copies CSVs to server-generated temp paths (preventing DuckDB glob expansion), and writes atomically via `os.replace` into `backend/data/uploads/<dataset>.duckdb`.
- **Uploads (`backend/app/routers/registry.py`, `limits.py`):** the upload route caps files at 50 MB while they arrive and at 500 columns, derives the dataset id from the file's content (no randomness), and stores a JSON sidecar with the name and column profile. A rejected file leaves nothing behind.

### B. Parameterized BI Query Layer (`backend/app/services/bi_queries.py`, `sql/03_audit_queries.sql`)
- Every NovaCart SQL query reads exclusively from `vw_*` semantic views.
- Uploaded tables have their own query module (`services/upload_queries.py`): identifiers come only from the stored column profile and are always quoted, and every value is bound through `?`.
- Every identifier (`metric`, `group_by`, `outcome`, `predictors`, `controls`, audit query name) is validated against module-level whitelists.
- Every user-supplied filter value (`date_from`, `date_to`, `channels`, `regions`, `devices`, `tiers`, `groups`) is bound via DuckDB `?` placeholders inside `build_filter_clause()`—never interpolated with f-strings.
- Audit queries in `sql/03_audit_queries.sql` are loaded by Python (compatible with `enable_external_access=False`).
- Every public query function returns a frozen `QueryResult(frame, trace)` dataclass, keeping the SQL layer pure (zero FastAPI imports).

### C. Statistical Engines (`backend/app/services/`)
Pure functions accepting `pandas.DataFrame` or array-like inputs and returning typed dataclasses paired with a dual-audience `Interpretation` (`backend/app/services/interpret.py`):
- `hypothesis.py` — two-proportion $z$/Fisher exact, Welch's $t$, Mann-Whitney $U$, Wilson/Newcombe CIs, seeded bootstrap CIs, power & MDE, Benjamini-Hochberg FDR
- `modeling.py` — naive vs. adjusted OLS/Logit with Breusch-Pagan + HC3 robust SEs and VIF, Kitagawa rate-mix decomposition, Beta-Binomial Empirical Bayes shrinkage
- `timeseries.py` — non-robust additive STL, recursive CUSUM changepoints with block-permutation p-values, AICc-selected ETS forecast with 80%/95% PIs
- `distributions.py` — skewness/excess kurtosis, 0–5% trim sensitivity, p99-overflow histograms, Silverman KDE, normal Q-Q, Tukey IQR fences
- `profiler.py` — column roles for an upload, its overview cards, the skew / small-group / missing-value / multiple-comparison checks and the Stat Lab vocabulary each file supports
- `blindspots.py` — automated 7-rule auditor (`detect_blindspots`) plus shared lens-overlay analyses so dashboard overlays and blindspot cards always report identical numbers

### D. FastAPI Routers & Contract (`backend/app/main.py`, `backend/app/schemas.py`, `backend/app/routers/`)
- `schemas.py` defines the complete Pydantic v2 request/response contract (see `docs/contracts/API.md`).
- `main.py` sets `separate_input_output_schemas=False` (emitting a single clean `Filters` OpenAPI schema), configures CORS for `http://localhost:5173`, and maps domain exceptions to the unified `{ error: { code, message } }` JSON envelope:
  - `ValueError` → `400 bad_filter`
  - `DatasetNotFoundError` → `404 dataset_not_found`
  - `InsufficientDataError` → `422 insufficient_data`
  - `RequestValidationError` → `422 bad_filter` (or `upload_invalid` on `/api/datasets/upload`)
- `routers/common.py` provides `RequestDb` (single read-only connection per request), `Queries` (SQL trace collector), `MODEL_LOCK` (RLock guarding `warnings.catch_warnings` around logit/ETS fits under concurrent requests), and input validation (`check_input`).
- Endpoints:
  - `GET /api/health`, `GET /api/datasets`
  - `GET /api/dashboard/filter-options`
  - `POST /api/dashboard/kpis`, `POST /api/dashboard/chart/{chart_id}` (`trend`, `channel`, `campaigns`, `aov`), `POST /api/dashboard/blindspots`
  - `POST /api/statlab/{hypothesis,regression,timeseries,distribution}`
  - `POST /api/datasets/upload`, `POST /api/datasets/{dataset_id}/overview`, `GET /api/statlab/options/{dataset}`; the Stat Lab routes accept an upload's dataset id with its own columns

### E. React Frontend (`frontend/src/`)
- **State & URL synchronization (`frontend/src/state/`):** Zustand store (`useDashboardStore`) syncs `lens`, global `filters`, `activeNav` (`dashboard` / `statlab` / `data`), and `statLabPreset` bidirectionally with URL query parameters and browser `pushState` / `popstate` history.
- **Executive Dashboard (`HeaderBar.tsx`, `KpiStrip.tsx`, `DashboardGrid.tsx`, `components/lens/`):**
  - Renders 5 KPI cards and 4 lazy-loaded Plotly charts (`PlotlyChart.tsx`).
  - Switching `Traditional BI ↔ Statistical Lens` upgrades cards in place using `kpi.lens` and `chart.lens_overlay` while preserving Traditional BI data if an overlay is omitted on a sparse cohort.
  - Clicking **Investigate in Stat Lab →** on any `BlindspotPanel` card navigates to Stat Lab with the pre-populated cohort filters and module parameters.
- **Uploaded datasets (`CsvUploadModal.tsx`, `components/DatasetOverview/`):** choosing an upload replaces the dashboard with one card per column; in the Statistical Lens each check can hand a preset to the Stat Lab.
- **Guided tour (`components/GuidedTour.tsx`, `tour/`):** five steps and a summary mirrored in `?tour=1&tour_step=…`. Steps set the lens, filters and card controls, follow their target above the tour bar, and put the user's own view back on close.
- **Integrated Stat Lab (`components/StatLab/`):** 4 independent studio tabs (`HypothesisModule`, `RegressionModule`, `TimeSeriesModule`, `DistributionModule`) sharing `InterpretationCard` (`Executive Summary` and `Statistical Details` tabs) and `ModuleErrorBanner`.
- **Single-source theme (`frontend/src/theme.ts`):** emits CSS RGB channel tokens consumed by Tailwind and Plotly (`charts/layout.ts`, `charts/lensBuilders.ts`).

---

## 3. The SQL Inspector Trace

Transparency is enforced at the API boundary: every BI and Stat Lab response includes `sql: SqlTrace`, an ordered list of `{ label, sql, params }` entries representing the exact DuckDB queries executed to produce that response.

```text
bi_queries.get_channel_funnel(conn, filters)
   └─► QueryResult(frame, trace=[{ label, sql: "SELECT ... FROM vw_channel_funnel WHERE ...", params: [...] }])
          └─► Queries.run() deduplicates identical trace entries per HTTP request
                 └─► API response includes `sql: SqlTrace`
                        └─► SqlDrawer.tsx tokenizes SQL (comments, strings, numbers, `?` placeholders),
                            renders bound parameter chips, and supports verbatim SQL copying.
```

Because `SqlDrawer.tsx` (`<dialog>.showModal()`) displays the exact parameterized query and bound parameter list returned by the server, analysts and engineers can audit or copy-paste every calculation directly into DuckDB.

---

## 4. Determinism & Reproducibility

Every non-deterministic operation in both data generation and statistical inference is seeded with `SEED = 20261203`:

- **Synthetic dataset generation (`backend/app/db/seed_novacart.py`):** derives child RNG streams via `numpy.random.SeedSequence(20261203)`, sorts ties stably (`kind="mergesort"`), builds into a temporary `.duckdb` file, and swaps atomically via `os.replace`. Two runs produce identical table contents across all views (DuckDB file headers may vary by build timestamp).
- **Statistical engines (`backend/app/services/__init__.py`):** `SEED = 20261203` seeds:
  - `N_BOOT = 5000` bootstrap resamples and permutation Mann-Whitney tests (`hypothesis.py`)
  - Shapiro-Wilk subsampling above `5,000` rows (`hypothesis.py`)
  - 500-point residual scatter subsampling (`modeling.py`)
  - `999` block permutations for CUSUM changepoint p-values (`timeseries.py`)

---

## 5. Contract-First Type Generation & Mock Mode

1. `backend/app/schemas.py` is the single source of truth for API shapes (`docs/contracts/API.md`).
2. `cd frontend && npm run gen:types` runs `openapi-typescript http://localhost:8000/openapi.json -o src/api/types.ts`.
3. `frontend/src/api/client.ts` consumes those generated types and supports offline/CI verification via `VITE_USE_MOCKS=1`, which lazy-loads matching JSON fixtures from `frontend/src/mocks/*.json` only in mock builds.
