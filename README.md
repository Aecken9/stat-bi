<img src="assets/icon.svg" width="64" height="64" alt="">

# StatLens BI

**StatLens BI** is a full-stack statistical business intelligence platform (DuckDB + FastAPI + React/Plotly) whose dashboards audit themselves for the statistical traps traditional BI misses. With one toggle (`Traditional BI` ↔ `Statistical Lens`), KPIs and charts upgrade in place with confidence intervals, empirical Bayes shrinkage, Kitagawa rate-mix decomposition, outlier-robust distributions, and structural changepoint markers—and any flagged blindspot launches straight into a four-module **Stat Lab** backed by the exact parameterized DuckDB SQL (`View SQL`). Upload your own CSV to have it profiled and checked the same way, or take the built-in two-minute tour.

---

## What Traditional BI Misses (NovaCart Flagship Case Study)

NovaCart (`backend/data/novacart.duckdb`, seeded deterministically with `SEED = 20261203` across **59,000 sessions**, **7,634 orders**, **4,500 customers**, and **18 campaigns**) embeds six realistic analytical traps verified against the live API under default filters (the dashboard lists them as seven blindspot cards: row 3 is two of them):

| # | Blindspot | What Traditional BI Shows | What StatLens BI Reveals | Method |
|---|---|---|---|---|
| 1 | **The Phantom Crisis** | November conversion drops **−5.47% MoM** (`12.99%` → `12.28%`, `600/4,620` → `550/4,480`), flashing a red alert | **Within sampling noise:** −0.71 pp (`95% CI [−2.10, +0.63] pp`, `z = −1.019`, `p = 0.308`); at 80% power the smallest detectable change is **1.91 pp** (`MDE`; observed power **17.5%**) | Two-proportion $z$-test, 95% Wilson & bootstrap CIs, power/MDE |
| 2 | **Simpson's Paradox** | Overall Q2 → Q3 conversion **falls −0.39 pp** (`13.06%` → `12.67%`) despite spend rising `$12,975` → `$15,709` | **All 6 channels improved** (`+0.29` to `+1.95 pp`), but **Paid Social** traffic share surged **+13.9 pp** (`11.8%` → `25.6%`). **Rate effect: +0.59 pp**, **Mix effect: −0.98 pp** | Kitagawa rate-mix decomposition + 95% Wilson CIs |
| 3 | **Small-Sample Mirage & Multiple Testing** | *Alumni Pilot* leads all 18 campaigns at **22.2%** conversion (`4/18` sessions) | **Empirical Bayes shrinkage** ($\hat{\alpha}=30.47, \hat{\beta}=193.93$, pooled `13.85%`) pulls it to **14.2%** (**rank #1 → #7**); **0 of 18** survive **BH-FDR** (`min q = 0.265`) | Beta-Binomial EB shrinkage, funnel bounds, Benjamini-Hochberg FDR |
| 4 | **The Whale Skew Trap** | Q3 mean AOV surges **+17.65% QoQ** (`$127.77` → `$150.31`) | **Median AOV fell −3.97%** (`$93.30` → `$89.60`). **6 wholesale orders** (`$6,622`–`$12,600`) skew Q3 (**γ₁ = 18.37**); excluding the top 1% turns the change to **−3.29%** (**−5.54%** excl. wholesale) | Skewness audit, p99-overflow histogram, violin overlay, 0–5% trim sensitivity |
| 5 | **Confounded Promo Effect** | `SAVE20` buyers average **$649.99 LTV** vs. **$174.77** (`+$6.47/order` naive margin, `p = 0.00039`) | **Selection bias:** **64.4%** of VIP orders use `SAVE20` vs. **6.0%** of Standard. Controlling for `tenure_days` & `tier` (`HC3` SEs, `max VIF = 3.49`), `SAVE20` **reduces margin by −$41.41/order** (`p = 3.74e-22`) | Naive vs. adjusted OLS (`HC3` robust SEs), VIF diagnostics, forest plot |
| 6 | **Mobile Latency Changepoint** | Seasonal day-of-week swings mask checkout latency regressions on aggregate KPIs | Unrecovered **+170.4 ms (+20.8%)** structural slowdown in **mobile** checkout starting **2026-08-12** (`p ≤ 0.001`, the permutation floor); desktop shows no shift | Non-robust STL decomposition + block-permutation CUSUM |

---

## Dashboard & Stat Lab Tour

### Traditional BI vs. Statistical Lens
Every card starts as a clean executive BI view and upgrades in place when **Statistical Lens** is toggled—surfacing 95% confidence intervals, median callouts, empirical Bayes rank shifts, Kitagawa mix-shift alerts, wholesale outlier separation, and clickable **Investigate in Stat Lab →** handoffs.

| Traditional BI (Default) | Statistical Lens (Audited) |
|---|---|
| ![Traditional BI Dashboard](docs/img/readme-traditional.png) | ![Statistical Lens Dashboard](docs/img/readme-statistical-lens.png) |

### Integrated Stat Lab
Clicking **Investigate in Stat Lab →** (or navigating to **Stat Lab**) opens four modeling studios scoped to the active SQL cohort, each returning dual-audience **Executive Summary** and **Statistical Details** tabs plus the exact DuckDB SQL trace.

| Hypothesis & A/B Studio | Driver & Confounding Modeler |
|---|---|
| ![Stat Lab Hypothesis Studio](docs/img/readme-statlab-hypothesis.png) | ![Stat Lab Regression Studio](docs/img/readme-statlab-regression.png) |

### Guided Tour
**Take the 2-minute tour** (or open `/?tour=1`) walks the Phantom Crisis, Simpson's Paradox, the small-sample mirage, whale skew and the confounded promo on the live data, then offers the latency changepoint and a CSV upload. Each step sets up its own view; closing the tour puts your filters, lens and view back.

| Step 2: Simpson's Paradox | Step 5: Confounded Promo |
|---|---|
| ![Guided tour on the channel card](docs/img/w3-tour-2-simpson-paradox.png) | ![Guided tour on the forest plot](docs/img/w3-tour-5-confounded-promo.png) |

### Bring Your Own CSV
**Upload CSV** accepts a UTF-8 file with a header row (up to 50 MB and 500 columns). Each upload becomes its own DuckDB file: **Traditional BI** shows one overview card per column, the **Statistical Lens** adds checks for skew, small groups, missing values and multiple comparisons, and **Investigate in Stat Lab →** runs the matching module on the file. Uploads stay in `backend/data/uploads/`.

| Upload | Overview with the Statistical Lens |
|---|---|
| ![CSV upload dialog](docs/img/w3-csv-upload-modal.png) | ![Uploaded dataset overview with statistical checks](docs/img/w3-csv-overview-statistical.png) |

| Traditional BI overview | A check handed to the Stat Lab |
|---|---|
| ![Uploaded dataset overview](docs/img/w3-csv-overview-traditional.png) | ![Stat Lab result for an uploaded column](docs/img/w3-csv-statlab-handoff.png) |

---

## Quick Start

### Prerequisites
- **Python 3.12** with [`uv`](https://docs.astral.sh/uv/)
- **Node.js LTS** with `npm`

### 1. Seed NovaCart & start the FastAPI backend (`:8000`)

```bash
cd backend
uv sync
uv run python -m app.db.seed_novacart
uv run uvicorn app.main:app --reload
```

> **Windows note:** If Windows Application Control blocks `uvicorn.exe`, launch via the module entrypoint instead:
> ```powershell
> uv run python -m uvicorn app.main:app --reload
> ```

### 2. Start the React frontend (`:5173`)

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173** in your browser. Vite proxies `/api/*` requests directly to `http://localhost:8000`.

### Useful development & verification commands

```bash
# Backend tests (includes all 10 planted-trap tests) & linter
cd backend && uv run pytest -q && uv run ruff check .

# Frontend lint, production build, and OpenAPI TypeScript codegen (with backend running on :8000)
cd frontend && npm run lint && npm run build
cd frontend && npm run gen:types

# Browser tests (Playwright; starts its own API and dev server, so free ports 8000 and 5173 first)
cd frontend && npx playwright install chromium && npm run test:e2e
```

---

## Architecture & Methodology

```mermaid
flowchart LR
  Seed["seed_novacart.py<br/>(SEED = 20261203)"] --> DuckDB[("DuckDB<br/>Star Schema")]
  DuckDB --> Views["Governed Semantic Views<br/>(sql/02_semantic_views.sql)"]
  Views --> BIQ["bi_queries.py<br/>(Parameterized ? SQL + SqlTrace)"]
  BIQ --> Engine["Pure Stat Engines<br/>(SciPy · Statsmodels · scikit-learn)"]
  BIQ --> API["FastAPI Routers<br/>(/api/dashboard · /api/statlab · /api/datasets)"]
  Engine --> API
  API -->|"JSON + SqlTrace"| UI["React + Zustand + Plotly<br/>(Dashboard · Stat Lab · SQL Drawer)"]
```

- **[Statistical Methodology (`docs/methodology.md`)](docs/methodology.md):** formulas, test-selection rules, assumption checks, and exact code locations for every statistical engine (`hypothesis.py`, `modeling.py`, `timeseries.py`, `distributions.py`, `blindspots.py`).
- **[System Architecture (`docs/architecture.md`)](docs/architecture.md):** governed semantic views, `enable_external_access=False` read-only isolation, SQL Inspector trace flow, determinism (`SEED = 20261203`), and OpenAPI-driven TypeScript codegen.

---

## Tech Stack

| Layer | Stack |
|---|---|
| **Data & SQL Engine** | DuckDB 2.x (in-process analytical SQL, star schema + governed `vw_*` views, CSV uploads loaded into isolated `.duckdb` files) |
| **Backend API & Stat Engine** | Python 3.12, FastAPI, Pydantic v2, `pandas`, `numpy`, `scipy`, `statsmodels`, `scikit-learn` |
| **Frontend UI** | React 18, TypeScript (strict), Vite, Tailwind CSS, Zustand (URL-synced state), Plotly (`react-plotly.js`) |
| **Quality & Codegen** | `pytest`, `ruff`, ESLint, `tsc`, Playwright, `openapi-typescript`, GitHub Actions CI |

---

## Project Structure

```text
stat-bi/
├── sql/
│   ├── 01_schema.sql              # Star schema DDL (dim_* and fact_* tables)
│   ├── 02_semantic_views.sql      # 9 governed BI views (vw_daily_kpis, vw_sessions, etc.)
│   └── 03_audit_queries.sql       # Named parameterized blindspot audit queries
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI app, CORS, unified error handlers
│   │   ├── schemas.py             # Pydantic contract models (drives /openapi.json)
│   │   ├── db/                    # DuckDB connection manager, CSV loader & deterministic seeder
│   │   ├── services/              # Pure stat engines, governed query builder & blindspot rules
│   │   └── routers/               # /api/health, /api/datasets, /api/dashboard/*, /api/statlab/*
│   └── tests/                     # Pytest suite (traps, BI queries, stat engines, API contracts)
├── frontend/
│   └── src/
│       ├── api/                   # Typed HTTP/mock client & OpenAPI-generated types.ts
│       ├── charts/                # Shared Plotly layout & Statistical Lens chart builders
│       ├── components/            # HeaderBar, KpiStrip, DashboardGrid, SqlDrawer, lens/, StatLab/, DatasetOverview/
│       ├── tour/                  # Guided tour steps, copy, target tracking and view restore
│       ├── mocks/                 # Contract-aligned JSON fixtures for offline/CI mode
│       └── state/                 # Zustand store with bidirectional URL & history sync
│   └── e2e/                       # Playwright tests of the dashboard, CSV upload and tour
└── docs/
    ├── DESIGN.md                  # Canonical product specification
    ├── methodology.md             # Statistical methods, formulas, assumptions & code references
    ├── architecture.md            # Data flow, SQL Inspector trace & determinism
    ├── contracts/                 # API.md & DATA_SPEC.md
    ├── decisions/                 # Architecture Decision Records (ADRs)
    └── workflow/                  # Multi-agent orchestration board, briefs, roles & playbooks
```

---

## How It Was Built

StatLens BI was built using a **contract-first, two-provider multi-agent workflow** orchestrated in [T3 Code](https://t3.codes):

- **Contract-first foundation (Wave 0):** Freeze `backend/app/schemas.py`, `docs/contracts/API.md`, `docs/contracts/DATA_SPEC.md`, generated TypeScript types, and mock JSON fixtures so backend and frontend lanes develop in parallel without blocking each other.
- **Disjoint lane ownership:** Every task runs in its own git worktree and `lane/*` branch with exclusive file ownership enforced by CI, preventing merge conflicts across parallel lanes.
- **Cross-provider verification:** Statistical acceptance tests (`test_traps.py`) and the data generator (`seed_novacart.py`) are authored by different model providers (Claude and Gemini), and every pull request is cross-reviewed by the opposing provider before squash-merging into `master`.

Read the full operating model in [`docs/workflow/WORKFLOW.md`](docs/workflow/WORKFLOW.md) and the live build ledger with measured wave-by-wave results in [`docs/workflow/BOARD.md`](docs/workflow/BOARD.md#handoff-log).
