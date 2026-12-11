# Architecture

One repository, three layers: a **DuckDB** semantic layer, a **FastAPI** backend with the statistical engines, and a
**React + TypeScript + Plotly** frontend, joined by a contract-first OpenAPI schema.

## 1. System overview

```mermaid
flowchart TB
  subgraph UI["React views (Zustand + URL state)"]
    direction LR
    Dash["Dashboard<br/>Traditional ↔ Statistical Lens"]
    Explore["Explore<br/>scan · root cause · session budget"]
    Lab["Stat Lab<br/>5 studios"]
    Methods["Methods<br/>validation results"]
    Data["Data<br/>CSV upload"]
    Bench["SQL Workbench<br/>+ SQL Inspector drawer"]
  end

  subgraph API["FastAPI (one process)"]
    direction TB
    R1["routers: dashboard · channel_economics<br/>datasets · health"]
    R2["routers: statlab · event_impact · insights"]
    R3["router: sql_workbench"]
    Q["query modules<br/>bi_queries · kpi_queries · upload_queries<br/>(parameterized SQL + SqlTrace)"]
    S["pure statistical services<br/>inference · hypothesis · modeling · did · timeseries<br/>distributions · blindspots · kpi_stats · insights_* · viz_*"]
    G["sql_guard<br/>parser + AST allow-list"]
  end

  subgraph Sandbox["SQL worker sandbox"]
    W["worker processes (python -I)<br/>stdlib + DuckDB only<br/>OS memory cap · 10 s kill"]
  end

  subgraph Store["DuckDB files"]
    NC[("novacart.duckdb<br/>star schema + 9 vw_* views")]
    UP[("uploads/&lt;id&gt;.duckdb<br/>one per CSV")]
  end

  Dash --> R1
  Dash --> R2
  Data --> R1
  Explore --> R2
  Lab --> R2
  Bench --> R3
  R1 --> Q
  R2 --> Q
  R1 --> S
  R2 --> S
  Q -->|"read-only"| NC
  Q -->|"read-only"| UP
  R3 --> G
  G -->|"JSON frames over stdio"| W
  W -->|"read-only, external access off"| NC
  W -->|"read-only, external access off"| UP
  Harness["app/validation<br/>(offline simulations)"] -.->|calls the same functions| S
  Harness -.->|"results.json"| Methods
```

## 2. Data layer (`sql/`, `backend/app/db/`)

- **Star schema** (`sql/01_schema.sql`): `dim_customers`, `dim_campaigns`, `dim_products`, `fact_sessions`,
  `fact_orders`.
- **Semantic views** (`sql/02_semantic_views.sql`): `vw_daily_kpis`, `vw_monthly_kpis`, `vw_channel_funnel`,
  `vw_campaign_performance`, `vw_order_values`, `vw_customer_ltv`, `vw_mobile_latency_daily`, `vw_sessions`,
  `vw_dataset_row_counts`. NovaCart queries read views, never base tables.
- **Seeding** (`db/seed_novacart.py`): deterministic from `SEED = 20261203`, built into a temporary file and swapped in
  atomically.
- **Connections** (`db/database.py`): read-only per request with `READ_ONLY_CONFIG` (no external access, no extension
  loading, 1 GB memory limit, locked configuration).
- **Uploads** (`routers/registry.py`, `limits.py`): UTF-8 CSV up to 50 MB and 500 columns; each file becomes its own
  DuckDB database with a content-derived id and a JSON sidecar holding the column profile. A rejected file leaves
  nothing behind.

## 3. Backend (`backend/app/`)

| Layer | Modules | Rule |
|---|---|---|
| Routers | `health`, `datasets`, `dashboard` (with `kpis`, `charts`, `bridge`, `overview`), `channel_economics`, `insights`, `statlab`, `event_impact`, `sql_workbench` | validate, query, call a service, shape the response |
| Queries | `bi_queries`, `kpi_queries`, `upload_queries`, `sql/03_audit_queries.sql` | identifiers from whitelists or the stored column profile; every value bound with `?` |
| Services | `inference` (shared verdicts, intervals, TOST, clustering, power, shrinkage), `hypothesis`, `modeling`, `did`, `timeseries`, `distributions`, `blindspots`, `kpi_stats`, `insights_*`, `viz_*`, `comparison`, `interpret`, `profiler` | pure functions, no FastAPI |
| SQL Workbench | `sql_guard`, `sql_workbench`, `sql_worker` | see section 4 |
| Validation | `app/validation/` | simulations with a known truth that call the production services ([docs](validation/README.md)) |

