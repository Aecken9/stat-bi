# StatLens BI: Final Design

> **Status:** Final design v2 (2026-12-03). Supersedes `Design Plan.pdf` (v1), which stays in the repo for history.
> **Repo:** `Aecken9/stat-bi` · **Product name:** StatLens BI

---

## 0. What changed from v1 (summary)

The v1 plan was a strong **curated demo**: one dataset, a fixed 4-chart dashboard, five planted "traps", and four fixed Stat Lab modules. It did not yet deliver two parts of the product vision: **general Tableau-style analysis** and **user-defined tests and models**. v2 keeps everything good from v1 and rebuilds it on a general engine.

| Area | v1 | v2 (this doc) | Why |
|---|---|---|---|
| BI core | Hard-coded `DashboardGrid` with 4 charts | **Workbench**: drag-and-drop shelves, marks, calculated fields, filters, dashboards and cross-filtering, all compiled to SQL | "Standard Tableau capabilities" means people can build any view, not only the ones we built |
| Semantic layer | SQL views | **Governed metrics** in YAML. Each metric declares its *statistical type* (proportion, mean, ratio, count) | Metric metadata picks the right CI and test automatically. This ties BI and stats together. |
| Custom tests | Not present | **Three tiers**: configured catalog → **resampling test builder** (any statistic) → **Python plugin API** | Core requirement |
| Custom models | Fixed "Driver Modeler" | **Formula-based model builder**, model registry, diagnostics, and **model-as-a-field** (predictions usable in charts, compiled to SQL) | Core requirement. Closes the loop between BI and models. |
| Multiple testing | BH-FDR inside some modules | **Analysis Ledger** logs every test in a session. The Blindspot Auditor corrects for its *own* multiple checks. | A tool that makes slicing easy must also guard against p-hacking |
| Charts | Plotly.js | **Vega-Lite** (grammar of graphics) | Shelves map 1:1 to Vega-Lite encodings. Specs are serializable JSON. Stat overlays are just extra layers. |
| SQL generation | String templates | **sqlglot AST compiler** with an allow-list | Injection-safe, testable, and it can show and transpile its SQL |
| Dataset | 60k sessions / 7.5k orders (12.5% CR, unrealistic) | ~250k sessions at ~3% CR (≈7.5k orders), order line items, spend table, and a 6th story (randomized experiment) | Realistic numbers. The "Phantom Crisis" math checks out (§5.4). |
| Delivery | Local app | **Live hosted demo** (one Docker image), CI, and an *Export to notebook* button | Recruiters click links. They rarely clone repos. |
| Plan | 5 build phases | 8 milestones, **each one deployable**, with MoSCoW cut lines | Scope risk is the biggest threat to a portfolio project |
| Workspace path | `~\.gemini\antigravity\scratch\statlens-bi` | This repo | Single source of truth |

---

## 1. Vision and positioning

**One-liner:** *StatLens BI is a self-service BI tool that does what Tableau does, then tells you whether the pattern you're looking at is real, and lets you prove it with your own tests and models without leaving the dashboard.*

### The four pillars

1. **Workbench (BI parity).** Drag-and-drop visual analysis over a governed semantic layer: shelves, marks, filters, calculated fields, dashboards, and a live SQL inspector.
2. **Statistical Lens.** A toggle that upgrades every view in place with confidence intervals, control limits, shrinkage, and distribution views. A **Blindspot Auditor** flags statistical traps in the current view.
3. **Stat Lab.** One click from any chart, with its exact filtered cohort, into hypothesis testing, distributions, time series, and modeling. Every result has an executive summary and a statistical-detail view.
4. **Build your own.** A **Custom Test Builder** and a **Custom Model Builder**. Saved tests and models become reusable, versioned assets. Models can be used as fields in charts.

### Two audiences, two paths

| Visitor | Time | Path |
|---|---|---|
| Recruiter / hiring manager | ~2 min | Landing page → **Guided Tour** (6 stories, auto-driven) → "Export to notebook" wow moment |
| Technical interviewer | ~20 min | README → architecture → ADRs → tests → build a custom test on their own CSV |

---

## 2. Goals, non-goals, success criteria

**Goals**
- G1. Anyone can build common Tableau-style views (bar, line, scatter, heatmap, histogram, box, text table) with filters and calculated fields.
- G2. Every view can show its uncertainty, and the tool warns before a user acts on noise.
- G3. Users can define **custom statistical tests** (any statistic, through resampling) and **custom models** (formula-based), then save, version, and reuse them.
- G4. Every result can be reproduced from its SQL and an exported Python notebook.
- G5. The repo works as a **hiring artifact**: live demo, clean architecture, tests that check the statistics, and readable docs.

**Non-goals (v1.0)**
Multi-user auth and RBAC, enterprise connectors (Snowflake etc.), geographic maps, real-time streaming, mobile authoring, pixel-perfect Tableau parity.

**Success criteria (measured at the v1.0 release)**
- Live URL loads to an interactive dashboard in **< 3 s** (warm).
- Workbench queries on the demo data: **p95 < 300 ms**.
- **All 6 planted stories** are recovered by automated tests within tolerance.
- Statistical engine: **type-I-error calibration tests** pass (§10.3). Reference values match scipy/statsmodels (and R where scripted) to 1e-6.
- A recruiter can finish the Guided Tour **without reading instructions**.
- CI is green: lint, types, unit, property, calibration, and e2e tests.

---

## 3. Hiring-signal map

This table is the reason the project exists. Each feature should map to a skill a hiring manager screens for.

