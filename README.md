<img src="assets/icon.svg" width="64" height="64" alt="">

# StatLens BI

**A BI dashboard that audits itself.** Flip one switch and the same charts show which changes are real, which are noise,
and which say the opposite of the truth. DuckDB + FastAPI + React/Plotly.

**Live demo:** [statlens-bi.onrender.com](https://statlens-bi.onrender.com/) (Render free tier: it sleeps when idle, so the first visit takes about a minute to wake and the dashboard can take a minute more to fill; after that it's quick).

![The same dashboard in Traditional BI and with the Statistical Lens](docs/img/w7-hero.gif)

## What traditional BI gets wrong

NovaCart is a synthetic online store (59,000 sessions, 7,634 orders, 18 campaigns, seeded with `SEED = 20261203`) with
traps planted in it. Every number below is what the app returns with default filters.

| Trap | A normal dashboard says | StatLens says |
|---|---|---|
| **Phantom crisis** | November conversion is down **5.47%** (12.99% → 12.28%) | **Inconclusive:** −0.71 pp, 95% CI [−2.09, +0.67], p = 0.31. This volume can only detect about **2.08 pp** a month |
| **Simpson's paradox** | Conversion **fell** 0.39 pp from Q2 to Q3 (13.06% → 12.67%) | **All 6 channels rose** (sign test p = 0.031). Paid Social went from 11.8% to 25.6% of traffic: mix **−0.98 pp**, rate **+0.59 pp** |
| **Small-sample mirage** | *Alumni Pilot* leads 18 campaigns at **22.2%** | That is 4 of 18 sessions. Shrunk to **14.2%**, rank **1 → 7** |
| **Multiple testing** | Some campaigns look like winners | **0 of 18** survive Benjamini-Hochberg (smallest q = 0.265) |
| **Whale skew** | Q3 mean order value **up 17.65%** ($127.77 → $150.31) | The **median fell 3.97%** ($93.30 → $89.60); 6 wholesale orders drive the mean. The mean change is itself **inconclusive**: +$22.54, 95% CI [−$2.84, +$47.93] |
| **Confounded promo** | `SAVE20` orders earn **$6.47 more** net margin | At the same tenure and tier it is associated with **$41.41 less** per order (95% CI [−$49.88, −$32.95], customer-clustered) |
| **Hidden latency step** | Weekly swings hide it | Mobile checkout slowed **170 ms (+20.8%)** on **2026-08-12** and never recovered |

## Feature tour

### Traditional BI ↔ Statistical Lens
Every card starts as a plain executive view and upgrades in place: verdicts (*clear change*, *no meaningful change*,
*inconclusive*), intervals, shrunk rankings, rate-vs-mix splits, and an **Investigate in Stat Lab →** button on each
blindspot.

| Traditional BI | Statistical Lens |
|---|---|
| ![Dashboard, traditional](docs/img/w7-dashboard-traditional.png) | ![Dashboard, statistical lens](docs/img/w7-dashboard-lens.png) |
| ![Chart cards, traditional](docs/img/w7-cards-traditional.png) | ![Chart cards, statistical lens](docs/img/w7-cards-lens.png) |

### Explore and "What changed"
**What changed** sums up the latest period in plain sentences. **Explore** tests a set of candidate findings,
applies one false-discovery correction across all of them (33 on NovaCart, 4 survive), prices them in dollars per
month where it can, and breaks changes into rate and mix.

![Explore view](docs/img/w7-explore.png)

### Stat Lab
Five studios on the active filters, each with a plain-language summary, the statistical details and the SQL:
**Hypothesis & A/B**, **Driver & Confounding**, **Time Series**, **Distribution** and **Event Impact**
(difference-in-differences with a pre-trend check; the latency step comes out at +172 ms against desktop).

| Hypothesis & A/B | Driver & Confounding |
|---|---|
| ![Hypothesis studio](docs/img/w7-statlab-hypothesis.png) | ![Driver studio](docs/img/w7-statlab-driver.png) |

| Time Series | Event Impact |
|---|---|
| ![Time series studio](docs/img/w7-statlab-timeseries.png) | ![Event Impact studio](docs/img/w7-statlab-event-impact.png) |

### SQL Workbench
Every number carries the SQL that produced it. Open it in the workbench, edit it and run it: read-only, in a sandboxed
worker process with memory and time limits.

![SQL Workbench](docs/img/w7-sql-workbench.png)

### Bring your own CSV
Upload a CSV (UTF-8, header row, up to 50 MB and 500 columns) and get an overview card per column; the lens adds checks
for skew, small groups, missing values and multiple comparisons, each handing off to the Stat Lab.

| Overview | With the Statistical Lens |
|---|---|
| ![CSV overview](docs/img/w7-csv-traditional.png) | ![CSV overview with checks](docs/img/w7-csv-lens.png) |

### Methods: how often are we wrong?
A simulation harness runs the production functions on data with a known truth, 500 to 2,000 times per check:
**84 of 95** guarantees within target, **7 borderline**, **4 outside**, plus 10 deliberately naive contrast cases
that show what each safeguard buys. The app publishes every row on its **Methods** page
([how it works](docs/validation/README.md), [per method](docs/methodology.md)).

![Methods validation page](docs/img/w7-methods.png)

A two-minute **guided tour** (`/?tour=1`) walks the traps on the live data.

## Quick start

Needs **Python 3.12** with [`uv`](https://docs.astral.sh/uv/) and **Node.js LTS**.

```bash
# API on :8000
cd backend
uv sync
uv run python -m app.db.seed_novacart
uv run python -m uvicorn app.main:app --reload

# UI on :5173, in a second terminal
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. For the single-image Docker build and the hosted demo, see
[`docs/deploy.md`](docs/deploy.md).

```bash
cd backend && uv run python -m pytest -q && uv run ruff check .     # tests, including the planted traps
cd backend && uv run python -m app.validation.run --fast            # validation harness, quick run
cd frontend && npm run lint && npm run build
cd frontend && npx playwright install chromium && npm run test:e2e  # needs ports 8000 and 5173 free
```

## Tech stack

| Layer | Stack |
|---|---|
| Data | DuckDB 2.x: star schema, governed `vw_*` views, one database file per upload |
| Backend | Python 3.12, FastAPI, Pydantic v2, NumPy, pandas, SciPy, statsmodels, scikit-learn |
| Frontend | React 18, TypeScript (strict), Vite, Tailwind, Zustand, Plotly, CodeMirror |
| Quality | pytest, ruff, ESLint, Playwright with axe, a simulation harness, GitHub Actions |

Design details: [architecture](docs/architecture.md) · [methodology](docs/methodology.md) ·
[API contract](docs/contracts/API.md) · [product spec](docs/DESIGN.md)

## How it was built

By a team of AI agents (Claude and Gemini) run as parallel **lanes**: each task had a written brief, its own git
worktree and branch, an exclusive set of files, and tests as the definition of done. A contract (schemas, API and data
spec) was frozen first so lanes could work in parallel; the trap tests and the data generator were written by different
providers; and the repository, not a chat, was the memory. The operating model, briefs and build log are in
[`docs/workflow/`](docs/workflow/WORKFLOW.md).

## Honest limitations

- **Synthetic data.** NovaCart was built to contain these traps. It shows what the methods catch, not how often real
  businesses fall into them. The comparisons are observational: adjusted associations are not causal effects.
- **Very unequal, skewed groups** (40 vs 400, 50 vs 1,000) give 9-11% false positives on mean differences instead of 5%.
  These four checks are marked as expected failures in the test suite, and the app warns when it sees the pattern.
- **Event Impact with autocorrelated weeks:** improved, target not met (about 6.5% false positives instead of 5%; far
  worse if the whole weekly gap series is autocorrelated, and short windows are not corrected at all).
- **Changepoints:** on series that are both autocorrelated and trending, the STL + CUSUM detector raises a false alarm
  about **a quarter to 30%** of the time (not a harness row; [how it was measured](docs/methodology.md#12-stl-and-cusum-changepoints)).
  Curved drifts can also read as steps.
- **SQL sandbox:** workers run as the same OS user without file-system or network isolation, and macOS has no memory cap.
  See [the residual risks](docs/architecture.md#4-sql-workbench-sandbox).
- **No authentication or multi-tenancy.** One year of data, so no annual seasonality.