`schemas.py` is the single Pydantic contract ([`contracts/API.md`](contracts/API.md)). `main.py` maps domain errors to
one JSON shape, `{ "error": { "code", "message" } }`. Methods are described in [`methodology.md`](methodology.md).

## 4. SQL Workbench sandbox

User-written SQL is the only untrusted code path, so it has its own defences, in order:

1. **Guard** (`sql_guard.py`, in the API process): one statement; `SELECT` / `WITH` / `DESCRIBE` / `SHOW` / `EXPLAIN`
   only; table functions by allow-list; file-reading "replacement scans" and environment or secret functions rejected;
   size bounds on functions whose output an argument sets.
2. **Separate worker process** (`sql_worker.py`): a fresh `python -I` interpreter with the standard library and DuckDB,
   no app code and a scrubbed environment, talking JSON frames over stdin/stdout.
3. **Hardened connection:** read-only, `enable_external_access = False`, configuration locked.
4. **Hard limits:** an OS memory cap per worker (default 1.5 GB: a Job Object on Windows, `RLIMIT_DATA` on Linux), a
   10 s timeout enforced by killing the worker, row caps (10,000 on screen, 1,000,000 on export) and a worker pool cap.

A query that blows up takes down its worker, not the dashboard.

**Residual risks** (documented, not closed): the worker runs as the same OS user with no file-system or network
isolation (DuckDB's disabled external access and the guard are the controls); only Windows forbids child processes;
macOS has no memory cap (timeout only). Details in [`contracts/API.md`](contracts/API.md), section 4b.

## 5. Frontend (`frontend/src/`)

- **State** (`state/`): a Zustand store synced both ways with the URL and browser history (view, lens, filters, Stat Lab
  preset), plus the session test ledger in `sessionStorage`.
- **Views:** Dashboard (KPI strip, revenue bridge, What changed, four chart cards, channel economics, blindspot panel),
  Explore (`components/insights/`), Stat Lab (`components/StatLab/`: Hypothesis, Driver, Time Series, Distribution,
  Event Impact), Methods (`components/methods/`), Data and uploaded-dataset overviews (`components/DatasetOverview/`),
  SQL Workbench (`components/SqlWorkbench/`, CodeMirror) and the guided tour (`tour/`).
- **Plain language:** `explain/` holds the glossary and concept cards behind every dotted term.
- **Types and mocks:** `api/types.ts` is generated from `/openapi.json`; `VITE_USE_MOCKS=1` serves the fixtures in
  `mocks/` for offline and CI builds.

## 6. The SQL trace

Every BI, Stat Lab, insight and workbench response carries `sql: SqlTrace`, the ordered `{ label, sql, params }` list of
queries that produced it. The SQL Inspector shows them with their bound parameters, and **Open in SQL Workbench** runs
them again, so any number on screen can be traced to a query.

## 7. Single-image deploy

The public demo is one container with one origin: the UI is built to static files and served by the same FastAPI
process that answers `/api/*`, and NovaCart is seeded while the image is built.

```mermaid
flowchart LR
  Browser -->|"HTTPS, one origin"| C
  subgraph C["One Docker image (non-root, port from PORT, default 7860)"]
    direction TB
    U["uvicorn + FastAPI"] -->|"/"| SPA["built React app<br/>(frontend/dist)"]
    U -->|"/api/*"| App["routers + services"]
    App --> DB[("novacart.duckdb<br/>seeded at build,<br/>copied at startup")]
    App --> Tmp[("temporary uploads")]
    App --> Workers["SQL workers"]
  end
```

Demo mode (`STATLENS_DEMO=1`) lowers the limits: 5 MB uploads, at most 20 kept, 2 SQL workers with a 1 GB cap each.
The demo is hosted on Render's free plan ([`render.yaml`](../render.yaml): 512 MB, about 0.1 CPU), which adds
`STATLENS_PROFILE=small`: 2 MB uploads, 5 kept, 1 SQL worker with a 200 MB cap, and one DuckDB thread with 256 MB.
Uploads are shared by every visitor and vanish on restart; there is no authentication. Build, run and hosting setup are in
[`deploy.md`](deploy.md).

## 8. Determinism

Every random draw (data generation, bootstraps, permutations, simulated critical values, posterior draws, subsampling)
comes from a `numpy.random.Generator` seeded with `SEED = 20261203` or a documented seed derived from it. The same
request on the same data returns the same numbers.