| Role | What they look for | Where it shows up |
|---|---|---|
| **Data Analyst** | SQL, dashboards, business storytelling, sound conclusions | Workbench, SQL Inspector, executive summaries, the 6 stories |
| **BI / Analytics Engineer** | Dimensional modeling, semantic layer, metric governance, data tests | Star schema, `metrics.yml`, grain declarations, data-quality tests |
| **Data Scientist** | Inference, experiment design, modeling, causal reasoning, validation | Stat Lab, custom tests, model builder, calibration tests, naive-vs-adjusted, the explain-vs-predict split |
| **Software Engineer (data)** | Architecture, typing, testing, CI/CD, security, deployment | sqlglot compiler, plugin API, typed OpenAPI client, sandboxing, Docker, CI |

---

## 4. Product design

### 4.1 Workbench (Tableau-style core)

**Layout:** Data pane (left) · Shelves and canvas (center) · **Stats pane** (right, analogous to Tableau's Analytics pane).

| Capability | Must | Should | Could |
|---|---|---|---|
| Data pane | Tables, fields auto-typed as Dimension/Measure, discrete/continuous, date hierarchy (Y/Q/M/W/D) | Governed metrics folder | Field descriptions from YAML |
| Shelves | Columns, Rows, Color, Size, Label, Tooltip, Detail, Filters | Pages (small multiples via facet) | — |
| Marks | Bar, Line, Area, Point/Scatter, Text table, Histogram, Box plot | Heatmap, Dual axis | Map (choropleth) |
| "Show Me" | Recommend a mark from the shelf contents | — | — |
| Aggregations | SUM, AVG, MEDIAN, COUNT, COUNTD, MIN, MAX | Percentiles, STDDEV | — |
| Calculated fields | Row-level expressions (validated SQL subset) | LOD-style `FIXED` expressions | `INCLUDE`/`EXCLUDE` |
| Table calcs | Running total, % of total, difference / % diff from previous | Moving average, rank | YoY with date alignment |
| Filters | Categorical list, numeric range, date range/relative, Top N | Context filters (ordering) | — |
| Parameters | — | Numeric/categorical parameters used in calcs | — |
| Dashboards | Grid of saved worksheets, global filters | **Action filters** (click a mark to filter other sheets) | Highlight actions |
| Persistence | Save/load workbooks (JSON spec), shareable URL state | Version history per workbook | — |
| Export | CSV of view data, PNG/SVG of chart, the SQL | — | — |

**Viz spec (the core contract).** Every worksheet is a JSON document validated by Pydantic on the backend and by generated TypeScript types on the frontend:

```jsonc
{
  "datasource": "novacart",
  "mark": "bar",
  "encodings": {
    "x": { "field": "channel.name", "type": "nominal" },
    "y": { "metric": "conversion_rate" },              // governed metric
    "color": { "field": "session.device", "type": "nominal" }
  },
  "filters": [{ "field": "date", "op": "between", "value": ["2026-01-01", "2026-06-30"] }],
  "calcs": [{ "name": "is_mobile", "expr": "device = 'mobile'" }],
  "stats": { "interval": "ci95", "controlLimits": false, "shrinkage": false }
}
```

The backend **compiles** this spec to SQL (§6.3), runs it in DuckDB, and returns `{ data, sql, metricMeta, auditFindings }`. The frontend turns it into a Vega-Lite spec. Stats overlays become extra layers: `errorbar`, `errorband`, `rule`.

### 4.2 Governed semantic layer

`semantic/metrics.yml` defines each business metric once:

```yaml
metrics:
  - name: conversion_rate
    label: Conversion Rate
    type: proportion            # drives CI + test selection
    numerator: count_if(session.converted)
    denominator: count(session.session_id)
    unit: session
    format: percent
  - name: aov
    label: Average Order Value
    type: mean
    expr: order.gross_revenue
    unit: order
    robust_alternative: median  # Lens shows median alongside
  - name: revenue_per_session
    type: ratio                 # delta-method CI
    numerator: sum(order.gross_revenue)
    denominator: count(session.session_id)
```

**Metric type → default statistics.** This is the main integration between BI and stats.

| Metric type | CI | Two-group test | Control chart |
|---|---|---|---|
| `proportion` | Wilson | Two-proportion z (Fisher if any expected cell < 5) | p-chart |
| `mean` | t (bootstrap if \|skew\| > 1) | Welch t → Mann-Whitney U if heavily non-normal | X̄-chart |
| `ratio` | **Delta method** | Delta-method z | — |
| `count` | Poisson exact | Poisson rate test (E-test) | c/u-chart |

The `unit` field records the randomization/analysis unit. When a metric's unit differs from the row grain (for example, sessions nested in customers), the engine uses **cluster-robust** standard errors.

### 4.3 Statistical Lens and Blindspot Auditor

**Lens toggle (Traditional ↔ Statistical).** The same views, upgraded in place:
- KPI cards: point estimate ± 95% CI, median next to mean, and a **Signal / Noise** badge based on p-chart / control limits, not a raw MoM delta.
- Trends: CI ribbons, control limits, changepoint markers.
- Category bars: error bars. Small-n bars fade out, with an Empirical-Bayes shrinkage toggle and a funnel-plot view.
- Value distributions: mean bars switch to box/violin, with an "Exclude top 1%" toggle.

**Auditor rules.** These are deterministic and documented, and each one has a test.

| Rule | Trigger on current view | Evidence shown | Opens in Stat Lab |
|---|---|---|---|
| Noise alert | A KPI delta is flagged as a change but sits inside the control limits / CI | p-value, CI, control chart | Hypothesis |
| Mix shift (Simpson's) | The aggregate trend's sign differs from the trend in most subgroups | Kitagawa rate-vs-mix decomposition | Hypothesis (stratified) |
| Small-sample mirage | A top/bottom-ranked category has n below the power threshold | Funnel plot, EB-shrunk rank | Hypothesis (multi-group + BH) |
| Skew distortion | A mean is shown and \|skew\| > 2 or the top 1% holds > X% of the total | Skewness, trim sensitivity | Distribution |
| Confounding risk | Comparing groups whose covariates are imbalanced (SMD > 0.1) | Balance table (standardized mean differences) | Model builder (naive vs adjusted) |
| Multiple comparisons | The view implies more than 10 pairwise comparisons | Count of implied tests, BH-adjusted flags | Hypothesis |

**The auditor corrects for itself.** It runs many checks on each view, so it applies BH-FDR (q = 0.10) across its own findings before showing badges. It is small, but it shows real statistical maturity, and it goes in the README.

Every badge has an **"Investigate in Stat Lab →"** button. The button passes the *compiled cohort SQL* and the matching module, so nothing is exported to CSV.

### 4.4 Stat Lab (built-in modules)

All modules are implemented **through the same plugin API that users get** (§4.5, Tier 3). The built-in tests dogfood the extension system.

1. **Hypothesis and A/B Studio.** Two-group and k-group comparisons. Test selection is automatic from the metric type plus assumption checks, and the user can override it. Reports effect size (Cohen's d / relative lift / odds ratio), bootstrap CI, power, MDE, and BH-FDR for k groups. Includes a **sample-size planner**.
2. **Distribution and Outlier Sensitivity.** Histogram + KDE, Q-Q plot, mean / median / trimmed-mean table, and a trim slider (0–5%) that shows KPI sensitivity live.
3. **Time-Series Intelligence.** STL decomposition, changepoint detection (PELT via `ruptures` on the STL residual, with a CUSUM chart for display), and ETS forecasts with 80/95% prediction intervals.
4. **Model Builder.** See §4.6.

### 4.5 Custom Tests: three tiers

**Tier 1: Configured tests (no code).** Pick any catalog test and set its options: sidedness, α, paired/unpaired, equal variance, continuity correction, exact vs asymptotic. Save it as a named preset, for example *"Weekly CR check: two-sided, α = 0.01, Wilson"*.

**Tier 2: Resampling Test Builder (any statistic, no code).** This is the headline custom feature.
- The user defines a **statistic** as an aggregate expression in the validated SQL subset, for example `quantile_cont(gross_revenue, 0.9)`, `sum(net_margin) / count(*)`, or `median(x) - avg(x)`.
- They choose a **design**: two-group difference or ratio, k-group (max-difference or F-like), paired, or a one-sample statistic against a constant.
- They choose a **null scheme**: permutation (label shuffling), stratified permutation (shuffle within strata, for example within tier), or bootstrap CI only.
- Options: iterations B (default 2,000), seed, alternative hypothesis.
- **Output:** observed statistic, p-value `(1 + #{|T*| ≥ |T|}) / (B + 1)`, percentile/BCa CI, a null-distribution histogram with the observed value marked, and a generated plain-English summary.
- **Engine:** the *resampling compiler* turns the test into **one DuckDB query**. Permutations use deterministic shuffles (`ORDER BY hash(row_id, iter, seed)` inside each iteration). Bootstrap uses hashed index draws joined back to the cohort. The statistic is then aggregated `GROUP BY iter, grp`. It is vectorized and reproducible, and it never runs user code in Python.
- Guardrail: rows × B ≤ 20M on the hosted demo.
- Saved tests become reusable **Test Definitions** with name, statistic, design, scheme, and version. They appear in the Stat Lab catalog next to the built-ins and can run on any cohort with compatible fields.

**Tier 3: Plugin API (code, for developers).**

```python
@register_test
class TrimmedMeanDiff(StatTest):
    id = "trimmed_mean_diff"
    label = "Trimmed-mean difference (Yuen's t)"
    applies_to = {MetricType.MEAN}
    class Params(BaseModel):            # → auto-generated UI form via JSON Schema
        trim: confloat(ge=0, le=0.25) = 0.1
        alternative: Literal["two-sided", "less", "greater"] = "two-sided"
    def run(self, cohort: Cohort, params: Params) -> TestResult: ...
```

- Every test returns a typed `TestResult`: statistic, p, CI, effect size, assumptions[], narrative fields, and the SQL used. That is enough for the UI to render it **with no test-specific frontend code**.
- `docs/PLUGINS.md` walks through adding a test in about 30 lines, and an example PR shows it. This is a strong code-review talking point.
- Arbitrary user Python is **not** executed on the server. Stretch: an in-browser **Pyodide** sandbox for ad-hoc Python tests (§12).

### 4.6 Custom Models

**Builder UI (GUI ↔ formula, two-way).** Drag fields to *Outcome*, *Predictors of interest*, and *Controls*. Add interactions, `log()`, polynomial, and categorical encodings. The formula text updates live, and power users can type the formula directly:

```
net_margin ~ promo_used + C(tier) + tenure_months + promo_used:C(tier)
```

| Family | Must | Should | Could |
|---|---|---|---|
| Linear (OLS) | ✓ with HC3 / cluster-robust SE | WLS | Quantile regression |
| Logistic | ✓ (odds ratios, AUC) | — | — |
| Count | — | Poisson / NegBin GLM | — |
| Regularized / ML | — | Ridge/Lasso, Gradient Boosting (sklearn) with CV | Mixed effects |

**Explain vs predict is a first-class choice.** Each model is tagged as one or the other, and the tag changes the default outputs:
- *Explanatory:* coefficients, CIs, robust SEs, VIF, residual diagnostics (residuals vs fitted, Q-Q, Cook's distance), and **naive vs adjusted coefficients side by side in a forest plot**.
- *Predictive:* time-aware train/test split (to prevent leakage), k-fold CV, RMSE/MAE or AUC/PR-AUC, a calibration plot, and permutation importance.

**Model registry.** Each saved model records its formula, family, options, cohort SQL, a hash of the data snapshot, seed, library versions, metrics, and artifacts. That makes every model **fully reproducible**. Models are versioned (`promo_margin_v3`), and any two can be compared: AIC/BIC, CV score, and an overlaid coefficient forest plot.

**Model-as-a-field.** This is where the "expands Tableau" claim lives. A saved model appears in the Data pane as fields: `ŷ`, `residual`, and `P(y=1)` for logistic. Users can drop them onto any shelf, for example to color customers by predicted churn probability or to plot residuals by region.
- For linear and GLM models whose terms can be expressed in SQL (linear, categorical, interaction, log, polynomial), the fitted equation is **compiled into a SQL expression**. Scoring is pushed down to DuckDB with no data movement. Example: `1/(1+exp(-(β0 + β1*promo_used + CASE tier WHEN 'VIP' THEN β2 ... END)))`
- Other models (splines, sklearn) are scored in Python and materialized to a session table keyed by row id.

**Export to notebook.** Any Stat Lab result or model can be exported as a `.ipynb` / `.py` file with the SQL, data-loading code, and fitting code. It reproduces the numbers exactly, and it is the strongest "this is real" moment for technical reviewers.

### 4.7 Analysis Ledger

Every test and model fit in a session is appended to a ledger: what was tested, on which cohort, and the result. The ledger panel shows:
- the number of hypotheses tested this session,
- a **session-wide BH-adjusted** view ("3 of your 14 findings survive FDR correction"),
- one-click "Export ledger" (Markdown/JSON) as an analysis audit trail.

This deals honestly with the garden-of-forking-paths problem that self-service BI creates, and it is a strong interview talking point.

### 4.8 Dual-audience interpretation card

Each result has four tabs:
1. **Executive summary.** A plain-English takeaway and a recommended action, generated from deterministic templates. It uses hedged language where it should ("associated with", not "causes", for observational models).
2. **Statistical details.** Test statistic, df, p, CI, effect size, and the formulas used.
3. **Assumptions and caveats.** Each check shows pass/warn/fail plus what it means.
4. **Reproduce.** The exact DuckDB SQL and a Python snippet, plus *Export notebook*.

### 4.9 Guided Tour and BYO data

- **Guided Tour:** a floating 6-step tour, one step per story in §5.3. It sets filters, flips the Lens, and opens Stat Lab automatically. The tour is itself a saved workbook plus a script of UI actions, which proves the story dashboard was built *with* the Workbench and not hard-coded.
- **BYO CSV/Parquet:** drag-and-drop upload (≤ 50 MB on the hosted demo). The profiler detects types, roles (id / date / dimension / measure / binary outcome), null rates, cardinality, and skew. It then suggests a starter dashboard, and the Lens, Stat Lab, custom tests, and models all work on the new data.

---

## 5. Flagship dataset: NovaCart E-Commerce and Digital Marketing

The data is synthetic and deterministic (fixed seed), with planted effects. The README says so plainly, and **parameter-recovery tests** prove that the analytics find the planted truth.

### 5.1 Scale
12 months · ~250,000 sessions · ~3.0% conversion (≈7,500 orders, ≈19,000 line items) · ~4,500 customers · 6 channels · 18 campaigns · 6 regions · ~120 products. Size on disk is under 15 MB as Parquet.

### 5.2 Star schema

```mermaid
erDiagram
    dim_date ||--o{ fact_sessions : "date_key"
    dim_date ||--o{ fact_orders : "date_key"
    dim_date ||--o{ fact_campaign_spend : "date_key"
    dim_customer ||--o{ fact_sessions : "customer_id (nullable)"
    dim_customer ||--o{ fact_orders : "customer_id"
    dim_region ||--o{ dim_customer : "region_id"
    dim_channel ||--o{ fact_sessions : "channel_id"
    dim_channel ||--o{ dim_campaign : "channel_id"
    dim_campaign ||--o{ fact_sessions : "campaign_id (nullable)"
    dim_campaign ||--o{ fact_campaign_spend : "campaign_id"
    fact_sessions ||--o| fact_orders : "converts_to"
    fact_orders ||--|{ fact_order_items : "order_id"
    dim_product ||--o{ fact_order_items : "product_id"
    dim_experiment ||--o{ fact_sessions : "variant"

    fact_sessions {
        bigint session_id PK
        int date_key FK
        timestamp ts
        int customer_id FK
        int channel_id FK
        int campaign_id FK
        int region_id FK
        varchar device
        int pages_viewed
        int checkout_latency_ms
        varchar exp_variant
        boolean converted
        bigint order_id FK
    }
    fact_orders {
        bigint order_id PK
        bigint session_id FK
        int customer_id FK
        int date_key FK
        varchar promo_code
        decimal discount_pct
        decimal gross_revenue
        decimal discount_amount
        decimal cogs
        decimal shipping_cost
        decimal net_margin
    }
    fact_order_items {
        bigint order_id FK
        int line_no
        int product_id FK
        int qty
        decimal unit_price
    }
    fact_campaign_spend {
        int campaign_id FK
        int date_key FK
        decimal spend
    }
    dim_customer {
        int customer_id PK
        date signup_date
        int region_id FK
        varchar tier
        varchar acquisition_channel
        boolean is_wholesale
    }
    dim_campaign {
        int campaign_id PK
        varchar name
        int channel_id FK
        date start_date
        date end_date
        decimal budget
    }
    dim_product {
        int product_id PK
        varchar name
        varchar category
        decimal list_price
        decimal unit_cost
    }
    dim_channel {
        int channel_id PK
        varchar name
    }
    dim_region {
        int region_id PK
        varchar name
    }
    dim_date {
        int date_key PK
        date date
        int dow
        int week
        int month
        int quarter
        boolean is_holiday
    }
    dim_experiment {
        varchar variant PK
        varchar experiment
        date start_date
        date end_date
    }
```

**Grain is declared per table** in `semantic/tables.yml`, for example `fact_sessions: one row per web session`. **Data tests** check primary-key uniqueness, FK integrity, non-negative money, `net_margin = gross - discount - cogs - shipping`, and `converted ⇔ order_id IS NOT NULL`.

### 5.3 The six "what traditional BI misses" stories

| # | Story | Traditional BI shows | StatLens reveals | Method | Generator target (asserted in tests) |
|---|---|---|---|---|---|
| 1 | **Phantom Crisis** | Latest-month CR down ~6% MoM (red KPI) | Inside normal noise | Two-proportion z, Wilson CI, p-chart | Relative drop 5–7%, p ∈ [0.2, 0.4], inside 3σ limits |
| 2 | **Mix-Shift Trap** (Simpson's) | Overall CR falls QoQ despite more spend | Every channel improved. Paid Social's volume share grew and pulled the blend down. | Kitagawa rate/mix decomposition | All 6 channel CRs ↑, aggregate ↓, mix effect < −(rate effect) |
| 3 | **Small-Sample Mirage** | One tiny campaign tops the CR leaderboard | It shrinks to near average, and 0 of 18 campaigns survive FDR | Funnel plot, Beta-Binomial EB, BH | Top raw campaign n ≈ 40 sessions, EB rank ≥ 8, BH survivors = 0 |
| 4 | **Whale Skew** | Q3 AOV +18% | Median AOV −4%. Six wholesale orders drive the mean. | Skewness, box/violin, trim sensitivity | Mean Δ +15–20%, median Δ −3 to −5%, γ₁ > 3 |
| 5 | **Confounded Promo** | Promo orders have higher LTV | Promos were targeted at VIPs. Adjusted for tier and tenure, promos *reduce* net margin. | Naive vs adjusted OLS/logit, SMD balance table, forest plot | Naive β > 0, adjusted β < 0 with 95% CI excluding 0 |
| 6 | **The Real Experiment** (new) | Checkout A/B "not significant" at week 2, so it gets killed | Underpowered at week 2, significant at the pre-planned 4-week horizon. Peeking inflates false positives. | Power/MDE planner, two-proportion z, peeking simulation | True lift +6% relative; p(2 wk) > 0.1; p(4 wk) < 0.05 |

There is also a **time-series bonus**: a mobile checkout-latency regression starting in month 9 lowers mobile CR by about 8% relative. It is hidden in weekly seasonality and surfaced through STL + PELT changepoint detection (the changepoint date must be found within ±3 days).

Story 6 provides a randomized counterpart to Story 5's observational confounding. Putting experiment and observational analysis side by side is a strong data-science interview topic.

### 5.4 Sanity check on the numbers (why v2 scaled sessions up)

At ~21k sessions/month and a 3% CR, a 6% relative drop is Δ ≈ 0.0018. The SE of the difference is √(2 · 0.03 · 0.97 / 21,000) ≈ 0.00166, so z ≈ 1.1 and p ≈ 0.27. That matches the story. With v1's 60k sessions at 12.5% CR, the conversion rate itself would have been unrealistic for e-commerce.

---

## 6. Architecture

### 6.1 System diagram

```mermaid
flowchart LR
  subgraph Browser["Browser: React + TS"]
    WB[Workbench<br/>shelves → viz spec]
    LENS[Lens / Auditor badges]
    LAB[Stat Lab + Builders]
    VL[Vega-Lite renderer]
    LEDGER[Analysis Ledger]
  end

  subgraph API["FastAPI (single container)"]
    Q["/query → Viz Compiler (sqlglot)"]
    SEM[Semantic layer<br/>metrics.yml / tables.yml]
    AUD["/audit → Blindspot rules"]
    ST["/tests → Test Registry<br/>(built-ins + custom + plugins)"]
    RS[Resampling Compiler]
    MD["/models → Model Registry<br/>formulaic + statsmodels/sklearn"]
    SQLM[Model → SQL compiler]
    DS["/datasets → Ingest + Profiler"]
    NB["/export → Notebook generator"]
  end

  subgraph Storage
    DEMO[(novacart.duckdb<br/>read-only)]
    SESS[(session workspace<br/>DuckDB + Parquet, TTL 24h)]
    META[(app.sqlite<br/>workbooks, tests, models, ledger)]
  end

  WB --> Q --> SEM
  Q --> DEMO & SESS
  Q --> AUD
  LAB --> ST --> RS --> DEMO & SESS
  LAB --> MD --> SQLM --> Q
  DS --> SESS
  ST & MD & WB --> META
  Q --> VL
  LAB --> NB
  ST --> LEDGER
```

### 6.2 Key design decisions (each recorded as an ADR in `docs/adr/`)

| ADR | Decision | Alternatives considered |
|---|---|---|
| 001 | **DuckDB** as the analytical engine, in-process | Postgres (needs a server, slower OLAP), pandas-only (no SQL story) |
| 002 | **sqlglot AST** for all generated SQL | String templates (injection risk, untestable) |
| 003 | **Vega-Lite** for charts | Plotly (imperative traces, poor fit to a shelf grammar), ECharts |
| 004 | Separate **analytical store (DuckDB)** from the **app metadata store (SQLite)** | One DuckDB for both (DuckDB has a single writer and is a poor OLTP store) |
| 005 | **Metric types** drive the choice of statistical method | Users pick tests manually everywhere |
| 006 | **No server-side user Python.** Custom tests use the SQL-subset + resampling compiler. Plugins are code-reviewed. | Sandboxed exec on the server (hard to secure) |
| 007 | Statistical results are deterministic: seeds are stored on every resampling result | Unseeded (results can't be reproduced) |
| 008 | One Docker image; FastAPI serves the built SPA | Separate frontend host (CORS, two deploys) |

### 6.3 Request flow: a Workbench query
1. The frontend sends a viz spec to `POST /api/query`.
2. The compiler resolves fields and metrics through the semantic layer, chooses joins from the declared relationships (star-join planner), and builds a sqlglot AST: SELECT, aggregates, GROUP BY, filters, and window functions for table calcs. For `stats.interval`, it adds the sufficient statistics (n, sum, sum of squares, successes) to the select list, so CIs are computed **in the same query**.
3. Calculated-field expressions are parsed with sqlglot and checked against the allow-list (columns, arithmetic, CASE, approved scalar and aggregate functions). Anything else is rejected with a precise error.
4. DuckDB executes the query. The result is cached by `hash(compiled SQL + dataset version)`.
5. The auditor rules run on the result plus metric metadata. Findings get BH-adjusted.
6. The response contains `{data, sql (pretty-printed), metricMeta, findings, timingMs}`.

### 6.4 Security model
- **SQL:** AST allow-list. Only `SELECT` is allowed, with no table functions (`read_csv`, `glob`, …), no `ATTACH`, `COPY`, or `PRAGMA`. Identifiers resolve only against the semantic catalog.
- **DuckDB hardening:** query connections attach the demo DB (read-only) and the session workspace, then run `SET enable_external_access = false; SET lock_configuration = true;`. They also set a memory limit and thread cap, and a watchdog calls `interrupt()` after 10 s.
- **Ingestion** runs in a separate short-lived connection that may read only the validated upload path and writes Parquet into the session workspace.
- **Isolation:** an anonymous session cookie maps to a per-session workspace, so visitors never see each other's uploads, tests, or models. A TTL cleanup job removes old workspaces.
- **Limits:** upload ≤ 50 MB, rows × B ≤ 20M for resampling, rate limiting per session.

---

## 7. Tech stack

| Layer | Choice | Notes |
|---|---|---|
| Python | 3.12, **uv** (env and lockfile), **ruff**, **mypy** (strict on `core/`) | uv makes setup a single command |
| API | **FastAPI**, Pydantic v2 | OpenAPI schema is the contract |
| Analytics | **DuckDB**, **sqlglot**, pyarrow | |
| Stats/ML | numpy, scipy, **statsmodels**, scikit-learn, **formulaic** (formula → design matrix), **ruptures** (changepoints) | |
| App metadata | SQLite via SQLModel | Workbooks, tests, models, ledger |
| Frontend | **React + TypeScript + Vite**, **pnpm** | |
| UI kit | Tailwind CSS + **shadcn/ui** (Radix) | Accessible primitives, polished SaaS look |
| Charts | **Vega-Lite** via `react-vega` | |
| State/data | **TanStack Query** (server state), **Zustand** (workbook state) | |
| Interaction | **dnd-kit** (keyboard-accessible drag-and-drop), **react-grid-layout** (dashboards), **CodeMirror 6** (SQL/formula editors), TanStack Table | |
| API client | **openapi-typescript + openapi-fetch**, generated from FastAPI | End-to-end types; drift fails CI |
| Testing | pytest, **hypothesis** (property tests), Vitest, **Playwright** (e2e) | |
| CI/CD | GitHub Actions → build Docker image → deploy | |

---

## 8. Repository layout

```text
stat-bi/
├── README.md                    # Recruiter-first: live link, GIF, 3 bullets, architecture
├── Design Plan.pdf              # v1 (historical)
├── docs/
│   ├── DESIGN.md                # this document
│   ├── adr/                     # 001-duckdb.md … 008-single-image.md
│   ├── PLUGINS.md               # write a custom test in about 30 lines
│   ├── METHODOLOGY.md           # every statistical method, formula, and reference
│   └── CASE_STUDY.md            # the 6 stories written as an analyst report
├── semantic/
│   ├── tables.yml               # grain, keys, relationships
│   └── metrics.yml              # governed metrics + statistical types
├── sql/
│   ├── 01_schema.sql            # star schema DDL
│   └── 02_views.sql             # convenience marts (vw_daily_kpis, vw_channel_funnel)
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py              # FastAPI app, static SPA, session middleware
│   │   ├── api/                 # routers: query, audit, tests, models, datasets, export, ledger
│   │   ├── core/
│   │   │   ├── semantic.py      # YAML loader, catalog, join graph
│   │   │   ├── compiler/        # viz spec → sqlglot AST; calc-field validator
│   │   │   ├── resampling.py    # permutation/bootstrap → single SQL query
│   │   │   └── security.py      # AST allow-list, DuckDB hardening
│   │   ├── stats/
│   │   │   ├── registry.py      # StatTest ABC, @register_test
│   │   │   ├── tests/           # built-in tests (proportions, means, nonparam, …)
│   │   │   ├── intervals.py     # Wilson, t, delta-method, bootstrap
│   │   │   ├── shrinkage.py     # beta-binomial EB
│   │   │   ├── decomposition.py # Kitagawa
│   │   │   ├── timeseries.py    # STL, PELT, ETS
│   │   │   └── multiplicity.py  # BH, Holm
│   │   ├── models/              # formula builder, fitters, diagnostics, registry, to_sql.py
│   │   ├── audit/               # blindspot rules
│   │   ├── ingest/              # upload, profiler
│   │   ├── export/              # notebook generator
│   │   └── db/                  # duckdb + sqlite connection managers
│   ├── data_gen/
│   │   └── novacart.py          # deterministic generator with planted stories
│   └── tests/
│       ├── unit/  property/  calibration/  stories/  golden_sql/  api/
├── frontend/
│   ├── package.json
│   └── src/
│       ├── api/                 # generated OpenAPI client
│       ├── features/
│       │   ├── workbench/       # DataPane, Shelves, Canvas, StatsPane, ShowMe
│       │   ├── dashboard/       # grid, action filters
│       │   ├── lens/            # badges, overlays
│       │   ├── statlab/         # module shells driven by TestResult schema
│       │   ├── builders/        # CustomTestBuilder, ModelBuilder
│       │   ├── ledger/
│       │   ├── tour/
│       │   └── upload/
│       ├── viz/                 # viz spec → Vega-Lite translator
│       └── components/ui/       # shadcn primitives
├── e2e/                         # Playwright: tour, build-a-chart, custom-test, model-as-field
├── Dockerfile                   # multi-stage: pnpm build → python runtime
└── .github/workflows/ci.yml
```

---

## 9. API surface (v1)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/catalog?dataset=` | Fields, metrics, types, hierarchies |
| POST | `/api/query` | Viz spec → `{data, sql, metricMeta, findings}` |
| POST | `/api/calc/validate` | Validate a calculated-field expression |
| GET | `/api/tests` | Catalog: built-in, custom, and plugin tests, each with a JSON-Schema params form |
| POST | `/api/tests/run` | Run a test on a cohort (spec or SQL ref) → `TestResult` |
| POST/GET | `/api/tests/custom` | Create, list, or version custom test definitions |
| POST | `/api/models/fit` | Fit a formula model → coefficients, diagnostics, metrics |
| GET/POST | `/api/models` | Registry: list, save, compare |
| GET | `/api/models/{id}/sql` | Compiled SQL scoring expression (when supported) |
| POST | `/api/datasets/upload` | Ingest CSV/Parquet → profile |
| GET/POST | `/api/workbooks` | Save and load workbooks and dashboards |
| GET | `/api/ledger` | Session ledger + session-wide BH view |
| POST | `/api/export/notebook` | Reproducible `.ipynb` for a result or model |

---

## 10. Quality and verification

### 10.1 Test pyramid
- **Unit:** every statistical function checked against scipy/statsmodels reference values. Fixtures include values generated in R (a script ships in `backend/tests/reference/`).
- **Golden SQL:** viz spec → compiled SQL snapshots. A compiler change shows up as a readable diff.
- **Property-based (hypothesis):** compiled SQL always parses, filters commute, the allow-list rejects every generated malicious expression, and Wilson CIs always lie in [0, 1].
- **Story / parameter recovery:** generate NovaCart and assert every target in §5.3.
- **Data tests:** keys, FKs, and accounting identities (§5.2).
- **API:** contract tests on every router.
- **E2E (Playwright):** Guided Tour completes, build a bar chart with a CI, create and run a custom permutation test, and fit a model then use `ŷ` on a shelf.

### 10.2 CI (GitHub Actions)
`ruff` · `mypy` · `pytest` (with coverage) · `pnpm typecheck` · `eslint` · `vitest` · OpenAPI client drift check · Playwright against the built Docker image · deploy on merge to `master`.

### 10.3 Statistical calibration tests
- **Type-I error:** simulate 2,000 datasets under H₀ for each built-in test and for the resampling engine. The rejection rate at α = 0.05 must fall inside the 99% binomial interval around 0.05.
- **Coverage:** 95% CIs (Wilson, delta method, bootstrap) must cover the true parameter in about 95% of simulations.
- **Power sanity:** the sample-size planner's predicted power matches simulated power within ±3 points.

These tests separate the project from a typical portfolio dashboard: *the statistics are tested, not just the code.*

---

## 11. Deployment and operations
- **Image:** multi-stage Dockerfile. Node stage runs `pnpm build`. Python slim stage installs deps with uv, copies the built SPA, and bakes in `novacart.duckdb` at build time.
- **Host:** any container host with a free or low-cost tier (for example Fly.io, Google Cloud Run, Render, or a Hugging Face Docker Space). Keep one instance warm during active job-search periods so cold starts don't land on a recruiter.
- **Local dev:** `uv run fastapi dev` + `pnpm dev`, with a Vite proxy to the API. Docker is *not* needed locally because CI builds the image.
- **Observability (light):** structured JSON logs, request timing middleware, a `/healthz` endpoint, and an "About this build" footer with the git SHA.

---

## 12. Roadmap and milestones

Effort estimates assume about 15–20 hrs/week. **Every milestone ends with a deploy to the live URL.**

| # | Milestone | Scope | Exit criteria | Est. |
|---|---|---|---|---|
| **M0** | Foundations | Install Python 3.12 + Node LTS + uv + pnpm; scaffold monorepo; CI; Dockerfile; deploy a "hello" page; ADR-001…004 | Live URL serves the SPA and `/healthz`; CI green | 1 wk |
| **M1** | Data and semantic layer | Schema, NovaCart generator (all 6 stories + latency), `tables.yml`, `metrics.yml`, data tests, story-recovery tests | `pytest tests/stories` green; generator under 10 s | 1.5 wk |
| **M2** | Compiler and Workbench core | Viz spec, sqlglot compiler, catalog API, shelves UI, 7 marks, filters, calc fields, SQL Inspector, save/load workbooks | Build any of the v1 four charts from scratch in under 60 s; golden SQL tests | 3 wk |
| **M3** | Stats engine and Lens v1 | Test registry + built-ins, metric-type intervals, Stats pane overlays, Hypothesis and Distribution modules, interpretation cards, Ledger. **First "NovaCart Story" workbook (stories 1 and 4)** | Calibration tests green; Lens toggle works on any worksheet | 2 wk |
| — | **Checkpoint: Portfolio v0.5** | *Already a credible, shareable project* | | |
| **M4** | Custom Models | Model builder (GUI ↔ formula), OLS/logit + robust SE, diagnostics, registry, compare, model-as-field (SQL pushdown), notebook export | Story 5 reproducible in the builder; `ŷ` usable on a shelf | 2 wk |
| **M5** | Custom Tests | Configured presets, resampling compiler + builder UI, plugin API + docs, example plugin | Permutation engine calibration green; custom test saved and rerun on a different cohort | 1.5 wk |
| **M6** | Auditor, time series, tour | Blindspot rules + self-FDR, stories 2/3/6, time-series module, dashboards + action filters, Guided Tour | All 6 stories surfaced by the auditor; tour e2e green | 2 wk |
| — | **Release: Portfolio v1.0** | README, GIF, 90-s video, CASE_STUDY.md | | |
| **M7** | BYO data and polish | Upload + profiler + starter dashboard, accessibility pass, dark mode, perf tuning | Upload a public dataset and run a custom test end to end | 1.5 wk |

**Total:** about 14–15 weeks to v1.0 plus BYO data.

**If time runs short, cut in this order** (the project stays coherent at each step): M7 → dashboards' action filters → Story 6 → time-series forecast (keep STL + changepoint) → plugin API docs (keep the internal registry). **Never cut:** the compiler, Lens, custom resampling tests, model-as-field, calibration tests, or the live deploy.

**Stretch (post-v1):** in-browser Pyodide custom Python tests · propensity-score / IPW alongside regression adjustment · sequential testing (always-valid p-values) for Story 6 · Bayesian A/B · Arrow IPC transport · Postgres/MotherDuck connector · mixed-effects models · natural language → **viz spec** with an LLM (output validated against the same schema, never raw SQL).

---

## 13. Portfolio packaging

- **README (first screen):** live demo button, a 10-second GIF of the Lens toggle, three bullets (BI parity / statistical guardrails / custom tests and models), and an architecture diagram. The engineering depth goes further down.
- **90-second video:** Phantom Crisis → Lens → Stat Lab → custom permutation test → Export notebook.
- **`CASE_STUDY.md`:** the six stories written as an analyst would present them to a VP. This is the writing sample.
- **`METHODOLOGY.md`:** every method with a formula and a citation. It signals rigor to data-science interviewers.
- **Resume bullets** (template; fill in real numbers after the build):
  - *Built a self-service BI tool with a Tableau-style visual builder that compiles visual specs into injection-safe DuckDB SQL through a sqlglot AST compiler (N golden tests, p95 X ms).*
  - *Designed a resampling engine that turns user-defined statistics into single vectorized SQL queries for permutation and bootstrap tests, validated by type-I-error and coverage simulation tests.*
  - *Implemented a formula-based model registry whose fitted GLMs compile to SQL, so predictions can be used as chart fields without moving data.*
- **Pinned GitHub repo** with topics, a social preview image, and a clean commit history (conventional commits, small PRs with descriptions).

---

## 14. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Scope creep (this is a big design) | High | High | Deployable milestones, explicit cut order, v0.5 checkpoint |
| Workbench UX eats all the time | High | Med | Limit marks to 7; Show Me only recommends; reuse shadcn |
| Statistical bugs undermine credibility | Med | High | Reference + calibration tests; METHODOLOGY.md |
| Planted stories look fake | Med | Med | Realistic base rates (§5.4), noise everywhere, a candid "synthetic data" note |
| Hosted demo is cold or down when a recruiter clicks | Med | High | Warm instance, `/healthz` uptime monitor, GIF/video fallback in the README |
| Security hole via calc fields or uploads | Low | High | AST allow-list, DuckDB external-access lock, property tests |
| Vega-Lite limits for a specialty stat plot | Low | Low | Pre-compute data server-side; Plotly allowed for that one view |

---

## 15. Open decisions

| Decision | Recommendation |
|---|---|
| Product name vs repo name (`StatLens BI` / `stat-bi`) | Keep **StatLens BI** as the product name; the repo name is fine |
| Hosting provider | Start with a free container host; make the final choice at M0 |
| Chart library switch (Plotly → Vega-Lite) | **Switch**, per ADR-003 |
| Include Story 6 (experiment) | Yes, but it is the first story to cut if time is short |

---

## Appendix A: Disposition of v1 items

| v1 item | v2 status |
|---|---|
| Executive BI Canvas + SQL Inspector | **Kept, generalized** into the Workbench; the curated dashboard is now a saved workbook |
| Traditional ↔ Statistical Lens toggle | **Kept**; driven by metric types |
| Blindspot Auditor (5 traps) | **Kept + extended** (6 stories, self-FDR, balance check) |
| Stat Lab: Hypothesis, Regression, Time-Series, Distribution | **Kept**; regression grows into the Custom Model Builder |
| Dual-audience card (Exec / Stats) | **Kept + 2 tabs** (Assumptions, Reproduce) |
| 5-step recruiter tour | **Kept** as a 6-step tour |
| BYO CSV upload | **Kept**, moved to M7 |
| `seed_novacart.py` | **Kept**, rescaled and given recovery tests |
| Plotly.js | **Replaced** by Vega-Lite |
| String SQL templates | **Replaced** by the sqlglot compiler |
| Phases 0–5 | **Replaced** by milestones M0–M7 |
