# StatLens BI — Final Design & Implementation Plan

> Text transcription of `Design Plan.pdf` (the PDF is image-only, so agents can't grep it and pay
> vision tokens every time they read it). **This file is the canonical spec.** If it disagrees with
> the PDF, fix it here and note the change in `docs/decisions/`.

## 1. Product Vision & Portfolio Positioning

**StatLens BI** is an integrated Statistical Business Intelligence platform designed to impress hiring
managers across **Data Analyst, BI Engineer, and Data Science** roles. It shows why statistical rigor
can't be replaced by drag-and-drop dashboards by uniting three capabilities over a **single governed
SQL layer**:

1. **Executive BI Canvas:** familiar Tableau-style KPIs, filters, and charts with a live SQL Inspector.
2. **Statistical Lens & Blindspot Auditor:** a one-click toggle (`Traditional BI` ↔ `Statistical Lens`)
   that audits the active view in real time and exposes hidden statistical traps (sampling noise,
   Simpson's paradox, small-sample mirages, outlier skew, multiple-testing false positives, confounding).
3. **Integrated Stat Lab:** one-click handoff from any filtered dashboard chart into full statistical
   modeling (Hypothesis Testing, Confounding/Driver Regression, Time-Series Decomposition, Distribution
   Sensitivity) without exporting CSVs, with **Executive Summary** and **Statistical Details** tabs.

## 2. Tech Stack & Project Structure

- **Data & SQL engine:** DuckDB (in-process analytical SQL for the relational case study and uploaded CSVs).
- **Backend API & stat engine:** Python 3.12 + FastAPI with `duckdb`, `pandas`, `numpy`, `scipy`,
  `statsmodels`, `scikit-learn`.
- **Frontend UI:** React + TypeScript + Vite + Tailwind CSS + Plotly.js (executive SaaS BI look with
  interactive statistical visuals: error bars, confidence ribbons, funnel plots, violin/density
  distributions, forest plots, and STL subplots).
- **Workspace:** this git repo (see ADR-0002; the PDF's `...\.gemini\antigravity\scratch\statlens-bi`
  path is superseded).

### Repository layout

```text
statlens-bi/
├── sql/
│   ├── 01_schema.sql            # Star schema DDL (dim_* and fact_* tables)
│   ├── 02_semantic_views.sql    # Governed BI marts (vw_daily_kpis, vw_channel_funnel, etc.)
│   └── 03_audit_queries.sql     # Reusable SQL templates shown in the SQL Inspector
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app & CORS setup
│   │   ├── schemas.py           # (added) Pydantic models = the API contract
│   │   ├── db/
│   │   │   ├── seed_novacart.py # Deterministic NovaCart generator with 5 planted traps
│   │   │   └── database.py      # DuckDB connection manager + CSV table loader
│   │   ├── services/
│   │   │   ├── bi_queries.py    # Parameterized SQL builder returning data + raw SQL
│   │   │   ├── blindspots.py    # Automated Statistical Lens auditor
│   │   │   ├── hypothesis.py    # Parametric/non-parametric tests, power/MDE, BH-FDR
│   │   │   ├── modeling.py      # Naive vs. controlled OLS & logistic regression + VIF
│   │   │   ├── timeseries.py    # STL decomposition, changepoint detection, forecasts
│   │   │   └── distributions.py # Skewness, trimmed means, outlier sensitivity, Q-Q
│   │   └── routers/             # /api/dashboard, /api/statlab, /api/datasets
│   └── tests/                   # Pytest suite validating statistical accuracy & traps
├── frontend/
│   └── src/
│       ├── components/
│       │   ├── HeaderBar.tsx       # Dataset switcher, filters, Traditional/Stat Lens toggle
│       │   ├── GuidedTour.tsx      # 5-step interactive recruiter walkthrough banner
│       │   ├── KpiStrip.tsx        # Dual-mode KPI cards (CIs, medians, p-values, badges)
│       │   ├── DashboardGrid.tsx   # 4 core charts + blindspot badges + Stat Lab handoff
│       │   ├── SqlDrawer.tsx       # Slide-over inspector for the exact DuckDB SQL query
│       │   ├── StatLab/            # Hypothesis, Regression, Time-Series, Distribution tabs
│       │   └── CsvUploadModal.tsx  # BYO CSV upload + automatic schema & role profiler
│       └── App.tsx
└── README.md                    # Recruiter-friendly architecture & methodology write-up
```

## 3. Flagship Dataset: "NovaCart E-Commerce & Digital Marketing"

A realistic 12-month, multi-table star schema: ~60,000 web sessions, ~7,500 orders, ~4,500 customers,
18 campaigns, 6 regions.

**Entities and relationships**

| From | Relationship | To |
|---|---|---|
| dim_customers | places (1:N) | fact_orders |
| dim_customers | generates (1:N) | fact_sessions |
| dim_campaigns | attributes (1:N) | fact_sessions |
| dim_campaigns | attributes (1:N) | fact_orders |
| dim_products | included in (1:N) | fact_orders |
| fact_sessions | converts_to (1:0..1) | fact_orders |

Column-level detail lives in `docs/contracts/DATA_SPEC.md`.

### The 5 engineered "What Traditional BI Misses" stories

Built deterministically into the data so a recruiter can find real insights in under 2 minutes.

| # | Blindspot | What traditional BI shows | What StatLens BI reveals | Method |
|---|---|---|---|---|
| 1 | **The Phantom Crisis** | Latest month conversion drops ~6% MoM (red KPI alert) | The change is within normal sampling noise (p > 0.25) | Two-proportion z-test + 95% Wilson CI ribbon |
| 2 | **The Mix-Shift Trap (Simpson's Paradox)** | Overall conversion falls QoQ despite more marketing spend | *Every* acquisition channel improved; Paid Social volume mix shifted the overall rate down | Kitagawa rate-mix decomposition (rate vs. composition effect) |
| 3 | **The Small-Sample Mirage** | A small region/campaign (n ≈ 18) tops the ROI/conversion bar chart | The tiny sample inflates variance; the shrunk estimate ranks near average; 0 of 18 campaigns stay significant after multiple-testing correction | Funnel plot bounds + Beta-Binomial empirical Bayes shrinkage + Benjamini-Hochberg FDR |
| 4 | **The Whale Skew Trap** | Q3 average order value (AOV) surges +18% | Median AOV actually *fell* ~4%; 6 bulk wholesale outliers skewed the mean (γ₁ > 3) | Skewness audit, IQR/violin overlay, interactive top-1% trim sensitivity |
| 5 | **The Confounded Promo Effect** | Orders with a 20% promo code show higher customer revenue/LTV | Selection bias: promos went mostly to loyal VIP buyers; controlling for tenure & tier, promos *reduce* net margin | Naive vs. controlled OLS & logistic regression + VIF diagnostics + forest plot |

Plus, in time series: a subtle **mobile checkout latency regression** causes a real structural
changepoint hidden inside seasonal noise, surfaced by STL decomposition + CUSUM changepoint detection.

## 4. Key User Workflows

### Workflow A: Executive Dashboard ↔ Statistical Lens

- **Traditional BI mode (default on load):** clean KPI cards, trend line, channel bar chart, campaign
  leaderboard, and AOV/promo comparison, plus global filters (Date Range, Channel, Region, Device,
  Customer Tier) and a **View SQL** button on every card.
- **Toggle to Statistical Lens:** upgrades every visual in place:
  - KPIs show 95% CIs, median vs. mean callouts, and significance badges (*Signal* vs. *Noise*).
  - The trend chart overlays 95% confidence ribbons and flags the structural changepoint.
  - The channel chart shows a **Simpson's Paradox Alert** with a rate-vs-mix breakdown.
  - The campaign leaderboard adds error bars, an **Empirical Bayes Shrinkage / Funnel Plot** toggle,
    and an FDR-adjusted significance indicator.
  - The order value chart swaps mean bars for violin/box distributions with a live
    **"Exclude Top 1% Outliers"** toggle.
- Every Blindspot Badge has an **"Investigate in Stat Lab →"** button that opens the Stat Lab
  pre-configured with the exact filtered SQL cohort and the relevant statistical module.

### Workflow B: Integrated Stat Lab (4 modules)

1. **Hypothesis & A/B Studio:** compare any metric across two groups or periods; auto-checks
   normality/skew and variance equality to choose Welch's t-test vs. Mann-Whitney U vs. two-proportion
   z-test; reports bootstrap CI, Cohen's d / relative lift, power, MDE, and Benjamini-Hochberg FDR for
   multi-group comparisons.
2. **Driver & Confounding Modeler:** choose an outcome (`net_margin`, `gross_revenue`, `converted`)
   and predictors/controls; compares **Unadjusted (Naive BI)** vs. **Adjusted (Controlled Model)**
   coefficients side by side in a forest plot with R²/AUC, VIF warnings, and residual plots.
3. **Time-Series Intelligence:** STL decomposition (Observed, Trend, Seasonal, Residual), automated
   structural changepoint markers, and a short-term forecast with 80%/95% prediction intervals.
4. **Distribution & Outlier Sensitivity:** histogram + KDE + Q-Q diagnostics, a Mean vs. Median vs.
   5% Trimmed Mean table, and an interactive trim slider (`0%` to `5%`) showing KPI sensitivity live.

Every Stat Lab result includes a **Dual-Audience Interpretation Card**:

- **Executive Summary tab:** plain-English takeaway and recommended business action.
- **Statistical Details tab:** exact test statistics, assumption checks, formulas/notes, and the exact
  DuckDB SQL used.

### Workflow C: Guided Recruiter Tour & BYO CSV Upload

- **5-step guided tour:** a floating tour bar walks a recruiter through all 5 NovaCart blindspots in
  ~2 minutes (auto-setting filters, toggling Statistical Lens, and opening Stat Lab with short callouts).
- **BYO CSV upload:** drag and drop any CSV; DuckDB ingests it, auto-detects numeric/date/categorical
  columns, renders a dynamic BI overview with **Statistical Lens** checks (skew, small n, noise,
  multiple comparisons), and unlocks all 4 **Stat Lab** tabs on the user's own data.

## 5. Phased Implementation & Verification Plan

1. **Phase 0 — Toolchain setup:** verify/install Python 3.12+ and Node.js LTS, initialize the project
   structure, Python virtualenv, and Vite React TypeScript app.
2. **Phase 1 — Relational data & SQL semantic layer:** write the `sql/` star schema and views, implement
   `seed_novacart.py` to generate the DuckDB database, and verify all 5 statistical phenomena numerically.
3. **Phase 2 — Backend API & statistical engine:** FastAPI endpoints for parameterized BI queries
   (returning data + raw SQL), automated blindspot auditing, all 4 Stat Lab engines, and CSV ingestion,
   verified with a `pytest` suite.
4. **Phase 3 — Frontend executive BI & Statistical Lens:** the SaaS dashboard, global filters,
   `Traditional BI` ↔ `Statistical Lens` toggle, interactive Plotly charts, blindspot badges, and the
   SQL Inspector drawer.
5. **Phase 4 — Stat Lab UI, guided tour, BYO CSV & polish:** the 4 Stat Lab workbenches with Executive
   vs. Statistical output tabs, the 5-step recruiter walkthrough, the CSV upload modal, and the portfolio
   `README.md`.
6. **Phase 5 — End-to-end verification:** backend tests (`pytest`), frontend TypeScript/production build
   (`npm run build`), and a live run verifying every chart, blindspot alert, Stat Lab calculation, and
   CSV upload flow.

> The multi-agent build re-cuts these phases into parallel **waves** (see `docs/workflow/WORKFLOW.md`).
> The phases above still describe *what* gets built; the waves describe *who builds it when*.
