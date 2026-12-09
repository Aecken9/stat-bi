# BOARD — task ledger & file ownership

The orchestrator owns this file. Lane agents may only (a) flip their own row's **Status**, and
(b) append to *Contract Change Requests* and *Handoff Log*. Status values: `todo` · `ready` (deps met)
· `doing` · `review` (PR open) · `done` (merged) · `blocked`.

Provider key: **C** = Claude Code (Pro) · **G** = Gemini via Antigravity (Google AI Pro). Model is a default;
the orchestrator may override it in the brief.
Gemini models: from Wave 3 on (user, 2026-12-04), Gemini **lanes** run on **Hydrogen** (`gemini-4-hydrogen`,
the "Flash" tier). **Neon** (`gemini-4-neon`, the "Pro" tier) stays for cross-provider reviews and for fix passes
on the W2 lanes already running on it.
From 2026-12-05 (user): lean on Gemini again (quota full): Gemini reviews and fix passes on **Neon**; new lanes default to Gemini where they fit; the statistics audit stays on Claude.

## Waves
| Wave | Lanes running in parallel | Gate to the next wave |
|---|---|---|
| W0 Foundation | L-CONTRACT (C) · L-SCAFFOLD (G) | `schemas.py` + mocks + CI merged; `npm run build` and `pytest` green on master; orchestrator generates `frontend/src/api/types.ts` |
| W1 Core | L-TRAPTEST (C, short) → L-DATA (G) · L-STATS (C) · L-FE-SHELL (G) | `test_traps.py` green; stats unit tests green; dashboard renders from mocks |
| W2 Engine & Lens | L-API (C) · L-BIQ (G) · L-FE-LENS (G) · L-FE-LAB (G) | every endpoint live; UI switched from mocks to the real API |
| W3 Experience | L-CSV-API (C) · L-CSV-UI (C, was G) · L-TOUR (C, was G) · L-STATS-CP (C) · L-DOCS (G) → L-E2E (C) | Playwright E2E green on the guided tour + CSV flow |
| W4 Finished dashboard | L-POLISH (C/G) on the backlog · user explores the dashboard | done: the user explored the dashboard and delivered two statistical audits plus their own review (2026-12-07); consolidated in `docs/stats-audit.md`, which replaces L-STATS-AUDIT |
| W5a Foundations | L-CONTRACT-W5 (C) · L-STATS-CORE (C) · L-EXPLAIN (G) | Wave 5 pins merged; `services/inference.py` tested and stats-verified; glossary, Term, ConceptCard, VerdictPill and EvidenceBadge merged |
| W5b Honest numbers | L-KPI (C) · L-LAB-TESTS (G) · L-LAB-DRIVER (C) · L-LAB-DIST (G) · L-LAB-TS (G) · L-LENS-CARDS (C) | every §3–§4 verdict in `docs/stats-audit.md` applied; stats-verifier clean; e2e green — PASSED 2026-12-08 (#24–#29) |
| W6a Contract pins | L-CONTRACT-W6 (G) | Wave 6 pins in `API.md`, `schemas.py`, hardened `database.py`, `services/{sql_guard,comparison}.py`, stub routers, mocks, regenerated `types.ts`, and W6b briefs merged; cross-provider review (Claude) to pass before W6b |
| W6b Insight engine & SQL | L-VIZ · L-INSIGHTS · L-DID · L-SQL-API · L-SQL-UI | Explore mode, What-changed brief, Event Impact studio, core charts with cross-filtering and the SQL Workbench live; workbench security review passed |
| W7 Proof & hardening | L-VALIDATE (simulation harness + Methods page) · E2E for new features · README refresh · ui-qa and accessibility sweep · release (orchestrator) | Phase 5 checklist in DESIGN.md §5 all ticked |

## Lanes
| ID | Wave | Prov / model | Owns (may edit) | Depends on | Brief | Status |
|---|---|---|---|---|---|---|
| L-CONTRACT | W0 | C / Sonnet (plan mode) | `backend/pyproject.toml`, `backend/uv.lock`, `backend/app/{__init__,schemas,main}.py`, `backend/tests/test_schemas.py`, `frontend/src/mocks/**`, `docs/contracts/**`, `.github/**` | — | `briefs/W0-L-CONTRACT.md` | done |
| L-SCAFFOLD | W0 | G / Gemini 4 Hydrogen | `frontend/**` except `src/mocks`, `src/api/types.ts`; `docs/img/w0-shell.png` | — | `briefs/W0-L-SCAFFOLD.md` | done |
| L-TRAPTEST | W1 | C / Sonnet | `backend/tests/test_traps.py`, `backend/tests/conftest.py` | L-CONTRACT | `briefs/W1-L-TRAPTEST.md` | done |
| L-DATA | W1 | G / Neon | `sql/**`, `backend/app/db/**` | L-TRAPTEST | `briefs/W1-L-DATA.md` | done |
| L-STATS | W1 | C / Sonnet | `backend/app/services/{__init__,hypothesis,modeling,timeseries,distributions,interpret}.py`, `backend/tests/test_stats_*.py` | L-CONTRACT | `briefs/W1-L-STATS.md` | done |
| L-FE-SHELL | W1 | G / Neon | `frontend/src/components/{HeaderBar,KpiStrip,DashboardGrid,SqlDrawer}*`, `frontend/src/App.tsx`, `frontend/src/state/**`, `frontend/package.json`, `frontend/package-lock.json`, `docs/img/w1-*.png` | L-SCAFFOLD | `briefs/W1-L-FE-SHELL.md` | done |
| L-API | W2 | C / Sonnet | `backend/app/main.py`, `backend/app/routers/**`, `backend/app/services/blindspots.py`, `backend/tests/test_api_*.py`, additions to `backend/tests/conftest.py` | L-BIQ, L-STATS | `briefs/W2-L-API.md` | done |
| L-BIQ | W2 | G / Neon | `backend/app/services/bi_queries.py`, `sql/03_audit_queries.sql`, `backend/tests/test_bi_queries.py`, additive changes to `sql/02_semantic_views.sql` | L-DATA | `briefs/W2-L-BIQ.md` | done |
| L-FE-LENS | W2 | G / Neon | `frontend/src/components/lens/**`, `frontend/src/charts/**`, `frontend/src/components/{DashboardGrid,KpiStrip}.tsx`, `docs/img/w2-lens-*.png` | L-FE-SHELL | `briefs/W2-L-FE-LENS.md` | done |
| L-FE-LAB | W2 | G / Neon | `frontend/src/components/StatLab/**`, `frontend/src/App.tsx`, `frontend/src/state/**`, `docs/img/w2-lab-*.png` | L-FE-SHELL | `briefs/W2-L-FE-LAB.md` | done |
| L-CSV-API | W3 | C / Sonnet | `backend/app/services/{profiler,upload_queries}.py`, `backend/app/routers/**`, `backend/app/main.py`, `backend/tests/test_csv_*.py`, additions to `backend/tests/conftest.py` | L-API | `briefs/W3-L-CSV-API.md` | done |
| L-CSV-UI | W3 | C / Sonnet (from G) | `frontend/src/components/{CsvUploadModal.tsx,DatasetOverview/**,HeaderBar.tsx,StatLab/**}`, `frontend/src/App.tsx`, `frontend/src/state/**`, `docs/img/w3-csv-*.png` | L-FE-LAB | `briefs/W3-L-CSV-UI.md` | done |
| L-STATS-CP | W3 | C / Sonnet | `backend/app/services/{timeseries,blindspots}.py`, `backend/tests/test_stats_timeseries*.py`, `backend/tests/test_api_story.py` | L-API | `briefs/W3-L-STATS-CP.md` | done |
| L-TOUR | W3 | C / Sonnet (from G) | `frontend/src/components/GuidedTour.tsx`, `frontend/src/tour/**`, `frontend/src/main.tsx`, `docs/img/w3-tour-*.png` | L-FE-LENS, L-FE-LAB | `briefs/W3-L-TOUR.md` | done |
| L-DOCS | W3 | G / Hydrogen | `README.md`, `docs/methodology.md`, `docs/architecture.md`, `docs/img/readme-*.png` | W2 done | `briefs/W3-L-DOCS.md` | done |
| L-E2E | W3 | C / Sonnet | `frontend/e2e/**`, `frontend/playwright.config.ts`, `frontend/package*.json` (devDep + script), `frontend/tsconfig*.json`, `frontend/eslint.config.js`, `.github/workflows/ci.yml` (e2e job), `.gitignore` | L-CSV-API, L-CSV-UI, L-TOUR | `briefs/W3-L-E2E.md` | done |
| L-POLISH | W4 | C / Sonnet | `frontend/src/**` (types.ts by regeneration only), `backend/app/**` (`schemas.py` only for API.md Wave 4 pins), `backend/tests/**`, `frontend/e2e/**` (keep green), `README.md`, `docs/architecture.md`, `docs/img/**` | W3 done | `briefs/W4-L-POLISH.md` | done |
| L-CONTRACT-W5 | W5a | C / Sonnet | `docs/contracts/API.md` (Wave 5 pins), `backend/app/schemas.py`, `backend/tests/test_schemas.py`, `frontend/src/mocks/**`, `frontend/src/api/types.ts` (regenerated), stub-only edits in `backend/app/routers/**` and `frontend/src/**` | W4 done | `briefs/W5-L-CONTRACT-W5.md` | done |
| L-STATS-CORE | W5a | C / Sonnet | `backend/app/services/inference.py`, `backend/tests/test_stats_inference.py` | W4 done | `briefs/W5-L-STATS-CORE.md` | done |
| L-EXPLAIN | W5a | G / Neon | `frontend/src/components/explain/**`, `frontend/src/explain/**`, `frontend/src/theme.ts`, additive `Term`/ⓘ wrapping in `frontend/src/{components,charts}/**`, `frontend/e2e/**` (keep green), `docs/img/w5-explain-*.png` | W4 done | `briefs/W5-L-EXPLAIN.md` | done |
| L-KPI | W5b | C / Sonnet | `backend/app/routers/{kpis,bridge}.py`, new `services/kpi_*.py`, KPI tests, `frontend/src/components/{KpiStrip,RevenueBridge*}.tsx`, bridge slot in `DashboardGrid.tsx`, KPI/bridge mocks (shared-file rules: `briefs/W5b-COMMON.md`) | L-STATS-CORE, L-CONTRACT-W5, L-EXPLAIN | `briefs/W5-L-KPI.md` | done |
| L-LAB-TESTS | W5b | G / Neon | `backend/app/services/hypothesis.py`, hypothesis handler in `routers/statlab.py`, hypothesis tests, `StatLab/{HypothesisModule,ChannelBreakdown}.tsx`, hypothesis mocks (shared-file rules: `briefs/W5b-COMMON.md`) | L-STATS-CORE, L-CONTRACT-W5, L-EXPLAIN | `briefs/W5-L-LAB-TESTS.md` | done |
| L-LAB-DRIVER | W5b | C / Sonnet | `backend/app/services/modeling.py`, regression handler in `routers/statlab.py`, regression tests, `StatLab/RegressionModule.tsx`, regression mocks (shared-file rules: `briefs/W5b-COMMON.md`) | L-STATS-CORE, L-CONTRACT-W5, L-EXPLAIN | `briefs/W5-L-LAB-DRIVER.md` | done |
| L-LAB-DIST | W5b | G / Neon | `backend/app/services/distributions.py`, distribution handler + `aov` builder, distribution/AOV tests, `StatLab/DistributionModule.tsx`, `lens/AovOverlay.tsx`, AOV lens builder + card, mocks (shared-file rules: `briefs/W5b-COMMON.md`) | L-STATS-CORE, L-CONTRACT-W5, L-EXPLAIN | `briefs/W5-L-LAB-DIST.md` | done |
| L-LAB-TS | W5b | G / Neon | `backend/app/services/timeseries.py`, time-series handler, time-series tests, additive latency-percentile columns in `sql/02_semantic_views.sql`, `StatLab/TimeSeriesModule.tsx`, mocks (shared-file rules: `briefs/W5b-COMMON.md`) | L-STATS-CORE, L-CONTRACT-W5, L-EXPLAIN | `briefs/W5-L-LAB-TS.md` | done |
| L-LENS-CARDS | W5b | C / Sonnet | `backend/app/services/blindspots.py`, `trend`/`channel`/`campaigns` builders, `test_api_story.py` + `test_lens_*.py`, `frontend/src/components/lens/**` except `AovOverlay.tsx`, their lens builders and cards, mocks (shared-file rules: `briefs/W5b-COMMON.md`) | L-STATS-CORE, L-CONTRACT-W5, L-EXPLAIN | `briefs/W5-L-LENS-CARDS.md` | done |
| L-W5-POLISH | W5 polish | G / Neon | `frontend/src/explain/glossary.ts`, `frontend/src/components/{DashboardGrid.tsx,lens/{Aov,Channel,Campaigns}Overlay.tsx,StatLab/{Distribution,TimeSeries}Module.tsx}`, `frontend/e2e/distribution.spec.ts`, `backend/app/{routers/{charts,statlab},services/{distributions,timeseries}}.py` (format only), `backend/tests/test_api_endpoints.py` (format only), `docs/img/w5-l-lens-cards-after-campaigns-revenue*.png` | W5b done | — | review |
| L-CONTRACT-W6 | W6a | G / Neon | `docs/contracts/API.md` (Wave 6 pins), `backend/app/schemas.py`, `backend/app/db/database.py` (B5 read-only hardening), `backend/app/services/{sql_guard,comparison}.py`, `backend/tests/test_schemas.py`, `frontend/src/mocks/**`, `frontend/src/api/types.ts` (regenerated), stub-only routers in `backend/app/routers/**` + `main.py`, `docs/workflow/briefs/W6-*.md`, `docs/workflow/BOARD.md` (additive) | W5b done | `briefs/W6-L-CONTRACT-W6.md` | review |
| L-VIZ | W6b | G / Neon | `backend/app/routers/channel_economics.py`, new `services/viz_*.py`, additive trend/KPI updates in `routers/{charts,kpis}.py`, `frontend/src/components/{ChannelEconomics*,DashboardGrid,KpiStrip,HeaderBar}.tsx`, `frontend/src/{charts,state}/**`, `dashboard-channel-economics` + trend mocks (shared-file rules: `briefs/W6-COMMON.md`) | L-CONTRACT-W6 | `briefs/W6-L-VIZ.md` | review |
| L-INSIGHTS | W6b | G / Neon | `backend/app/routers/insights.py`, new `services/insights*.py`, `backend/tests/test_insights_*.py`, `frontend/src/components/insights/**`, additive session-budget state + `App.tsx`/`HeaderBar.tsx` slots, `insights-*.json` mocks (shared-file rules: `briefs/W6-COMMON.md`) | L-CONTRACT-W6 | `briefs/W6-L-INSIGHTS.md` | review |
| L-DID | W6b | C / Sonnet | `backend/app/routers/event_impact.py`, new `services/did.py`, additive `event_impact` options in `services/profiler.py` & `routers/datasets.py`, `backend/tests/test_*did*` + `test_api_event_impact.py`, `StatLab/EventImpactModule.tsx`, additive 5th tab in `StatLabWorkbench.tsx` + `urlSync.ts`, `statlab-event-impact` mock (shared-file rules: `briefs/W6-COMMON.md`) | L-CONTRACT-W6 | `briefs/W6-L-DID.md` | review |
| L-SQL-API | W6b | C / Sonnet | `backend/app/routers/sql_workbench.py`, `backend/app/services/{sql_workbench,sql_guard}.py`, `backend/tests/test_sql_*.py`, additive `SqlTimeoutError` handler in `main.py`, `sql-*.json` mocks (shared-file rules: `briefs/W6-COMMON.md`) | L-CONTRACT-W6 | `briefs/W6-L-SQL-API.md` | review |
| L-SQL-UI | W6b | G / Neon | `frontend/src/components/SqlWorkbench/**`, additive triggers in `HeaderBar.tsx` & `SqlDrawer.tsx` & `App.tsx`, CodeMirror deps in `frontend/package*.json` (shared-file rules: `briefs/W6-COMMON.md`) | L-CONTRACT-W6 | `briefs/W6-L-SQL-UI.md` | review |

## Contract Change Requests
| # | Lane | File | Change | Why | Decision |
|---|---|---|---|---|---|
| 1 | L-CONTRACT | `AGENTS.md` | In "Hard rules", replace `sql: string[]` with `sql: SqlTrace` (`{label, sql, params}[]`) | AGENTS.md disagrees with `docs/contracts/API.md`; `schemas.py` follows API.md, and the SQL Inspector needs the labels and params | accepted 2026-12-03 (AGENTS.md updated) |
| 2 | L-TRAPTEST | `docs/contracts/DATA_SPEC.md` | Under "Semantic views", pin the columns `test_traps.py` reads (views may have more): `vw_monthly_kpis(month, sessions, orders)`; `vw_channel_funnel(channel, month, sessions, orders, spend)`; `vw_campaign_performance(campaign_id, sessions, orders)`, one row per campaign; `vw_order_values(order_id, customer_id, order_ts, gross_revenue, net_margin, promo_code, is_wholesale)`, one row per order; `vw_customer_ltv(customer_id, tier, tenure_days, lifetime_revenue)`, one row per customer; `vw_mobile_latency_daily(date, device, avg_checkout_latency_ms)`, one row per day for at least `mobile` and `desktop`, all 365 days. `month` and `date` are DATE columns (`month` = first day of the month). Quarterly sessions and orders in `vw_channel_funnel` must sum exactly to `vw_monthly_kpis`, so both views assign each order to the same month | DATA_SPEC names the views but no columns, so L-DATA and the tests need one agreed list. Names follow the fixtures' SQL traces where they have them | accepted with changes 2026-12-03 (see DATA_SPEC) |
| 3 | L-TRAPTEST | `docs/contracts/DATA_SPEC.md` | T3: state the EB estimator: Beta(α, β) fitted by maximum likelihood on the beta-binomial marginal of the 18 campaigns; shrunk rate = (α + k)/(α + β + n) | The rank depends on it. On the mock campaigns, maximum likelihood (α≈298, β≈1955, as in the fixture) ranks the small campaign 7th; unweighted method of moments ranks it 1st. L-STATS `eb_beta_binomial_shrink` and L-API should use the same estimator | accepted with changes 2026-12-03 (see DATA_SPEC) |
| 4 | L-TRAPTEST | `docs/contracts/DATA_SPEC.md` | State the readings the tests use. T4: order value = `gross_revenue`. T5: a SAVE20 user has ≥ 1 SAVE20 order; naive LTV compares purchasers only; the OLS and the promo share by tier are per order. T6: the reference step is a least-squares fit with day-of-week effects and a linear trend, sized relative to the mean before it; CUSUM dates the new level from the day after |S_t| peaks; "single" / "none" = no further mobile step, and no desktop step, of ≥ 7.5% (searched ≥ 21 days from the year's ends and ≥ 7 days from the first step). A short bump that reverts is diluted by a one-edge step fit and may pass | The T1–T6 table leaves these open | accepted with changes 2026-12-03 (see DATA_SPEC) |
| 5 | L-API | `backend/tests/test_schemas.py` | Replace the parametrized `test_stub_route_serves_its_fixture` with a test of the one remaining stub: `def test_upload_stub_serves_its_fixture():` then `response = call("datasets-upload")`, `assert response.status_code == 200, response.text`, `assert response.json() == load("datasets-upload")`. Keep the file's other tests | Live routes cannot equal the stub fixtures, so 13 of its 14 cases fail and CI's backend job on the L-API PR stays red until this lands (the new test also passes on today's `master`). `test_api_*.py` cover the live routes; CI has no prebuilt database, so any live-route test needs a seeded fixture such as `api_client`. Verified on a clean copy of the branch: 380 passed | accepted, applied on master |
| 6 | L-API | `docs/contracts/API.md` (and `backend/app/schemas.py` for `delta_pct`) | Wave 2 pin 1: (a) two-group binary `power` and `mde_pp` may be null (sparse cells use Fisher's test); (b) `interpretation.details.statistics` keys depend on the request: `shift_ms` only for latency with a detected shift, `shift`/`shift_pct` only with a shift, logit fits have `auc` instead of `r2`, `naive_<term>`/`adjusted_<term>` follow the first predictor; (c) make KPI `delta_pct` nullable for a zero previous value, which is sent as 0 today | Real cohorts produce all three. A zero baseline currently reads as "0% change" | (a)(b) accepted, see API.md pin 5; (c) deferred to W3/W4 |
| 7 | L-API | `docs/contracts/API.md` | Wave 2 pin 2: decide what the Statistical Lens does when a cohort is too small for a chart's overlay (campaigns: fewer than two campaigns; AOV: under 3 orders in a quarter, or no promo comparison). Option: send `data` without `lens_overlay` | L-API ships 422 `insufficient_data` with a message naming what is missing, so switching lens replaces data that Traditional BI shows | accepted: omit lens_overlay, keep data (API.md pin 5) |
| 8 | L-API | `backend/app/services/timeseries.py` (L-STATS) | Refine each accepted changepoint's date with a least-squares two-mean split inside its segment | When a range ends soon after a step, or a cohort is small, the CUSUM split can date it far too early (the mobile step of 08-12 as 08-01). L-API now hides such steps from the card and overlay, but the Stat Lab still shows them, and no card appears where a refined date could be reported. A `stats-verifier` scratch test of the refinement on a single break read 08-12 in all 16 cohorts tried; multi-shift segments untested || accepted 2026-12-04: W3 lane L-STATS-CP |
| 9 | L-CSV-API | `backend/tests/test_schemas.py` | **Blocks CI on the L-CSV-API PR.** Replace `test_upload_stub_serves_its_fixture` with: `def test_upload_answers_with_its_model(monkeypatch, tmp_path):` then `monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))`, `response = call("datasets-upload")`, `assert response.status_code == 200, response.text`, `s.DatasetUploadResponse.model_validate(response.json())` | The upload route is live, so it cannot answer with the stub fixture. The old test also writes a dataset into `backend/data/uploads/` on every run. Verified on copies: branch 549 passed, `master` (60a1e02) 406 passed; `ruff` clean | accepted 2026-12-04, applied on master |
| 10 | L-CSV-API | `docs/contracts/API.md` (Wave 3 pins), `frontend/src/mocks/datasets-upload_7f3a9c-overview.json` | Pin what L-CSV-API had to decide: (a) `multiple_comparisons` tests a group only when it and the rest have ≥ 30 values and vary, and for a 0/1 metric expect ≥ 5 ones and zeros; evidence adds `groups_skipped`; with fewer than 2 testable groups there is no check. (b) A `hypothesis` preset on a continuous metric carries `groups` (two groups of ≥ 30); the fixture's presets omit it, which pin 4 makes `bad_filter`. (c) A numeric time-series metric is the **mean** per period (`rows` is the count). (d) Predictors list categorical columns with 2–50 values only; `small_n` is one check per column. (e) Consider narrowing the `id` rule: any all-distinct integer column (e.g. a revenue in whole units) and any all-distinct column ending in "id" (`amount_paid`) becomes `id` and drops out of the overview and Stat Lab | (a) Welch as pinned reported p = 1.5e-152 for a 2-row constant group, and false `warn` in 22–71% of null simulations with rare 0/1 or zero-inflated data (stats-verifier). (b)–(d) the pins leave them open or they could not run. (e) implemented as pinned | accepted 2026-12-04 as API.md Wave 3 pin 4: (a)–(d) as proposed; (e) narrowed, the `id` role needs an id name |
| 11 | L-TOUR | `frontend/src/components/StatLab/RegressionModule.tsx`, `frontend/src/components/DashboardGrid.tsx` (and its lens overlays) | Add `data-testid="regression-forest-plot"` to the "Naive vs. Adjusted Forest Plot" card; if cheap, also test ids on the campaigns "Funnel Plot" and order value "Quarterly AOV" buttons | The tour finds the forest card by its heading text and a Tailwind class, and the two buttons by their visible text, so a wording or style change would break steps 3-5 without a build error | accepted 2026-12-05: forest plot id added by L-CSV-UI (#18); the two DashboardGrid button ids go to L-POLISH |
| 12 | L-CSV-UI | `docs/contracts/API.md` (Wave 3 pins), `backend/app/schemas.py` | Give `/api/statlab/options/{dataset}` the values of each `hypothesis.group_by` entry, e.g. `group_values: Record<string, string[]>` | A categorical grouping column may have 2–50 values, but the only list the UI has for an upload is the overview card's top 10 (date parts are derived from the date card's min and max; NovaCart's months, quarters and campaigns are still constants in the frontend). Stubbed: the two-group form offers the top 10 plus the pair a preset names. (#9 and #10 are L-CSV-API's, #11 is L-TOUR's) | accepted in principle 2026-12-05, deferred to W4 (L-POLISH) |
| 13 | L-CSV-API | `backend/app/schemas.py`, `docs/contracts/API.md` (Wave 3 pin 2), generated types, `CheckCallout.tsx` (L-CSV-UI) | Make `OverviewCheck.investigate` optional (`StatLabPreset \| None = None`), omit it when no module can run, and hide the Investigate button then | Pin 2 wants both that `small_n` and `missing` fire and that every check carries a runnable preset. A table with no usable numeric column and no usable date column has no runnable Stat Lab call. Stubbed: the check fires, its message says nothing can run, and its preset is a `distribution` of that column, which answers `bad_filter` or `insufficient_data` | deferred to W4 (orchestrator) |
| 14 | L-CSV-API | `docs/contracts/API.md` (Wave 3 pins 2 and 4a) | Replace Welch in `multiple_comparisons`: a pooled-SE z or exact test for 0/1 metrics, and a rank test (Mann-Whitney) or a resampling test for other metrics | `stats-verifier` null simulations of the pinned rule, share of tables that falsely `warn`: skewed or zero-inflated metrics 0.19–0.75 (normal control 0.05–0.08; Mann-Whitney with BH 0.08 on one zero-inflated case); 0/1 up to 0.18 (20 groups of 500 at 3%; pooled-SE z 0.05). The check's own preset usually disagrees. Today only a caution in the message of a significant check on a skewed metric | deferred to W4 (orchestrator) |
| 15 | L-POLISH | `.github/workflows/ci.yml` (`lane-ownership` job) | **PR #20 fails this check by design.** Let the job accept `backend/app/schemas.py` on `lane/L-POLISH-*`, or merge PR #20 with it red | The brief gives L-POLISH `schemas.py` for API.md Wave 4 pins 1–3, but the job refuses any `schemas.py` change outside `lane/L-CONTRACT`. The diff holds only the three pins (`cross-reviewer`), `types.ts` is regenerated from it, and `docs/contracts/**` is untouched. Reverting would drop deliverable 2 | open |
| 16 | L-KPI | `docs/contracts/API.md` (mock list, line 15) | Add `dashboard-chart-revenue_bridge` to the mock-name list. Then L-KPI (or the orchestrator) copies `frontend/src/mocks/w5/dashboard-chart-revenue_bridge.json`, already the full live response, to `frontend/src/mocks/dashboard-chart-revenue_bridge.json` | Wave 5 pin 3 says L-KPI adds the name to the mock list when the bridge serves real numbers, but the W5b lanes may not edit `docs/contracts/**`. `test_mock_files_match_the_names_in_api_md` fails if the main fixture exists without the name, so the card's mock mode reads the `w5/` example for now. **Also asks approval for the `backend/tests/test_schemas.py` edits already on the branch** (W5b-COMMON wants a CCR for any schema-test change; pins 0, 2 and 3 force all four): (a) the KPI fixture test checks the verdict's interval on the change instead of `lens` (pin 2 drops `lens`); (b) the T1 fixture test reads `verdict.state == "inconclusive"` and the verdict p within 5e-3 of the pooled p (clustering moves it, 0.3081 to 0.3126 live); (c) `test_w5_example_changes_its_fixture` skips a `{}` patch (pin 0: the applied part leaves the patch); (d) the bridge stub test becomes `test_revenue_bridge_answers_with_the_pinned_models` (strict model validation of `data` and `lens_overlay`) | accepted (orchestrator, 2026-12-08): the test_schemas.py edits approved; the mock name, main fixture and ENDPOINTS entry added on master |
| 17 | L-LENS-CARDS | `backend/tests/test_schemas.py` | In `test_w5_example_changes_its_fixture`, let a fully applied patch be `{}`: `patch = json.loads((W5_DIR / f"{name}.json").read_text(encoding="utf-8"))`, then `if name != BRIDGE and patch: assert w5(name) != load(name)`. Then empty `w5/dashboard-chart-channel.json`, `w5/dashboard-chart-campaigns.json` and `w5/dashboard-blindspots.json` | API.md pin 0 asks the lane that fills a field to remove that part from the `w5/` patch, but this lane fills all of those three patches, and an empty patch fails the test. They are left as they were, so `test_schemas` still validates their illustrative values (e.g. `tau_pp: 0.715`, the old Simpson wording) laid over the live fixtures. The trend patch keeps only `expected_range` (not delivered, see the handoff) | accepted 2026-12-08 (orchestrator): keep the fully applied patches, no `test_schemas.py` change; the trend patch keeps `expected_range` for W6 L-VIZ |
| 18 | L-W5-POLISH | `docs/contracts/API.md` (Wave 2 pin 4 & Wave 5 pin 6), `frontend/src/components/StatLab/{types,HypothesisModule}.tsx`, `frontend/src/mocks/statlab-hypothesis.json` | Add a clustered t-test identifier (e.g. `two_proportion_cluster_t`) to the allowed `result.test` values for two-group binary hypothesis tests when `clustered_by` is set and the statistic is `t` (with `G − 1` df) instead of `z`, and decide whether `result.t` / `df` should replace or sit alongside `result.z` | API.md Wave 2 pin 4 currently allows only `two_proportion_z` for two-group binary results (Wave 5 pin 6 added only `quantile_diff`), and fixture key checks plus `BinaryHypothesisResult` in `frontend/src/components/StatLab/types.ts` pin `result.test == "two_proportion_z"` and `result.z`. Consequently `services/hypothesis.py` emits `result.test = "two_proportion_z"` even when `interpretation.details.statistics` reports clustered `t` (`t = -1.010`, `df = 6351`). Left unchanged to respect the contract | accepted (orchestrator, 2026-12-08): implemented in PR #31 (L-CONTRACT-W6) as `two_proportion_t_clustered` (`HypothesisTestName`); follow-up for L-LAB-TESTS owner in W6 to emit it |
| 19 | L-SQL-API | `backend/tests/test_schemas.py` | Approve two edits beyond the pre-authorized `W6_STUB_ENDPOINTS` removal (already on the branch): (a) `test_w6_sql_export_stub_and_error_routes` drops its stub-export header asserts (kept: the 404 and event-impact cases); (b) in `test_sql_query_and_export_endpoints_enforce_sql_guard`, the literal-`?` case asserts `status in (200, 404)` instead of `200` | Both call the live SQL routes through the module `client`, which has no seeded database in CI, so a live route answers 404. The forbidden, syntax and `bad_filter` cases still pass without a database (`precheck_sql` runs before the dataset is opened). The live 200 and export headers are asserted in `test_sql_workbench.py` (`api_client`) | accepted (orchestrator, 2026-12-09) |
| 20 | L-SQL-API | `docs/contracts/API.md` (Wave 6 pin 4b.1), `docs/DESIGN.md` §6.1 | Decide the hard memory cap for workbench queries: either (a) run them in a worker process under an OS memory limit (Windows Job Object / `RLIMIT_AS`) that is killed on timeout, or (b) record that the pinned in-process design is accepted for a local single-user app with the residual risk below | **Security review (Claude cross-reviewer) still holds this as a BLOCKER (B3).** DuckDB 2.0.1 builds some values in one step that `conn.interrupt()` cannot stop and that `memory_limit` does not fully track. The guard now bounds every size-controlled function (`range`/`generate_series` lists, `repeat`, `lpad`/`rpad`, `list_resize`, `format`/`printf`, `bar`, `bitstring`) by a statement-wide 256 KB budget, but growth through `replace`/`regexp_replace` nesting and `\|\|` chains across CTE columns cannot be bounded statically: a 279-char nested `replace` reached 2.26 GB at 8 levels (10 GB extrapolated at 9). Only an OS-level cap closes it; that changes pin 4b's execution model, so it is not done in this lane | accepted as residual risk (user, 2026-12-09): option (b), recorded in API.md §4b (3ab958b); the OS-level worker sandbox is a W7 hardening item, required before any shared or hosted deployment |

## Handoff Log
<!-- Append one block per finished lane, via docs/workflow/playbooks/lane-handoff.md -->

### L-CONTRACT — 2026-12-03 — Claude / Sonnet 5.5
- Delivered:
  - `backend/` uv project (Python 3.12): `pyproject.toml` (pytest `traps` marker, ruff rules), `uv.lock`
  - `backend/app/schemas.py`: models for every type and request/response in API.md
  - `backend/app/main.py`: stub app, CORS for :5173, 11 path operations (the chart route serves 4 charts), contract error shape for bad requests
  - `frontend/src/mocks/*.json`: 14 fixtures; the stub serves these files directly
  - `backend/tests/test_schemas.py`: fixtures, routes, OpenAPI, errors, cross-fixture totals, T1–T6
  - `.github/workflows/ci.yml`: a `detect` job replaces the job-level `hashFiles()`; lane guard kept
  - `docs/contracts/API.md`: "v1 conventions" and informative fixture shapes (percent values are in percent: 12.0 = 12%)
- Verified: `uv sync --locked` ok · `uv run ruff check .`: "All checks passed!" · `uv run pytest -q`: 70 passed, 1 warning (Starlette deprecates httpx in TestClient) · live uvicorn served `/api/health` and `/openapi.json` with 11 paths · openapi-typescript 7.13.0 on that spec gives one `Filters`, `alpha?`, `horizon?` · CI result: see the PR checks
- Measured (mock fixtures, not the real DB):
  - T1: Oct 565/4620, Nov 517/4480, drop 5.6%, p = 0.31
  - T2: overall 13.39% → 13.06%, all 6 channels up, Paid Social share +11.0 pp, rate +0.40 pp, mix −0.73 pp, campaign spend up
  - T3: Alumni Pilot n = 18, raw 27.8% → shrunk 13.3% (rank 7), 0/18 pass BH (min q = 0.40)
  - T4: mean AOV +18.0%, median −4.0%, 6 wholesale orders, Q3 skew 18.5
  - T5: naive promo +5.55 USD (p = 0.002), adjusted −29.87 USD (p ≈ 1e-51), max VIF 2.0, promo share VIP 60.8% vs Standard 6.8%
  - T6: step on 2026-08-12, +170 ms (+20.8%), p = 0.001
- Deviations from brief / new deps: new Python deps fastapi, uvicorn[standard], duckdb, pandas, numpy, scipy, statsmodels, scikit-learn, pydantic, python-multipart; dev pytest, ruff, httpx. The fixture generator was a throwaway seeded script (`SEED = 20261203`) and is not committed. Pre-PR review was the Claude `cross-reviewer` (no blockers; findings fixed); the Gemini cross-provider review is still due.
- Open questions / follow-ups:
  - CCR #1 (AGENTS.md `sql` shape).
  - L-DATA / orchestrator: if every Paid Social session carried a `campaign_id`, T2's low Paid Social rate would likely make those campaigns significant and break T3's "0 of 18". The mock campaign rows are a smaller sample that doesn't add up to the channel totals.
  - L-TRAPTEST / L-STATS: on the mock latency series, robust STL bends the trend around the step, and CUSUM on its residuals misses 2026-08-12 by more than 7 days. Non-robust STL, or CUSUM on observed − seasonal, finds it.
  - L-API: unknown routes and wrong methods still return FastAPI's `{detail}` body; API.md has no error code for them.
  - L-TRAPTEST's PR will be red until L-DATA lands. Later API tests may need a seed step in CI.

### L-SCAFFOLD — 2026-12-03 — Gemini 4 Hydrogen (Antigravity)
- Delivered: Vite + React 18 + TypeScript (strict) + Tailwind + ESLint + Plotly scaffold (`frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, `frontend/tsconfig*.json`, `frontend/tailwind.config.ts`, `frontend/eslint.config.js`), single-source theme tokens emitting RGB channels (`frontend/src/theme.ts`), generic typed API client wired to `frontend/src/mocks/*.json` via `VITE_USE_MOCKS=1` (`frontend/src/api/client.ts`; temporary `mocks-tmp/` and fallback removed after L-CONTRACT merged), shared Plotly layout/lazy wrapper (`frontend/src/charts/layout.ts`, `frontend/src/charts/PlotlyChart.tsx`, `frontend/src/charts/PlotlyChartInner.tsx`), executive SaaS app frame (`frontend/src/App.tsx`, `frontend/src/main.tsx`, `frontend/src/index.css`, `frontend/index.html`, `frontend/src/vite-env.d.ts`), and shell screenshot (`docs/img/w0-shell.png`).
- Verified: `cd frontend && npm ci && npm run lint && npm run build` green (0 lint errors/warnings; `tsc -b && vite build` 57 modules, main chunk 161.56 kB + lazy `PlotlyChartInner` chunk 4,691.71 kB); `VITE_USE_MOCKS=1 npm run build` green (all 14 real mock fixtures emitted as lazy chunks only in mock build); live dev server verified against real `src/mocks/health.json` with 0 console/network errors and `docs/img/w0-shell.png` recaptured via T3 `preview_snapshot`.
- Measured: Sticky header computed `backgroundColor` = `rgba(255, 255, 255, 0.95)`, sidebar computed `width` = `232px`, `/api/health` resolved `OK · novacart-mock-20261203`, 5 KPI placeholders and 4 Plotly chart cards rendered at 1440×960 with `displayModeBar: false`.
- Deviations from brief / new deps: Added devDependencies `vite@^7`, `@types/node@^22`, `openapi-typescript`, `@types/plotly.js`, and `@types/react-plotly.js`. Captured `docs/img/w0-shell.png` via T3 `preview_snapshot` after `npx -y playwright screenshot` reported missing local Playwright browser executable.
- Open questions / follow-ups: Generate `frontend/src/api/types.ts` via `npm run gen:types` at the W0 gate and switch `Lens`/`Badge` in `src/App.tsx` to generated types.

### W0 gate — 2026-12-03 — orchestrator: PASSED
- Merged: PR #5 (L-CONTRACT), PR #4 (L-SCAFFOLD); `master` at 70ff14c, CI run 47213960705 green
- Verified on `master`: `ruff check` clean · `pytest -q`: 70 passed · `npm ci`, `npm run lint`, `npm run build` ok
- Generated `frontend/src/api/types.ts` (openapi-typescript 7.13.0, from the stub API); lint and build still ok
- Dispatched: L-TRAPTEST, L-STATS, L-FE-SHELL. L-DATA follows the L-TRAPTEST merge

### L-FE-SHELL — 2026-12-03 — Gemini 4 Neon (Antigravity)
- Delivered:
  - `frontend/src/state/{lens,urlSync,index}.ts`: zustand store (`useDashboardStore`) for global `lens`, `filters`, `activeNav`, and `statLabPreset`, bidirectionally synced to URL query params using repeated keys (`getAll`/`append`, preserving commas/whitespace and unrelated params like `?tour=1`), real calendar date validation (`isValidIsoDate`), `pushState` on view switches and Stat Lab handoffs (`?preset=` + `history.state`), and `popstate` hydration that restores or clears `statLabPreset`.
  - `frontend/src/components/HeaderBar.tsx`: dataset switcher (`GET /api/datasets`, including unknown `?dataset=` fallback option), draft-buffered date-range inputs rejecting partial years and inverted ranges with inline validation, accessible multi-select filter popovers for Channel, Region, Device, and Customer Tier (`GET /api/dashboard/filter-options`), active filter counter + reset, and keyboard-accessible `Traditional BI ↔ Statistical Lens` toggle.
  - `frontend/src/components/KpiStrip.tsx`: 5 live KPI cards (`POST /api/dashboard/kpis`) with tabular numerals, directional delta badges, negative-safe compact USD formatting (`-$21.5k`), refetch `Updating…` cue + disabled **View SQL** while loading/errored, and `data-slot="kpi-blindspots"` (`aria-live="polite"`) showing blindspot audit loading/error (`Audit unavailable`) states; in Statistical Lens mode, renders 95% CI ranges, AOV median callout, and icon+text Signal/Noise/Warning badges with p-values.
  - `frontend/src/components/DashboardGrid.tsx`: 4 plain Plotly chart cards (`trend` with Conversion line on overlaying `y2` in front of `y` Sessions bars; `channel` with dynamic period labels + Overall; `campaigns` horizontal leaderboard with Top 10 / All 18 toggle; `aov` Quarterly AOV / Promo LTV with dynamic labels) accepting per-chart `Record<ChartId, ChartSlotState>` (`{ data, loading, error }`), per-card error/updating states, screen-reader severity labels on blindspot badges, **View SQL** (disabled when stale/loading/errored), and named slots (`renderBlindspotSlot`, `renderLensOverlay`) for `L-FE-LENS`.
  - `frontend/src/components/SqlDrawer.tsx`: native `<dialog>.showModal()` modal slide-over with explicit `Tab`/`Shift+Tab` focus trap, background inertness, `Escape` + focus restoration, lossless SQL tokenizer (comments `-- ...`, strings, scientific notation `1e-3`, `?` placeholders), bound parameter chips, and verbatim `entry.sql` copy.
  - `frontend/src/App.tsx`: replaced W0 placeholders and hand-written types with `components["schemas"][...]` from `src/api/types.ts`; independent per-chart fetches clearing stale data on failure; separate `useEffect([filters])` for blindspot audit (no refetch on lens toggle, clears stale audit on filter change, surfaces error state); preserved named slots for `L-FE-LAB`, `L-CSV`, and `L-TOUR`.
  - `docs/img/w1-traditional.png`, `docs/img/w1-statistical-lens.png`, `docs/img/w1-sql-drawer.png`: retaken verified full-page screenshots at 1440×1380.
- Verified: `cd frontend && npm ci`: 480 packages, 0 vulnerabilities · `npm run lint`: clean (0 errors/warnings) · `npm run build`: `tsc -b && vite build` ok (67 modules, main chunk 206.62 kB) · `VITE_USE_MOCKS=1 npm run build`: ok (14 mock chunks emitted only in mock build) · live dev runs verified in headless preview: (1) failed requests (non-mock server with no backend) rendered 6 `[role="alert"]` errors (`Audit unavailable`, KPI error, 4 per-card chart errors), 0 stale charts, and all 5 `View SQL` buttons disabled; (2) `Investigate in Stat Lab` → browser `Back` restored Dashboard & cleared preset → `Forward` restored Stat Lab & `hypothesis` preset; (3) SQL `<dialog>` trapped `Tab`/`Shift+Tab` across its 4 buttons and `Escape` closed + restored focus to `View SQL`; (4) URL `?tour=1&dataset=custom_unknown&date_from=2026-13-45&channels=Search%2C%20Brand&channels=Email` preserved `?tour=1` and `"Search, Brand"` across lens toggle, dropped invalid date, and showed `custom_unknown (Unknown)` in dataset `<select>`.
- Measured (rendered from NovaCart mocks):
  - KPIs (Traditional BI → Statistical Lens): Sessions `4,480` (`-3.0%`, 95% CI `[4,337, 4,623]`, `Noise · p = 0.92`), Conversion `11.54%` (`-5.6%`, 95% CI `[10.64%, 12.51%]`, `Noise · p = 0.31`), Revenue `$57,095` (`-10.2%`, 95% CI `[$50.7k, $63.5k]`, `Noise · p = 0.36`), AOV `$110.44` (`-1.8%`, 95% CI `[$103.07, $117.80]`, `Median $81.35`, `Noise · p = 0.70`), Net margin `$23,984` (`-9.6%`, 95% CI `[$21.5k, $26.5k]`, `Noise · p = 0.36`).
  - Charts: Channel Overall `13.39% → 13.06% (-0.33 pp)` while all 6 channels rise; Campaigns #1 `Alumni Pilot 27.8%`; AOV Q2 `$115.99` → Q3 `$136.87` (`+18.0%`); 7 blindspots surfaced across KPI + 4 chart slots in Lens mode.
- Deviations from brief / new deps: Added runtime dependency `zustand@^5.1.0` (specified in brief). Playwright MCP was not available in this environment, so screenshots were captured via T3 `preview_snapshot` (same approach as `L-SCAFFOLD`).
- Open questions / follow-ups:
  - `L-FE-LENS`: `DashboardGrid` now takes `charts: Record<ChartId, ChartSlotState>` (`{ data, loading, error }`) and `KpiStrip` accepts `blindspotsLoading` / `blindspotsError`; mount chart overlays via `DashboardGrid`'s `renderLensOverlay` / `renderBlindspotSlot` props and `KpiStrip`'s `renderBlindspotSlot` prop.
  - `L-FE-LAB`: consume `useDashboardStore((s) => s.statLabPreset)` inside `data-slot="statlab-workbench"` (now persisted in `?preset=` + `history.state` across reloads and Back/Forward).
  - `L-TOUR`: mount the guided tour bar into `data-slot="guided-tour"`; unrelated URL params like `?tour=1` are preserved by `serializeStateToSearch`, and filters use repeated query params (`?channels=A&channels=B`).

### L-TRAPTEST — 2026-12-03 — Claude / Sonnet 5.5
- Delivered:
  - `backend/tests/conftest.py`: session fixtures that build the DB with `app.db.seed_novacart.build(path)` (in process and in a new process) and open it read-only; tests skip only while the module file is missing
  - `backend/tests/test_traps.py`: 10 tests marked `traps` (T1–T6, determinism, real views and their columns, view row rules, dataset sizes); trap statistics computed from the views with scipy/statsmodels
  - PR: https://github.com/Aecken9/stat-bi/pull/7
- Verified: `uv sync` ok · `uv run ruff check .`: "All checks passed!" · `uv run pytest -q -rs`: 70 passed, 10 skipped (`app.db.seed_novacart does not exist yet`) · `--collect-only`: 10 tests · CI result: see the PR checks · `stats-verifier` and `cross-reviewer` run, findings fixed, no blockers · Gemini cross-provider review of 0d6ebce: no blockers, 3 SHOULD and 3 NIT
- Measured (throwaway fake views shaped from the mock fixtures, not the real DB; orders, customers and desktop latency were synthetic):
  - T1 drop 5.64%, p = 0.31 · T2 rate +0.40 pp, mix −0.73 pp, Paid Social share +11.0 pp · T3 n = 18, raw 27.8% → 13.3% (rank 7), 0/18, min q = 0.40
  - T4 mean AOV +18.0%, median −4.0%, 6 wholesale orders, skew 18.5 · T6 step 2026-08-12, about +20%, CUSUM on the same day
- Review fix pass (after Gemini; rebased on 6a4dbf2):
  - Tests follow the new DATA_SPEC sections: every `vw_*` is a view in `main` and `vw_daily_kpis` exists; `month`/`date` are DATE; row grain per view; funnel and monthly KPIs agree month by month; `spend` and `tenure_days` as defined; dataset sizes ±5%; unique channel × month in T2
  - SHOULD 3 / CCR #3 and NIT 3: the EB fit (κ in [1e-2, 1e6], sum-of-logs likelihood) and STL (default seasonal window) already complied, so no statistic is computed differently; no subagents run
  - NIT 2 (`C(tier)` baseline): kept as DATA_SPEC writes it
  - Checked on throwaway views outside the repo: a coherent fake passes the 4 structure and determinism tests; each of 13 planted flaws fails the matching one; T1–T6 still pass on the earlier trap-shaped data
- Deviations from brief / new deps: no new deps. Beyond the brief: view, row-rule and size tests (the last two from review), and a third build in a new process for determinism. In the first pass the stats-verifier ran before its fixes; the fixes were rechecked with its scripts and by the cross-reviewer.
- Open questions / follow-ups:
  - CCRs #2–#4 are decided (DATA_SPEC). L-STATS must use the T3 estimator in `services/modeling.py`.
  - L-DATA: keep daily mean latency noise at about 4% or less, with no large one-day spikes. In simulations with a +20% step, the spec's non-robust STL CUSUM starts missing at about 6% noise, and a single +50% outlier day made it miss half the time. The fixture latency series already has a 4.5% secondary step against the 7.5% limit.
  - T3's rank rests on tiny differences when the campaigns are no more spread than binomial (the L-DATA brief asks for κ < 1e4; the tests don't assert it). T6 can pass a short bump that reverts.
  - This fix pass has not had a second cross-provider review.

### L-STATS — 2026-12-03 — Claude / Sonnet 5.5
- Delivered (`backend/app/services/`, pure functions; every public engine returns a dataclass with an `interpretation`):
  - `__init__.py`: `SEED`, `InsufficientDataError`, input cleaning · `interpret.py`: shared `Interpretation` builders
  - `hypothesis.py`: `compare_two_groups` (Welch / Mann-Whitney / two-proportion z, reason logged as the first assumption; seeded bootstrap CI, effect size, power, MDE; `as_api_result()` / `as_api_charts()`), `wilson_ci` (+ array helper `wilson_bounds`), `bh_fdr`
  - `modeling.py`: `naive_vs_adjusted` (OLS/logit, R²/AUC, VIF), `kitagawa_decomposition`, `eb_beta_binomial_shrink` (marginal-MLE prior, exact binomial vs pooled rate, BH, funnel limits)
  - `timeseries.py`: `stl_decompose` (non-robust), `cusum_changepoints`, `forecast` (ETS, 80/95% PIs), `analyze_timeseries` (all three under one interpretation)
  - `distributions.py`: `describe`, `trim_sensitivity`, `histogram_payload`, `kde_payload`, `qq_payload`, `iqr_outliers`
  - `backend/tests/test_stats_{hypothesis,modeling,timeseries,distributions,interpret}.py`
- Verified (after rebase on 7f02120): `uv sync --locked` ok · `uv run ruff check .`: "All checks passed!" · `uv run pytest -q`: 236 passed, 10 skipped (traps: no seed module yet), 1 warning (Starlette/httpx) · `uv run pytest -q tests/test_stats_*.py`: 166 passed · first pass: `stats-verifier` reported 21 defects and one caller note, fixed with regression tests or disclosed; `cross-reviewer`: no blockers, SHOULDs 1–4 and 3 of 5 NITs fixed · CI result: see the PR checks
- Measured (engines on the W0 mock fixtures, not the real DB):
  - T1: z = −1.0156, p = 0.3098, diff −0.69 pp, power 0.17, MDE 1.86 pp
  - T2: total −0.33 pp, rate +0.40 pp, mix −0.73 pp, Simpson detected
  - T3: prior α = 298.1, β = 1955.4; Alumni Pilot 27.8% → 13.3% (rank 7); 0/18 significant, min q = 0.40
  - T4: Q3 mean 136.87, median 81.23, skew 18.52, 192 upper-fence outliers; Q2 vs Q3 Mann-Whitney p = 0.097
  - T5: no rows in the mocks; on seeded synthetic data (true promo effect −30) the naive effect is positive and the adjusted one negative
  - T6: 2026-08-12, +170.0 ms, p = 0.001 (CUSUM on observed − seasonal)
- Deviations from brief / new deps: no new deps. Added `analyze_timeseries`. OLS switches to HC3 errors when Breusch-Pagan p < 0.05 (with a leverage-1 row: HC1, or classical if a predictor term depends on that row); two-proportion p-values come from Fisher when an expected cell is < 10 (power/MDE then null). STL keeps the statsmodels seasonal window 7, as DATA_SPEC now says (the mock note says 35). `services` imports models from `app.schemas`.
- Open questions / follow-ups:
  - L-API, time series: call `analyze_timeseries(series, freq, horizon)`. Missing dates are interpolated, so fill true zeros first. `cusum_changepoints(stl.resid)` alone locates the T6 step (`peak_date`) but reports no changepoint; pass `level=stl.deseasonalized`.
  - L-API, errors: map `InsufficientDataError` → `insufficient_data`, other `ValueError` → `bad_filter`. Engines need only 2 values per group; n < 30 is flagged in `assumptions`, so L-API decides whether to reject it.
  - L-API / L-FE-LAB: continuous hypothesis results differ from the binary fixture (`diff`, `mde`, `mde_units`, `estimand`, `df`; charts `group_summaries`, `bootstrap_diff`). `p_value`, `power`, `mde` and median CIs can be null. L-API computes `promo_share_pct_by_tier`.
  - Changepoint limits: steps on a strong trend, reverting shifts and evenly spaced steps can be missed; p-values are optimistic under strong autocorrelation (flagged). Weekly settings are tested on synthetic data only.
  - Not done: bootstrap takes a few seconds at ~30k rows per group; short-series forecast intervals are too narrow (flagged under 30 periods).
- Review fix pass (Gemini review of 0e7c7b9: no BLOCKERs, 6 SHOULD, 4 NIT):
  - CCR #3: κ = α + β bounded to [1e-2, 1e6]; the log-likelihood cancels the ln κ terms exactly and uses Stirling's series for large arguments (memory does not grow with the counts). An underdispersed case hits the cap and keeps rank 7 under reordering. Against `fit_beta_binomial` in `test_traps.py` on 22 data sets: shrunk rates within 1.3e-6 pp, same rank for the top campaign
  - SHOULDs 1–6 fixed, each with a test that fails on the old engines: leverage-1 rows no longer use float64 HC3; zero-mean trim sensitivity (material above 0.05 SD); skewed data with mean = median claim no direction; notes name the Newcombe fallback; no MDE when alpha ≥ 0.8; `horizon` is validated on short series and the forecast spread is `forecast_resid_sd` (`resid_sd` stays STL's)
  - NITs, all 4 fixed: infinities rejected in `bh_fdr` / `wilson_ci`; no more splitting once `max_changepoints` is reached (ends are still trimmed) and `block_length` ≥ series length is an error; the reversal headline no longer says "lowers/raises"
  - `stats-verifier` on the fix diff: no numerical defects; 3 low (a note, a docstring, an over-claiming test), fixed in wording and the test, not re-verified
- T6 against DATA_SPEC (CCR #4): `stl_decompose` matches (`period=7`, seasonal window 7, non-robust; residuals equal statsmodels) and `cusum_changepoints(stl.resid).peak_date` is the day after |S_t| peaks (tested; 2026-08-12 on the mock). Differences, all in the engine's own detection, not in the tests:
  - `analyze_timeseries` dates accepted shifts on observed − seasonal, because residual-only CUSUM cannot accept or size a step the trend has absorbed. Over 60 synthetic seeds per setting (step 123–250 ms, drift 0–40 ms a year) the two dates differ in 3–18 runs; the residual rule is at most 1 day from the truth, the engine at most 5
  - `magnitude` is mean after − mean before on that series, not the least-squares step with weekday effects and trend: with 40 ms a year of drift it reads 186–189 ms for a true 170 (the reference reads 164–170)
  - Acceptance is p ≤ 0.01, ≥ 1 noise SD, step beats line and 14-day segments, not the tests' 7.5% "single"/"none" rule
- Follow-up for the orchestrator: if the reported T6 date must equal the tests' reading, `analyze_timeseries` could date accepted shifts from the residual peak nearby (not done here).

### Orchestrator notes after L-STATS merged — 2026-12-03
- For the Wave 2 briefs (L-API, L-FE-LAB): pin the continuous-metric hypothesis result keys (they differ from the binary mock, some can be null) in API.md; call `analyze_timeseries`; map `InsufficientDataError` to `insufficient_data`.
- Open design deviation (with the user): `analyze_timeseries` dates a shift on observed − seasonal, so its date can differ from the DATA_SPEC residual reading by a few days (both within ±7 on synthetic data).

### L-DATA — 2026-12-03 — Gemini 4 Neon (Antigravity)
- Delivered:
  - `sql/01_schema.sql`: NovaCart star schema (`dim_customers`, `dim_campaigns`, `dim_products`, `fact_sessions`, `fact_orders`) with PK/FK/unique constraints matching `docs/contracts/DATA_SPEC.md`.
  - `sql/02_semantic_views.sql`: 8 governed views in `main` (`vw_daily_kpis`, `vw_monthly_kpis`, `vw_channel_funnel`, `vw_campaign_performance`, `vw_order_values`, `vw_customer_ltv`, `vw_mobile_latency_daily`, `vw_sessions`) with DATE `month`/`date` columns, non-fan-out `spend` aggregation, fixed `2026-11-30` `tenure_days`, and session-grain filtering (`vw_sessions`: timestamp/date/month, channel, campaign_id, device, region, customer tier, checkout_latency_ms, converted, and order values).
  - `backend/app/db/database.py` & `backend/app/db/__init__.py`: `get_conn(dataset="novacart", read_only=True)` (with `config={"enable_external_access": False}` on read-only connections), `db_session(...)`, `load_csv(path, table, *, dataset=None, overwrite=False)` (copies CSV to a safe temp filename to prevent glob expansion, validates non-empty non-binary UTF-8 & non-zero rows in a temp DuckDB file before atomic `os.replace`, raises `InvalidUploadError` or `DatasetExistsError`), `dataset_path()`, and `list_datasets()`.
  - `backend/app/db/seed_novacart.py`: vectorized deterministic generator (`SEED = 20261203` with `np.random.SeedSequence` child generators), clean baseline + modular `plant_*()` functions for T1–T6, stable `mergesort` ordering, atomic temp-file build + `os.replace`, `build(path: Path) -> dict[str, float]` returning measured view statistics, and CLI `__main__` entrypoint.
- Review fix pass (after Claude PR #9 review of `06ea808`):
  - **B1**: all customer signups placed strictly before `2025-12-01` (`tenure_days >= 366`): `0` pre-signup sessions/orders, stationary monthly VIP order share (`0.303`–`0.341`), zero unplanted `analyze_timeseries` level shifts in daily revenue or net margin, and Q3 basket shift genuinely drives T4's median drop (`shift OFF: -1.39%` → `shift ON: -3.97%`).
  - **S1**: removed the artificial Oct–Nov slump; honest `2.22%` expected Oct→Nov dip (`0.990×` Oct, `0.968×` Nov), Nov vs Apr–Sep conversion `z = -1.097, p = 0.2725` (`> 0.05`).
  - **S2**: Campaigns 1–17 attributed purely independently of `converted` from eligible `(channel, date)` sessions; Campaign 18 (`Alumni Pilot`, `n = 18, k = 4`) is the planted small-sample mirage (`p = 0.30` vs Referral and vs pooled). Result: `0/18` significant vs own channel (`min q = 0.9400, min p = 0.2246`), `0/18` vs pooled (`min q = 0.2647`), and no attributed-vs-unattributed gap in any channel (`Email p = 0.2473`, `Paid Search p = 0.3967`, `Paid Social p = 0.7951`, `Referral p = 0.5128`).
  - **S3**: `fact_sessions.region` matches `dim_customers.region` for all identified sessions (`0` mismatches).
  - **S4**: wholesale whale accounts have varied pre-window signup dates (`2024-03-09`..`2025-05-05`), irregular non-monotonic quantities (`[88, 55, 110, 65, 95, 60]`), exact catalog COGS (`0` mismatches vs `round(quantity * unit_cost, 2)`), and B2B wholesale trade breaks in `discount_amount`.
  - **S5–S8, N1, N5, N6**: added `vw_sessions`; staged CSV copies prevent glob expansion (`d[1].csv` verified); empty/whitespace/header-only/binary/invalid-UTF-8 uploads raise `InvalidUploadError` leaving no DB behind; read-only connections set `enable_external_access=False` (concurrent read-only connections + blocked `read_csv_auto`/`COPY TO` verified); `mergesort`, atomic DB build (`os.replace`), and `overwrite=False` (`DatasetExistsError`) implemented.
- Verified: `uv sync` ok · `uv run ruff format --check app/db/` ok · `uv run ruff check .`: "All checks passed!" · `uv run python -m app.db.seed_novacart` (twice): 0.76s and 0.79s (< 20s), all 34 measured metrics identical · `uv run pytest -q -m traps -rs`: 10 passed, 236 deselected (0 skipped) · `uv run pytest -q`: 246 passed, 1 warning (0 skipped) · B1/S1–S8/N1/N5/N6 checks + `analyze_timeseries` audit all passed.
- Measured (from `backend/data/novacart.duckdb` semantic views, `SEED = 20261203`):
  - Sizes: `fact_sessions` 59,000 · `fact_orders` 7,634 · `dim_customers` 4,500 · `dim_products` 120 · `dim_campaigns` 18 · `regions` 6 · `vw_sessions` 59,000 rows (7,634 converted)
  - T1 (Phantom Crisis): Oct 600/4,620 (12.9870%) → Nov 550/4,480 (12.2768%), relative drop 5.47%, z = −1.019, p = 0.3080; Nov vs Apr–Sep z = −1.097, p = 0.2725
  - T2 (Simpson's Paradox): overall Q2 13.0640% → Q3 12.6710%, all 6 channels rise (Direct 12.75% → 13.06%, Email 15.81% → 17.76%, Organic Search 13.38% → 13.78%, Paid Search 13.51% → 13.83%, Paid Social 6.99% → 7.28%, Referral 14.13% → 14.45%), Paid Social share +13.86 pp, spend Q2 $12,975 → Q3 $15,709, Kitagawa rate effect +0.589 pp, mix effect −0.982 pp
  - T3 (Small-Sample Mirage): Campaign 18 (`Alumni Pilot`) n = 18, k = 4, raw 22.222% (#1) → EB shrunk 14.221% (rank 7), pooled 13.849%, prior α = 30.47, β = 193.93 (κ = 224.4), 0/18 significant vs pooled (min q = 0.2647), 0/18 vs own channel (min q = 0.9400)
  - T4 (Whale Skew): Q2 n = 1,940 (mean $127.77, median $93.30) → Q3 n = 1,964 (mean $150.31, median $89.60), mean AOV +17.65%, median AOV −3.97% (shift OFF: −1.39% → shift ON: −3.97%), 6 Q3 wholesale orders (6 all periods), Q3 skewness γ₁ = 18.37
  - T5 (Confounded Promo): naive LTV `SAVE20` users $649.99 vs others $174.77; naive `net_margin ~ promo` +$6.47 (p = 0.00525); controlled OLS `net_margin ~ promo + tenure_days + C(tier)` promo coef −$41.41 (p = 3.12e-53, n = 7,634); promo share VIP 64.37% vs Standard 6.02% (10.7×); max VIF 2.33
  - T6 (Mobile Latency Changepoint): mobile step on 2026-08-12: +168.8 ms (+20.61%), best further mobile step +0.76%, desktop best step +1.13% (2026-11-05), non-robust STL residual CUSUM changepoint 2026-08-12 (+0 d from step)
  - Oct vs Nov per-order noise: `gross_revenue` Oct $123.58/med $92.18 vs Nov $120.61/med $84.68 (Welch p = 0.6132, Mann-Whitney p = 0.3670); `net_margin` Oct $71.80/med $56.30 vs Nov $68.63/med $49.88 (Welch p = 0.3257, Mann-Whitney p = 0.3973)
  - `analyze_timeseries`: `vw_mobile_latency_daily` mobile `[('2026-08-12', +170.44 ms, p = 0.001)]`, desktop `[]`; `vw_daily_kpis` revenue `[]`, net_margin `[]`
- Deviations from brief / new deps: none (no new dependencies). Uploaded CSVs live in isolated per-dataset DuckDB files under `backend/data/uploads/<dataset>.duckdb`.
- Open questions / follow-ups:
  - `L-BIQ` / `L-API`: use `vw_sessions` for arbitrary multi-filter queries (date/channel/region/device/tier) without touching base tables; map `InvalidUploadError` → `upload_invalid`.
  - `L-CSV`: `load_csv(path, table, *, dataset=None, overwrite=False)` writes atomically to `backend/data/uploads/<dataset>.duckdb` and returns row count; `get_conn(dataset, read_only=True)` enforces `enable_external_access=False`.

### Orchestrator notes after L-DATA merged — 2026-12-03
- PR #9 merged (7d60eb1) after one fix pass. On master: `pytest -q` 246 passed with the seeded database; ruff clean.
- DATA_SPEC determinism now means identical table contents, not identical file bytes (approved by the user).
- The `analyze_timeseries` dating deviation needs no change for NovaCart: the engine reports the planted mobile shift on 2026-08-12 exactly.
- **PAUSED at the user's request.** Next, when the user says continue: run the W1 gate on master, then write the W2 briefs. Nothing in W2 is dispatched.
- For the W2 briefs: use `vw_sessions` for filtered queries; map `InvalidUploadError` to `upload_invalid` without echoing its message (it can contain server paths); the campaign leaderboard ranks by conversion (the small-sample pilot does not top ROI).
- Known data limits, no trap depends on them: daily session volume steps down on 2026-10-01 (about -14 per day, p=.007); every customer signed up before the 12-month window, so there are no new customers during the year.

### W1 gate — 2026-12-04 — orchestrator: PASSED
- Merged: PR #6 (L-TRAPTEST), PR #7 (L-FE-SHELL), PR #8 (L-STATS), PR #9 (L-DATA); `master` at 9f765c1, CI green
- Verified on `master`: seed build ok · `pytest -q -m traps -rs`: 10 passed, 0 skipped · `pytest -q`: 246 passed · ruff check and format clean · `npm ci`, `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build` ok
- Dashboard from mocks checked with the Playwright MCP (ui-qa): header, filters, 5 KPIs, 4 drawn charts, SQL drawer, Lens toggle, URL persistence of `?lens=statistical`; no console errors
- W2 setup: `API.md` gains "Wave 2 pins" (fixture shapes binding, dashboard semantics, Stat Lab vocabulary, hypothesis result shapes). Ownership moves: L-FE-LENS takes `DashboardGrid`/`KpiStrip`, L-FE-LAB takes `App.tsx` and `state/**`, L-BIQ may add to `sql/02_semantic_views.sql`, L-API may add test fixtures
- Dispatched: L-BIQ, L-FE-LENS, L-FE-LAB. L-API follows the L-BIQ merge (it builds on `bi_queries.py`)

### L-BIQ — 2026-12-04 — Gemini 4 Neon (Antigravity)
- Delivered:
  - `sql/02_semantic_views.sql` (additive only): added `monthly_spend` to `vw_campaign_performance`, added `quarter`, `tenure_days`, and `campaign_name` to `vw_sessions`, and added `vw_dataset_row_counts` so every query stays strictly on `vw_*` views.
  - `sql/03_audit_queries.sql`: 6 named, filter-parameterized audit queries (`promo_share_by_tier`, `wholesale_quarter_summary`, `mobile_vs_desktop_latency_daily`, `promo_confounding_frame`, `monthly_conversion_audit`, `campaign_conversion_audit`) loaded in Python (compatible with `enable_external_access=False`).
  - `backend/app/services/bi_queries.py` (pure functions, no FastAPI imports; percent in percent, money in USD, latency in ms):
    - `QueryResult(frame, trace)`: frozen result dataclass returning a `DataFrame` and `SqlTrace` entries (`{"label", "sql", "params"}`) with `?` placeholders and JSON-safe params.
    - `build_filter_clause(filters, *, alias="", date_col="date", extra_conditions=(), extra_params=(), include_where=True)`: turns any `Filters`-like object into a parameterized `WHERE` fragment + params (empty lists = all; `date_from > date_to` raises `ValueError`).
    - `get_filter_options(conn)`: distinct `channels`, `regions`, `devices`, non-null `tiers`, plus `date_min` and `date_max`.
    - `get_dataset_row_counts(conn)`: base table row counts via `vw_dataset_row_counts`.
    - `get_monthly_kpis(conn, filters)`: per-month `month`, `period`, `sessions`, `orders`, `conversion_pct`, `revenue`, `aov`, `net_margin`.
    - `get_month_orders(conn, filters, months)`: per-order `order_id`, `month`, `period`, `date`, `gross_revenue`, `net_margin`, `is_wholesale`, `promo_code` for named months.
    - `get_daily_series(conn, filters, *, metric="sessions", split_by_device=False)`: daily `value` for any whitelisted metric in `TIMESERIES_METRICS`, optionally split by `device`.
    - `get_channel_monthly(conn, filters)`: per-channel × month `sessions`, `orders`, `conversion_pct`, `revenue`, `net_margin`, `spend`.
    - `get_channel_funnel(conn, filters, *, periods=("2026-Q2", "2026-Q3"))`: per-channel × quarter plus `Overall` summary row (`is_overall`, `sessions`, `orders`, `conversion_pct`, `revenue`, `spend`); `periods=None` returns all quarters.
    - `get_campaigns(conn, filters)`: per-campaign leaderboard (`campaign_id`, `campaign_name`, `channel`, `start_date`, `end_date`, `sessions`, `orders`, `conversion_pct`, `spend`, `revenue`, `roi`) ranked by `conversion_pct DESC`.
    - `get_aov_quarters(conn, filters, *, periods=("2026-Q2", "2026-Q3"))`: per-quarter `orders`, `revenue`, `mean_order_value`, `median_order_value`.
    - `get_order_values(conn, filters, *, periods=("2026-Q2", "2026-Q3"))`: per-order `gross_revenue`, `net_margin`, `is_wholesale`, `promo_code`, `promo` for selected quarters.
    - `get_promo_summary(conn, filters)`: `SAVE20` vs `No promo` purchaser `customers` & `mean_ltv` plus order `orders` & `mean_net_margin`.
    - `get_session_cohort(conn, filters, *, columns=None)` & `get_order_cohort(conn, filters, *, columns=None)`: whitelisted session-grain and order-grain frames covering API.md Stat Lab vocabulary plus `month`, `quarter`, `campaign_name`, `promo`, `promo_flag`, `tenure_days`, `tier`.
    - `get_hypothesis_frame(conn, filters, *, metric, group_by, groups=None)`: whitelisted `(group, value)` frame for `POST /api/statlab/hypothesis` (auto session/order grain, non-null groups).
    - `get_regression_frame(conn, filters, *, outcome, predictors, controls=(), family)`: whitelisted modeling frame enforcing API.md grain/family rules with boolean `promo` (`SAVE20 = True`) ready for `modeling.naive_vs_adjusted`.
    - `get_distribution_frame(conn, filters, *, metric)`: whitelisted `(id, value)` frame ready for `distributions.*`.
    - `load_audit_queries()`, `list_audit_queries()`, `run_audit_query(conn, name, filters)`: Python loader and whitelisted runner for `sql/03_audit_queries.sql`, plus convenience wrappers `get_promo_share_by_tier` and `get_wholesale_quarter_summary`.
  - `backend/tests/test_bi_queries.py`: 10 tests verifying DATA_SPEC totals, monthly vs channel × month reconciliation under default/channel/device/date filters, empty frames on unknown filter values, SQL trace re-executability and views-only enforcement, SQL injection safety, non-whitelisted identifier rejections, `enable_external_access=False` read-only execution, and direct integration with `hypothesis`, `modeling`, and `distributions`.
- Verified: `uv run python -m app.db.seed_novacart` ok (0.77s) · `uv run ruff format --check .`: "22 files already formatted" · `uv run ruff check .`: "All checks passed!" · `uv run pytest -q -rs`: "256 passed, 1 warning" (0 skipped; all 10 trap tests + 10 BI query tests green).
- Measured (default filters on seeded `novacart.duckdb`):
  - `2026-10` vs `2026-11` (`get_monthly_kpis` + `get_month_orders`):
    - `2026-10`: `4,620` sessions · `600` orders · `12.9870%` conversion · `$74,146.20` revenue · `$123.58` mean AOV (median `$92.18`) · `$43,077.22` net margin (mean `$71.80`, median `$56.30`)
    - `2026-11`: `4,480` sessions · `550` orders · `12.2768%` conversion · `$66,335.75` revenue · `$120.61` mean AOV (median `$84.68`) · `$37,747.38` net margin (mean `$68.63`, median `$49.88`)
  - `2026-Q2` vs `2026-Q3` (`get_channel_funnel`, `get_aov_quarters`, `wholesale_quarter_summary`):
    - Overall funnel: Q2 `14,850` sessions, `1,940` orders, `13.0640%` conv, `$12,975.00` spend → Q3 `15,500` sessions, `1,964` orders, `12.6710%` conv, `$15,709.00` spend (all 6 channels rise: Direct `12.75%→13.06%`, Email `15.81%→17.76%`, Organic Search `13.38%→13.78%`, Paid Search `13.51%→13.83%`, Paid Social `6.99%→7.28%`, Referral `14.13%→14.45%`)
    - AOV: Q2 `1,940` orders, `$247,867.17` rev, mean `$127.77`, median `$93.30`, `0` wholesale orders → Q3 `1,964` orders, `$295,211.92` rev, mean `$150.31` (`+17.65%`), median `$89.60` (`−3.97%`), `6` wholesale orders (`$58,914.14`, `19.96%` of Q3 revenue; mean excl. wholesale `$120.68`)
  - Promo (`get_promo_summary`, `promo_share_by_tier`): `SAVE20` `911` customers / `2,066` orders / mean LTV `$649.99` / mean net margin `$77.62` vs `No promo` `2,368` customers / `5,568` orders / mean LTV `$174.77` / mean net margin `$71.15`; promo share by tier Standard `6.02%`, Plus `13.82%`, VIP `64.37%`.
- Deviations from brief / new deps: none (no new dependencies). Added `get_channel_monthly`, `get_hypothesis_frame`, `get_regression_frame`, and `get_distribution_frame` alongside the general cohort functions so L-API can fetch exact API.md Pin §3 slices with minimal SQL traces.
- Open questions / follow-ups:
  - `L-API`: every query function accepts `schemas.Filters` (or `None`) and raises `ValueError` for invalid date ranges or non-whitelisted vocabulary (map to HTTP 400 `bad_filter`). Pass `periods=None` to `get_channel_funnel` / `get_aov_quarters` / `get_order_values` if dynamic non-Q2/Q3 date ranges should compare other quarters.

### Orchestrator notes after L-BIQ merged — 2026-12-04
- PR #10 merged after Claude's review (no blockers). API.md pins added from its SHOULDs: spend scope (campaign `roi` null under region/device/tier filters), quarter charts use the last two full quarters in range, `promo` group_by only for per-order metrics.
- Left for L-API to handle: `periods=None` for non-default ranges, Timestamp to ISO date formatting, `TypeError` on wrong types (Pydantic shields it).
- Dispatched L-API.

### L-FE-LAB — 2026-12-04 — Gemini 4 Neon (Antigravity)
- Delivered:
  - `frontend/src/components/StatLab/types.ts` & `format.ts`: API.md Wave 2 Pin §3 vocabulary constants (metrics, group-bys with `promo` gated to per-order metrics, regression outcomes/features, time-series & distribution metrics), local narrowed types for all three Hypothesis shapes (`two_proportion_z`, `welch_t` / `mann_whitney_u`, `bh_fdr_vs_pooled`) and open `charts` payloads, plus null-safe `"n/a"` formatters and `ApiError` normalization.
  - `frontend/src/components/StatLab/InterpretationCard.tsx` & `ModuleErrorBanner.tsx`: dual-audience Interpretation Card with accessible `Executive Summary` (headline, takeaway, recommended action) and `Statistical Details` (method, test statistics grid, icon+text passed/failed assumption checks, notes, and **View SQL** button opening `SqlDrawer`), plus inline `role="alert"` error banner for `insufficient_data`, `bad_filter`, and `dataset_not_found`.
  - `frontend/src/components/StatLab/HypothesisModule.tsx`: Hypothesis & A/B Studio with metric/group-by/scope/group-pair/alpha form (`All groups (BH-FDR)` enabled only for binary `converted`; `group_by: "promo"` disabled for session metrics `converted` & `checkout_latency_ms` per master `c91f8bb`), rendering binary two-proportion, continuous Welch/Mann-Whitney, and multi-group BH-FDR shapes (Wilson/group CIs, difference with CI, test choice + reason, power/MDE, bootstrap difference histogram with null/observed/CI markers, and multi-group BH table + funnel plot with 95%/99.8% envelopes and EB shrinkage overlay).
  - `frontend/src/components/StatLab/RegressionModule.tsx`: Driver & Confounding Modeler with outcome/family auto-sync (`converted` → `logit` with order-only features disabled), disjoint predictor/control chips, confounding sign-reversal banner, `R²`/`AUC` + `n` + max VIF summary cards, explicit VIF ≥ 5 warning banner + table, naive vs. adjusted forest plot (with optional intercept toggle), residuals-vs-fitted plot, and promo-share-by-tier selection-bias chart.
  - `frontend/src/components/StatLab/TimeSeriesModule.tsx`: Time-Series Intelligence studio with metric, frequency (`D`/`W`), validated horizon (`1–365`), and store-synced device filter; changepoint summary strip, aligned 4-panel STL decomposition (`Observed`, `Trend`, `Seasonal`, `Residual`) with dashed CUSUM changepoint markers, and trailing-history + ETS forecast chart with 80%/95% prediction interval ribbons.
  - `frontend/src/components/StatLab/DistributionModule.tsx`: Distribution & Outlier Sensitivity studio with metric selector and live debounced (250 ms) 0–5% trim slider; Mean / Trimmed Mean / Median comparison table, skewness & kurtosis diagnostics, histogram + KDE overlay (with dedicated amber p99 overflow bin so extreme wholesale orders never compress the main body), Normal Q-Q plot with Q1–Q3 reference line, 0–5% trim sensitivity curve, and top upper-fence outliers table.
  - `frontend/src/components/StatLab/StatLabWorkbench.tsx`, `index.ts`, & `frontend/src/App.tsx`: mounted tabbed workbench into `data-slot="statlab-workbench"` with active cohort chips, blindspot preset banner + clear button, StrictMode-safe one-shot preset handoff preserving Back/Forward URL sync, and stable `data-testid`s across all tabs, inputs, and Run buttons for `L-TOUR`.
  - `docs/img/w2-lab-{hypothesis,regression,timeseries,distribution}.png`: full-width screenshots of all 4 modules rendered from mocks.
- Verified:
  - `cd frontend && npm ci`: 480 packages, 0 vulnerabilities
  - `npm run lint`: clean (0 errors, 0 warnings)
  - `npm run build`: `tsc -b && vite build` green (77 modules, main chunk 302.78 kB)
  - `VITE_USE_MOCKS=1 npm run build`: green (77 modules + 14 lazy mock chunks)
  - Live headless browser verification (T3 preview Chromium at 1440×1400 on `VITE_USE_MOCKS=1`, 0 console errors): all 7 Dashboard blindspot presets (`bs-phantom-crisis`, `bs-simpson`, `bs-small-sample`, `bs-multiple-testing`, `bs-confounding`, `bs-changepoint`, `bs-whale-skew`) open the matching module, pre-fill params & cohort filters, auto-run once, and render Plotly visuals; `Statistical Details` tab opens `SqlDrawer` with verbatim SQL (`vw_monthly_kpis`); browser Back/Forward restores Dashboard and re-hydrates Stat Lab preset; Distribution trim slider live-debounces (`5.0%` → `2.0%`); Regression `converted` auto-switches family to `logit` and disables `promo`/`is_wholesale`.
- Measured (rendered from NovaCart mocks):
  - Hypothesis (`bs-phantom-crisis`): `-0.69 pp` (`95% CI [-1.98 pp, +0.62 pp]`), `z = -1.016`, `p = 0.310`, `Cohen's h = -0.021`, `Power = 17.4%`, `MDE = 1.86 pp`, 2 Plotly charts.
  - Regression (`bs-confounding`): `R² = 13.4% (0.134)`, `n = 7,637`, `Max VIF = 2.03`, `promo` flips `+5.55` (naive) → `-29.87` (adjusted), 3 Plotly charts.
  - Time Series (`bs-changepoint`, `devices: ["mobile"]`): changepoint `2026-08-12` (`+170.4 ms`, `p = 0.001`), `365` observed + `30` forecast periods, 5 Plotly charts (4 STL panels + forecast).
  - Distribution (`bs-whale-skew`, `trim_pct: 5`): Mean `$136.87` (`+$55.64 / +68.5%` vs median), 5% Trimmed Mean `$101.30`, Median `$81.23`, Skew `18.52`, Kurtosis `369.1`, `n = 2,024`, `192` upper-fence outliers, 3 Plotly charts.
- Deviations from brief / new deps: none (no new npm dependencies). Playwright MCP was not available in this Antigravity session (only `t3-code` MCP tools were mounted), so interactive checks and screenshots were captured via T3 Code's headless Chromium `preview_*` tools.
- Open questions / follow-ups:
  - `L-TOUR`: stable `data-testid`s are exposed on `statlab-workbench`, `statlab-tab-{hypothesis,regression,timeseries,distribution}`, all module inputs/chips/sliders, `*-run` buttons, and `interpretation-{card,tab-executive,tab-details,view-sql}`.
  - Continuous (`welch_t`, `mann_whitney_u`) and multi-group (`bh_fdr_vs_pooled`) Hypothesis renderers are built against API.md Pin §4 & `services/hypothesis.py` and ready to be exercised live once `L-API` lands.
- Review fix pass (after Claude PR #11 review of `cd152ca` — 0 BLOCKERs, 5 SHOULD, 5 Visual, 7 NIT):
  - **SHOULD 1–5**: preset effect cleanups reset `loading` when aborting an active mid-flight preset request (so clicking `Clear preset` mid-flight never stalls in `Running…`); Regression `family` is now strictly derived from `outcome` (`converted` → `logit`, continuous → `ols`, disabled read-only select); `"Confounding Sign Reversal Detected"` requires both naive and adjusted 95% CIs to exclude 0; Distribution sensitivity active marker plots at `(runTrimPct, response.summary.trimmed_mean)` rather than snapping to whole percents or live slider state; Distribution histogram always treats the last bin as the > p99 overflow bin per API.md.
  - **Visual 1–5**: added `ResizeObserver`-backed `ChartFrame.tsx` + `min-w-0 overflow-hidden` across all module cards so Plotly charts fit strictly inside containers at 1024 px (`scrollWidth: 1009 <= 1024`, zero card overflow or plot overlap across all 4 modules); moved Histogram Median/Trimmed/Mean reference labels into a clean inline key strip above the plot; removed clipped parentheticals from Hypothesis/Regression select options (shown as concise hints beside labels); gave Hypothesis `"Two groups"` / `"All groups (BH-FDR)"` high-contrast active styling + `aria-pressed`; changed workbench heading from `<h1>` to `<h2>` so only one `<h1>` exists on Stat Lab; recaptured all 4 `docs/img/w2-lab-*.png` screenshots.
  - **NITs (all 7 fixed)**: blocked `Group A === Group B` with inline alert and disabled Run button; added unknown `result.test` fallback card showing `InterpretationCard` + payload; kept all 4 module panels mounted (`hidden` when inactive) so tab switching preserves user edits without re-applying presets; derived multi-group CI header from `result.alpha`; filtered `null` continuous group estimates out of Plotly bars; added WAI-ARIA `ArrowLeft`/`ArrowRight`/`Home`/`End` keyboard navigation to both module and InterpretationCard tablists.

### Orchestrator notes after L-FE-LAB merged — 2026-12-04
- PR #11 merged after one fix pass (Claude review: no blockers; browser re-check by the orchestrator passed).
- L-POLISH backlog: the "Investigating Dashboard Blindspot" banner stays visible on other Stat Lab tabs; the "Observed" label sits on the bootstrap histogram bars; at 1024 px the histogram legend takes much of the card height.
- Process: run only one Playwright QA agent at a time (they share one browser). Gemini lanes still lack the Playwright MCP in Antigravity and use T3's preview browser.

### L-FE-LENS — 2026-12-04 — Gemini 4 Neon (Antigravity)
- Delivered:
  - `frontend/src/charts/layout.ts`: added `hexToRgba` theme helper (zero ad-hoc hex colors) and default `shapes: []` / `annotations: []` in `createPlotlyLayout` so toggling lenses never leaves stale Plotly overlays.
  - `frontend/src/charts/lensBuilders.ts`: pure Plotly chart builders for Statistical Lens mode across all 4 dashboard cards (`buildTrendLensChart`, `buildChannelLensChart`, `buildCampaignsLensChart`, `buildAovLensChart`) plus client-side AOV distribution & naive promo margin helpers; Plotly remains lazy-loaded via `PlotlyChart.tsx`.
  - `frontend/src/components/lens/{types,BlindspotPanel,TrendOverlay,ChannelOverlay,CampaignsOverlay,AovOverlay,index}.ts(x)`:
    - Defensive runtime narrowers (`parse*Data`, `parse*Overlay`) handling missing/null overlay fields and nullable `campaign.roi` (`"n/a"` without breaking the leaderboard) + dynamic quarter/period labels read from responses.
    - **Trend:** 95% Wilson CI ribbon behind the conversion line, dashed vertical changepoint marker(s) with concise annotations, and an inline changepoint banner.
    - **Channel:** **Simpson's Paradox Alert** banner when `simpson_detected` with Kitagawa rate-vs-mix decomposition (`Total`, `Rate`, `Mix` + visual diverging bar + biggest mix-shift driver) and per-channel 95% CI error bars (plus Wilson 95% CI on Overall and a vertical divider separating channels from Overall).
    - **Campaigns:** 95% CI horizontal error bars on raw conversion, **EB Shrinkage / Funnel Plot** toggle (shrinkage connectors + diamond markers + rank change tags `#raw→#shrunk` + pooled line; Funnel Plot with 95% & 99.8% control bounds + small-sample mirage annotation), and a BH-FDR significance indicator (`n_significant`, `fdr_q`).
    - **AOV & Promo:** Quarterly mean bars swap to violin + inner box distributions with a live client-side **"Exclude Top 1% Outliers"** toggle (`v <= p99`) showing the mean shift live, distinct wholesale order markers (`wholesale_values`), and per-quarter skewness (`γ₁`) badges; Promo LTV view displays the **Naive vs. Adjusted OLS** sign-reversal panel and horizontal effect chart with 95% CI (`promo_adjusted`).
    - **BlindspotPanel:** readable severity badges (`● Critical`, `▲ Warning`, `○ Audit Note`) expanding to plain-English summary, formatted evidence chips, and **Investigate in Stat Lab →** wired through `onInvestigate`.
  - `frontend/src/components/DashboardGrid.tsx`, `frontend/src/components/KpiStrip.tsx`: integrated all Statistical Lens overlays and defensive KPI lens guards while keeping Traditional BI mode unchanged and resetting lens-only toggles + chart keys on mode switch so zero stale overlays persist.
  - `docs/img/w2-lens-{trend-channel,campaigns-shrinkage-aov-violin,campaigns-funnel-aov-trimmed,aov-promo-adjusted}.png`: verified Lens screenshots covering every upgraded chart and interactive sub-view.
- Verified (after rebase on `origin/master` `cca53d7`): `cd frontend && npm ci`: 480 packages, 0 vulnerabilities · `npm run lint`: clean (0 errors, 0 warnings) · `npm run build`: `tsc -b && vite build` ok (75 modules, main chunk 252.78 kB + lazy `PlotlyChartInner` 4,690.35 kB) · `VITE_USE_MOCKS=1 npm run build`: ok (14 mock chunks emitted only in mock build) · live headless preview roundtrip (`Statistical Lens → Traditional BI → Statistical Lens → Traditional BI`): 0 console errors, 0 stale overlays/shapes/violins in Traditional mode, lens-only controls reset on flip, and `Investigate in Stat Lab →` handed off the exact preset.
- Measured (rendered from NovaCart mocks in Statistical Lens):
  - Trend: 12-month 95% Wilson CI ribbon + changepoint `2026-08-12` (`mobile checkout latency +170.4 ms`, `p = 0.001`).
  - Channel: Simpson's Paradox Alert active (`Total −0.33 pp = Rate +0.40 pp + Mix −0.73 pp`, `Paid Social 12.0% → 23.0% (+11.0 pp)`), 95% CIs across all 6 channels + Overall.
  - Campaigns: `0 / 18 significant · BH FDR q < 0.05`, `Pooled 13.28%`, `Alumni Pilot 27.8% → 13.3% (#1 → #7, n = 18)` inside 95% funnel bound.
  - AOV & Promo: Q2 skew `3.30`, Q3 skew `18.52`, `6` wholesale orders (`$5.3k–$11.1k`); live **Exclude Top 1% Outliers** moves Q2 mean `$115.99 → $111.01` and Q3 mean `$136.87 → $109.19` (QoQ mean `+18.0% → −1.6%`, matching fixture `mean_excl_top1pct` to 4 decimals); Promo view shows `Naive +$5.56` vs `Adjusted −$29.87` (`95% CI [−$33.71, −$26.02]`, `p < 0.001`).
- Deviations from brief / new deps: none (no new npm dependencies). Playwright MCP was not exposed in this Antigravity harness (only `t3-code` MCP `preview_*` tools were available), so screenshots and interactive checks were captured using the T3 headless browser (`preview_snapshot` / `preview_evaluate`).
- Review fix pass (after Claude PR #12 cross-review of `1888c45`: 0 BLOCKERs, 7 SHOULD, 4 Visual, 5 NIT):
  - **SHOULD 1:** Restored exact master chart heights in Traditional BI mode (`260px`, and `380px` for Campaigns `All 18`).
  - **SHOULD 2:** Relaxed `parseTrendData`, `parseChannelData`, `parseCampaignsData`, and `parseAovData` so only plotted fields are required; missing hover-only fields render safely as `"n/a"`.
  - **SHOULD 3:** Memoized all four chart parsers, overlays, AOV quarter summaries (single sort pass shared between chart and banner), and figure builders via `useMemo`; removed `excludeTop1Pct` from AOV's `<PlotlyChart key>` and added `datarevision` so toggling "Exclude Top 1%" updates Plotly in place without remounting (`sameDomNode = true` verified).
  - **SHOULD 4–5:** Replaced all spread `Math.max`/`Math.min` calls with loop-based `arrayMax`/`arrayMin` helpers; dropped unmatched wholesale values instead of assigning them to the last quarter.
  - **SHOULD 6:** Renamed Promo labels to `"Naive (group mean difference)"` and `"Adjusted (OLS)"` without naming model controls.
  - **SHOULD 7:** Added a dev-mode `console.warn` check if client top-1% trim diverges from `mean_excl_top1pct` by `> 0.01` (0 warnings on fixtures).
  - **Visual 1–4:** Added reserved-height `LensOverlaySkeleton` while awaiting Lens payloads to prevent layout jumps; recomputed Fisher skewness live when "Exclude Top 1%" toggles (`Q2 3.30 → 1.85`, `Q3 18.52 → 2.05`); repositioned `"Mean"`, `"6 wholesale"`, and `"Pooled 13.3%"` annotations to eliminate all overlaps and added `$` units on every log y-axis tick; expanded Trend height in Lens mode (`352px` alongside Simpson banner) to remove empty card whitespace; recaptured all 4 `docs/img/w2-lens-*.png` screenshots.
  - **NITs (all 5):** `"incl. N wholesale"` counts excluded wholesale orders only; mirage callout gated on the same condition as its highlight trace; Promo hover uses `formatSignedUsd` (`+$5.56`, `−$29.87`); Trend uses `"95% CI"` rather than `"Wilson"`; funnel arrays sorted ascending by `n`.
- Open questions / follow-ups:
  - Once `L-API` merges, verify all 4 charts against the live `:8000` API with `VITE_USE_MOCKS` unset, including filtered cohorts where `campaign.roi` is `null` and non-Q2/Q3 date ranges.

### Orchestrator notes after L-FE-LENS merged — 2026-12-04
- PR #12 merged after one fix pass and a rebase (Claude review: no blockers; browser re-check passed).
- L-POLISH backlog: promo effect axis reads "$−40" (should be "−$40"); the "A few wholesale orders drive the AOV surge" callout stays while outliers are excluded.
- W2 remaining: L-API. Then the W2 gate (every endpoint live; UI on the real API).
- **PAUSE (user, 2026-12-04):** finish L-API (review, fix pass, merge), then stop before the W2 gate until the user says continue.

### Orchestrator decisions on L-API's CCRs — 2026-12-04
- CCR #5 accepted and applied on master (`test_schemas.py`: only the upload stub is still checked against its fixture).
- CCR #6 (a)(b) accepted (API.md pin 5); (c) nullable `delta_pct` deferred to W3/W4.
- CCR #7 accepted: omit `lens_overlay` and keep `data` when the overlay can't be computed (API.md pin 5). The dashboard already falls back to the plain chart.

### L-API — 2026-12-04 — Claude / Sonnet 5.5
- Delivered:
  - `backend/app/routers/{common,health,datasets,dashboard,kpis,charts,statlab}.py`: live handlers for every API.md endpoint, one read-only connection per request, `sql: SqlTrace` on every BI and Stat Lab response; `POST /api/datasets/upload` stays a stub (L-CSV)
  - `backend/app/services/blindspots.py` (pure): the 7 rules plus the shared analyses behind the lens overlays
  - `backend/app/main.py`: routers and error mapping (422 `insufficient_data`, 400 `bad_filter`, 404 `dataset_not_found`; unknown routes and methods keep `{detail}`)
  - `backend/tests/test_api_endpoints.py`, `test_api_story.py`; additive `api_client` fixture in `conftest.py`
- Verified (rebased on b533c09): `uv sync --locked` ok · `uv run python -m app.db.seed_novacart` ok · `uv run ruff check .`: "All checks passed!" · `ruff format --check`: "33 files already formatted" · `uv run pytest -q`: **13 failed, 380 passed**, 1 warning, none skipped; all 13 are `test_schemas.py::test_stub_route_serves_its_fixture` (CCR #5; with that change on a clean copy: 380 passed) · `tests/test_api_*.py`: 137 passed · `npm run lint` clean, `npm run build` ok · `/openapi.json` unchanged (11 paths), so `types.ts` needs no regeneration
  - Live, API on :8000 + `npm run dev` without mocks (Playwright MCP): Statistical Lens dashboard, all requests 200, all 4 overlays drawn; all 7 "Investigate in Stat Lab" buttons ran their module (hypothesis, regression, time series, distribution) with 200 and no alerts; `regions=West&date_to=2026-06-30` compared Q1 with Q2, campaign `roi` null in 15/15, no alerts or console errors. The only console errors on the default walk were 422s from the channel and AOV charts refetching under a preset's one-quarter date filters (contract behaviour)
  - `uvicorn.exe` is blocked on this machine by Windows Application Control (os error 4551); the server was started with `uv run python -m uvicorn app.main:app`
- Measured (default filters, seeded database)
  - KPIs 2026-11 vs 2026-10, all badge `noise` (value / previous / delta, 95% CI, p):
    - sessions 4,480 / 4,620 / −3.03%, [4,309.8, 4,650.2], p = 0.9310
    - conversion 12.2768% / 12.9870% / −5.47%, [11.35, 13.27], p = 0.3080
    - revenue $66,335.75 / $74,146.20 / −10.53%, [$58,063.87, $74,607.63], p = 0.3088
    - AOV $120.61 / $123.58 / −2.40%, [$112.37, $128.85], median $84.68, p = 0.6132
    - net margin $37,747.38 / $43,077.22 / −12.37%, [$33,096.30, $42,398.46], p = 0.1913
  - Blindspots (all 7):
    - `phantom_crisis`: p 0.3080, z −1.019, delta −5.47% (95% interval of the change −2.1 to +0.6 points)
    - `simpson`: rate +0.589 pp, mix −0.982 pp, Paid Social share +13.86 pp
    - `small_sample`: Alumni Pilot, n 18, raw 22.22% → shrunk 14.22%, rank 7 of 18
    - `whale_skew`: mean +17.65%, median −3.97%, skew 18.37, 6 wholesale orders, mean change without the top 1% −3.29%, without wholesale orders −5.54%
    - `confounding`: naive +$6.47 (p 0.00039), adjusted −$41.41 (p 3.7e-22, HC3)
    - `changepoint`: mobile, 2026-08-12, +170.44 ms, +20.80%, p 0.001
    - `multiple_testing`: 18 tested, 0 significant, min q 0.2647
  - Channel Q2 → Q3: 13.064% → 12.671% (−0.393 pp), spend $12,975 → $15,709. AOV Q2 mean $127.77 / median $93.30 → Q3 $150.31 / $89.60. Campaigns pooled 13.85%, prior α 30.47, β 193.93
  - Fewer under filters: desktop → whale, confounding, multiple_testing; Standard tier → changepoint, multiple_testing
- Blindspot thresholds (chosen here; API.md pins none):
  - `ALPHA` 0.05; `MIN_N` 30 per cell, month, quarter or promo arm (API.md's "too little data" example)
  - phantom: relative drop ≥ 3% (smaller falls alarm no one), p ≥ 0.05, and a 95% interval for the change that includes zero
  - Simpson: sign reversal with every channel × quarter cell ≥ 30
  - small sample: every campaign tied for the top raw rate has < 30 sessions, is not significant and loses first place after shrinkage; silent when shrunk rates differ by < 0.5 pp, since the ranks then order rounding noise
  - multiple testing: ≥ 5 campaigns of ≥ 30 sessions, none surviving BH, best raw rate ≥ 1.2 × pooled
  - whale: mean AOV rise ≥ 10%, later-quarter skew > 3 (DATA_SPEC T4), and less than half the rise left without the top 1% (values above the linear 99th percentile); wholesale orders are named only if less than half the rise is left without them
  - confounding: naive > 0 > adjusted, both p < 0.05
  - changepoint: slowdown ≥ 10% that has not recovered by half; largest one. A step is used (card and overlay) only if the 7 days from its date already average at least half of it
- Behaviour to know about:
  - KPI tests: Welch on zero-filled daily values for sessions, revenue and net margin (interval = daily-mean t interval × days), two-proportion z for conversion, Welch on orders for AOV. Under 30 observations: badge `warning`, p 1.0
  - Latency changepoints (card and trend overlay) are detected on the history from the dataset's first day and reported if dated inside the filtered range; the card's preset therefore drops `date_from`
  - Requests with unpaired surrogates or lists over 1,000 values are `bad_filter`
- Review: `stats-verifier` reproduced every default number and found 1 BLOCKER (a range starting shortly before the latency step misdated it), 6 SHOULD and NITs; `cross-reviewer`: no blockers, 3 SHOULD, 4 NIT. Fixed: the blocker and the SHOULDs on small-sample, multiple-testing, phantom, whale and surrogate input; the phantom title no longer says "within normal noise" and its summary gives the interval; AOV interval clipped at 0; multi-group intervals follow `alpha`. Contract gaps are CCR #6 and #7. The fix pass was not re-run through either subagent (new tests, a date and cohort sweep and the live check instead)
- Deviations from brief / new deps: no new deps. The KPI statistics sit in `routers/kpis.py` (L-API owns only `blindspots.py` under `services/`)
- Open questions / follow-ups:
  - Orchestrator: CCR #8 (L-STATS engine)
  - L-STATS engine limits (CCR #8): the Stat Lab time series run by hand can misdate a step when the range starts or ends close to it. The dashboard card and overlay are covered for the start (history is used) and mostly for the end (see the fix pass)
  - L-POLISH: `simpson` is `critical` although no single channel's rise is significant; the confounding title is causal for an observational adjustment; the sessions, revenue and margin deltas compare totals while their p-values compare daily means (months differ in length)
  - Speed: see the fix pass timings
  - L-CSV: replace the upload stub in `routers/datasets.py`. L-BIQ: filter de-duplication is quadratic in list length (capped here)
- Review fix pass (after Gemini's PR #13 review of `b887cb4`: LGTM, no blockers, 2 SHOULD, 3 NIT; rebased on 7cba382)
  - CCR #5 applied on master. CCR #7 (API.md pin 5): a chart whose overlay cannot be computed returns `data` without `lens_overlay`
  - SHOULD 1: latency shifts come from STL + CUSUM only (no ETS forecast); the audit and the trend overlay no longer take the model lock. 100 mixed concurrent requests beside logit and ETS fits matched their solo answers (run on `b01edde`'s code)
  - SHOULD 2: the weekly time series no longer runs or traces an unused daily query. NITs 1–3: date bounds queried once per request; a continuous metric without groups is rejected before querying; the AOV interval is the latest month's own whenever it has 2 orders
  - Timings, `b887cb4` → `6261cad` (real uvicorn server, same database, 3-run medians after one warm-up): `/dashboard/blindspots` 1,443 → 671 ms · statistical `/dashboard/chart/trend` 1,213 → 494 ms · both at once 2,347 → 1,120 ms
  - `stats-verifier` on `b01edde`: no BLOCKER; the earlier start-of-range blocker is resolved (all 255 `date_from` values up to 08-12 give the same card) and every default number reproduces; `latency_shifts` matched `analyze_timeseries` on 60 shifts. 2 SHOULD, 3 NIT, handled in `6261cad`:
    - SHOULD 1 (latency dated far too early when a range ends soon after the step or in narrow cohorts, e.g. 08-01 for 08-12; the earlier note here understated it): the 7-day check above. Own sweep after the fix, 17 cohorts × 23 end dates: 189 cards, 122 exact, 66 within 4 days, 1 at 5 days (VIP in West, `date_to` 09-15 reads 08-17), none beyond 7; 202 cases show no card. Unfiltered: no card for `date_to` up to 08-21, 08-08/08-09 for 08-22 to 08-25, 08-12 from 08-26. Narrow cohorts can still read a few days early after 08-26
    - SHOULD 2: `phantom_crisis` no longer says "noise" beside an interval that excludes zero
    - NITs: `multiple_testing` states the leader's session count and drops "survives correction" when no raw p is below 0.05; the `small_sample` spread floor rose from 0.1 to 0.5 pp; the largest shift's `shift_pct` is now the engine's own
  - The `6261cad` changes came after the verifier run and were checked by tests and the sweep, not by another subagent run
  - Verified: `uv run ruff check .` clean · `uv run pytest -q -rs`: 400 passed, 1 warning, none skipped · default-filter KPIs and blindspot evidence unchanged from the list above

### W2 gate — 2026-12-04 — orchestrator: PASSED
- Merged: PR #10 (L-BIQ), #11 (L-FE-LAB), #12 (L-FE-LENS), #13 (L-API); `master` at 4a96a41
- Verified on `master`: seed ok · `pytest -q -rs`: 400 passed, 0 skipped · ruff clean · `npm ci`, lint, build, mock build ok
- Live (uvicorn + `npm run dev`, no mocks; ui-qa with Playwright): Traditional and Lens render real numbers matching the DATA_SPEC story; all 7 blindspots present; all 7 Investigate handoffs give real results; filters update without errors. Default-filter timings: chart trend 0.53 s, channel 0.13 s, campaigns 0.11 s, AOV 0.20 s
- CCR #8 accepted as W3 lane L-STATS-CP
- W3 setup: API.md "Wave 3 pins" (upload, overview, Stat Lab options); `schemas.py` gains `DatasetOverview*` and `StatLabOptionsResponse` with stub routes and 3 fixtures; `types.ts` regenerated (additive only). L-CSV split into L-CSV-API (C) and L-CSV-UI (G)
- Dispatched: L-CSV-API, L-CSV-UI, L-TOUR, L-STATS-CP, L-DOCS. L-E2E follows the CSV and tour merges

### W3 pause — 2026-12-04 — orchestrator
Paused at the user's request: the Gemini quota is used up. Resume order is below.
- **L-CSV-API**: PR #15 (head a0d79df). CCR #9 and #10 decided and applied on `master` (see below). Still due: the Gemini cross-review, a `stats-verifier` re-check of the review fixes, and the pin 4e change (an `id` column needs an id name). Rebase after this commit; its board edits will conflict here
- **L-STATS-CP**: PR #16 (head 1d62c79). Card dates within 3 days of 08-12 in every cohort tried; 32 of 2,574 Stat Lab/overlay shifts still 4+ days off (mostly a step split into two changepoints). Still due: the Gemini cross-review
- **L-DOCS**: PR #14 (head 5d00b33). Claude review LGTM; the wording fix pass (4 SHOULD, 6 NIT in the PR comment) never started on quota. Resend, then merge
- **L-CSV-UI**, **L-TOUR**: stopped on the Gemini quota with *uncommitted* work in their worktrees (`t3-3a5b2edb…` and `t3-4a89e103…`); nothing pushed. Resume the same threads so they keep their context; L-CSV-UI must also follow Wave 3 pin 4 (pass preset params through unchanged)
- **L-E2E**: brief still to write once L-CSV-API, L-CSV-UI and L-TOUR merge
- CCR #9 accepted: `test_upload_stub_serves_its_fixture` becomes `test_upload_answers_with_its_model` (writes to a temp data dir). `master`: 406 passed
- CCR #10 accepted as API.md Wave 3 pin 4 (a)–(d); (e) narrowed: the `id` role needs an id name, so all-distinct integer measures stay numeric. Fixture `datasets-upload_7f3a9c-overview.json` presets now carry `groups`; evidence gains `groups_skipped`
- Open question from L-STATS-CP (for W4): merge or re-test two changepoints that re-dating brings within 14 days of each other

### W3 merges — 2026-12-05 — orchestrator
- Resumed 2026-12-05 leaning on Claude (Gemini weekly quota ~30%): L-CSV-UI and L-TOUR moved to Claude Sonnet from the Gemini WIP (both largely rewritten); L-DOCS fix pass by Claude; Gemini (Hydrogen) used only for cross-reviews
- Merged: PR #16 L-STATS-CP (Gemini LGTM), #14 L-DOCS (orchestrator re-read of the fix pass), #15 L-CSV-API (Gemini LGTM; stats-verifier re-check found 1 blocker, fixed), #18 L-CSV-UI (Gemini LGTM, 3 NITs fixed), #17 L-TOUR (Gemini LGTM, 1 SHOULD + 4 NITs fixed)
- Contract: pin 4e also counts `CustomerID`-style names as ids (450eabf); pin 4c `rows:mean` alias (e0d18a0). CCR #11 accepted, #12 and #13 deferred to W4 polish, #14 to the W4 statistics audit
- Plan: DESIGN.md §6 adds the SQL Workbench and the statistics audit; W4 finishes the dashboard first, then the audit (user)
- In progress: L-E2E (the W3 gate)

### W3 gate — 2026-12-05 — orchestrator: PASSED
- Merged: PR #19 L-E2E (Gemini LGTM, 2 NITs left as is); `master` at 3da8c3b
- Verified on `master`: seed ok · ruff clean · `pytest -q`: 630 passed · `npm ci`, lint, build ok · `npm run test:e2e`: 13 passed (56 s) · CI `e2e` job green on the PR
- W4 setup: API.md "Wave 4 pins" 1–3 (nullable KPI `delta_pct`, grouping `values` in options, optional `investigate`); brief `W4-L-POLISH.md`. Dispatched L-POLISH (Claude). The statistics audit follows once the user has explored the finished dashboard
- L-E2E Gemini NITs for later: tour step 1 copy depends on the audit answering within 10 s; `expectModuleResult` is only safe on a module's first run

### W4 polish merged — 2026-12-05 — orchestrator
- PR #20 L-POLISH merged (Gemini Neon LGTM: 3 SHOULD fixed by the orchestrator in 1a6fa32, 1 NIT fixed). CCR #15 accepted: `lane-ownership` lets `lane/L-POLISH*` edit `schemas.py` (8775a6f)
- Next: the user explores the finished dashboard; their notes form the next polish round; then L-STATS-AUDIT
- Open NITs from the review: the "link dates were reversed" note survives a dataset switch; one Retry refetches every card; the tour's scroll-settle timeout isn't cancelled on exit

### L-POLISH backlog (collected through W3)
- Dashboard: Stat Lab presets with a short date range (Oct–Nov, Jul–Sep) leave the channel and AOV cards on 422 `insufficient_data` when the user returns; show a friendly "needs two full quarters in the date range" state instead of an error, and avoid the background refetch
- Dashboard: in Lens, the campaign and AOV callout pills took 5–8 s to appear on a fresh load (API calls are < 0.7 s); investigate request contention
- Investigate presets overwrite the global filters, so the blindspot count changes (7 → 2–6) after a handoff; consider restoring filters on Back to the dashboard
- Simpson preset opens only the aggregate Q2 vs Q3 test; consider a per-channel view
- Promo LTV subtitle mixes per-customer LTV with a per-order margin figure; Distribution interpretation lacks $ units
- Stat Lab: the blindspot banner stays on other module tabs; the "Observed" label sits on the bootstrap histogram bars; the histogram legend is tall at 1024 px
- Lens: promo effect axis reads "$−40" (should be "−$40"); the wholesale callout stays while outliers are excluded; AOV violin mean labels overlap at small cohorts (West + mobile)
- KPI `delta_pct` with a zero previous value (CCR #6c)
- Timeseries: a single step can be split into two changepoints after re-dating (30 cases in the L-STATS-CP sweep; 26 cards understate ~170 ms as 112–135 ms)
- CCR #12: `/api/statlab/options/{dataset}` lists each grouping column's values (UI offers only the top 10 for uploads today)
- CCR #13: `investigate` optional on overview checks, and the UI hides the button (text-only uploads with no date column have no runnable preset)
- CCR #11 rest: `data-testid`s on the campaigns "Funnel Plot" and AOV "Quarterly AOV" buttons; then the tour uses them
- Tour: focus stays on the body after following a summary link; seven `w3-tour-*.png` show the header before #18; only steps 1 and 3 captured at 1024 px
- README and architecture.md still call the upload routes "upcoming stubs"; refresh with the tour and CSV screenshots
- Statistics audit (not polish): CCR #14 Welch false warnings on skewed and 0/1 upload metrics; quasi-separation in logit (L-STATS follow-up)

### L-STATS-CP — 2026-12-04 — Claude / Sonnet 5.5
- Delivered:
  - `backend/app/services/timeseries.py`: each accepted CUSUM split is re-dated by least squares (two means) on the deseasonalized series between its neighbours, same direction only, at least 3 periods from them and at most 2 minimum segments (28 days, 12 weeks) from the tested split. Detection and p-values are unchanged; magnitudes are taken at the final dates. No signature change
  - `backend/app/services/blindspots.py`: the "first 7 days must show half the step" rule is gone (`STEP_CHECK_DAYS`, `STEP_CHECK_SHARE` removed; nothing imported them). Card and overlay report the Stat Lab's shifts, filtered as before (`since`, 10%, recovered)
  - Tests: new `backend/tests/test_stats_timeseries_dating.py`; `test_api_story.py` now expects 08-12 where it expected no card
  - Cause: the CUSUM split stays 14 days from a segment's ends and |S_k| favours the middle, so a late or early step was dated toward the middle
- Verified (`origin/master` at 60a1e02): `uv run python -m app.db.seed_novacart` ok · `uv run python -m pytest -q -rs`: 441 passed, 1 warning, none skipped (`pytest.exe` is blocked here by Application Control) · `uv run ruff check .`: "All checks passed!" · `ruff format --check .`: "34 files already formatted"
- Measured: mobile latency step of 08-12, 34 cohorts (all, 6 regions, 3 tiers, 6 channels, 18 tier × region). "Shown" counts upward shifts over 40 ms within 45 days of 08-12 (cards: one per case). Before = 60a1e02. Shift count and p-values matched in all 3,196 cases

  Range ends (dataset start to 08-13…09-30 daily, 10-15, 10-31, 11-30; 1,768 cases):

  | Surface | Shown | Exact | 1–3 days off | 4–7 | >7 | Cases with none |
  |---|---|---|---|---|---|---|
  | Stat Lab before | 1478 | 838 (56.7%) | 309 | 130 | 201 | 307 |
  | Stat Lab after | 1489 | 1373 (92.2%) | 88 | 24 | 4 | 305 |
  | Overlay before | 1258 | 838 (66.6%) | 309 | 88 | 23 | 527 |
  | Overlay after | 1489 | 1373 (92.2%) | 88 | 24 | 4 | 305 |
  | Card before | 1236 | 838 (67.8%) | 309 | 88 | 1 | 532 |
  | Card after | 1461 | 1373 (94.0%) | 88 | 0 | 0 | 307 |

  Range starts (07-01…08-11 daily to dataset end; 1,428 cases):

  | Surface | Shown | Exact | 1–3 days off | 4–7 | >7 | Cases with none |
  |---|---|---|---|---|---|---|
  | Stat Lab and overlay before | 1085 | 266 (24.5%) | 591 | 209 | 19 | 347 |
  | Stat Lab and overlay after | 1085 | 1015 (93.5%) | 66 | 4 | 0 | 347 |
  | Card before | 1078 | 266 (24.7%) | 591 | 209 | 12 | 350 |
  | Card after | 1081 | 1015 (93.9%) | 66 | 0 | 0 | 347 |

  - Unfiltered card: first shown for `date_to` 08-18, dated 08-12 (before: none to 08-21, 08-08/08-09 for 08-22…08-25)
  - Default numbers unchanged: 08-12, +170.44 ms, +20.80%, p 0.001
- Target "no shown step more than 3 days off": **met for the card** (0 of 2,542), **not fully for the Stat Lab and overlay**: 32 shifts of 2,574 are 4 or more days off, all 46–68 ms and none on a card
  - 30 are a second, smaller shift beside the step (dated within 3 days): the engine accepted two changepoints for one step (VIP × West, Plus × Southeast, VIP × Northeast). Removing them means changing detection. The 4 over 7 days are Plus × Southeast reading 08-29
  - 2 are the only shift shown: VIP × Northeast, `date_to` 08-23/08-24, reads 08-08 (before: 07-27)
  - Where the step is split, the card carries only the larger part: 26 cards read 112–135 ms of about 170
- Review: `stats-verifier` on 7d1959b found 1 BLOCKER (re-dating was unbounded: the default `sessions` series moved its 10-01 drop to 01-01 with the old p-value) and that a rule I had added, hiding the smaller of two close shifts, dropped genuine steps; `cross-reviewer`: no blockers, 3 SHOULD. Fixed with the 28-day bound, by removing that rule, and in the direction tests. `stats-verifier` re-check on 82e22a8: no BLOCKER or SHOULD; its p-value wording NIT is fixed in 2e87a62. `cross-reviewer` did not re-run after the fixes
- Deviations from brief / new deps: no new deps. The two constants above were removed, not kept
- Open questions / follow-ups:
  - Orchestrator: decide whether detection should merge or re-test shifts that re-dating brings closer than the minimum segment (the 30 split-step cases, and the understated cards)
  - Re-dating is not better everywhere. Weak step mid-series (+40 on noise sd 30, day 100 of 200, 200 seeds): share over 7 days off goes from 27% to 31% with AR(1) 0.6 noise and from 7% to 9% with independent noise. Steps near an end gain far more (+90 at day 20: exact 36% → 87%; at day 180: 31% → 79%)
  - Weekly West latency now reads week 08-17, not 08-10 (which holds only part of the new level)
  - Detection is unchanged, so a step in the last few days is still not accepted. Existing engine behaviour seen on synthetic data: after cutting off an edge break it can accept a 1–2% shift elsewhere
  - Cross-provider (Gemini) review of the PR is still due

### L-DOCS — 2026-12-04 — Gemini 4 Hydrogen (Antigravity)
- Delivered:
  - `README.md`: portfolio pitch, "What Traditional BI Misses" 6-trap table with live-verified numbers, Traditional vs. Statistical Lens & Stat Lab screenshots, Wave 4 placeholder for Guided Tour & BYO CSV screenshots, Quick Start (including Windows `python -m uvicorn` note), Mermaid architecture summary, tech stack, project structure, and "How It Was Built" section linking `docs/workflow/WORKFLOW.md` and `docs/workflow/BOARD.md#handoff-log`.
  - `docs/methodology.md`: formulas, assumptions, test-selection rules, and exact `backend/app/services/` references for two-proportion z / Welch / Mann-Whitney + Fisher exact, Wilson & Newcombe CIs, seeded bootstrap CIs, power/MDE, BH-FDR, Beta-Binomial EB shrinkage & funnel bounds, Kitagawa decomposition, OLS/Logit with HC3 SEs & VIF, STL + block-permutation CUSUM, ETS forecast, skewness/trimming/KDE/Q-Q/IQR outliers, and blindspot/KPI rules.
  - `docs/architecture.md`: DuckDB → 9 semantic `vw_*` views → `bi_queries.py` → pure statistical engines → FastAPI routers → React/Plotly data flow, Mermaid diagram, `SqlTrace` SQL Inspector flow, determinism (`SEED = 20261203`), and OpenAPI TypeScript codegen.
  - `docs/img/readme-traditional.png`, `docs/img/readme-statistical-lens.png`, `docs/img/readme-statlab-hypothesis.png`, `docs/img/readme-statlab-regression.png`: captured at 1440 px against live `:8000` (`uv run python -m uvicorn app.main:app`) + `:5173` (`npm run dev`, no mocks).
- Verified:
  - `cd backend && uv sync && uv run python -m app.db.seed_novacart`: `Built .../novacart.duckdb in 0.80s`
  - `cd backend && uv run ruff check .`: `All checks passed!` · `uv run pytest -q`: `406 passed, 1 warning in 69.94s`
  - `cd frontend && npm ci`: `480 packages, 0 vulnerabilities` · `npm run lint`: clean · `npm run build`: `tsc -b && vite build` green (`89 modules transformed`)
  - Live API & browser verification: queried `/api/health`, `/api/datasets`, `/api/dashboard/{kpis,blindspots,chart/channel,chart/campaigns,chart/aov}`, and `/api/statlab/{hypothesis,regression,timeseries,distribution}` on `:8000` with default filters; verified 0 `[role="alert"]` banners and all Plotly charts rendered in Chromium preview; verified all relative markdown links resolve (`MISSING LINKS: []`).
- Measured (live API at `http://127.0.0.1:8000`, default filters on seeded `novacart.duckdb`):
  - T1: Oct `600/4,620` (`12.99%`) → Nov `550/4,480` (`12.28%`), relative drop `−5.47%` (`−0.71 pp`, `95% CI [−2.10, +0.63] pp`), `z = −1.019`, `p = 0.308`, power `17.5%`, MDE `1.91 pp`
  - T2: Q2 `13.06%` → Q3 `12.67%` (`−0.39 pp`), spend `$12,975` → `$15,709`, Paid Social share `+13.9 pp` (`11.8% → 25.6%`), Kitagawa rate `+0.59 pp`, mix `−0.98 pp`
  - T3: *Alumni Pilot* `4/18` (`22.2%`, rank #1) → EB shrunk `14.2%` (rank #7 of 18; `α = 30.47, β = 193.93`, pooled `13.85%`); `0/18` significant after BH-FDR (`min q = 0.265`)
  - T4: Q2 mean `$127.77` / median `$93.30` → Q3 mean `$150.31` (`+17.65%`) / median `$89.60` (`−3.97%`), `6` wholesale orders (`$6,622`–`$12,600`), `γ₁ = 18.37`, excl. top 1% `−3.29%`, excl. wholesale `−5.54%`
  - T5: `SAVE20` LTV `$649.99` vs. `$174.77`; naive `net_margin` `+$6.47` (`p = 0.00039`), adjusted `−$41.41` (`95% CI [−$49.78, −$33.05]`, `p = 3.74e-22`, `HC3`, `n = 7,634`, `max VIF = 3.49`); promo share VIP `64.4%` vs. Standard `6.0%`
  - T6: mobile latency step `2026-08-12`, `+170.4 ms` (`+20.8%`), `p = 0.001`
- Deviations from brief / new deps: none (no new dependencies; T3 preview Chromium used for live screenshots since Playwright MCP is not configured in this harness).
- Open questions / follow-ups:
  - Wave 4 / `L-POLISH`: replace the Guided Tour and BYO CSV placeholder section in `README.md` with screenshots once `L-TOUR` and `L-CSV-UI` merge.
- Fix pass (2026-12-04, Claude / Sonnet 5.5; Claude review of PR #14: LGTM, 4 SHOULD, 6 NIT; rebased on 0092841):
  - SHOULD: upload described as loader only, the route as a stub (also the overview and Stat Lab options stubs in `architecture.md`); Shapiro-Wilk rule says either group; the chi-square no longer claims to check exchangeability; tour/CSV placeholder reworded, marked upcoming
  - NIT: BH section cites `modeling.eb_beta_binomial_shrink` (`modeling.py:800-803`); "independent resamples"; trim flag is 5% trim vs plain mean; T1 leads with the MDE and says "observed power"; T6 `p ≤ 0.001` (permutation floor); project root `stat-bi/`
  - Also: the "BYO CSV column names" line in `methodology.md` now calls the upload upcoming
  - Verified: `uv run ruff check .` clean · `uv run pytest -q`: 406 passed, 1 warning · `npm run lint` clean, `npm run build` ok · no missing relative links in the three docs · API (TestClient, reseeded database): T1 p 0.308, observed power 17.5%, MDE 1.91 pp; T6 2026-08-12, p 0.001. Screenshots unchanged

### L-CSV-API — 2026-12-04 — Claude / Sonnet 5.5
- Delivered:
  - `backend/app/services/profiler.py` (pure): column roles, upload and NovaCart Stat Lab options, overview cards, the four lens checks with presets, per-period series
  - `backend/app/services/upload_queries.py`: parameterized SQL; identifiers only from the stored profile, quoted
  - `backend/app/routers/`: `registry.py` (upload storage: one DuckDB file plus a JSON sidecar per dataset; ids from a content hash, no randomness), `limits.py` (413 while the body is still arriving), `overview.py`, and uploads wired into `datasets.py`, `statlab.py`, `common.py`; `main.py` error handling
  - Tests: `backend/tests/test_csv_{upload,overview,statlab}.py`; `csv_api` fixtures appended to `conftest.py`
- Verified:
  - `uv run python -m pytest -q`: 548 passed, 1 failed (`test_schemas.py::test_upload_stub_serves_its_fixture`, the old upload stub: **CCR #9**). With CCR #9 applied on a copy: 549 passed, none skipped
  - `ruff check`: "All checks passed!" · `ruff format --check`: 41 files already formatted · `/openapi.json` from the live branch server equals `master`'s
  - Live (`python -m uvicorn`, port 8137, temp data dir): uploaded `orders.csv` (7,634 rows) and `sessions.csv` (59,000) exported from NovaCart, statsmodels' real `co2` weekly series (2,284), and a generated 49 MB / 1,180,000-row file; overview, every check preset and the Stat Lab modules answered, no 500s; a 98 MB body got 413 `upload_invalid`; dashboard on an upload got `bad_filter`. One expected 422: the co2 quarters I picked hold 13 weeks each
  - Reviews before the PR: `stats-verifier` and `cross-reviewer` (no blockers). Fixed: overconfident multiple comparisons, wrong row-number outlier ids, 500s from extreme magnitudes and zoned sentinel dates, `null` skew/kurtosis, ragged CSVs loading as one column, large OLS holding the model lock, timestamp `n_unique`, a misleading skew title, uncapped outliers
- Measured:
  - Uploaded NovaCart exports reproduce the dashboard dataset: T5 promo net margin naive +6.4657, adjusted −41.4132 (both identical to `novacart`); T1 p = 0.308012 (identical); checkout latency mean 699.99 / median 731 (identical)
  - Crafted CSV (n = 100): skew `x` 4.1295 critical (mean 5.95, median 1), `m` 1.5 warn; `small_n` `g=C` n = 29 (B at 30 not flagged); missing `y` 2.0% info, `z` 15.0% warn, `w` at exactly 1% not flagged; multiple comparisons on `g`: 2 tested, 1 skipped, min p 0.4117, min q 0.5859
  - Fixture-shaped `marketing_leads` (n = 1,200): `deal_value` skew 2.77 (mean 4,358, median 2,408), 37 missing (3.08%), `Partner` n = 14; region 0 of 6 significant (min p 0.069, min q 0.414)
  - Crafted Stat Lab table: OLS `x` 2.066 (planted 2), `segment[b]` 5.156 (planted 5); level step dated 2026-03-02 (planted), magnitude 9.80 (planted 10)
  - 49 MB file: upload 1.9 s, overview 1.0 s, slowest Stat Lab call 6.1 s (logit)
- Deviations from brief / new deps: no new deps. Beyond the pins (see CCR #10): the multiple-comparisons guards, `groups` in continuous hypothesis presets, mean per period. Added limits: 500 columns; upload time series up to 5,000 periods; outlier list cut to the 1,000 largest; regressions over rows × terms³ = 2e10 refused; magnitudes ≥ 1e60 read as missing and < 1e-60 as zero; fewer bootstrap draws (stated in the notes) for very large continuous comparisons. Headerless files are rejected only when every column name reads as a value. `pytest.exe` is blocked on this machine, so tests ran as `python -m pytest`
- Open questions / follow-ups:
  - CCRs #9 and #10 are decided and applied; #13 and #14 are open. Gemini cross-provider review still due
  - L-CSV-UI: send preset `params` through unchanged (they may include `groups`); upload regressions return `charts.promo_share_pct_by_tier: {}`
  - `small_n` with only continuous metrics: its preset compares two large groups (or shows a distribution), since the Stat Lab cannot test a group under 30
  - L-STATS-CP: a constant series (every row 0.1) reads "A possible shift near the edge of the series cannot be dated yet" (stats-verifier; `timeseries.py`)
  - L-DATA: `load_csv` accepts some ragged files by changing delimiter or skipping a preamble; only the collapse into one column is caught here. It also rejects a file whose column type changes after the sniffing sample
- Second pass (2026-12-04 and 05; rebased on 6e0498a; the Verified and Measured lines above describe the first pass):
  - Pin 4e: an `id` needs an id name. Pin 4a: a 0/1 group needs ≥ 5 ones and ≥ 5 zeros on each side, observed (before: expected at the pooled rate). 4b–4d and the overview mock already matched
  - `stats-verifier` on c6d70f2 (now 3a6d551): 1 BLOCKER, 3 SHOULD, 4 NIT; earlier fixes confirmed, no 500s found. BLOCKER fixed: upload OLS silently dropped predictors far from zero (a millisecond-timestamp control gave promo +25.9; correct −9.6). Such columns are now measured from a nearby origin (stated in the notes); inputs on extreme scales are refused
  - SHOULD fixed: upload OLS could swallow the separation warning of a concurrent logit, so a separated fit is now also refused on AUC = 1. The two Welch calibration SHOULDs are in the pinned rule: CCR #14. NIT fixed: no time-series preset past year 9900
  - L-CSV-UI findings: `small_n` and `missing` now fire on tables nothing can run on (stand-in preset, CCR #13); presets use a metric that varies among the groups (up to five 0/1 columns, else the first numeric one); long date ranges fall back to weekly rows
  - Verified: `uv run python -m pytest -q -rs`: 618 passed, none skipped · `ruff check` and `ruff format --check` clean (42 files) · `/openapi.json` equals `master`'s · live server: NovaCart orders export with campaign names, all 8 check presets 200; timestamp case −9.623 (matches centred least squares); the reviewer's separated logit under 4 concurrent OLS clients, 186 of 186 refused. The fixes after the `stats-verifier` run were not re-reviewed
  - Follow-ups, orchestrator: should an `ID` suffix (`CustomerID`, `OrderID`) be an id name? Today it is a numeric measure and can be the checks' first metric, as are repeating keys such as `customer_id`
  - Follow-ups, L-STATS engines: condition regressors and detect separation from fitted probabilities inside `modeling.py`; logit refuses predictors around 1e-6 as "separates"; the distribution text advises median or trimmed mean for a 0/1 column
  - Follow-ups, other: `missing` presets open analyses that do not address missingness; regressions near the size budget take 45–80 s (logit holds the model lock); integers above 2^53 are rounded in cards; CCR #12 (L-CSV-UI) is not implemented
- Final pass (2026-12-05, after the Gemini review: LGTM on d1e8aff): pin 4e takes `CustomerID`-style names (450eabf); `missing` presets try metrics like `small_n`; ragged files with a quoted first header cell are rejected; a numeric column called `rows` is the time-series metric `rows:mean`; CCRs #13 and #14 deferred to W4; the quasi-separation nit stays with L-STATS. `uv run python -m pytest -q -rs`: 630 passed, none skipped; ruff clean

### L-CSV-UI — 2026-12-04 — Google (WIP, stopped on quota) + Claude / Sonnet 5.5
- Delivered:
  - `frontend/src/components/CsvUploadModal.tsx`: drag/drop or picker, `.csv` / non-empty / 50 MB checks, progress, cancel, `upload_invalid`, 413 and network messages; success switches the dataset
  - `frontend/src/components/DatasetOverview/**`: a card per column (histogram, top values, count over time; charts mount near the viewport), checks with all their evidence and **Investigate in Stat Lab**, View SQL, loading / error / back-to-NovaCart states
  - `frontend/src/components/HeaderBar.tsx`: Upload button; uploads show only the filters their options list
  - `frontend/src/components/StatLab/**` (new `vocabulary.ts`): every form driven by `/api/statlab/options/{dataset}`; presets sent through unchanged (pin 4b); uploads show their own column names and plain numbers
  - `frontend/src/App.tsx`, `state/lens.ts`: NovaCart-only endpoints are not called for uploads; a dataset never shows another's data
  - `data-testid="regression-forest-plot"` for L-TOUR (change request 11); heading and classes unchanged
  - `docs/img/w3-csv-{upload-modal,overview-traditional,overview-statistical,statlab-handoff}.png`
  - The Gemini WIP's structure was kept; its Stat Lab state handling, upload modal and fetch logic were rewritten (it invented preset fields, copied the NovaCart vocabulary, called NovaCart filter options on uploads and faked a progress percentage)
- Verified:
  - `npm ci` ok · `npm run lint`: clean · `npm run build`: green · `VITE_USE_MOCKS=1 npm run build`: green
  - Mocks: upload returns `upload_7f3a9c`; both lenses; all 4 Investigate handoffs; all 4 modules; no console errors or warnings
  - Live against PR #15's backend (a0d79df): CSVs uploaded through the UI (marketing leads, text-only), plus an orders export; both lenses, View SQL, all 5 checks on the leads file, every module, date-filtered runs, unknown dataset id
  - NovaCart side by side with `master`'s frontend, before the review fixes: dashboard text identical; all 7 blindspot handoffs and 4 module defaults gave identical result text (apart from the option labels below). The only console errors were the dashboard's 422s after short-range presets, on both (already in the L-POLISH backlog)
  - `cross-reviewer`: no blockers; its upload-modal bug (dismissing the file picker closed the modal) and nits fixed. `ui-qa`: 1 high (tiles collided at 1024 px) and the frontend medium/low items fixed; fixes re-checked in the browser
- Measured (live, 1,200-row leads CSV): 5 checks; `Deal Value ($)` skew 6.47, mean 4,200.65 vs median 2,326.09, 37 missing (3.1%); `Lead Source` BH-FDR min p 0.121, min q 0.607; Webinar vs Trade Show runs Mann-Whitney U, p 0.414
- Deviations from brief / new deps: no new dependencies.
  - Upload progress is indeterminate: the API client uses `fetch`, which reports no upload bytes
  - NovaCart hypothesis metric labels and time-series option order now come from the options endpoint (e.g. "Order value (USD)" for "Gross Revenue / AOV"); defaults and results are unchanged. Presets without `alpha` are no longer given one
  - Layout changes that also touch NovaCart: the regression coefficient and VIF tables stack below 1280 px
- Open questions / follow-ups:
  - Change request 12 (group values in Stat Lab options) is pending; until then a categorical grouping offers its top 10 values
  - Cross-review by the Google provider is still due (the rework is Claude's)
  - L-CSV-API: a text-only CSV gets `checks: []` although `small_n` should fire (the UI withholds its all-clear and keys the amber bars); on the orders export the `campaign_name` `small_n` preset picks `is_wholesale`, with 0 successes in all 18 campaigns; `missing` presets open analyses that do not address missingness; the `is_wholesale` skew check advises median or trimmed mean for a 0/1 column
  - L-POLISH: small amber and green text is under 4.5:1 contrast (`theme.ts`); the app shell is not responsive below about 768 px (as on `master`); cancelling an upload cannot undo an ingest the server already started
  - Re-run the live check once PR #15 merges (its pin 4e change was still due)
- Fix pass (2026-12-05, Claude / Sonnet 5.5; Gemini review of PR #18: LGTM, 3 NIT, all fixed): date drafts reset on a dataset switch, the Stat Lab options error is keyed by dataset, and an upload shows no header filters until its options arrive. `npm run lint`, `npm run build` and the mock build pass; not re-checked in a browser; not rebased (waits for PR #15)
- Rebase (2026-12-05, onto 0d2df0c with PR #15 merged; Claude / Sonnet 5.5): the time-series alias `rows:mean` reads "rows (mean per period)"; `npm run lint`, `npm run build` and the mock build pass; live against `master`'s backend a 7,634-row NovaCart export (both lenses, 10 checks, one Investigate handoff, all 4 modules) and a CSV with a `rows` column ran with no console errors or failed API calls; date-draft reset and upload filters from the fix pass confirmed in the browser

### L-TOUR — 2026-12-04 — Claude / Sonnet 5.5 (took over the Gemini WIP)
- Delivered:
  - `frontend/src/components/GuidedTour.tsx`: "Take the 2-minute tour" launcher (in `data-slot="guided-tour"`), spotlight, Esc, focus return; `frontend/src/main.tsx` mounts it beside `<App />`
  - `frontend/src/tour/{steps,copy,audit,navigation,layout,useStepTarget}.ts` and `TourDock.tsx`: five self-setting-up steps and a summary on a bar docked to the bottom; `?tour=1&tour_step=1..5|summary`; callout numbers come from the live blindspot audit, with wording without numbers if it fails
  - `docs/img/w3-tour-{1..5}-*.png`, `w3-tour-6-summary.png`, `w3-tour-1024-step{1,3}.png`
  - The WIP built, but was rewritten apart from the `main.tsx` mount: Back from step 5 walked mixed URLs, Esc on a filter menu also closed the tour, the floating bar could cover its target, card controls were abandoned after 12 s, and numbers were hardcoded from the mocks
- Verified:
  - `cd frontend && npm ci && npm run lint && npm run build` (`tsc -b && vite build`, 98 modules) and `VITE_USE_MOCKS=1 npm run build`: green
  - Live (seeded NovaCart, API :8020, vite :5190, T3 preview browser) at 1440×900 and 1024×768: all steps and the summary, target never under the bar; one history entry per move; browser Back/Forward; Exit, Esc, Restart, Finish and both summary links; Esc with a filter menu or the SQL drawer open; direct load of a later step; filter change and Stat Lab tab switch show "Return to step n"
  - Mocks: all steps, summary, Back and Exit; console errors and warnings captured from page load: none
  - `cross-reviewer`: 2 BLOCKER, 4 SHOULD, 5 NIT. Fixed: step 5 stuck on "Loading" after a tab switch, p-value wording, auto-scroll pulling the page back, stale callouts after filter or model edits, copy NITs; board entry added. The fixes were re-checked live, not by a second subagent run
- Measured (live, default filters): T1 −5.5%, p = 0.31 · T2 rate +0.59 pp, mix −0.98 pp, Paid Social share +13.9 pp · T3 Alumni Pilot n = 18, 22.2% → 14.2% (rank 7), 0/18 · T4 mean +17.6%, median −4.0%, 6 wholesale orders, mean excl. top 1% −3.3% · T5 +$6.47 → −$41.41 · T6 2026-08-12, +170 ms (+21%)
- Selectors the tour depends on (all still present on L-CSV-UI's pushed WIP, 652f824):
  - Frame: `[data-slot="guided-tour"]`, `header` (height), `dialog[open]` and `defaultPrevented` (Esc)
  - Step 1: `section[aria-label="KPI summary strip"]` (`aria-busy`, `[role="alert"]`), `[data-kpi-id="conversion"]` (text "95% CI")
  - Steps 2-4: `[data-chart-card="channel"|"campaigns"|"aov"]` (`aria-busy`, `[role="alert"]`), `[data-slot="lens-overlay"]`, its next sibling and `.js-plotly-plot` inside it, `[data-lens-banner]`
  - Step 3: `[role="group"][aria-label="Campaign statistical view"]` button "Funnel Plot" (`aria-pressed`)
  - Step 4: `[role="group"][aria-label="Order value view"]` button "Quarterly AOV" (`aria-pressed`), `[data-toggle="exclude-top-1pct"]` (`aria-checked`)
  - Step 5: `[data-testid="statlab-workbench"]`, `statlab-error-banner`, `statlab-tab-regression` (`aria-selected`), `regression-run` (`disabled`), `h4` "Naive vs. Adjusted Forest Plot" with its closest `.rounded-lg` (CCR #11)
  - Store: `setLens`, `toggleLens`, `hydrateFromUrl`, `setActiveNav`, `openStatLabWithPreset`, `parseStateFromSearch`, `serializeStateToSearch`
- For L-E2E (the tour's own test ids): `tour-launcher`, `tour-launcher-bar`, `guided-tour-bar` (`data-tour-step` = `phantom-crisis`, `simpson-paradox`, `small-sample-mirage`, `whale-skew`, `confounded-promo`, `summary`), `tour-progress`, `tour-status` (`data-status` = `loading`, `slow`, `ready`, `error`, `away`), `tour-spotlight`, `tour-lens-compare`, `tour-return`, `tour-exit`, `tour-back`, `tour-next`, `tour-finish`, `tour-restart`, `tour-summary-timeseries`, `tour-summary-csv`
- Deviations from brief / new deps: no new deps. Screenshots are from live data (the mock run was checked, not screenshotted; at 1024 px only steps 1 and 3 are saved), taken with the T3 preview browser because the parallel lane held the Playwright MCP. Steps write the URL and call `hydrateFromUrl` instead of `openStatLabWithPreset`, which would add a second history entry. Step 3 opens the funnel view (shrinkage is one click away)
- Open questions / follow-ups:
  - Merge order (orchestrator): the summary offers CSV upload, as the brief asks, but on today's `master` the Data tab is still a placeholder and the upload route a stub. Merge after L-CSV-API and L-CSV-UI, or accept that until they land
  - CCR #11. Re-walk the tour after L-CSV-UI merges (it rewrites `App.tsx`, `state/lens.ts` and `StatLab/**`)
  - Not fixed (NIT): following a summary link leaves focus on the page body
- Fix pass (2026-12-05; Gemini cross-review of `f997324`: LGTM, 1 SHOULD, 4 NIT, all fixed):
  - SHOULD: the summary's latency link builds its preset from the audit already in hand (built-in copy if there is none), so no late navigation is left pending
  - NITs: "Return to step n" moves focus to Next; the "Still loading" notice also counts the wait for step 5's preset; Tab inside the tour bar keeps auto-follow; step 5 reads as loading only while the Run button says "Fitting"
  - The forest plot is found by `[data-testid="regression-forest-plot"]` (CCR #11, added by L-CSV-UI in PR #18), with the heading lookup as fallback until that merges
  - Verified: `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build` green. Live steps 4-5 and summary on this branch, plus the hung-audit case (step 5 "slow" by 13 s; latency link opens at once and nothing fires 12 s later). A scratch merge with `origin/lane/L-CSV-UI-overview` linted, built and passed the same steps 4-5 and summary using the new test id, with the backend of this branch; only `BOARD.md` conflicts in that merge
- Rebase (2026-12-05, onto 2a5c863 with PRs #15 and #18 merged): the summary's CSV offer now opens the real upload modal through the header's `upload-csv-button` (a new selector dependency; this settles the merge-order note), step 5 finds `regression-forest-plot`; whole tour live on `master`'s backend at 1440 and 1024 px with no header collisions, a CSV uploaded from the summary; `npm run lint`, `npm run build` and the mock build pass; summary screenshot retaken (the other seven predate the new header).

### L-E2E — 2026-12-05 — Claude / Sonnet 5.5
- Delivered:
  - `frontend/playwright.config.ts`: Chromium at 1440×900, one worker; `webServer` seeds NovaCart into a fresh `statlens-e2e-*` temp folder (`STATLENS_DATA_DIR`) and starts uvicorn :8000 and Vite :5173; trace and screenshot on failure; `retries` 0 locally, 1 in CI. `e2e/global-teardown.ts` deletes the folder
  - `frontend/e2e/{dashboard,tour,csv}.spec.ts` (5 + 3 + 5 tests) and `e2e/test.ts` (shared helpers; every test also fails on an uncaught page error or a 5xx)
  - `frontend/e2e/fixtures/leads.csv` (600 rows) with its generator `make_leads_csv.py` (`SEED = 20261203`)
  - `npm run test:e2e`; `tsconfig.e2e.json` so `npm run build` type-checks the specs; lint ignores the Playwright output folders
  - `.github/workflows/ci.yml`: new `e2e` job (existing jobs unchanged); uploads `playwright-report` and `test-results` on failure
- Verified (Windows, on `master` 9388a61 with PR #17 merged):
  - `npm run test:e2e`: 13 passed, 3 runs in a row, no retries; 52–54 s each, 53–55 s wall including the NovaCart seed. A run with `CI=1` and an empty Vite cache (before the tour-summary test and review fixes): 12 passed, 56 s
  - `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build`: green · `uv run pytest -q`: 630 passed · `ruff check` (backend and the generator): clean
  - After the runs: nothing listening on :8000 / :5173, no `statlens-e2e-*` temp folder, nothing in `backend/data/uploads/`
  - CI `e2e` job: see the PR checks
  - `cross-reviewer`: no blockers, 2 SHOULD, 4 NIT. Fixed: Vite's `VITE_API_BASE_URL` pinned empty, an inherited data-dir variable replaced, teardown cannot fail a run, two stronger assertions, a CI `globalTimeout`
- Measured (asserted by the suite): T1 conversion 12.28% vs 12.99%, −5.47%, p 0.308, badge noise; all 7 blindspots · T2 Paid Social share 11.8% → 25.6%, rate +0.59 pp, mix −0.98 pp · T3 Alumni Pilot n 18, shrunk 14.2% (rank 7), 0/18 · T4 mean +17.6%, median −4.0%, 6 wholesale; 32 top-1% orders excluded, mean then −3.3% · T5 +6.466 → −41.413 USD · T6 2026-08-12, +170 ms · upload: 600 rows, 5 Lens checks, `deal_value` skew 5.34 (mean 827.91, median 443.35), Trade Show n 12, 36 `response_hours` missing, 180 daily periods
- Selectors the suite depends on:
  - Test ids: `lens-toggle-{traditional,statistical}`, `dataset-select`, `upload-csv-button`, `csv-upload-modal`, `csv-file-input`, `csv-upload-error`, `dataset-overview`, `overview-card-<column>`, `overview-check-count`, `overview-check-{skew-deal_value,small_n-channel,missing-response_hours}`, `overview-investigate-skew-deal_value`, `statlab-workbench`, `statlab-preset-banner`, `statlab-tab-{hypothesis,regression,timeseries,distribution}`, `statlab-error-banner`, `interpretation-card`, `hypothesis-{metric,group-by,mode-two,group-a,group-b,run}`, `regression-{outcome,predictor-plan,run,forest-plot}`, `timeseries-{metric,run}`, `distribution-{metric,run}`, `guided-tour-bar` (`data-tour-step`), `tour-{launcher,progress,status,spotlight,next,back,exit,finish,summary-timeseries,summary-csv}` (`tour-status` has `data-status`)
  - Data attributes: `[data-kpi-id]`, `[data-blindspot-id]`, `[data-chart-card]`, `[data-lens-banner="simpson"|"campaigns"|"aov-quarters"]`
  - Roles and names: region "KPI summary strip"; buttons "View SQL", "Close SQL Inspector", "Investigate in Stat Lab", "Dashboard…", "Stat Lab…", "Inspect Audit SQL…", "Funnel Plot"; dialog "SQL Inspector · KPI Summary"; switch "Exclude Top 1% Outliers"; `tabpanel`; table rows starting `Basic`, `Pro`, `plan`, `promo`, containing "Arithmetic Mean"; the forest plot's heading
  - DOM: `pre` in the SQL Inspector, `.js-plotly-plot` in the forest plot; the text "Updating…" as the Stat Lab's refetch marker; the visible copy and numbers the specs assert
- Deviations from brief / new deps:
  - New devDependency: `@playwright/test` ^1.65.2 (run `npx playwright install chromium` once)
  - `reuseExistingServer` is off locally too: a developer's own API would receive the uploads. Free :8000 and :5173 before a run
  - `.gitignore` unchanged: `playwright-report/` and `test-results/` were already listed
  - One test beyond the brief: the tour summary's "Upload a CSV" opens the modal and leaves the tour
  - The board row's Brief cell was filled in as the orchestrator asked
- Open questions / follow-ups:
  - No app bugs blocked a journey; no `test.fixme`; no new change request
  - Risk, not observed: the tour's numbers come from an audit that aborts after 10 s (`tour/audit.ts`), so a very slow runner could fail the number on step 1
  - The L-E2E row's owned paths are narrower than the brief (`package*.json`, `tsconfig*.json`, `eslint.config.js`, `ci.yml` are allowed there)
  - Cross-review by the Google provider is still due

### L-POLISH — 2026-12-05 — Claude / Sonnet 5.5
- Delivered (PR #20):
  - Sweep first (`ui-qa` on `master`), added to the list and fixed: header and filter row 232 px tall at 1024; status and muted text under 4.5:1; raw ids and keys in evidence chips, test statistics, regression columns and preset banners; trend ticks, hidden session bars, colliding changepoint labels; funnel legend without the small-sample point; empty upload date fields; a reversed link range silently ignored; small CSV overviews drawing late
  - Backlog: friendly states for date ranges a view cannot answer; filters restored after a Stat Lab handoff; wholesale callout set aside while the top 1% is excluded; preset banner on its own tab; Wave 4 pins 1–3 (CCR #6c, #12, #13); promo and unit wording, "−$40", bootstrap and histogram labels, violin labels; per-channel view for the Simpson preset (shows the channel endpoint's numbers, runs no new test); the two card-toggle test ids and focus after tour links (CCR #11 rest); README, `docs/architecture.md`, README and `w3-tour-*` screenshots at both widths
  - Tour: closing it restores lens, filters, view, Stat Lab tab and scroll, unless the user has since changed cohort
  - Last sweep and reviews, fixed: Distribution, residual and promo-share captions that contradicted the result; tiny logit coefficients shown as 0.000; a one-period trend without its interval; 0/1 columns advised to use the median; "Warning · p = 1.00" on untestable KPIs (now "Too few to test"); raw error codes; focus lost after Investigate; stale regression results without a cue; seasonal panel without the changepoint line; weekly forecast caption; unexplained invalid horizon; regression and comparison headline grammar; tour latency link overridden by the restored tab; upload date-part groups ignoring the date filter in the two-group form
  - New files: `frontend/src/state/{datasetLabel,focus}.ts`, `tour/restore.ts`, `components/StatLab/{ChannelBreakdown.tsx,quarters.ts}`, `backend/tests/{test_units,test_latency_cache}.py`, `docs/img/l-polish/`
- Verified (at `0a464ca`): `uv run python -m pytest -q -p no:cacheprovider -rs`: 684 passed, 2 warnings, none skipped · `ruff check` and `ruff format --check` clean · `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build` green · `npm run test:e2e`: 13 passed (40.8 s) · default-filter story numbers and 7 blindspots unchanged
  - `ui-qa` first and last (last run: no high, 3 medium, 14 low; handled above or listed below)
  - `stats-verifier`: no method, test, threshold or interval changed; its late wording findings are fixed in `0a464ca`, not re-read by a subagent
  - `cross-reviewer` on `ebb5a66`: no blockers; 2 SHOULD and the README and comment NITs fixed in `68b5dfd`, checked in the browser, not re-reviewed
- Measured:
  - Lens callout pills on a fresh load: 2.6–3.0 s before, 1.34–1.38 s after (the brief's 5–8 s did not reproduce on this machine). Cause: StrictMode sent each dashboard request twice, and the audit and trend overlay computed the same latency shifts at once; aborted requests are no longer sent and the latest latency results are shared
  - Per-channel Q2 → Q3: overall 13.06% → 12.67% (−0.39 pp = rate +0.59 + mix −0.98); conversion rose in 6 of 6 channels
- Deviations from brief / new deps: no new dependencies. `e2e/csv.spec.ts` assertions follow the new preset wording and read the upload error code from `data-error-code`. The Google cross-provider review is still due. CI `lane-ownership` is red because `schemas.py` changed (CCR #15)
- Left open, with reasons:
  - Statistics audit (methods and thresholds are out of scope): one latency step can still split into two changepoints (backlog item); CCR #14; logit quasi-separation; KPI deltas compare totals while p-values compare daily means; "The mean is a fair summary" can sit beside a mean far above the median when |skew| ≤ 1; a near-empty cohort keeps intervals such as [0%, 100%] and a −100% change beside "Too few to test"; the IQR fence still lists every rare 1 of a 0/1 column (now explained beside the list); a 0/1 headline under 30 rows says so in its action but gives no interval; a `pct` hypothesis metric would read its interval in % rather than points (no such metric today)
  - Behaviour kept: Stat Lab results and form choices reset when the cohort changes or the tour returns, so no result is shown for another cohort; the lens toggle does not change the Stat Lab, Data view or CSV date and category cards; CSV multiple-comparisons Investigate runs one pair, and missing-values Investigate opens Distribution without addressing missingness (W3 presets); regression tables and forest plot keep model term names to match the formula and SQL; KPI interval lines abbreviate to $k and prose rounds more than cards do; the all-groups headline counts every significant group but its text names only the top one
  - Minor: the per-channel card can read "Not enough data" for a quarter pair reaching outside the data (2025-Q4 vs 2026-Q1); the options route runs one query per grouping (2.3 s on a 30 MB upload with 500 categorical columns, measured by `cross-reviewer`); the shell is not responsive below about 768 px; cancelling an upload cannot undo a started ingest; L-E2E's two Gemini NITs are untouched
  - Not owned: `docs/methodology.md` still calls the CSV upload upcoming

### Audits consolidated; W5a dispatched — 2026-12-07 — orchestrator
The user explored the dashboard and delivered two statistical audits (`Statistical Audit 1`, `Statistical Audit 2`, repo
root) and their own review. These are consolidated in `docs/stats-audit.md`: findings D1–D16, Stat Lab §4, explanation §5,
insights §6, and lanes §8. This replaces the L-STATS-AUDIT lane. Plan: W5a foundations (contract pins, inference
toolkit, explanation layer) → W5b honest numbers (six feature lanes in parallel) → W6 insight engine, core charts and SQL
Workbench → W7 validation harness and hardening. Decisions waiting for the user are in `docs/stats-audit.md` §9 (default view,
threshold defaults, any generator change).

### L-EXPLAIN — 2026-12-07 — Gemini 4 Neon (Antigravity)
- Delivered:
  - `frontend/src/theme.ts`: WCAG AA (>= 4.5:1) colourblind-safe semantic colour roles (`raw` slate `#475569`, `adjusted` indigo `#4338ca`, `caution` amber `#b45309`, `up`/`down` blue/orange diverging pair `#0369a1`/`#c2410c`, `neutral` grey `#525e71`), structured `semanticColors` export, and `--sl-*` CSS custom properties while preserving all legacy `ThemeColors` exports (`signal`, `noise`, `warning`, `critical`, `accent`).
  - `frontend/src/explain/{glossary,concepts,index}.ts` and `frontend/src/explain/LANGUAGE.md`: 42-term plain-language glossary registry (every required term from `W5-L-EXPLAIN.md` with 1-sentence jargon-free `plain`, `why`, live-verified NovaCart `example`, and optional `technical` name), 18 concept-card definitions (all 6 core concepts + Stat Lab input guides), and the Wave 5b–7 language policy (D16 verb hierarchy, `pp` + `%` pairing, 3 sig figs on cards, plain-name display table).
  - `frontend/src/components/explain/{Term,ConceptCard,ConceptDiagrams,VerdictPill,EvidenceBadge,useFloatingPopover,index}.tsx`: zero-dependency portal-positioned popovers (`createPortal` to `document.body`, viewport clamping/flipping, `ResizeObserver`, `Esc` close with focus restore, hover + click + keyboard focus); 6 semantic inline SVG diagrams (`hypothesis_test`, `driver_vs_confounder`, `before_after_vs_ab`, `rate_vs_mix`, `changepoint`, `mean_vs_median`); 4-state `<VerdictPill>` (`clear_change | inconclusive | no_meaningful_change | insufficient_data`, direction by arrow + colour, certainty by solid/outlined/grey/dashed fill); 4-level `<EvidenceBadge>` (`randomized | quasi_experimental | adjusted_association | descriptive` with 4-bar strength meter).
  - Additive wrapping across `frontend/src/components/{KpiStrip,DashboardGrid}.tsx`, `frontend/src/components/lens/{TrendOverlay,ChannelOverlay,CampaignsOverlay,AovOverlay,BlindspotPanel}.tsx`, `frontend/src/charts/lensBuilders.ts`, `frontend/src/components/DatasetOverview/{CheckCallout,ColumnCard}.tsx`, and `frontend/src/components/StatLab/{StatLabWorkbench,InterpretationCard,ChannelBreakdown,HypothesisModule,RegressionModule,TimeSeriesModule,DistributionModule}.tsx`: plain names on display (`small-sample adjusted rate` for EB shrinkage, `rate vs. mix breakdown` for Kitagawa) with technical names in `<Term>` popovers, `<Term>` on Statistical Details test-statistic labels, and ⓘ `<ConceptButton>` beside every Stat Lab module title and input label. Zero data-flow, layout, or `data-testid` changes; `frontend/e2e/**` untouched.
  - `docs/img/w5-explain-{term-popover,concept-card,verdicts}.png`: live screenshots at 1440×900.
- Verified (after rebase onto `origin/master` `b6ff811`):
  - `cd frontend && npm run lint`: clean (0 errors, 0 warnings)
  - `cd frontend && npm run build`: ok (`tsc -b && vite build`, 123 modules)
  - `cd frontend && VITE_USE_MOCKS=1 npm run build`: ok (123 modules + mock chunks)
  - Playwright E2E suite (isolated lane ports 8020/5190 against fresh seeded `novacart.duckdb`): `13 passed (42.4s)` (`csv.spec.ts`, `dashboard.spec.ts`, `tour.spec.ts`)
  - Live `ui-qa` audit via Playwright at `1440×900` and `1024×768`: 0 console/network errors, 0 viewport clipping (including right-edge KPI/Channel triggers and `overflow-hidden` Statistical Details cards), 0 trigger overlap, mouse hover + keyboard focus + `Enter`/`Esc` verified across Dashboard, Lens cards, and all 4 Stat Lab tabs; visual inspection caught and fixed browser focus outline on dialog wrapper and SVG right margin on `hypothesis_test`.
  - Self-audit: 0 ad-hoc hex colors in `components/explain/**`, 100% CRLF preserved, all changed paths strictly within owned files.
- Measured (verified directly against seeded `novacart.duckdb` API & WCAG 2.1 contrast):
  - Contrast ratios (all >= 4.5:1): `raw` 7.58:1 / 6.92:1, `adjusted` 7.90:1 / 7.07:1, `caution` 5.02:1 / 4.84:1, `up` 5.93:1 / 5.57:1 (white on solid 5.93:1), `down` 5.18:1 / 4.88:1 (white on solid 5.18:1), `neutral` 6.57:1 / 5.99:1.
  - NovaCart example values matched to live API: Oct→Nov conversion 12.99% → 12.28% (−0.71 pp, −5.5%, 95% CI [−2.10 pp, +0.63 pp], p = 0.31, MDE 1.91 pp); Q2→Q3 overall 13.06% → 12.67% (−0.39 pp = rate +0.59 pp + mix −0.98 pp, Paid Social 11.8% → 25.6%); Alumni Pilot 4/18 (22.2% #1 → 14.2% #7, 95% Wilson CI [9.0%, 45.2%], 0/18 BH-FDR, min q = 0.265); Q2→Q3 AOV mean $127.77 → $150.31 (+17.6%), median $93.30 → $89.60 (−4.0%), 6 wholesale orders, full-year mean $131.78 / median $92.18 / 5% trimmed $111.60 / 533 IQR flags; SAVE20 naive +$6.47 → adjusted −$41.41/order (R² = 11.4%, max VIF = 3.49, VIP share 64.4% vs Standard 6.0%); mobile latency +170 ms (+20.8%) on 2026-08-12 (p = 0.001, forecast ~986 ms).
- Deviations from brief / new deps: none (zero new dependencies; portal positioning built with native `createPortal` + `ResizeObserver`). Because ports 8000/5173 were occupied by the user's running servers, E2E and UI QA ran against isolated lane ports 8020/5190 with temporary uncommitted configs (deleted before commit).
- Open questions / follow-ups:
  - Cross-provider review by Claude is due on the PR.
  - W5b lanes (`L-KPI`, `L-LAB-TESTS`, `L-LAB-DRIVER`, `L-LAB-DIST`, `L-LAB-TS`, `L-LENS-CARDS`) can import `Term`, `ConceptButton`, `VerdictPill`, `EvidenceBadge` from `frontend/src/components/explain`, semantic tokens from `frontend/src/theme.ts`, and follow `frontend/src/explain/LANGUAGE.md`.

### L-CONTRACT-W5 — 2026-12-07 — Claude / Sonnet 5.5
- Delivered (branch `lane/L-CONTRACT-W5-pins`):
  - `docs/contracts/API.md` "Wave 5 pins" §0–§11. It covers:
    - how to use the pins
    - the shared `Verdict` and its TOST rule
    - KPI, revenue bridge, evidence level, comparison window and card verdict
    - hypothesis, regression, distribution and time series
    - the lens cards
    - plumbing and ownership
  - `backend/app/schemas.py`:
    - `Verdict`, `EvidenceLevel`, `KpiThresholds`, a typed `ChartOptions`, and the `revenue_bridge` chart id with `RevenueBridgeData` and `RevenueBridgeOverlay`
    - Card fields on `ChartResponse`, and the new request and response fields of all four Stat Lab modules
    - `*Additions` models for keys that go inside the open lens overlays
    - Every new field is optional or nullable. The live API leaves the new fields out, and no v1 field changed.
  - Routers (stub only):
    - New `routers/bridge.py`: the revenue-bridge stub (empty steps, null totals)
    - Chart builders now take `options` and may return card fields
    - `kpis_response()` passes `thresholds` through
    - As a result, no W5b lane needs to edit `routers/dashboard.py`.
  - `frontend/src/mocks/w5/`: one example per pinned response (merge patches onto the unchanged main fixtures), plus `requests.json`.
  - `backend/tests/test_schemas.py`: 44 new tests, covering:
    - every patched example against its model (strict)
    - the three-state and TOST rule on every example verdict
    - numbers derived from the v1 fixtures
    - the stub route and options plumbing
    - new 422 cases
  - `frontend/src/api/types.ts` regenerated (openapi-typescript 7.13.0, the locked version).
  - `DashboardGrid.tsx`: `ChartId` excludes `revenue_bridge`, so the grid keeps its four cards.
- Verified:
  - `uv run pytest -q`: 728 passed
  - `ruff check` and `ruff format --check`: clean
  - `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build`: green
  - `npm run test:e2e`: 13 passed. It ran on :8010/:5191 through a temporary, uncommitted config, because :8000 and :5173 were in use.
- Measured:
  - The default-filter story numbers are unchanged; all trap tests pass.
  - The example verdicts follow the D1 rule. For example:
    - Oct→Nov conversion −0.69 pp [−1.98, +0.62]: inconclusive, TOST p 0.61
    - Sessions per day +0.2% [−3.9, +4.6]: no meaningful change, TOST p 0.013
  - Power at 0.5 pp is 0.11, with n ≈ 66k per group.
- `cross-reviewer` on the first four commits: no blockers and 6 SHOULDs. All fixed in `fbb8af7` and `fb1043c`:
  - Plumbing so lanes don't share `dashboard.py`
  - Wrong example TOST p values
  - The CI level TOST uses, and that clear change wins
  - Bridge AOV is all orders
  - Strict bridge validation
  - An explicit hypothesis threshold map
  - NITs: dollar-impact formula, concentration rounding, ignored options, LMDI edge case, a duplicate window
  These fixes were not re-reviewed.
- Deviations from brief / new deps: no new deps. `routers/bridge.py` is a new file; it gives L-KPI its own module instead of an edit to L-LENS-CARDS' `charts.py`.
- Decisions for the orchestrator (all written in API.md):
  - `evidence_level`, not `evidence`, because `Blindspot.evidence` is taken.
  - `KpiLens` is kept unchanged, not mapped. L-KPI drops `kpi.lens` when `KpiStrip` moves to `verdict`.
  - Hypothesis fields are top-level response fields, not inside the open `result`. `result.power` is removed by L-LAB-TESTS.
  - The verdict state reads the reported 95% CI, so TOST runs at 0.025 per side.
  - The campaign `shrunk_pct` and `shrunk_rank` (T3) stay; the hierarchical estimate is the new `adjusted_pct`.
  - `changepoints[0].p_value` carries the block-bootstrap p.
  - W5b lanes may edit their own endpoints' main fixture and `w5/` patch when they fill a field in.
  - The net-profit label and the retail-only AOV are pinned for L-KPI, not applied here.
- Open questions / follow-ups: the BOARD row's owned paths don't list `routers/bridge.py` for L-KPI.

### W5a merges; W5b briefed — 2026-12-07 — orchestrator
- #21 L-EXPLAIN merged after a Claude cross-review (3 MUST, all fixed by Gemini and spot-checked by the orchestrator).
- #22 L-CONTRACT-W5 merged after a Gemini LGTM. The orchestrator applied its 5 SHOULDs and 4 NITs, and changed the verdict precedence: no meaningful change wins when the CI lies inside ±threshold.
- User decisions (stats-audit §9): Traditional stays the default; threshold defaults approved; trap numbers stay.
- W5b briefs written (`W5b-COMMON.md` + six lane briefs). They dispatch when L-STATS-CORE merges.

### L-STATS-CORE — 2026-12-07 — Claude / Sonnet 5.5
- Delivered: `backend/app/services/inference.py` (pure functions, frozen dataclasses, seeded `Generator`) and `backend/tests/test_stats_inference.py` (72 tests). For the W5b lanes:
  - D1 verdict: `verdict` (follows API.md Wave 5 pin 1 as the orchestrator amended it on 2026-12-07: no_meaningful_change wins over clear_change, `threshold=None` allowed, `ci_level`). TOST: `tost_means` (Welch) and `tost_proportions` (inverts the Newcombe interval by default, so the state and `tost_p < (1 − ci_level)/2` always agree; Farrington–Manning score test optional), `tost_normal` (any Wald/t interval: per-day change, Poisson rates, clustered ratios), and `threshold=` on `bca_mean_difference`/`quantile_difference` returns a TOST p that inverts the same bootstrap interval. Every TOST matches the interval it is paired with. Pass `alpha=(1 − ci_level)/2` to the TOST functions
  - Proportions: `proportion_difference` (Newcombe method 10 CI). Its `p_value` inverts the interval, so it always agrees with the CI; the pooled score test is in `z`/`p_value_score`. Also `score_z`
  - D4 clustering: `cluster_ratio`, `cluster_ratio_difference` (delta method, G/(G−1), customers may appear in both periods, missing ids are singleton clusters, log-ratio interval for the % change)
  - Heavy tails: `bca_mean`, `bca_mean_difference` (with its BCa achieved-significance p), `quantile_difference` (percentile bootstrap)
  - Power: `proportion_power`/`proportion_mde` (pooled-null, unpooled-alternative normal approximation, both directions), `mean_power`/`mean_mde`, `sample_size`, `mde_sentence` (the pinned `mde_text` wording)
  - D2 per-day: `per_day_change` (OLS with weekday effects when both periods cover all 7 weekdays, else Welch on the daily values), `per_day_rate_change` (Poisson Wald from totals). `per_day_a/b` and `raw_relative_pct` are pin 2's total ÷ calendar days. The tested estimand (`level_*`, `diff_per_day`, `relative_*`) is weekday-balanced when dates are given, and it can differ from the raw ratio (−0.30% vs −0.93% in a cross-review example). L-KPI must pick one and show the same basis in the tile and the verdict; the weekday-adjusted one needs a CCR on pin 2
  - D5 bridge: `revenue_bridge` (pin 3 step ids; log identity exact in every replicate; LMDI `effect_usd`; optional `margin_pct` step for net profit; day bootstrap)
  - Driver: `e_value` (RR/OR/HR/SMD/difference), `cooks_distance`
  - Distribution: `medcouple` (exact, O(n log n), handles ties), `adjusted_boxplot_fences`, `concentration` (top shares, Gini, Lorenz)
  - Time series: `block_bootstrap_test` (moving blocks; returns p, resamples, floor hit and `few_blocks`), `block_length_ar1` (Politis–White AR(1) plug-in), `cusum_statistic`
  - Lens cards: `rate_mix_breakdown` (Kitagawa with bootstrap CIs), `sign_test`, `cochran_mantel_haenszel` (with the MH odds ratio and its RBG interval), `hierarchical_shrinkage` (campaigns within channels on the empirical logit; REML τ/ω with profile intervals; `tau_pp`; credible intervals; rank intervals by simulation; REML is O(m) by Woodbury, while the posterior step is one dense O(m³) solve, 0.5 s for 200 campaigns)
- Verified (at `b6e6c86`, rebased on `f5e65ef`): `uv run pytest -q`: 800 passed (the new file runs in about 9 s) · `ruff check` and `ruff format --check` clean. Every function is checked against scipy/statsmodels, a published example (Newcombe 1998 Table II; VanderWeele & Ding 2017) or a hand derivation given in the test. `stats-verifier` found no formula errors; its findings are fixed in `34dd66b` (headline proportion p, `few_blocks`, refusing a truncated bridge bootstrap, O(m) REML, two-sample BCa scaling, `sample_size` at n = 1, the medcouple test reference). `cross-reviewer`: no blockers; its 4 SHOULDs and the NITs on field mapping, validation and docstrings are fixed in `b6e6c86` and in this entry, and not re-reviewed
- Measured:
  - Oct→Nov conversion 600/4,620 vs 550/4,480: −0.710 pp, Newcombe CI −2.075 to +0.657 pp (Wald −2.08 to +0.65), pooled z = −1.019, score p = 0.3080, interval p = 0.3081
  - Sessions per day 4,620/31 vs 4,480/30: z = 0.096, p = 0.923; −3.0% total, +0.20% per day
  - MDE at the 12.99% baseline (80% power): 1.91 pp down, 2.04 pp up. The headline (either direction) is 2.04 pp (15.7%). The audit's "about 1.9 pp" is the decrease
  - Coverage on 1,000 seeded draws: clustered ratio CI 94.9% (the iid CI gives 85.8%); BCa mean (log-normal σ 0.5, n 100) 94.0%
  - Block bootstrap false positives at 5% on AR(1) without a change: 6% (ρ 0.7, n 365; the iid bootstrap gives 76–84% depending on the seed); 13–16% at ρ 0.9, n 90, where `few_blocks` is set
- Deviations from brief / new deps: no new dependencies. The verdict follows the orchestrator's precedence change, not the brief's line 20. The `proportion_mde` headline `mde` is the larger of the two directions: 2.04 pp (15.7%) at the audit's baseline, while the brief, the audit and pin 2's `mde_text` example say about 1.9 pp, which is the decrease (`mde_decrease` = 1.91). L-LAB-TESTS and the contract owner should confirm which one the UI shows. Interpretation prose (role card) is left to the W5b lanes, apart from `mde_sentence`. Shrinkage uses the normal approximation, one of the brief's two options
- Open questions / follow-ups:
  - statsmodels 0.15 bugs: `score_test_proportions_2indep` with `value ≠ 0` uses `count0*diff` where Miettinen–Nurminen has `nobs0*diff` (wrong restricted MLE); `medcouple(use_fast=True)` is wrong with ties. Do not use either as a reference
  - Known limits, documented in the docstrings: all intervals are conditional on the empirical-Bayes τ and ω; the revenue bridge and rate/mix bootstraps treat days and sessions as independent; per-day OLS ignores autocorrelation; clustering cannot see logged-out sessions of known customers (if anonymous sessions belong to known customers, the SE is understated: 89% coverage in that simulation)
- Gemini cross-review fix pass (verdict: changes needed): every MUST, SHOULD and NIT is fixed in `f4b158a` and the follow-up commit:
  - Newcombe TOST no longer fails when d equals the margin up to rounding
  - a per-day change with zero SE is a certain change (±inf, p = 0), and rounding noise from an exact fit counts as zero
  - every TOST requires 0 < alpha < 0.5
  - `proportion_mde` stays finite: `mde_increase`/`mde_decrease` may be None, a new `direction` field says which, and `mde_sentence` reads "increases of …" when only one direction is detectable
  - clustered ratios use t with G − 1 df (`df` field; `RatioDifference.z` is renamed `statistic`). With 12 strongly clustered customers t covers 88% and normal 86%; at G = 30, 91% and 90%. Treat G < 30 as approximate
  - CMH, `score_z` and shrinkage validate their counts
  - edge cases in `_bca_level`, `sample_size`, `_to_rr` and `cooks_distance`
  - a two-channel closed-form check of the shrinkage posterior (Henderson's prediction-error variance)

  `stats-verifier` re-ran on the changed functions: all correct, apart from the rounding-noise case and an upper-tail precision loss, both now fixed. `uv run pytest -q`: 812 passed; `ruff` clean

### W5a gate — 2026-12-07 — orchestrator: PASSED
- #23 L-STATS-CORE merged after a Gemini review (2 MUST: the Newcombe TOST bracket and the zero-SE per-day p; both fixed and spot-checked by the orchestrator; every other formula independently re-derived by Gemini). 812 backend tests are green.
- W5a done (#21, #22, #23). W5b dispatched: L-KPI (C), L-LAB-TESTS (G), L-LAB-DRIVER (C), L-LAB-DIST (G), L-LAB-TS (G), L-LENS-CARDS (C). Ports: API 8011–8016 and Vite 5181–5186, in that order.

### L-LAB-TESTS — 2026-12-08 — Gemini / Neon (Antigravity)
- Delivered:
  - `backend/app/services/hypothesis.py`: Wave 5 `run_hypothesis_test` built on `services/inference.py` (no observed power anywhere; two-sided 80% MDE + `power_at_target` with `n_needed`; study design `before_after` / `observational_groups` / `randomized` with `evidence_level`; explicit continuous methods `welch_bca` default, `quantile` → `quantile_diff`, and `mann_whitney` with Brunner–Munzel / DeLong matched p & CI described as stochastic dominance rather than medians; Newcombe hybrid score CI + inverted p and cluster-robust delta-method / cluster-BCa estimators; three-state verdict + TOST at `alpha / 2` per side; monthly `dollar_impact` + CI; honest assumptions checklist). Legacy `compare_two_groups`, `wilson_ci`, `wilson_bounds`, and `bh_fdr` preserved untouched for `routers/kpis.py` and `services/blindspots.py`.
  - `backend/app/routers/statlab.py`: additive Wave 5 wiring for `/api/statlab/hypothesis` (NovaCart `customer_id` clustering with NULL anonymous sessions as singletons, upload `cluster_by`, `threshold` defaults, `continuous_method`, all-order AOV & monthly scaling for `dollar_impact`, all-groups BH-FDR returning `evidence_level: "descriptive"` and `verdict: null`).
  - `backend/app/services/profiler.py`: minimal additive `cluster_columns(profile)` helper exposed on `/api/statlab/options/{dataset}`.
  - `frontend/src/components/StatLab/{HypothesisModule,ChannelBreakdown}.tsx` + additive updates in `StatLab/{types,format,vocabulary}.ts`: `<VerdictPill>`, `<EvidenceBadge>`, design badge (`Before/after (not randomized)` / `Observational groups (not randomized)`), continuous method picker, action threshold input with metric defaults, upload cluster picker, monthly dollar impact card (replacing Cohen's h/d small/medium/large labels), power-at-target + 80% MDE card + plain-language `mde_text` callout (zero observed power), honest cluster/Wilson CI headings, and typographic `−` + `pp`/`%` together.
  - Mocks & tests: `frontend/src/mocks/{statlab-hypothesis.json,statlab-options-upload_7f3a9c.json,w5/statlab-hypothesis.json}`, `backend/tests/{test_stats_hypothesis_w5.py,test_api_statlab_hypothesis.py}` plus updates to `test_stats_hypothesis.py`, `test_api_endpoints.py`, `test_api_story.py`, `test_csv_statlab.py`, and `frontend/e2e/dashboard.spec.ts`.
  - Screenshots: `docs/img/w5-lab-tests-{before,after,after-1024,continuous}.png`.
- Verified:
  - `cd backend && uv run ruff check .`: All checks passed! · `uv run ruff format --check .`: 49 files already formatted · `uv run python -m pytest -q`: **837 passed, 2 warnings** (0 failed, 0 skipped).
  - `cd frontend && npm run lint`: clean · `npm run build`: ok · `VITE_USE_MOCKS=1 npm run build`: ok · `npx playwright test` (on lane ports 8012/5182): **13 passed (49.5s)**.
  - UI QA at 1440px and 1024px: zero console/page errors, zero horizontal overflow (`scrollWidth === innerWidth`), visually inspected all before/after screenshots.
  - Independent `stats-verifier` and `cross-reviewer` run; all findings (fallback prose/notes for `< 20` clusters and zero-SE binary/continuous, `tost_p` in zero-SE small-cluster fallback, Brunner–Munzel matched p/CI + complete-separation guard for `mann_whitney`, no synthetic draws labeled "Bootstrap", cluster-robust CI headings, and `p < 0.001` formatting) fixed and re-tested.
- Measured (live seeded NovaCart DB):
  - Oct vs Nov conversion (`600/4,620` vs `550/4,480`, clustered by `customer_id`, `G = 6,352` incl. 3,521 anonymous singletons): `−0.71 pp (−5.5%)`, 95% CI `[−2.09 pp, +0.67 pp]`, `t = −1.010`, `p = 0.3124`, `TOST p = 0.618` at `±0.50 pp`, verdict `inconclusive`, `design = before_after`, `evidence_level = descriptive`. Two-sided 80% MDE `2.04 pp (about 15.7%)`; power at `0.50 pp` target `10.8%` (`n_needed = 72,114/group`). Implied monthly impact `−$4,193/mo` (`95% CI [−$12,328, +$3,943]`) at full-year AOV (`$131.78`), or `−$3,887/mo` (`[−$11,428, +$3,655]`) on the Oct–Nov blindspot cohort.
  - Q2 vs Q3 `gross_revenue` (`n = 1,940` vs `1,964`, `customer_id`-clustered, `±$5` threshold): `welch_bca` `+$22.54 (+17.6%)`, 95% BCa CI `[+$3.40, +$58.05]`, `p = 0.016`, monthly impact `+$14,759/mo` (`[+$2,226, +$38,004]`), 80% MDE `$36.13 (28.3%)`, power at `$5` = `6.7%`; `quantile` median diff `−$3.70 (−4.0%)`, 95% CI `[−$11.50, +$0.28]`, `p = 0.078`, `dollar_impact = null`; `mann_whitney` `P(Q3 > Q2) = 47.8%`, `r = −0.045`, `threshold = null`, `dollar_impact = null`.
- Deviations from brief / new deps:
  - No new dependencies.
  - Added minimal `cluster_columns(profile)` in `backend/app/services/profiler.py` (orchestrator-approved), including both `role == "id"` and repeated id-named non-date columns (`is_id_name(c.name) and c.role != "date"`) so repeated `customer_id` columns on CSV uploads are selectable for clustering (since all-unique `role == "id"` columns have cluster size 1).
  - Added `_cluster_bca_mean_difference` in `backend/app/services/hypothesis.py` (with `inference.cluster_ratio_difference` delta-method fallback when `G < 20`) because `services/inference.py` provides unclustered `bca_mean_difference` and symmetric `cluster_ratio_difference`, not cluster-BCa.
  - Updated 4 lines in `backend/tests/test_api_story.py` (T1 hypothesis p-value tolerance for customer-clustered `0.3124` vs unclustered blindspot `0.3080`, plus `clustered_by` / `verdict` assertions) to keep `pytest` green; flagged for `L-LENS-CARDS` rebase awareness.
- Open questions / follow-ups:
  - `frontend/src/explain/glossary.ts:71` (`<Term id="power">`) still includes a pre-W5b note referencing observed power; outside `L-LAB-TESTS` ownership (follow-up for orchestrator / `L-EXPLAIN`).
  - `frontend/src/components/StatLab/StatLabWorkbench.tsx` tab subtitle still mentions `"Auto-selected tests, bootstrap CIs, power & BH-FDR"`; outside `L-LAB-TESTS` ownership.
  - Follow-up (cross-review, not refactored in this PR): the hypothesis handler in `backend/app/routers/statlab.py` (~114-202) copies the `get_hypothesis_frame` SQL and calls private helpers from `bi_queries` / `upload_queries`. Add optional `cluster_id` and `month` columns to `bi_queries.get_hypothesis_frame` / `upload_queries` and delete the router copy.
  - Needs a CCR: `mann_whitney` sets `verdict.basis = "rate"` (`hypothesis.py`, Mann-Whitney branch) although the estimate is a rank-biserial r; the `VerdictBasis` enum has no `"rank"` value, so the right fix is a contract change.
- Claude fix pass (Claude / Sonnet 5.5, 2026-12-08), after a Claude cross-review that found the PR otherwise correct:
  - Clustered power planning: MDE, power at target and `n_needed` use Kish effective n = n / deff per group (deff from `cluster_ratio_difference`, floored at 1); `n_needed` solves for n with n / deff, i.e. the iid n scaled by the deff. Unclustered paths unchanged. `mde_text` adds ", accounting for repeat customers" (`customer_id`) or ", accounting for clustering by <col>". NovaCart Oct vs Nov: deff 1.035 / 1.047, so MDE **2.08 pp (16.0%)** (not the estimated 2.06), power at 0.5 pp 10.6%, `n_needed` 75,064/group (was 2.04 pp, 10.8%, 72,114). The unclustered 2.04 pp pin stays in `test_stats_hypothesis_w5.py`; `test_api_statlab_hypothesis.py` now pins the clustered numbers.
  - Clustered binary: `interpretation.details.statistics` carries `t` (t with G - 1 df) instead of `z`; `result.z` is kept for the contract. `t` is not added to `result`, because the fixture key set (`test_api_shapes_match_the_fixture`, `test_response_has_every_key_of_its_fixture`) pins API.md's result keys.
  - New tests: `test_clustered_mde_power_and_n_needed_use_effective_n` (binary + continuous, numbers checked against `inference`), and `test_cluster_bca_matches_clustered_delta_method_with_shared_clusters` (G = 2,000 shared clusters, SEED: CI width within 5% of the clustered delta-method t interval (ratio 0.995), p within 0.01 (0.0066 vs 0.0065), TOST p 0.0140 vs 0.0120 at ±1.75, < 0.025).
  - UI: without `dollar_impact` the summary impact card shows the relative change (with the absolute pp / metric change) and "No dollar value for this metric" (rank tests: n/a); Cohen's h/d appear only in Statistical Details, with no size labels. Glossary `power` now says "The figure shown is power at your action threshold."; the Stat Lab subtitle reads "Verdicts, bootstrap CIs, MDE & BH-FDR".
  - Mocks: the `w5/statlab-hypothesis.json` override (threshold 1.0 / `power_at_target`) is removed (now `{}`, pin 0); `test_schemas.py` stays green. The main fixture's `mde_text` / action gain the clustering clause and its details `z` became `t`.
  - stats-verifier re-derived deff 1.0350 / 1.0469, MDE 2.0818 pp, power 0.1061, `n_needed` 75,064 and t = −1.0103 (p = 0.3124). Caveats it raised, left open: (a) the cluster BCa is anti-conservative at small G (G = 30, skewed cluster effects: 87% coverage vs 96% for the delta-method t), yet it runs from `MIN_CLUSTERS_FOR_BOOT = 20`; consider raising that to ~50 or preferring the delta method below it. (b) Per-group deffs ignore the Oct/Nov covariance from repeat customers (deff of the difference is 1.019), so clustered MDE / `n_needed` are slightly conservative. (c) `result.test` stays `two_proportion_z` when the statistic is t.
  - Verified: `pytest -q` **895 passed** (0 failed, 0 skipped) and `ruff check .` green; `ruff format --check .` flags only files outside this fix pass (`routers/charts.py`, `routers/statlab.py`, `services/distributions.py`, `services/timeseries.py`, `tests/test_api_endpoints.py`). Frontend `npm ci`, `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build` green; e2e 15 passed on lane ports 8012/5182.
  - Stale example, not edited (L-EXPLAIN): glossary `mde` still quotes 1.91 pp.

### L-KPI — 2026-12-08 — Claude / Sonnet 5.5
- Delivered (brief `W5-L-KPI.md` 1–8):
  - Verdicts on every KPI tile (pin 1), thresholds from the request over the defaults 5% / 0.5 pp / $5 (`routers/kpis.py`, `services/kpi_stats.py`). The Noise/Signal badges and `kpi.lens` are gone; `verdict` is sent in the Statistical Lens only
  - Flows (sessions, revenue, net profit) on pin 2's raw per-day basis: "−3.03% total · +0.202% per day"; Welch on the daily values with a delta-method interval on the % change, p and TOST on the same scale. The weekday-adjusted estimate is in `verdict.method` (Statistical details)
  - One interval, on the change (`<Term id="interval_change_vs_level">`); no level intervals
  - Conversion: Newcombe score interval and test on Kish effective counts, clustered by `customer_id` (anonymous sessions are singletons). AOV: retail mean with a BCa interval, the median beside it, and a `segment_note` naming the wholesale orders left out
  - "Net margin" → "Net profit" (id stays `net_margin`); `comparison_window` on the strip header and on the bridge card
  - D6 regression test (`test_revenue_and_conversion_run_their_own_tests`)
  - Revenue bridge (`routers/bridge.py`, `components/RevenueBridgeCard.tsx`): LMDI waterfall of the change from the previous month in both views, Revenue / Net profit toggle (a margin % step), factor table, plain summary sentence, View SQL; the Statistical Lens adds day-bootstrap whiskers and bracketed intervals (2,000 resamples, seed 20261203), the revenue (or net profit) per-day verdict and the Descriptive badge. No overlay when the slice has fewer than 30 orders (CCR #7 convention)
  - New: `services/kpi_queries.py` (three parameterized queries on `vw_sessions`), `services/kpi_stats.py`, `components/RevenueBridgeFormat.ts` (number formats shared by the strip and the bridge), `tests/test_api_kpis.py` (24), `tests/test_kpi_stats.py` (14); bridge slot in `DashboardGrid.tsx`; mocks: the KPI w5 patch merged into `dashboard-kpis.json` (w5 patch now `{}`), `w5/dashboard-chart-revenue_bridge.json` with the card fields; screenshots `docs/img/w5-l-kpi-{before,after}-{statistical,traditional}.png`, `w5-l-kpi-bridge.png`
- Verified (rebased on origin/master 481154f): `uv run python -m pytest -q`: 848 passed, none skipped · `ruff check` "All checks passed!" · `ruff format --check` clean · `npm run lint` clean · `npm run build` ok · `VITE_USE_MOCKS=1` build ok · e2e on the lane ports: 13 passed. `stats-verifier`: no blocker; re-derived every number by a second route (statsmodels cluster-robust OLS for the design effect, statsmodels `newcomb`, scipy BCa at 20,000 resamples, a pandas day bootstrap) and agreed. Its 3 SHOULDs are fixed (no bridge overlay on a thin slice; a flow whose base interval reaches zero is `insufficient_data`; the deff floor is documented as a conservative choice and tested). `cross-reviewer` (same provider, not a substitute for the Gemini review): no blocker, 5 SHOULDs fixed (bridge example numbers follow the KPI fixture again, mock mode hides the target toggle, LMDI wording moved into Statistical details, CCR #16 widened for the schema tests, this entry). `ui-qa` at 1440 and 1024, both lenses: no blocker; fixed whiskers (inside their bar), y-axis ticks ("−$5k"), the change interval breaking after its minus sign, and tiles stretching when one tile's details open (now a popover). Fixes were not re-run through the subagents (tests, e2e and a manual check at 1024 instead)
- Measured (live, default filters, Nov vs Oct 2026):
  - Sessions +0.202%/day [−4.46, +4.86], p 0.931, TOST p 0.022 → no meaningful change (−3.03% total)
  - Conversion −0.710 pp [−2.088, +0.669], p 0.3126, design effect 1.019, 6,352 clusters → inconclusive
  - Revenue −7.55%/day [−21.8, +6.73], p 0.294 → inconclusive. Net profit −9.45%/day [−23.2, +4.31], p 0.174 → inconclusive
  - AOV (retail) −$2.97 [−$14.8, +$8.52], p 0.617 → inconclusive; median $92.2 → $84.7
  - Bridge (audit 1): calendar days 29.46%, traffic per day −1.81%, conversion 50.53%, AOV 21.83% of the log drop (audit: 29.5 / −1.8 / 50.5 / 21.9); −$2.30k / +$142 / −$3.95k / −$1.70k = −$7.81k (−10.5%)
  - D6: the old "p = 0.31 twice" was a coincidence of magnitudes (Welch on daily revenue 0.3088, pooled z on conversion 0.3080); now 0.294 and 0.3126 from separate code paths. The phantom-crisis blindspot still reports the pooled 0.3080; both round to "p = 0.31" on screen
- Deviations from brief / new deps: no new dependencies.
  - Edits outside the BOARD row, all forced by pins 2–3 (the old tests asserted `kpi.lens` or the "Noise" text): `backend/tests/test_schemas.py` (CCR #16), `backend/tests/test_api_endpoints.py`, `backend/tests/test_api_story.py`, `frontend/e2e/{dashboard,tour}.spec.ts`, `frontend/src/tour/{copy,steps}.ts`; `frontend/src/components/RevenueBridgeFormat.ts` is a `.ts` helper next to the granted `RevenueBridge*.tsx`
  - No main bridge fixture yet (CCR #16: the API.md mock list); mock mode reads the `w5/` example and offers no net profit toggle
  - Calls private helpers: `inference._newcombe`, `_newcombe_p`, `_newcombe_tail` (the public TOST refuses non-integer effective counts), `inference._log_mean`, and `bi_queries._run_query`. Public wrappers would decouple this
  - The design effect is floored at 1 (conservative: one order per customer per month gives a raw deff below 1); `design_effect` in the method text is the raw value, marked "(floored at 1)"
  - A loss-making or near-zero previous month gives a flow `insufficient_data` (pin 2 fixes flows to %; a $/day fallback would need a CCR)
  - No threshold controls in the UI (they would live in `App.tsx`/state, outside this lane); the API honours `thresholds`. The bridge's verdict always uses the default threshold because `ChartRequest` has no `thresholds`
- Open questions / follow-ups:
  - CCR #16 (mock list and the `test_schemas.py` edits)
  - At 1024 the five tiles are tight: the "No meaningful change" pill and some "Worth acting on" lines wrap (readable, nothing clipped)
  - Two intervals for sessions per day on one screen: the tile's Welch [−4.46, +4.86] and the bridge's bootstrap [−4.28, +4.91]
  - A conversion threshold ≥ 100 pp answers 400 `bad_filter` (pin 2 lists 422)
  - Gemini cross-provider review still due

### L-LAB-TS — 2026-12-08 — Gemini 4 Neon (Antigravity)
- Delivered:
  - `sql/02_semantic_views.sql`: additive `p75_checkout_latency_ms` (`QUANTILE_CONT(..., 0.75)`) and `p95_checkout_latency_ms` (`QUANTILE_CONT(..., 0.95)`) columns on `main.vw_mobile_latency_daily`.
  - `backend/app/services/timeseries.py`: explicit OLS step-intervention model (`fit_level_shift`, seasonal dummies + step indicator(s), Newey-West HAC SEs with Bartlett lag `floor(4*(n/100)^(2/9))` and `t_{n-k}` 95% CI) removed before STL and restored sharply at the break date (`removed_from_stl=True`, exact `trend + seasonal + resid == observed` identity); moving-block bootstrap CUSUM via `services/inference.py::block_bootstrap_test` (`cusum_p` with honest floor flag, `changepoints[0].p_value == cusum_p.value`, jump-trimmed first-difference AR(1) Politis-White block length so a real step does not inflate lag-1 autocorrelation while genuine persistence raises block length, plus `few_blocks` tentative handling with 13–16% false-alarm caveat when `< 8` blocks fit); Brown-Forsythe moving-block bootstrap spread-change check (`detect_variance_change`); post-break ETS fit (`forecast_fit_from`), rolling-origin out-of-sample `backtest_forecast` (80% & 95% empirical PI coverage), and `forecast_caveats` (annual/holiday seasonality limit, Black Friday/December risk, post-break fit note); tailored per-metric action copy (no `"pricing"` for latency or uploads) and `evidence_level="descriptive"`.
  - `backend/app/routers/statlab.py` (additive inside Time Series handler): `statistic: "mean" | "p75" | "p95"` validation (`checkout_latency_ms` on NovaCart only, else 400 `bad_filter`), governed daily reads from `vw_mobile_latency_daily` (and filtered/weekly `QUANTILE_CONT` on `vw_sessions`), and all Wave 5 pin 9 response fields.
  - `backend/tests/test_stats_timeseries*.py` & `backend/tests/test_api_endpoints.py`: unit + API tests covering level-shift CI, zero backward STL leakage, moving-block bootstrap `cusum_p` floor & AR(1) FP control & `few_blocks`, `detect_variance_change`, `p75`/`p95` SQL & 400 validation, post-break ETS fit, rolling-origin backtest, caveats, tailored copy, and `evidence_level="descriptive"`.
  - `frontend/src/components/StatLab/TimeSeriesModule.tsx` (+ additive `vocabulary.ts` & `format.ts` labels) and `frontend/src/mocks/{statlab-timeseries.json,w5/statlab-timeseries.json}`: removed duplicated device dropdown in favor of a linked global-filter chip; added latency statistic picker (`mean` / `p75` / `p95`); surfaced `EvidenceBadge`, level-shift CI, `Step removed before STL` badge, honest `p < 0.001 (999 resamples)` display & `few_blocks` amber caveat, `variance_change` check, post-break ETS marker + badge, rolling-origin backtest coverage badges, and `forecast_caveats` callout using `semanticColors` from `theme.ts`.
  - Screenshots: `docs/img/w5-lab-ts-before.png`, `docs/img/w5-lab-ts-after-1440.png`, `docs/img/w5-lab-ts-after-1024.png`, `docs/img/w5-lab-ts-after-p95.png`.
- Verified:
  - Backend: `uv run python -m pytest -q` → **822 passed, 0 failed** (`tests/test_stats_timeseries*.py`, `test_api_endpoints.py`, `test_schemas.py` re-run after final ruff cleanup: **299 passed**); `uv run ruff check .` → **All checks passed!**.
  - Traps & determinism (`verify-traps.md`): two consecutive `uv run python -m app.db.seed_novacart && uv run python -m pytest -q tests/test_traps.py -rA` runs → **10/10 passed** with identical SHA-256 table hashes; T6 mobile step `2026-08-12`, `+168.8 ms (+20.61%)`, `+0 d` error.
  - `stats-verifier`: hand-derived OLS + Newey-West HAC (`L=5`), jump-trimmed Politis-White MBB block length, STL decomposition identity (`max_err = 1.14e-13`), Brown-Forsythe SD ratio, and rolling-origin ETS coverage all matched to `1e-9`–`1e-13`; edge cases (`n < 30`, constant/zero-variance, short series) verified.
  - Frontend: `npm run lint` (0 errors/warnings), `npm run build`, `VITE_USE_MOCKS=1 npm run build` all green.
  - Playwright E2E (dedicated ports `8015`/`5185`): `npx playwright test` → **13/13 passed (47.6s)**.
  - UI QA (1440px and 1024px): 0 console/page/API errors, 0 horizontal overflow (`1440/1440`, `1024/1024`), 0 hardcoded hex colors, 0 causal verbs, 0 leaked processes, all temporary lane configs removed.
- Measured (live API on NovaCart mobile `checkout_latency_ms`, `freq="D"`, `horizon=30`):
  - `mean`: changepoint `2026-08-12` (raw mean Δ `+170.44 ms`), trend- & weekday-adjusted `level_shift` `+168.85 ms`, 95% CI `[+164.24, +173.45]` (matches T6 `t6_step_ms = 168.848`, `removed_from_stl=true`); `cusum_p`: `p < 0.001, 999 resamples` (`floor_hit=true`, `block_length=1`); `variance_change`: `detected=false`, SD ratio `1.10×`, `p=0.709`; `forecast_fit_from="2026-08-12"`, Dec 30 forecast `972.3 ms` (95% PI `[943.8, 1000.7]` vs old smeared `[880, 1072]`); `backtest`: `71.7%` (80% PI) / `90.6%` (95% PI) over `6` rolling origins (`30`-step, per-origin AICc).
  - `p75`: `level_shift` `+168.42 ms` `[+163.63, +173.20]`, `backtest` `76.7%` / `91.7%`, Dec 30 forecast `1,007 ms` `[978, 1,037]`.
  - `p95`: `level_shift` `+168.78 ms` `[+162.37, +175.19]`, `backtest` `76.1%` / `94.4%`, Dec 30 forecast `1,062.4 ms` `[1,027.9, 1,096.8]`, SQL reads `vw_mobile_latency_daily.p95_checkout_latency_ms`.
- Cross-review fix pass (Claude PR #25 LGTM; 0 MUST, 2 SHOULD, 7 NIT):
  - SHOULD 1: updated `test_few_blocks_caveat_on_short_persistent_series` (`x[45:] += 20.0`, `alpha=0.05`) and dropped the `if result.changepoints:` guard so the tentative headline + `13-16%` action branch is always exercised.
  - SHOULD 2: added centred linear trend column to `fit_level_shift` (mobile latency step `+168.85 ms`, 95% CI `[+164.24, +173.45]`, matching `t6_step_ms`); made Executive Summary, Level-Shift card, STL chart, and CUSUM chip explicitly distinguish the trend- & weekday-adjusted intervention step from the raw deseasonalized mean shift; pinned `level_shift` in `test_api_endpoints.py` (`168.85 ± 0.1`) and against an independent `statsmodels` OLS+HAC fit in `test_stats_timeseries.py`.
  - NIT 3: pinned exact `cusum_p.value == 0.001` (`floor_hit=True`) in `test_novacart_session_drop_stays_in_october` and exact seeded `backtest` coverage (`pytest.approx`) in unit and API tests.
  - NIT 4: unified backtest coverage warning thresholds on the backend caveat (`< 0.65` / `< 0.85`, gated by backend `forecast_caveats`) as the single source of truth.
  - NIT 5: passed `model_trend=None` to `backtest_forecast` so each rolling origin selects ETS trend strictly on in-sample `data[:origin]` by AICc.
  - NIT 6: defaulted `detect_variance_change(..., n_resamples=VARIANCE_RESAMPLES)`, surfaced a `"Spread-change test suppressed"` note in `"Constant residual spread"` when `few_blocks` suppresses a spread shift, and removed the hard-coded `"999 resamples"` string from `formatVarianceP` in `TimeSeriesModule.tsx`.
  - NIT 7: derived `isFewBlocks` in `TimeSeriesModule.tsx` strictly from the failed `"Enough bootstrap blocks"` assumption.
- Deviations from brief / new deps: no new dependencies. Block length for CUSUM moving-block bootstrap uses Hall & Van Keilegom (2003) jump-trimmed first differences plugged into Politis-White (`_robust_block_length_ar1`) rather than raw `block_length_ar1(x)` because a large real step (like T6's +170 ms) inflates raw lag-1 autocorrelation to ~0.90 (`b = 60`), which caused false rejection of T6; on stationary AR(1) series (`rho in [0, 0.90]`) it matches `block_length_ar1` within ±1 and triggers `few_blocks` on short persistent series (`n = 90, rho = 0.9`).
- Open questions / follow-ups:
  - Move latency percentile SQL helpers (`_latency_percentile_daily`, `_latency_percentile_weekly` in `backend/app/routers/statlab.py:300-355`, currently whitelisted & parameterized) into `backend/app/services/bi_queries.py` in a shared-services pass.
  - `L-EXPLAIN` follow-up: add glossary entries and `<Term>` wrapping for `level-shift intervention`, `rolling-origin backtest`, `residual spread`, and `p75`/`p95`.

### L-LAB-DIST — 2026-12-08 — Gemini / Neon (Antigravity)
- Delivered:
  - `backend/app/services/distributions.py`, `backend/app/services/interpret.py` (additive `evidence_level` param): medcouple-adjusted boxplot fences (`fence_outliers`, delegating to `services.inference.adjusted_boxplot_fences`, comparing medcouple vs classic 1.5×IQR vs log-IQR), log-normal & normal Q-Q with exact Hazen plotting positions and explicit `clipped_points` annotation (never silent clipping), top-tail-only sensitivity (`tail_sensitivity`, labelled `"robustness check"`), revenue concentration & 21-point Lorenz curve (`concentration_payload` via `services.inference.concentration`), `tail_dominated` detection, and descriptive `evidence_level` with the mean/median interpretation rule.
  - `backend/app/routers/statlab.py` (distribution handler only) & `backend/app/routers/charts.py` (`aov` builder only): `segment: "all" | "retail" | "wholesale"` filtering via `vw_sessions.is_wholesale` (rejecting non-`"all"` on uploads with 400 `bad_filter`), default `qq="lognormal"` for positive USD metrics, AOV card `comparison_window` (`"2026-Q3 vs 2026-Q2"`) and `evidence_level: "descriptive"`, plus graceful handling of single-quarter wholesale (`2026-Q3` only). Kept `mean_excl_top1pct` in `lens_overlay.distributions` so `test_api_story.py` (owned by L-LENS-CARDS) remains green.
  - `frontend/src/components/StatLab/{DistributionModule.tsx,format.ts,types.ts,vocabulary.ts}`: All / Retail / Wholesale segment control, Log-normal / Normal Q-Q toggle with amber `clipped_points` annotation banner, `<EvidenceBadge>`, mean/median rule callout, 3-sig-fig skewness & excess kurtosis (`formatSigFigs`) with `"Driven by a few orders"` badge, medcouple vs classic 1.5×IQR comparison, Concentration + interactive Plotly Lorenz curve, and Top-Tail Sensitivity robustness check chart & table.
  - `frontend/src/components/lens/AovOverlay.tsx`, `frontend/src/charts/lensBuilders.ts` (AOV section), `frontend/src/components/DashboardGrid.tsx` (AOV card only): replaced "Exclude top 1%" with `All / Retail / Wholesale` segmented control wired to `POST /api/dashboard/chart/aov` with `options.segment` (so SQL Inspector traces the segment filter), box+dots plot for wholesale, linear scale for retail, log scale for all, 3-sig-fig skew + `"driven by a few orders"` badge, `<EvidenceBadge>`, mean/median rule, and `whale_skew` callout set-aside when viewing retail.
  - `frontend/src/mocks/{statlab-distribution,dashboard-chart-aov}.json` and `frontend/src/mocks/w5/{statlab-distribution,dashboard-chart-aov}.json`.
  - Tests & screenshots: `backend/tests/test_stats_distributions.py`, `backend/tests/test_api_endpoints.py`, `frontend/e2e/distribution.spec.ts`, Step 4 update in `frontend/src/tour/steps.ts` & `frontend/e2e/tour.spec.ts`, and before/after screenshots `docs/img/w5-L-LAB-DIST-*.png`.
- Verified:
  - Backend: `uv run ruff check .` -> `All checks passed!` · `uv run python -m pytest -q` -> `820 passed, 2 warnings` (0 failed, 0 skipped).
  - Independent statistical check against seeded `novacart.duckdb` + `scipy`/`numpy`: medcouple fences (Hubert & Vandervieren 2008), concentration/Lorenz, top-tail sensitivity, Q-Q clipping, skew/kurtosis, and quarterly AOV all matched.
  - Frontend: `npm run lint` -> clean (0 errors/warnings) · `npm run build` -> built cleanly · `VITE_USE_MOCKS=1 npm run build` -> built cleanly.
  - E2E (lane ports 8014/5184): `npx playwright test` -> `15 passed (50.7s)` (including `csv.spec.ts`, `dashboard.spec.ts`, `tour.spec.ts`, and new `distribution.spec.ts`).
  - UI QA (1440×1000 & 1024×900): 0 console errors, 0 page errors, 0 HTTP ≥ 400, 0px horizontal overflow on both Dashboard and Distribution studio; all after screenshots visually inspected.
- Measured (seeded NovaCart):
  - `gross_revenue` (`all`, n=7,634): mean `$131.78`, median `$92.18`, skew `31.5`, excess kurtosis `1,160` (`tail_dominated=True`), medcouple `0.3105`; **86** flagged by medcouple-adjusted fence (`$541.33`) vs **533** by classic 1.5×IQR vs **14** by log-IQR; top 0.1% (8 orders) = **6.02%** of revenue, top 1% (77 orders) = **10.33%**, Gini `0.445`; log-normal Q-Q clips `0` points, normal Q-Q annotates `6` clipped wholesale orders.
  - `gross_revenue` (`retail`, n=7,628): mean `$124.16`, median `$92.18`, skew `2.18` (`tail_dominated=False`), **80** medcouple vs **527** classic IQR.
  - `gross_revenue` (`wholesale`, n=6): mean `$9,819.02`, median `$9,897.00` (`$6,622–$12,600`), skew `−0.0872`, `0` flagged.
  - Order value card (`2026-Q2 → 2026-Q3`): `all` mean `$127.77 → $150.31` (**+17.6%**), median `$93.30 → $89.60` (**−4.0%**), Q3 skew `18.4`; `retail` mean `$127.77 → $120.68` (**−5.5%**), Q3 skew `2.32`; `wholesale` Q3 only (n=6, mean `$9,819`).
- Deviations from brief / new deps: no new dependencies.
  - Updated Step 4 in `frontend/src/tour/steps.ts` and `frontend/e2e/tour.spec.ts` (`[data-toggle="exclude-top-1pct"]` → `[data-testid="aov-segment-retail"]`) so the Guided Tour and E2E stay green after replacing "Exclude top 1%" on the Order value card.
  - Kept `mean_excl_top1pct` in backend `aov` overlay so `test_api_story.py` (L-LENS-CARDS) remains green.
  - Raw SQL segment query helpers in `backend/app/routers/statlab.py` and `backend/app/routers/charts.py` duplicate `bi_queries` SQL because `bi_queries.py` is owned by another W5b lane (all column expressions pull from `bi_queries._DISTRIBUTION_COL_SQL` / `_REGRESSION_COL_SQL` and all values are `?`-parameterized).
  - `backend/app/services/interpret.py` gained an optional `evidence_level` parameter (expect a rebase overlap with other W5b lanes).
- Open questions / follow-ups:
  - Give `bi_queries.get_*` an optional `segment` argument and delete the router copies in `routers/statlab.py` and `routers/charts.py`.
  - Add missing glossary entries in `frontend/src/explain/glossary.ts` for `Lorenz`, `Gini`, `medcouple`, `log-normal Q-Q`, and `top-tail trimming`.
- Cross-review fix pass (PR #24, Claude LGTM):
  - `DistributionModule.tsx`: send `trim_pct: 0` so summary omits the retired two-sided 5% trimmed mean; dropped `<Term id="trimmed_mean">` from `"Excl. top 1%"`.
  - `routers/statlab.py` & `routers/charts.py`: use `bi_queries._DISTRIBUTION_COL_SQL[metric]` and `bi_queries._REGRESSION_COL_SQL`; omit `comparison_window` when fewer than 2 quarters have data (e.g. single-quarter Wholesale).
  - `DashboardGrid.tsx`: added local `aovSegmentRetry` counter to `aovSegmentKey` and wired AOV card `onRetry` to bump it.
  - `lensBuilders.ts`: consume server `distributions[].tail_dominated` and `wholesale_by_period` when present (falling back to client computation only in mock mode).
  - `frontend/src/mocks/dashboard-chart-aov.json`: restored original compact formatting (3-line diff).

### L-LENS-CARDS — 2026-12-08 — Claude / Sonnet 5.5
- Delivered:
  - Channel card (D9): rate vs mix breakdown with bootstrap CIs (`blindspots.channel_changes`, `routers/charts.py` channel builder) drawn as a waterfall (Q2 13.06% → +0.589 pp rate → −0.982 pp mix → Q3 12.67%) and a per-channel change dot plot against zero (hollow = CI spans 0), blue/orange (`lensBuilders.buildChannelBreakdownChart`, `lens/ChannelOverlay.tsx`). Sign test, CMH and the blended-rate `verdict` on the card; wording "Conversion rose in all 6 channels"
  - Campaigns card (D10): within-channel hierarchical shrinkage (`blindspots.campaign_hierarchy`), τ with its interval, credible and rank intervals, `adjusted_pct`; funnel plot stays default, plus "Adjusted ranking" (rank 2–13 labels) and "Revenue / session", ranked by small-sample adjusted revenue per session (`blindspots.revenue_per_session`: adjusted conversion × order value shrunk toward the channel's (random-effects channel mean with coefficient 1 − B, retail order SD, draws floored at $0), credible and rank intervals from seeded joint draws; campaigns under 30 sessions are not ranked, so Alumni Pilot, #1 raw on 18 sessions, sits last as "too few sessions to rank"; raw shown as hollow dots). T3 `shrunk_pct`/`shrunk_rank` unchanged
  - Trend card (D11/D12): Aug 12 is `kind: "related_event"` ("related event (mobile checkout latency)"), no causal wording; Statistical Lens draws two stacked panels sharing the x-axis, monthly marks mid-month
  - Every card (D14): one verdict or insight pill plus "n more findings", `comparison_window` under the subtitle, evidence badge (`lens/CardFields.tsx`, `lens/BlindspotPanel.tsx`, `DashboardGrid.tsx` `ChartCardShell`)
  - Blindspots (D16): all 7 carry `evidence_level` (confounding = `adjusted_association`), causal-language pass, plain names ("small-sample adjusted rate", "rate vs mix breakdown"), 3-s.f. numbers with a real minus
  - Tests: `backend/tests/test_lens_cards.py` (new), `test_api_story.py` wording; fixtures `dashboard-chart-{channel,campaigns,trend}.json`, `dashboard-blindspots.json`; screenshots `docs/img/w5-l-lens-cards-*.png`
- Verified (merged with master `0982081` after the Gemini fixes): `uv run python -m pytest -q`: 959 passed · `uv run ruff check .`: all passed (`ruff format --check` flags 5 files, all other lanes' code: charts.py AOV SQL, statlab.py, distributions.py, timeseries.py, test_api_endpoints.py) · `npm run lint` clean · `npm run build` and `VITE_USE_MOCKS=1 npm run build` ok · `npm run test:e2e` (lane config, ports 8016/5186): 15 passed
- Reviews: `stats-verifier` reproduced every number; its BLOCKER (Simpson "unlikely by chance" printed whatever the sign-test p) and SHOULD/NITs are fixed in `cef30e5` (conditional wording + CMH caveat, tied adjusted ranks, τ reported as 0 at the optimizer floor with `tau_at_zero`, `omega_pp` null for one channel, robust 3-s.f. formatting, pinned verdict values, wider causal regex); not re-run through the verifier. `cross-reviewer`: no blockers; SHOULDs recorded here and in CCR #17. `ui-qa` (1440, 1024): the "n more findings" expander did not hide (fixed in `8b40852`) plus 6 minor issues, 4 fixed (red severity pills and a wrapped funnel legend entry left). Revenue-per-session change (orchestrator review): `stats-verifier` re-run on that change only, no blockers; its SHOULDs are fixed (exact random-effects channel-mean variance when t > 0, a channel without orders falls back to the overall AOV with one order's spread, t = 43.95 on a hand-checked case). Gemini cross-review (REQUEST CHANGES on that change) fixed: the channel mean enters the draws with coefficient 1 − B_i and a campaign without orders keeps the between-campaign variance (new test checks the interval width and covariance against the analytic Var = B s² + (1 − B)² Var(μ)); the order SD comes from retail orders ($105.76, was $298.69 with wholesale); draws floored at $0 (test on West/VIP/tablet/Q3 slices); the Revenue / session view is gated on `revenue_per_session_adjusted`; evidence labels for `channels_up`, `sign_test_p_value`, `cmh_p_value`, `z_p_value`; one p format (3 decimals below 0.095, so the banner reads p = 0.031 like the blindspot); campaigns too small to rank are a separate grey trace. `stats-verifier` re-run on the fix: no blockers, all numbers reproduced: Alumni Pilot $27.33 raw → $16.39 [11.95, 21.84] unranked, Email $24.11 rank 1 (1–4; the upper end is 4 or 5 depending on the seed, the test accepts both), t = 0
- Measured: blended Q2→Q3 −0.393 pp (−3.01%), Newcombe CI [−1.147, +0.360], p = 0.307, TOST p = 0.390 → inconclusive · rate effect +0.589 [−0.179, +1.342], mix −0.982 [−1.120, −0.850], total CI [−1.144, +0.336] (2,000 resamples) · 6/6 channels up, sign test p = 0.031 · CMH p = 0.127, MH OR 1.055 · τ = 0 pp (CI 0–1.85 pp): campaigns pool to their channel (Email 17.83%, Referral 14.75%, Paid Search 13.07%, Paid Social 9.07%) · Alumni Pilot raw 22.2% on 18 sessions → adjusted 14.75%, rank 2–13; T3 shrunk 14.221%, rank 7
- Deviations from brief / new deps: no new deps.
  - Not delivered: trend `expected_range` (pin 10), left for W6 L-VIZ; the trend `w5/` patch keeps only that part
  - `ChartCardShell` is shared, so the AOV card (L-LAB-DIST) also gets the one-pill rule, the window line and the badge (D14 asks for the same placement on every card; its e2e passes)
  - The blended verdict treats sessions as independent, not clustered by customer (audit D4)
  - Traditional trend keeps its dual axis (D12 applied in the Lens only)
  - Fields beyond the pins: `kitagawa.q2_rate_pct`/`q3_rate_pct`, `channels_down`, `cmh_odds_ratio`, `hierarchy.{tau_at_zero, omega_pp, overall_pct, channels[], draws}`, `rows[].{adjusted_rank, revenue_per_session_adjusted, revenue_per_session_cred_low, revenue_per_session_cred_high, revenue_per_session_rank, revenue_rank_low, revenue_rank_high}` (the rank keys are absent for a campaign under 30 sessions), `hierarchy.revenue_per_session` (model summary), blindspot evidence `channels_up`, `sign_test_p_value`, `cmh_p_value`; campaigns window suffix "· whole range"
  - Where a statistic cannot be computed (a channel with no sessions in a quarter, under 3 campaigns) the key is omitted, which pin 5 reads as null
  - Severity colours of blindspot pills (critical = red) are unchanged; the blue/orange rule is applied to the direction encodings
- Open questions / follow-ups:
  - CCR #17: `w5/dashboard-chart-{channel,campaigns}.json` and `w5/dashboard-blindspots.json` are fully applied but cannot be emptied while `test_w5_example_changes_its_fixture` requires a difference
  - `frontend/src/explain` glossary has no entries for sign test, CMH or credible interval; those terms appear as plain text
  - Revenue per session uses the SD over all retail orders ($105.76); the pooled spread within campaigns is about $120, so the order-value part of its intervals is slightly narrow (Win-Back's rank band would be 1–6 instead of 1–4). A campaign-orders-only spread is future polish: it needs `campaign_id` in `bi_queries.get_order_values` (owner: shared services), a possible CCR
  - Post-W5b (Gemini NIT): the AOV card (L-LAB-DIST) shows its comparison window and evidence badge twice, once from `ChartCardShell` and once from its own body

### L-LAB-DRIVER — 2026-12-08 — Claude Sonnet 5.5
- Investigation (deliverable 0): why the adjusted promo estimate (−$41.41) is bigger than the ~$26 "face value".
  - The ~$26 is 20% of the all-order AOV ($131.78), which is the wrong reference. 75.9% of SAVE20 orders are VIP, and the mean discount on SAVE20 orders is **$34.73** (VIP $39.98, Plus $19.64, Standard $15.47).
  - The generator (`plant_confounded_promo`) draws promo from tier only, gives wholesale P(promo) = 0, and sets margin = gross − 0.2·gross·promo − cogs. So the true per-order association is minus the discount, and it differs by tier.
  - Retail promo × tier interaction: −41.83 VIP, −24.92 Plus, −13.83 Standard. The single retail OLS coefficient (**−32.56**) is the n·p(1−p)-weighted average, not the ATT (−34.73).
  - The 6 wholesale orders ($1.5k–3.2k margin, all VIP, never promo) inflate the VIP no-promo baseline and pull the coefficient from −32.56 to **−41.41**. This −$8.85 is a positivity/leverage artifact. They are the 6 largest Cook's distances (0.33 down to 0.049, against 4/n = 0.00052); the 7th, a retail order, is 0.0055.
  - On gross revenue the same flip reads −40.19 with wholesale and −3.03 without (CI spans 0).
  - Huber gives −24.41: it downweights the large VIP orders, so it understates a proportional discount.
  - Per customer with non-buyers at $0 gives **+21.41** (CI −4.9 to 47.7). The code can only be used on a purchase, so frequent buyers are more often promo users.
  - The trap numbers are unchanged, per the user. The UI explains all of this rather than changing the data.
- Delivered:
  - `services/modeling.py`:
    - Text: "adjusted association" wording and `evidence_level = adjusted_association`. The "use the adjusted estimate" advice is replaced with a randomized-holdout action.
    - Errors: customer-clustered CR1 standard errors. Classical errors are kept, with a note, when a treatment term rests on a leverage-1 row.
    - VIF: one GVIF^(1/df) per input, and `treatment_vif` with an overlap check at 2.5.
    - Diagnostics: Gelman per-2-SD standardized coefficients, E-value (OLS d→RR; logit OR/√OR), Cook's-distance influence (top 10, 4/n), and a Huber robust refit.
    - `control_warnings`, and a sign-aware `promo_plausibility` against the SAVE20 discount.
  - `routers/statlab.py`, regression handler only: sensitivity rows (main, Huber, without wholesale, per customer with zeros), `outcome_basis` / `exclude_segment` options, and a positivity assumption for wholesale. A post-treatment control counts as a failed assumption. Every pin 7 key is sent, null where it does not apply.
  - `RegressionModule.tsx`:
    - Top of results: evidence strip with EvidenceBadge and the `driver_vs_confounder` ConceptButton up front, then plausibility, control-role and overlap banners.
    - Cards: adjusted association, E-value, treatment VIF and n. R² moved to a "Model details" line.
    - Inputs: a per-control "measured before/after treatment" role (default before), an outcome-basis select and a leave-out-wholesale checkbox.
    - Charts and tables: sensitivity dot plot and table, a per-2-SD toggle, and a Cook's distance stem plot.
  - Mocks: `mocks/statlab-regression.json` now has the pin 7 fields; `mocks/w5/statlab-regression.json` is the `exclude_segment` example.
  - Screenshots: `docs/img/w5-l-lab-driver-{before,after}-{1440,1024}.png`.
- Verified:
  - Backend: `uv run python -m pytest -q` gives 895 passed (after rebasing on L-KPI); `uv run ruff check .` gives "All checks passed!".
  - Frontend: `npm run lint` clean; `npm run build` and `VITE_USE_MOCKS=1 npm run build` built; `npm run test:e2e` gives 15 passed (lane ports 8013/5183 via an uncommitted override).
  - stats-verifier: 1 BLOCKER (clustered SEs bypassed the leverage-1 guard) fixed, along with its SHOULDs. cross-reviewer: no blockers, both SHOULDs addressed. ui-qa at 1440/1024: no blockers, 5 SHOULDs fixed.
- Measured (seeded NovaCart, default filters, controls tenure + tier):
  - Naive +6.466 and adjusted −41.413. Clustered 95% CI [−49.88, −32.95] over 3,279 customer clusters.
  - Treatment VIF 1.505. E-value 2.41, with a CI limit of 2.14.
  - Sensitivity rows: Huber −24.41, without wholesale −32.56 (n 7,628), per customer +21.41 (n 4,478).
- Deviations from brief / new deps:
  - No new dependencies.
  - **`services/bi_queries.py` (owned by L-BIQ), additive only:** `REGRESSION_CUSTOMER_FEATURES`, `_CUSTOMER_OUTCOME_SQL` and `get_customer_outcome_frame`. The per-customer outcome needs session-level `customer_id` (to include non-buyers), which no existing query exposed. All filter values are `?` parameters, and the outcome column comes from a whitelist checked first.
  - Plausibility uses the SAVE20 average discount ($34.7) as the bound, not the brief's ~$26.
  - The treatment VIF warning is at 2.5, not 5.
  - A `control_roles` key that is not a control is rejected as `bad_filter`.
  - The w5 patch fixture holds the `exclude_segment` example.
  - The love plot is skipped (optional in the brief).
- Open questions / follow-ups:
  - The blindspot evidence still uses HC3 p, while the lab uses clustered p. Both are < 1e−12 for the promo trap, so `test_api_story` holds.
  - The E-value standardizes by the SD of the outcome including wholesale, which is conservative.
  - `exclude_segment` filters in pandas after the query, so the SQL in the Inspector returns 6 more rows than n; disclosed in the basis note. Doing it in SQL needs a `bi_queries` change.
  - For a multi-level factor treatment, "controls explain X%" comes from GVIF^(1/df), which is not an R².
  - Add an `e_value` glossary term (L-EXPLAIN).
  - `with_assumption` in `routers/statlab.py` could move next to `with_note` in `routers/common.py`.
  - The w5 patch still inherits the main fixture's wholesale influence rows.
  - Cost: each NovaCart OLS request runs 2 extra queries and up to 3 extra fits.
  - `ruff format --check` flags 5 files on master (L-LAB-DIST/TS code in `charts.py`, `statlab.py`, `distributions.py`, `timeseries.py`, `test_api_endpoints.py`), not this lane's.
- Gemini cross-review fix pass (PR #29, APPROVE WITH SHOULDS):
  - The E-value returns null instead of overflowing.
  - SAVE20 copy appears only when promo is the treatment.
  - The Cook's distance log axis skips distances <= 0.
  - `formatTermLabel` puts plain term names in the banners, forest plot, coefficient table and VIF table. The `e2e/tour.spec.ts` row selector follows the new label.
  - The logit E-value copy now reads "no association", and the naive forest trace uses `colors.raw`.
  - Re-verified: pytest 925 passed, ruff clean, lint and both builds clean, e2e 15 passed.
  - NIT 2 is logged as a follow-up.

### W5b gate — 2026-12-08 — orchestrator: PASSED
- Merged: #24 L-LAB-DIST, #25 L-LAB-TS, #26 L-KPI, #27 L-LAB-TESTS, #28 L-LENS-CARDS, #29 L-LAB-DRIVER. Every PR had a cross-provider review (Gemini on Claude lanes, Claude on Gemini lanes) and stats-verifier; review fixes spot-checked by the orchestrator.
- Master 4234c01: pytest 959 passed, ruff check clean, test_traps 10 passed, frontend lint + build + mock build clean; e2e 15/15 green in CI on the final PR head (tree identical to master).
- Notable review catches: verdict precedence (no_meaningful_change wins); clustered MDE 2.08 pp; revenue-per-session ranking shrunk with a 30-session floor, posterior AOV variance fixed and order SD from retail orders ($105.76); E-value overflow guard; −$41.41 promo estimate explained (VIP-weighted $34.73 discount + 6 wholesale high-influence rows).
- Paused here at the user's request (W6 not dispatched). W6 carry-overs are in the lane Handoff Logs above; headline ones: router SQL duplication → bi_queries; threshold controls in the UI; public toolkit helpers; glossary entries (Lorenz, Gini, medcouple, Q-Q, level shift, backtest, p75/p95, sign test, CMH, credible interval); cluster bootstrap minimum ~50 clusters; result.test label when the statistic is t; Mann-Whitney rank basis (needs a CCR); campaign-only AOV spread (needs campaign_id in get_order_values); clustered blended-rate verdict; Traditional trend dual axis; AOV card duplicate badge; refresh revenue-per-session screenshots; `ruff format` drift in 5 backend files.

### L-W5-POLISH — 2026-12-08 — Gemini 4 Neon (Antigravity)
- Delivered:
  - Glossary & UI `<Term>` wrapping: added 12 plain-language entries (anchored to live NovaCart figures) in `frontend/src/explain/glossary.ts` (`lorenz_curve`, `gini_coefficient`, `medcouple`, `lognormal_qq_plot`, `top_tail_trimming`, `level_shift`, `rolling_origin_backtest`, `residual_spread`, `p75_p95`, `sign_test`, `cmh_test`, `credible_interval`); updated `mde` example from 1.91 pp to live clustered **2.08 pp (16.0% relative)** (confirmed `power` entry no longer contains the stale observed-power note). Wrapped first visible mentions additively with `<Term id=...>` in `frontend/src/components/StatLab/DistributionModule.tsx`, `frontend/src/components/StatLab/TimeSeriesModule.tsx`, `frontend/src/components/lens/ChannelOverlay.tsx`, `frontend/src/components/lens/CampaignsOverlay.tsx`, and `frontend/src/components/DashboardGrid.tsx`.
  - Backend formatting only: ran `uv run ruff format` on `backend/app/routers/charts.py`, `backend/app/routers/statlab.py`, `backend/app/services/distributions.py`, `backend/app/services/timeseries.py`, and `backend/tests/test_api_endpoints.py` (no logic changes).
  - Hypothesis `result.test` label: verified `docs/contracts/API.md` Wave 2 pin 4 / Wave 5 pin 6 only permit `two_proportion_z` for two-group binary tests; left `result.test` untouched and filed **CCR #18** in `docs/workflow/BOARD.md`.
  - Order value card duplicate window & evidence badge: removed duplicate `comparison_window` suffix from `Order Value & Promo` subtitle in `frontend/src/components/DashboardGrid.tsx`, removed duplicate `<EvidenceBadge>` from `frontend/src/components/lens/AovOverlay.tsx`, and added `evidenceLevelOverride` on `ChartCardShell` so both Quarters (`Descriptive`) and Promo LTV (`Adjusted association`) render exactly one evidence badge in `ChartCardShell`. Updated `frontend/e2e/distribution.spec.ts` to assert single `CardWindow` + single `EvidenceBadge` (0 inside `aov-quarters` banner).
  - Refreshed stale revenue-per-session screenshots against the live seeded API on lane ports 8018/5188: `docs/img/w5-l-lens-cards-after-campaigns-revenue-1440.png` and `docs/img/w5-l-lens-cards-after-campaigns-revenue-all-1440.png` (now showing Email campaigns at rank 1–4, other ranked campaigns at rank 5–17, and Alumni Pilot unranked in grey).
- Verified:
  - Backend: `cd backend && uv run ruff check .` → `All checks passed!` · `uv run ruff format --check .` → `56 files already formatted` · `uv run python -m pytest -q` → **959 passed, 2 warnings** (0 failed, 0 skipped).
  - Frontend: `cd frontend && npm ci && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` → all clean (0 lint errors/warnings; both builds green).
  - E2E (uncommitted lane config on ports 8018/5188, deleted afterwards): `npx playwright test` → **15 passed (54.2s)**.
  - Live UI inspection at 1440px: 0 console/page errors; AOV Quarters badge count = 1 (`descriptive`), AOV Promo badge count = 1 (`adjusted_association`); visually inspected both refreshed revenue-per-session PNGs; verified ports 8018/5188 closed and no leaked processes.
- Measured (live seeded NovaCart DB):
  - Full-year `gross_revenue` top-tail trimming: 0% mean `$131.78` / median `$92.18` → top 0.1% (8 orders) removed mean `$123.98` / median `$92.18` → top 5% (382 orders) removed mean `$106.97` (`−18.8%`).
  - Campaigns Revenue / session: Email (`Win-Back Series`, `Cart Recovery`, `Weekly Newsletter`, `VIP Early Access`) rank `1–4`; remaining 13 ranked campaigns rank `5–17`; `Alumni Pilot` (`n = 18`) unranked.
- Deviations from brief / new deps: no new dependencies. Used local Playwright (`frontend/node_modules/@playwright/test`) for the two screenshot captures because the Playwright MCP server was not configured in this session; closed browser and killed both servers by port afterwards.
- Open questions / follow-ups:
  - CCR #18 (clustered two-proportion `result.test` identifier).
- Claude cross-review fix pass (PR #30, APPROVE WITH SHOULDS):
  - SHOULD: rewrote `credible_interval` in `frontend/src/explain/glossary.ts` to match live `τ = 0` pooling (Alumni Pilot 4/18 = 22.2% raw pulled to 14.8%, 95% credible interval 12.0–18.0%, matching its Referral siblings, rank 2–13) and softened `why` to "less data means an estimate is pulled harder toward its group—and usually carries a wider range".
  - NIT: updated `cmh_test` common odds ratio in `glossary.ts` from `1.06` to `1.05` (exact `1.0545`).
  - NIT: added Promo LTV view toggle check in `frontend/e2e/distribution.spec.ts` asserting exactly 1 evidence badge (`adjusted_association`, 0 inside `aov-promo`).
  - Re-verified: `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build` clean; `npx playwright test` (ports 8018/5188) **15 passed (47.9s)**; servers stopped and temporary configs removed.

### L-CONTRACT-W6 — 2026-12-08 — Gemini / Neon (Antigravity)
- Delivered:
  - `docs/contracts/API.md`: added **"Wave 6 pins"** (§0–§5) covering cross-filtering onto existing global `Filters` (no new filter semantics), global comparison mode (`mom`/`qoq`/`custom`), KPI sparklines, trend metric picker / expected-range band / small multiples, `POST /api/dashboard/channel-economics` (`L-VIZ`), `POST /api/insights/{explore,what-changed,root-cause,session-budget}` (`L-INSIGHTS`), `POST /api/statlab/event-impact` + `StatLabOptionsResponse.event_impact` (`L-DID`), and `GET /api/sql/schema/{dataset}` + `POST /api/sql/{query,export}` with explicit six-layer read-only security model (`L-SQL-API`, `L-SQL-UI`). Added all 9 new JSON fixture names to the mock list.
  - `backend/app/schemas.py`: additive Wave 6 Pydantic models and optional fields only (Wave 1–5 models intact); widened `StatLabModule` (`+ "event_impact"`), `VerdictBasis` (`+ "rank"`, closing the W5b L-LAB-TESTS carry-over), `ErrorCode` (`+ "sql_forbidden"`, `"sql_syntax_error"`, `"sql_timeout"`), and optional `line`/`column` on `ErrorDetail`.
  - `backend/app/services/sql_guard.py`: pure-function read-only SQL validator using DuckDB's `extract_statements` + `json_serialize_sql()` AST walker enforcing single-statement allow-list (`SELECT`, `WITH ... SELECT`, `DESCRIBE`/`DESC`, `SHOW TABLES` / `SHOW <table>`, `EXPLAIN` / `EXPLAIN ANALYZE` of allowed read-only queries), strict table-function allow-list (`range`, `generate_series`, `unnest`, `pragma_table_info`), catalog `allowed_tables` enforcement & replacement-scan rejection, tokenizer-based `?` placeholder counting, and 1-based syntax error `(line, column)` parsing.
  - Stub routers registered in `backend/app/main.py`: `backend/app/routers/{channel_economics,insights,event_impact,sql_workbench}.py` plus `SqlGuardError` exception handler (with `exclude_none=True` in `_error()` so existing error payloads stay identical).
  - `frontend/src/mocks/`: 9 new main fixtures grounded in seeded NovaCart (`SEED = 20261203`): `dashboard-channel-economics.json`, `insights-explore.json`, `insights-what-changed.json`, `insights-root-cause.json`, `insights-session-budget.json`, `statlab-event-impact.json`, `sql-schema-novacart.json`, `sql-schema-upload_7f3a9c.json`, `sql-query.json`.
  - `frontend/src/api/types.ts`: regenerated with `openapi-typescript 7.13.0` against live uvicorn on port 8017 (stopped cleanly afterwards; 0 leaked processes).
  - `backend/tests/test_schemas.py`: updated `ENDPOINTS`, OpenAPI operation set (22 operations), optional-default checks, invalid-request checks, stub-route tests, additive round-trip tests, numerical invariant tests (channel economics, DiD, BH-FDR, Kitagawa, schema ordering), and 60+ SQL guard allow/reject/HTTP tests.
  - Draft briefs: `docs/workflow/briefs/W6-{COMMON,L-CONTRACT-W6,L-VIZ,L-INSIGHTS,L-DID,L-SQL-API,L-SQL-UI}.md` and W6a/W6b waves & lanes rows in `docs/workflow/BOARD.md`.
- Verified:
  - `cd backend && uv run ruff check .`: `All checks passed!`
  - `cd backend && uv run python -m pytest -q`: `1087 passed, 2 warnings` (0 failed, 0 skipped; `tests/test_schemas.py`: `237 passed`)
  - `cd frontend && npm ci && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build`: clean (0 lint errors/warnings; all 9 new mock fixtures emitted as lazy chunks in mock build only)
- Measured (seeded NovaCart fixtures, `SEED = 20261203`):
  - Event Impact DiD (`2026-08-12`, mobile vs desktop `checkout_latency_ms`, 16 relative-week bins): ATT `+171.63 ms` (`+20.98%`, 95% CI `[165.17, 178.09]`, `p = 6.56e-19`, full-year T6 intervention step `+168.85 ms`), pre-trend slope `+0.012 ms/wk` (`p = 0.9905`, `passed: true`), `evidence_level: "quasi_experimental"`.
  - Channel economics (full year): Paid Social CPO `$22.28`, ROAS `5.587×`, margin/session `$4.95`, net contribution/session `$3.31`; Email CPO `$3.60`, ROAS `35.748×`; Paid Search CPO `$19.65`, ROAS `6.811×`; Organic Search & Direct `$0` spend (`cpo: null`, `roas: null`); paid-only overall CPO `$12.23`, ROAS `10.71×`.
  - Explore scan: 18 hypotheses tested with BH-FDR, 3 significant (`SAVE20` `−$41.41/order`, Aug 12 mobile latency `+168.85 ms`, Paid Social mix `−0.98 pp`; Q3 wholesale AOV `p = 0.016` → `q = 0.072` not significant after BH-FDR), 1 small-cell (`Alumni Pilot`, `n = 18 < 30`, adjusted `14.75%`).
  - What-changed brief (`Nov 2026 vs Oct 2026`): all 3 findings strictly scoped to Oct/Nov 2026 (revenue/day `−7.55%` inconclusive, conversion `−0.71 pp` inconclusive, sessions/day `+0.20%` no meaningful change).
  - Session budget: 7 tests logged; 3 raw-significant → 2 FDR-significant after BH (Midwest `p = 0.032` → `q = 0.0747` flipped).
  - SQL schema (`novacart`): 9 governed `vw_*` views first, 5 base tables (`fact_sessions` 59,000, `fact_orders` 7,634, `dim_customers` 4,500, `dim_products` 120, `dim_campaigns` 18).
- Deviations from brief / new deps: no new dependencies (CodeMirror 6 deferred to `L-SQL-UI`). Dedicated `POST /api/dashboard/channel-economics` route instead of widening `ChartId` keeps `DashboardGrid.tsx` untouched and avoids an untagged `ChartData` union. Kept `VerdictUnit` unchanged from Wave 5 so `CardFields.tsx`'s exhaustive unit map stays untouched.
- Claude cross-review fix pass (PR #31, REQUEST CHANGES → all B1–B5, S1–S10, N1–N6, CCR #18 & orchestrator decisions addressed):
  - B1/B2/S10/N1/N2: rewrote `services/sql_guard.py` around DuckDB's `json_serialize_sql()` AST walker with strict table-function allow-list (`range`, `generate_series`, `unnest`, `pragma_table_info`), catalog `allowed_tables` enforcement & quoted-ident/string-literal replacement-scan rejection (`FROM "C:/x/secret.csv"`, `DESCRIBE "secret.csv"`, nested subquery comma-joins), dropped `PRAGMA` statements (restoring `DESIGN.md §6.1` parity), rejected `SHOW DATABASES` / `SHOW ALL TABLES`, mapped unknown `StatementType` `ValueError` (`UPDATE EXTENSIONS`) → `sql_forbidden`, and counted `?` placeholders via tokenizer symbols (`count_placeholders`). Verified 0 bypasses across all 150+ reviewer attack vectors.
  - B5/S1: hardened `app/db/database.py::get_conn(..., read_only=True)` (`READ_ONLY_CONFIG`: `enable_external_access=False`, `autoload_known_extensions=False`, `autoinstall_known_extensions=False`, `memory_limit="1GB"`, `threads=2`, `max_temp_directory_size="128MB"`, `lock_configuration=True`) as primary control for both NovaCart and uploads; tested directly against `SET`/`INSTALL`/`LOAD`/`read_csv`/`sql_auto_complete`.
  - B3/S2/S3/N3/N4: re-pinned DiD event-study inference on the weekly treated−control gap series over relative-week bins `rel_period = floor((date - event_date)/7)` (avoiding saturated arm×week SE = 0), added pre-trend slope t-test (`slope`, `slope_se`, `test="slope_t"`), explicit serial-correlation assumption, exact CI `[165.17, 178.09]`, non-zero analytic p-value, and within-week shared-shocks null DGP in `W6-L-DID.md`.
  - B4: added `family_size`, `scan_id`, `scan_p_values` on `SessionTestRecord`, de-duplication by `(source, normalized_sql, params)`, and advisory `sessionStorage` note.
  - S4–S9 & CCR #18: added shared `backend/app/services/comparison.py::resolve_comparison_window` with tests; pre-authorized `W6_STUB_ENDPOINTS` removal in `W6-COMMON.md`; aligned `API.md §5` ownership with `W6-COMMON.md`; added `comparison_mode`/`comparison_window` to `ExploreRequest`; made `insights-what-changed.json` strictly `Nov 2026 vs Oct 2026`; set paid-only overall CPO/ROAS (`paid_only_ratios: true`) and pinned `ChannelEconomicsResponse.verdict` to `net_contribution_per_session`; made CSV export count/truncated headers optional; added `HypothesisTestName` with `"two_proportion_t_clustered"` (CCR #18); replaced all 5 W6b briefs' open questions with orchestrator Decisions.
  - Merged `origin/master` (PR #30 `L-W5-POLISH`), kept both sides of `BOARD.md`, and marked CCR #18 accepted.
  - Re-verified: `cd backend && uv run ruff check .` (`All checks passed!`), `uv run ruff format --check .` (`62 files already formatted`), `uv run python -m app.db.seed_novacart` (ok, 0.79s), `uv run python -m pytest -q` (**1122 passed, 2 warnings**; `tests/test_schemas.py`: **272 passed**); `cd frontend && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` (all clean, 0 errors/warnings).
- Open questions / follow-ups:
  - Re-verify Claude cross-review on PR #31 before merging W6a and dispatching W6b.
  - Follow-up for `L-LAB-TESTS` owner (W6): emit `"two_proportion_t_clustered"` per CCR #18.

### W6a gate — 2026-12-08 — orchestrator: PASSED
- #30 L-W5-POLISH (Claude review: 1 SHOULD + 2 NITs, fixed) and #31 L-CONTRACT-W6 (Claude review: 5 BLOCKERs — SQL guard quoted-ident and nested-FROM bypasses, DiD saturated event-study SEs, session-budget family size, per-instance DuckDB hardening — all fixed; orchestrator re-ran 19 bypass queries: all blocked) merged. Master e1574c3.
- Orchestrator decisions recorded in the W6 briefs (Decisions sections). CCR #18 accepted (`two_proportion_t_clustered`); L-LAB-TESTS emit is a W6 follow-up.
- Follow-up: campaign hierarchy τ = 0 at REML makes campaigns pool fully to their channel; consider a weak prior on τ (W7 or later).
- W6b dispatched: L-VIZ (G, API 8021 / Vite 5191), L-INSIGHTS (G, 8022/5192), L-DID (C, 8023/5193), L-SQL-API (C, 8024/5194), L-SQL-UI (G, 8025/5195). Cross-provider reviews: Claude reviews G lanes, Gemini reviews C lanes; L-SQL-API also gets a security review.

### L-DID — 2026-12-08 — Claude / Sonnet 5.5
- Delivered:
  - `backend/app/services/did.py` (new, pure): relative-week bins `floor((date − event_date)/7)`, weekly arm means (pooled rows for means, per-day for flows, a flow week without rows counts as zero), gap DiD ATT with Welch SE and t(G − 1), leads/lags `gap_w − gap_ref` with SE `s_gap·√2` and t(G − 2), pre-trend slope t-test (df pre − 2; 2 pre weeks → untested, fails), the four pinned assumptions, verdict + TOST via `services/inference.py`, monthly revenue at stake, `quasi_experimental` interpretation; analytic p floored at the smallest positive double (never 0).
  - `backend/app/routers/event_impact.py`: live route (stub replaced) for NovaCart (`vw_sessions`; metrics `checkout_latency_ms`, `converted` (pp), `gross_revenue`, `net_margin`, `sessions`, `orders` (per day)) and uploads (date column + groupable column; `rows` per day, numeric means, 0/1 columns in pp). Drops the global `segment_by` filter and records it in the SQL trace label and an extra `Global <dim> filter dropped` assumption. 400 `bad_filter` for treated == control / unknown metric or segment; 422 `insufficient_data` for < 2 bins a side, an arm with no rows, or constant gaps.
  - Additive helpers: `bi_queries.get_event_impact_daily` / `get_event_impact_volume` (+ `EVENT_IMPACT_METRICS`, `EVENT_IMPACT_SEGMENTS`), `upload_queries.get_event_impact_daily`, `profiler.novacart_event_impact_options` / `upload_event_impact_options`, `datasets.statlab_options` fills `event_impact`.
  - Tests: `backend/tests/test_stats_did.py` (24: formulas by hand, planted +50 step, +5/week diverging pre-trend, G < 12, edge bins, missing arms, p floor, dollar formula, one-sided serial check (negative r passes with a conservative note, positive r fails), 2000-rep Monte Carlo), `backend/tests/test_api_event_impact.py` (26: flagship, independent SQL recompute, filter drop, date window, conversion/order dollar impact, flows, daily view, 400/422, options, upload CSV end-to-end). `W6_STUB_ENDPOINTS` minus `statlab-event-impact` (pre-authorized).
  - Frontend: `StatLab/EventImpactModule.tsx` (form pre-filled from the default preset; verdict pill, evidence badge, cluster and pre-trend badges; ATT / relative / p / revenue-at-stake tiles; event-study plot with 95% CI bars, event line between −1 and 0, shaded pre-trend region, hollow reference week; parallel-trends chart (weekly, or daily dots with a 7-day mean per side); 2×2 table; Interpretation card with assumptions and View SQL). 5th tab in `StatLabWorkbench.tsx`, `'event_impact'` in `urlSync.ts`, preset labels in `vocabulary.ts`, types in `types.ts`, 4 glossary entries (`difference_in_differences`, `parallel_trends`, `event_study`, `cluster_robust_se`), `e2e/event-impact.spec.ts`.
  - Mocks regenerated from live: `statlab-event-impact.json`, `statlab-options-novacart.json` (+ `event_impact`), `statlab-options-upload_7f3a9c.json` (+ `event_impact` for its columns). Screenshots `docs/img/w6-did-{before,after}-{1440,1024}.png`.
- Verified: `uv run python -m pytest -q`: **1171 passed**, 2 warnings, none skipped · `ruff check .`: All checks passed · `ruff format --check .`: 65 files already formatted · `npm ci && npm run lint` clean · `npm run build` ok · `VITE_USE_MOCKS=1 npm run build` ok · `npm run test:e2e` on lane ports 8023/5193: **17 passed**.
- Measured (NovaCart, 2026-08-12, mobile vs desktop, 8/8 weeks): ATT **+171.632 ms**, SE 3.031, 95% CI **[165.173, 178.092]**, p **6.56e-19**, G = 16, df 15, `clear_change` (threshold 25 ms), relative +20.97%; pre-trend slope +0.0116 ms/wk (SE 0.935, p 0.9905, passed); treated_pre 818.42, control_diff −1.20; n 4856/4824 (mobile), 3501/3554 (desktop). Conversion: ATT +2.16 pp (CI 0.28 to 4.03), revenue at stake +$8,160/month (CI +$1,064 to +$15,255). Monte Carlo (2000 reps, within-week shared-shock null): FPR 0.045, coverage 0.955; pre-trend test size 0.040; gap SE 3.24 vs naive row-level OLS SE 1.77 (naive FPR 0.28); planted step 10: coverage 0.955 (independent draws), mean ATT 10.01. Serial-correlation check under the null (G = 16, 2000 reps): one-sided r1 > 0.40 fires **0.8%** (the two-sided |r1| > 0.40 rule fired 14.3%).
- Reviews: `stats-verifier` reproduced every flagship number independently; 1 BLOCKER (an arm with no rows in a week/day crashed as 400) fixed with regression tests, NITs on tests fixed. `ui-qa` at 1440/1024: no blockers; fixed daily-chart readability, inline reason when Run is disabled, event-specific 422 advice, readable statistic names, label overlap and legend spacing. Gemini cross-review: APPROVE WITH SHOULDS (re-derived every flagship, conversion and simulation number). Fixed: `group_means` `n_*` now sum the surviving weekly bins (`did.cell_counts`), not the whole window; weekly parallel-trends hover reads "Week of <first day> · value · n" (points stay mid-week); `_lag1` pairs only adjacent relative weeks (None with < 2 pairs); NITs: reference-week label read from the response, "Net margin at stake per month" for `net_margin`, first-letter-only capitalisation (VIP, Paid Social), statistic key `t_stat` → `t` (shared label "t-statistic"), `docs/img/w6-did-after-*.png` refreshed.
- Deviations from brief / new deps: no new dependencies. The event window replaces the global date range (recorded as an assumption when a date filter was set; accepted by the orchestrator), since the window is defined by `event_date` ± weeks. `freq = "D"` changes only `parallel_trends` (rel_period = days from the event); the event study and inference stay weekly. Group means are equal-weight averages of the weekly arm means, so `att == treated_diff − control_diff` exactly. Dollar AOV = treated-arm post-event revenue / orders; the dollar CI scales only the ATT interval. `sessions` / `orders` have no default threshold. Added `frontend/e2e/event-impact.spec.ts` (not in the owned list).
- Open questions / follow-ups:
  - Resolved (orchestrator, API.md re-pin 1ab3544): the serial-correlation check is one-sided. It fails only for r1 > 0.40; r1 < −0.40 passes with a note that the SE is conservative. The flagship (r1 = −0.57) now passes all four assumptions. `_lag1` includes the pair straddling the event, matching the W6a fixture.
  - `App.tsx:41` sidebar now says "5 modeling studios" (one-line fix, authorized by the orchestrator).
  - Follow-ups (outside L-DID's paths, logged per orchestrator): `ModuleErrorBanner.tsx`'s `insufficient_data` hint ("widen the date range") does not fit Event Impact (the module appends its own advice); `format.ts` has no labels for the DiD statistic keys (the module relabels them client-side); shared badges/pills render at 11–12 px.
  - Wild cluster bootstrap for G < 12 deferred to W7 (per Decision 3).

### L-SQL-UI — 2026-12-08 — Gemini / Neon (Antigravity)
- Delivered:
  - `frontend/src/components/SqlWorkbench/**`: lazy-loaded interactive SQL Workbench modal (`DESIGN.md §6.1`, `API.md` Wave 6 pin 4) — lightweight native `<dialog>` shell (`SqlWorkbenchModal.tsx`) with `React.lazy` boundary (`SqlWorkbenchInner.tsx`), header strip (`WorkbenchHeader.tsx`) with **Data** dataset switcher (`GET /api/datasets`), active dataset + row count, row-cap selector (`100`/`1,000`/`5,000`/`10,000`), **Run** (`Ctrl+Enter`/`Cmd+Enter`), **Download CSV** (`POST /api/sql/export` live with streaming stall timer & Cancel button, or RFC 4180 client-side `Blob` in mock mode), and Close (`Escape` leaves editor first, second `Escape` closes modal and restores focus).
  - Left schema explorer (`SchemaPanel.tsx`, `TypeIcon.tsx`) loading `GET /api/sql/schema/{dataset}` with governed `vw_*` views first then base tables, search/filter box, expandable columns with type icons (`numeric`, `categorical`, `date`, `boolean`, `id`) & row counts, working-set checkboxes, click-to-insert identifiers, and per-table **Insert SELECT**.
  - Working-set chip bar & editable `?` parameter chips (`WorkingSetBar.tsx`, `sqlUtils.ts`) with **Insert SELECT** skeleton generator, mismatch warnings (including 0 `?` extra bound values), **Clear values**, and secondary **Inline parameters** action (Decision #1).
  - CodeMirror 6 SQL editor (`SqlEditor.tsx`) with schema-aware `@codemirror/lang-sql` + custom DuckDB autocomplete (tables/views after `FROM`/`JOIN`, working-set columns boosted first then referenced/all columns + DuckDB functions/keywords, alias resolution after `table.`), `Mod-Enter` execution, Tab-free keyboard focus navigation, accessible `.cm-content` `aria-label`, and error line/column wavy highlighting + **Jump to error**.
  - Sortable, column-resizable, paginated CSV results grid (`ResultsGrid.tsx`) with sticky header, row numbers, tabular right-aligned thousands-formatted numerics (aligned decimals; significant digits / scientific notation for tiny non-zero values), ISO dates, dim italic `NULL`, `elapsed_ms`, and `Truncated` badge distinguishing row-limit cap vs 32 MB display cap (`L-SQL-API` note).
  - Error banner (`ErrorBanner.tsx`) and Workbench API helper (`api.ts`) preserving `ErrorDetail.{code,message,line,column}` (`sql_forbidden`, `sql_syntax_error` including memory-limit title, `sql_timeout` distinguishing rapid busy 408 `"busy — try again"` vs query timeout, and cut-off/stalled CSV export error surfacing).
  - Additive entry points: **SQL** button in `frontend/src/components/HeaderBar.tsx`, **"Open in SQL Workbench"** button per trace in `frontend/src/components/SqlDrawer.tsx`, and modal state/mount in `frontend/src/App.tsx`.
  - E2E suite `frontend/e2e/sql-workbench.spec.ts` (7 specs) and before/after screenshots `docs/img/w6-sql-ui-{before-1440,before-drawer-1440,after-header-1440,after-drawer-1440,after-workbench-1440,after-workbench-1024,after-params-1440,after-error-1440}.png`.
- Verified:
  - Backend: `cd backend && uv run ruff check .` → `All checks passed!` · `uv run python -m pytest -q` → **1122 passed, 2 warnings** (0 failed, 0 skipped).
  - Frontend: `cd frontend && npm ci` (501 packages, 0 vulnerabilities) · `npm run lint` → clean (0 errors/warnings) · `npm run build` → green (main chunk `607.21 kB`, `+3.37 kB` over `603.84 kB` baseline, well under `25 kB` cap; lazy `SqlWorkbenchInner` chunk `488.61 kB` / `159.32 kB` gzip) · `VITE_USE_MOCKS=1 npm run build` → green.
  - E2E (uncommitted lane config on ports 8025/5195, deleted afterwards): `npx playwright test` → **22 passed (1.2m)** (including all 7 `e2e/sql-workbench.spec.ts` tests).
  - Mock-mode walkthrough (`VITE_USE_MOCKS=1` on port 5195) + UI QA at 1440×900 and 1024×768: 0 console errors, 0 page errors, 0px horizontal overflow (`1440/1440` and `1024/1024`), visually inspected all 8 before/after PNGs.
- Measured:
  - Main bundle delta: `603.84 kB` → `607.21 kB` (`+3.37 kB`, `+0.79 kB` gzip); CodeMirror 6 + Workbench isolated in lazy chunk `488.61 kB` (`159.32 kB` gzip).
  - Horizontal overflow: `0px` at 1440px and 1024px (Dashboard and SQL Workbench modal).
- Claude cross-review fix pass (PR #34, APPROVE WITH SHOULDS, 0 blockers; 5/5 E2E against PR #33 backend):
  - SHOULD 1 (`SqlWorkbenchInner.tsx`): reset `running`/`exporting` in `handleSelectDataset` and guard `finally` blocks on the active `AbortController` so switching datasets mid-query/export never leaves controls stuck.
  - SHOULD 2 (`sqlUtils.ts`): `formatSqlLiteral` wraps negative numbers in parentheses and `inlineSqlParameters` pads adjacent tokens with spaces (`10 -?` with `-5` → `10 - (-5)`), with test coverage for negative numbers, single quotes, backslashes, and `?`/`--` inside strings.
  - SHOULD 3 (`WorkingSetBar.tsx`): warn on any `params.length !== placeholderCount` mismatch (including 0 `?` placeholders) and relabel clear action to **Clear values**.
  - SHOULD 4 (`api.ts`, `WorkbenchHeader.tsx`, `SqlWorkbenchInner.tsx`): stream `res.body` with a 30 s per-chunk stall timer turning stalled/cut-off proxy streams into the interrupted error, and show a **Cancel export** button while exporting.
  - SHOULD 5 (`SqlEditor.tsx`, `SqlWorkbenchModal.tsx`): dropped `indentWithTab` so `Tab` never traps keyboard focus, and made first `Escape` inside CodeMirror blur/leave the editor (focusing Close) without closing the modal or losing the query; second `Escape` closes and restores focus.
  - NITs taken: `ResultsGrid.tsx` formats tiny non-zero floats in scientific notation (never `0`) and aligns decimals per numeric column; dataset switch only replaces SQL when editor is empty or unchanged from the last auto-default; failed queries clear the stale previous result; `.cm-content` gets `aria-label` via `EditorView.contentAttributes`; modal focuses Close button once loaded; parameter chip remove button moved outside `<label>`.
- Deviations from brief / new deps:
  - Pre-approved CodeMirror 6 packages added to `frontend/package.json` & `frontend/package-lock.json` (exact resolved versions): `codemirror@6.0.2`, `@codemirror/lang-sql@6.10.0`, `@codemirror/autocomplete@6.20.4`, `@codemirror/view@6.44.2`, `@codemirror/state@6.7.6`, `@codemirror/commands@6.11.2`. No grid library added (simple client-side pagination per Decision #3).
  - Kept `frontend/src/api/client.ts` untouched (outside lane ownership); `SqlWorkbench/api.ts` wraps `/api/sql/query` and `/api/sql/export` directly to preserve `ErrorDetail.{line,column}`, handle streaming CSV downloads with stall timeout, and provide mock-mode guard/syntax error simulation (`VITE_USE_MOCKS=1`).
- Open questions / follow-ups:
  - Once `L-SQL-API` (#33) merges, re-verify live execution of ad-hoc queries on uploaded CSVs and multi-thousand-row streaming exports end-to-end.
  - Deferred UI polish NITs (W7): arrow-key navigation in the Data switcher listbox, keyboard-accessible column resizing, 10–11 px badge/chip typography sweep, and surfacing export cap truncation status when streaming headers are omitted.

### L-SQL-API — 2026-12-08 — Claude / Sonnet 5.5
- Delivered:
  - `backend/app/routers/sql_workbench.py`: live `GET /api/sql/schema/{dataset}`, `POST /api/sql/query` and `POST /api/sql/export` (pin 4a). The order is: `precheck_sql` (no database opened), then `bad_filter` on a parameter count mismatch or a string over 10,000 chars, then the hardened `get_conn(dataset, read_only=True)`, then `validate_sql(..., allowed_tables=<the dataset's main tables and views>)`, then execution. Unknown or unbuilt datasets return `404 dataset_not_found` with no server path. Export streams with `Content-Disposition`; small results take a buffered fast path with `X-StatLens-Row-Count` and `X-StatLens-Truncated`; a `BackgroundTask` closes the export.
  - New `backend/app/services/sql_workbench.py` (pure):
    - Catalog: `list_catalog` (views first, then tables, alphabetical, with exact `COUNT(*)`), `allowed_tables` and `column_role`.
    - Execution: `QueryBudget` (a watchdog `threading.Timer` calls `conn.interrupt()` per DuckDB call from a shared 10 s budget; it is cancelled and joined), `run_query` (fetches `limit + 1` in cell-bounded batches with a 32 MB result cap) and `CsvExport`. `CsvExport` prefetches the first batch so early errors come back as JSON. A `weakref.finalize` gives back its slot and connection exactly once: on end, on error, on close, through a 600 s wall-clock watchdog, or on GC of a stream that never started.
    - Limits and errors: a semaphore allows 4 concurrent queries, with a 0.5 s wait and then `408`. JSON and CSV cells are serialized per pin 4a. DuckDB errors become `sql_syntax_error` with a 1-based `line`/`column` re-based onto the unstripped SQL. Paths are redacted, and IO and permission errors get a fixed message.
  - `backend/app/services/sql_guard.py` (all W6a tests still green):
    - `precheck_sql` (`DEFERRED_CATALOG`).
    - Proper CTE scoping: a CTE's body cannot see its own name, except in the recursive term. CTEs named after system views are refused, which closes a read of `duckdb_databases`/`pg_settings` paths and settings by shadowing.
    - `SHOW <table>`, which the pin allows and W6a refused.
    - Offline mode refuses system views.
    - Statement-wide byte budget for size-controlled scalar functions (see CCR #20).
    - `RecursionError` returns `sql_forbidden` instead of 500.
  - `backend/app/main.py`: `SqlTimeoutError` returns `408 sql_timeout`.
  - Tests:
    - `backend/tests/test_sql_workbench.py`: 35 tests, live NovaCart and an upload.
    - `backend/tests/test_sql_security.py`: 43 tests (31 before the Gemini review). The bypass battery has 198 attacks (175 before), run through both endpoints, on NovaCart and on an upload. They also run straight on the hardened connection without the guard: 91 "primary" attacks must fail there by themselves, and the guard-only rest are information leaks or policy cases.
    - Also covered: no side effects, upload isolation, resource exhaustion (timeout or memory error within 8 s, with no `Timer` threads left), dashboards answering while a workbench query times out, and slot release when a client disconnects before the stream starts or stops reading.
  - `frontend/src/mocks/sql-schema-novacart.json`: regenerated from the live response (only `nullable` on `vw_order_values`/`vw_sessions` changed, because DuckDB reports view columns as nullable). `sql-query.json` already equals the live answer except `elapsed_ms`; a test asserts both.
  - `backend/tests/test_schemas.py`: SQL names removed from `W6_STUB_ENDPOINTS` (pre-authorized), plus the two edits in CCR #19.
- Verified:
  - `cd backend && uv run ruff check .`: `All checks passed!`
  - `uv run ruff format --check .`: `65 files already formatted`
  - `uv run python -m pytest -q`: `1184 passed, 1 failed`. The failure is `test_traps.py::test_same_seed_builds_identical_tables`: its child process died with Windows `0xC0000142` (DLL init, the Smart App Control issue), and it passes alone (`1 passed`). The previous full run on this branch was `1183 passed`, 0 failed, 0 skipped. Re-run after merging master 3ab958b (2026-12-09): `1185 passed`, 0 failed, 0 skipped, so the seed-test failure was the Smart App Control flake. Ruff, frontend lint and both builds clean again.
  - `cd frontend && npm ci && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build`: clean.
  - `npx playwright test` on lane ports 8024/5194 (uncommitted `vite.lane.config.ts` and `playwright.lane.config.ts`): `15 passed`.
  - Live uvicorn on :8024:
    - File reads, multi-statement, `PRAGMA`, `COPY` and `current_setting` return `400 sql_forbidden` in under 0.15 s.
    - A cross join returns `408` after 10.2 s, while the dashboard KPIs, trend and channel answer 200 in 0.10–0.46 s during it.
    - A 59,000-row export streams in 1.0 s.
    - After 6 disconnects mid-export, a query still answers in 0.09 s.
- Measured (seeded NovaCart):
  - Schema: 9 views, then 5 tables. `fact_sessions` 59,000, `fact_orders` 7,634, `total_rows` 71,272.
  - Queries: `vw_sessions` with `limit=50` returns 50 rows, `truncated=true`. `WHERE channel = ?` with `["Paid Social"]` returns 8,794 rows, equal to a direct query.
  - Export cap patched to 25: 25 rows, `X-StatLens-Truncated: true`.
  - Timeout patched to 0.2 s: `408 sql_timeout`.
  - DuckDB 2.0.1 hazards found: scalar `range(2e9)`, `list_resize([1], 5e8)` and `repeat([1,2,3], 3e8)` ignore `interrupt()` for over 120 s (now refused).
  - What the primary control alone lets through, and the guard blocks: `PRAGMA database_list` (absolute db path), `duckdb_settings()` (temp dir path), `CHECKPOINT`, `VACUUM`, and `CREATE TEMP TABLE/MACRO`.
- Deviations from brief / new deps:
  - No new dependencies.
  - Additions beyond the pins, in-lane:
    - `precheck_sql` before the dataset is opened.
    - Amplifier byte budget.
    - Cap of 4 concurrent queries; a busy workbench returns `408 sql_timeout`.
    - A 32 MB displayed-result cap that sets `truncated` with fewer than `limit` rows.
    - 600 s export wall clock.
    - 10,000-char parameter strings.
  - An out-of-memory error maps to `400 sql_syntax_error`, because only three SQL codes exist.
  - A timeout or out-of-memory error after streaming has started aborts the chunked response, so the client gets an incomplete download and no in-body marker (L-SQL-UI: treat a failed download as an error).
  - CSV cells are not formula-escaped, to keep data exact.
  - `role` for result columns comes from name and type only (no data read).
- Open questions / follow-ups:
  - Security review: B1 (CTE shadowing) and B2 (slot leak) fixed and re-verified by the Claude cross-reviewer. B3 is closed as an accepted residual risk (CCR #20, user, 2026-12-09; API.md §4b). The re-review's non-blocking items are fixed: the deep-expression 500, the stalled-reader slot, summed `format` widths, lambdas over unsized lists, multibyte pad fills, and siblings counted.
  - A path that contains an apostrophe can leak its tail in a non-IO DuckDB message. This is a small risk, since IO errors already get a fixed message.
  - CCR #19 (`test_schemas.py` edits): accepted (orchestrator, 2026-12-09).
  - Additions beyond the pins (4 concurrent queries with `408` when busy, the 32 MB display cap that sets `truncated`, the 600 s export wall clock, 10,000-char parameter strings): accepted (orchestrator, 2026-12-09). **For L-SQL-UI:** a busy workbench answers `408 sql_timeout` within 0.5 s, so show it as "busy, try again" rather than a slow query; `truncated` can be true with fewer than `limit` rows; a long export can be cut off at 600 s; a failed or cut-off download is an error.
  - **W7 follow-up (hardening):** run workbench queries in a worker process under an OS memory cap (Windows Job Object / `RLIMIT_AS`) that is killed on timeout. Required before any shared or hosted deployment (CCR #20).
  - **Follow-up (CCR, later):** a dedicated error code for out-of-memory (e.g. `sql_resource_limit`); `400 sql_syntax_error` with a fixed memory message is accepted for now (orchestrator, 2026-12-09).
  - Gemini cross-provider + security review (2026-12-09): REQUEST CHANGES, 1 BLOCKER; every other attack class held up live. Fix pass, all reproductions added as regression tests and each new test mutation-checked to fail without its fix:
    - BLOCKER: `json_serialize_plan(sql, optimize := true)` binds and constant-folds the SQL string, so `current_setting('temp_directory'/'secret_directory')` leaked absolute paths and `range(...)` inside it skipped the amplifier bound. Now blocked with `json_serialize_sql`, `json_deserialize_sql`, `json_execute_serialized_sql` and `write_log`. Auditing `duckdb_functions()` on the hardened connection found more and blocked them: `sleep_ms`/`pg_sleep` (slot holding), `to_aggregate_state`/`combine`/`finalize`, `index_key`, every `__internal_*` function, and built-in macros whose body reads the catalog (`pg_get_viewdef`, `pg_get_constraintdef`, `get_block_size`, `format_type`; macros expand after the guard has seen only their name). `test_every_risky_duckdb_function_is_blocked_or_reviewed` fails on any risky-looking scalar/macro/aggregate/window function (or macro body) that is neither blocked nor in its reviewed allow-list, so a DuckDB upgrade cannot add one silently. Every table function outside the 4-name allow-list is checked as refused.
    - SHOULD 1: a lambda counts as bounded only over a literal list or a direct `range`/`generate_series` call with literal bounds (`list_concat(range(1), col)` is refused).
    - SHOULD 2: `CsvExport.close()` interrupts a running fetch and closes the connection only after taking the export's (now re-entrant) lock.
    - SHOULD 3: parameter strings are capped at any depth, and all parameters at 100,000 characters in total.
    - SHOULD 4: only `E'...'` takes backslash escapes; DuckDB has no `U&'...'` literal, so the tokenizer no longer invents one.
    - NITs: `precheck` records the tables a query reads and `check_catalog` checks them after the dataset opens, so the SQL is parsed once per request (a test asserts it refuses exactly what `validate_sql` refuses); sibling keys of table references are walked (`FROM t AT (VERSION => current_setting(...))`).
    - Re-verified after merging master (L-DID, PR #32): `uv run python -m pytest -q` **1246 passed**, 0 failed, 0 skipped (1197 before the merge); `ruff check` and `ruff format --check` clean (68 files); frontend lint, `npm run build` and `VITE_USE_MOCKS=1 npm run build` clean; e2e on 8024/5194 **17 passed** (15 before the merge). After also merging L-SQL-UI (PR #34): `pytest -q` **1246 passed**, ruff clean, `npm ci` + lint + both builds clean, e2e **24 passed** (including L-SQL-UI's `sql-workbench.spec.ts` against this backend).

### L-VIZ — 2026-12-08 — Gemini 4 Neon (Antigravity)
- Delivered:
  - **Expected-range band, metric picker & small multiples on Trend**: `backend/app/services/viz_trend.py` (trailing 6-month / min-3-prior-month t-prediction interval `mean ± t_{df,0.975} × s × sqrt(1 + 1/k)` with per-day calendar normalization for flow metrics `sessions`, `orders`, `revenue`, `net_margin` and 0 floor for non-negative metrics; `k` window counts & `t_critical` reported via `lens_overlay.expected_range_meta`), `backend/app/routers/charts.py` (`trend()` metric picker across all 6 metrics, `split_by` `device`/`region` small multiples with shared y-axis, and `expected_range`), `frontend/src/charts/trendBuilders.ts`, `frontend/src/components/lens/{TrendOverlay,types}.tsx`, and updated `frontend/src/mocks/dashboard-chart-trend.json` + emptied `frontend/src/mocks/w5/dashboard-chart-trend.json` (`{}`).
  - **Channel Economics endpoint & standalone card** (Decision #1): `backend/app/services/viz_economics.py` (seeded session-level nonparametric bootstrap 95% CIs, `SEED = 20261203`, small-cell flag `sessions < 30` or `orders < 5`, paid-only overall CPO/ROAS with `paid_only_ratios: true`, spend-scope guard when `regions`/`devices`/`tiers` filter out spend, and period verdict on `net_contribution_per_session` or `margin_per_session` when spend is hidden), `backend/app/routers/channel_economics.py` (live route replacing stub), and `frontend/src/components/ChannelEconomicsCard.tsx` placed beside Channel in `DashboardGrid.tsx` with Channels/Campaigns toggle, metric switcher, 3-sig-fig formatting (`fmtUsd`/`fmtRoas`), CI whiskers + table, spend-scope warning banner, click-to-filter, and View SQL.
  - **KPI sparklines, global comparison mode & action-threshold controls (stretch)**: additive helpers in `backend/app/services/bi_queries.py` (`get_monthly_kpis_split`, `get_monthly_kpi_sparklines`, `get_channel_economics_summary`, `get_campaign_economics_summary`, `get_economics_orders`, window-pair query helpers), `backend/app/routers/kpis.py` (`include_sparklines: true` with retail AOV for the AOV tile; `comparison_mode`/`comparison_window` via `services/comparison.py`, preserving default MoM bit-for-bit), additive `comparison_mode`/`comparison_window` forwarding in `backend/app/routers/{bridge,charts}.py`, `frontend/src/components/HeaderBar.tsx` (`Default / MoM / QoQ / Custom` control + custom window popover), `frontend/src/components/KpiStrip.tsx` (inline monthly SVG sparklines + Statistical Lens `Thresholds` popover), `frontend/src/components/RevenueBridgeCard.tsx`, `frontend/src/state/coverage.ts`, and `frontend/src/App.tsx`.
  - **Cross-filtering with undo stack & layout polish**: `frontend/src/state/{lens,index}.ts` (`filterHistory`, `applyChartFilter`, `toggleChartFilter`, `brushDateRange`, `undoFilter`), Plotly horizontal brush on Trend (`date_from`/`date_to`) and click cross-filtering on Channel bars/dots, Trend small-multiple panels, Campaigns rows (filtering `channels` to that campaign's channel per Decision #3), and Channel Economics bars/rows, with **Undo filter** (`data-testid="filter-undo"`) in the sticky `HeaderBar`; fluid `max-w-[1800px]` layout with full-width Trend row above `[Channel | Channel Economics]` and `[Campaigns | AOV]`.
  - **Tests & screenshots**: `backend/tests/test_viz_trend.py`, `backend/tests/test_api_channel_economics.py`, `backend/tests/test_schemas.py` (removed `"dashboard-channel-economics"` from `W6_STUB_ENDPOINTS` per pre-authorization), `backend/tests/test_lens_cards.py` (updated L-VIZ `expected_range` placeholder assertion), `frontend/e2e/viz.spec.ts`, and 6 before/after screenshots in `docs/img/w6-viz-{before-traditional-1440,before-statistical-1440,after-traditional-1440,after-statistical-1440,after-statistical-1024,after-small-multiples-1440}.png`.
- Verified (after merging `origin/master` at `3ab958b`):
  - Backend: `cd backend && uv run ruff check .` → `All checks passed!` · `uv run ruff format --check .` → `66 files already formatted` · `uv run python -m pytest -q` → **1142 passed, 2 warnings** (0 failed, 0 skipped).
  - Frontend: `cd frontend && npm ci && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` → all clean (0 lint errors/warnings, 0 vulnerabilities; both production and mock builds green).
  - E2E (uncommitted lane config on ports `8021`/`5191`, deleted afterwards; `origin/master` merge touched only `docs/contracts/API.md`): `npx playwright test --config playwright.lane.config.ts` → **18 passed (1.1m)** (0 console/page errors, 0 horizontal overflow at 1440px and 1024px; all 6 PNGs visually verified; ports 8021/5191 stopped cleanly).
- Measured (live seeded NovaCart DB, `SEED = 20261203`):
  - Channel economics (full year, `59,000` sessions, `7,634` orders, `$56,498` spend): Paid Social CPO `$22.28`, ROAS `5.59×`, margin/session `$4.95`, net contribution/session `$3.31`; Email CPO `$3.60`, ROAS `35.75×`, net/session `$11.38`; Paid Search CPO `$19.65`, ROAS `6.81×`, net/session `$7.50`; Referral CPO `$8.31`, ROAS `16.22×`, net/session `$8.76`; Organic Search & Direct `$0` spend (`cpo: null`, `roas: null`); paid-only overall CPO `$12.23`, ROAS `10.71×` (`paid_only_ratios: true`).
  - Campaign economics: 18 campaigns total — 3 small cells (`sessions < 30` or `orders < 5`, including `Alumni Pilot` `n = 18`), 15 non-small-cell campaigns.
  - Trend expected-range band: 9 monthly intervals (`Mar 2026`–`Nov 2026`, `k = 3..6` trailing prior months) on all 6 metrics; calendar-day normalized for flow metrics (`sessions`, `orders`, `revenue`, `net_margin`); `device` (3 panels) and `region` (6 panels) small multiples sum exactly to overall totals.
- Deviations from brief / new deps:
  - No new Python or JS dependencies. No changes to `docs/contracts/**` or `backend/app/schemas.py`.
  - Minimal additive edits outside the brief's summary row (non-overlapping with sibling W6b lanes' slots): `backend/app/routers/bridge.py`, `channel()`/`aov()` in `backend/app/routers/charts.py`, `frontend/src/components/RevenueBridgeCard.tsx`, and `frontend/src/App.tsx` to propagate global `comparison_mode`/`comparison_window` across all period-comparing dashboard cards per Decision #2 (and pass `include_sparklines: true` / `kpiThresholds` to KPIs); `backend/tests/test_lens_cards.py:435` updated from the W5 `# W6 L-VIZ` absence assertion to assert the 9 live `expected_range` intervals.
- Open questions / follow-ups:
  - Cross-provider review (Claude), `stats-verifier`, and `ui-qa` before merge.
  - `L-INSIGHTS` can reuse `comparisonMode`/`comparisonWindow` from `LensContext` for its What-Changed / Explore requests once merged.

### L-VIZ — 2026-12-09 — Claude Sonnet 5.5 (cross-review fixes; provider switch from Gemini after quota ran out)
- Provider switch: the Gemini agent ran out of quota after the first delivery; this entry is the Claude Sonnet 5.5 takeover in the same worktree/branch (`lane/L-VIZ-charts`, PR #35). It merged `origin/master` (191d215, both `bi_queries.py` helper blocks and both BOARD sides kept) and addresses the Claude cross-review:
- Fixed:
  - **S1 expected-range band vs truncated ranges** (`services/viz_trend.py`, `routers/charts.py::trend`): flow-metric (`sessions`, `orders`, `revenue`, `net_margin`) baselines and the target month are now normalized by the days actually inside `[date_from, date_to]` (`days_in_range`), not full calendar days. `date_to=2026-11-15` no longer flags November (Nov revenue $35,867 now sits inside its 15-day band; it was compared with a 30-day $53,290–$122,856 band). Tests: pure (truncated first/last month, non-flow metrics unaffected) and live (`date_to=2026-11-15` for revenue/orders/sessions/net_margin re-derived from the API points).
  - **S2 spend pro-rating** (`services/bi_queries.py`: `_month_overlap_share`, `get_channel_economics_summary`, `get_campaign_economics_summary`): monthly spend counts `overlap days / days in month` for each month the window touches (channel via `vw_channel_funnel`, campaign via a per-campaign month series). Nov 1–15 and Nov 16–30 each carry 50% of November ($5,257 → $2,628.50 each); whole-month ranges and the full year are unchanged ($56,498). `spend_note` (existing contract field) gains a pro-rating sentence when a window cuts a month (current or previous window under a comparison). Campaign rows only exist where the campaign had sessions in the window (pre-existing), so a campaign with none in one half drops out of that half's total.
  - **S3 verdict threshold** (`services/viz_economics.py::economics_period_verdict`): default threshold = 5% of the previous period's |net contribution per session| (or margin/session when spend is hidden); bootstrap TOST p (`tost_p`) feeds `inference.verdict`, so `no_meaningful_change` is reachable; `verdict.threshold` and the method text carry it, and the card shows "No-change band ±$X per session (5% of the previous period)". A previous value of ~0 gives no threshold (no equivalence test). The small-cell guard now also returns `insufficient_data` for fewer than 5 orders in either period.
  - **S4 text size**: no new text below 13 px in `ChannelEconomicsCard.tsx`, `KpiStrip.tsx` (lines this lane added; pre-existing master text untouched); Plotly annotation fonts in `trendBuilders.ts` raised to 12 px (13 crowds the changepoint labels).
  - **NITs**: `toggleChartFilter` toggles within a multi-select (select when empty, add/remove otherwise) and re-clicking the sole active value pops the undo stack when the prior snapshot is that click's selection (API.md 1a), else clears the key; manual filter edits (date, filter bar, `setFilters`, browser back/forward) clear the undo stack; `ChannelEconomicsCard` takes a `coverage` prop (`economicsCoverage` in `state/coverage.ts`, passed through `DashboardGrid`/`App`) so MoM/QoQ with too little data shows the calm empty state; per-row seeded RNG (`SeedSequence(20261203, spawn_key=(crc32(level:key),))`) so a row's CI is identical in filtered and full views; partial last KPI sparkline point is hollow and named in the title when `date_to` ends mid-month; added brush and re-click/multi-select/manual-edit e2e tests in `frontend/e2e/viz.spec.ts`. The band range reads **Mar–Nov 2026** (9 intervals, `k = 3..6`; the PR body said Apr–Dec).
- Follow-up (unchanged): the Campaign funnel plot's empty area.
- No new dependencies; no changes to `docs/contracts/**` or `backend/app/schemas.py`.
- Verified:
  - Backend: `uv run python -m pytest -q` **1277 passed**, 0 failed, 0 skipped (2 warnings); `ruff check .` and `ruff format --check .` clean (72 files). Frontend: `npm ci`, `npm run lint`, `npm run build`, `VITE_USE_MOCKS=1 npm run build` clean. E2E (lane ports 8021/5191, uncommitted configs deleted): **29 passed** (incl. 3 `viz.spec.ts` additions).
  - `stats-verifier` on S1–S3: **verified** (S1 Nov revenue band re-derived to full precision: [26,645, 61,428] with date_to=2026-11-15, actual $35,867 inside; S2 channel/campaign spend vs independent day arithmetic, max abs diff 0.0 over 7 windows, SQL placeholder count equals params; S3 threshold 0.4093 = 5% of |Oct $8.19|, `tost_p < 0.025` agrees with the CI-inside-threshold rule in 55 of 55 threshold/seed combinations, bootstrap CI [−2.158, 0.323] vs analytic [−2.181, 0.313]). Its notes: (D1) campaign summaries drop spend for campaigns with no sessions in the window (pre-existing INNER JOIN; Nov 16–30 loses 2 of 18 campaigns, $186); (D2) ad spend is fixed, not resampled — now stated in the verdict `method` text; (D3) the 5% threshold is fragile when the previous value is near break-even (only |prev| ≤ 1e-9 is guarded) — left as the orchestrator decided; consider a floor if it bites.

### L-INSIGHTS — 2026-12-08 — Gemini 4 Neon (Antigravity); cross-review fixes 2026-12-09 — Claude Sonnet 5.5
- **Provider switch:** the Gemini agent ran out of quota after the first delivery (PR #36). Claude Sonnet 5.5 took over the same worktree/branch (`lane/L-INSIGHTS-explore`), finished the `origin/master` merge (L-SQL-UI) and addressed the Claude cross-review (section "Cross-review fixes" at the end of this entry).
- Delivered:
  - Backend pure-function services (no FastAPI imports, seeded `SEED = 20261203`, reusing `services/inference.py`, `services/hypothesis.py::bh_fdr`, and `services/comparison.py::resolve_comparison_window`):
    - `backend/app/services/insights_explore.py`: dataset-wide fast analytic scan across all 4 families (`rate_mix`, `segment_diff`, `changepoint`, `association`), single global BH-FDR pass over `n_tests`, small-cell protection (`min_n`, default 30, EB/hierarchical shrinkage `adjusted_estimate`, non-significant after FDR, up to 2 trailing slots preserved in `findings[:max_findings]`), per-finding parameterized `sql: SqlTrace` and runnable `investigate: StatLabPreset`, ranking `significant_after_fdr` first then `|$/month|` or `|effect|`.
    - `backend/app/services/insights_what_changed.py`: strictly window-scoped `comparison_window` brief (`mom`/`qoq`/`custom`) with BH-FDR across window checks, plain-language associational headline, monthly dollar impact, and studio handoffs.
    - `backend/app/services/insights_root_cause.py`: multi-dimension Kitagawa rate-and-mix decomposition (`channel`, `device`, `region`, `tier` on NovaCart; categorical columns with 2–50 values on uploaded CSVs) with Simpson's paradox detection, seeded bootstrap CIs (`inference.rate_mix_breakdown`), sign test, CMH test (binary), and per-segment drivers with small-cell dimming.
    - `backend/app/services/insights_budget.py`: stateless BH-FDR across the session test ledger with `(source, normalized_sql, params)` deduplication, `family_size` / `scan_id` / `scan_p_values` accounting without double-counting, `flipped_by_fdr` detection, and concatenated SQL audit trail.
  - Additive parameterized DuckDB helpers in `backend/app/services/bi_queries.py` (reading `vw_sessions` / semantic views) and `backend/app/services/upload_queries.py`; live router implementations for all 4 routes in `backend/app/routers/insights.py`.
  - Backend tests: `backend/tests/test_insights_engine.py` (NovaCart Explore planted signals + BH-FDR + small-cell + runtime budget + all presets validated & executed live; 20-run seeded null simulation on 5 dims × 4 groups; uploaded CSV Explore + small-cell; What-changed strict `mom`/`qoq`/`custom` window coherence; Root Cause Kitagawa identity + NovaCart Q2→Q3 channel Simpson + continuous + uploaded CSV; Session Budget exact `scipy.stats.false_discovery_control` parity + dedupe + `family_size`/`scan_id`/`scan_p_values` + `flipped_by_fdr` + SQL audit concatenation); removed the 4 live insights routes from `W6_STUB_ENDPOINTS` in `backend/tests/test_schemas.py` (pre-authorized in `W6-COMMON.md`).
  - Frontend UI & session ledger:
    - `frontend/src/state/sessionBudget.ts` (exported via `frontend/src/state/index.ts`): advisory `sessionStorage` ledger with explicit logged **Reset session**, deduplication, Explore `family_size`/`scan_id`/`scan_p_values` logging, and passive `installStatLabSessionRecorder` observer so Stat Lab runs (including `event_impact`) are recorded without touching `StatLab/**` or `api/client.ts`.
    - `frontend/src/components/insights/{ExploreView,WhatChangedBrief,RootCausePanel,SessionBudgetPill,SessionBudgetDrawer,format,index}.tsx`: top-level **Explore** nav tab (`Dashboard · Explore · Stat Lab · Data`, via additive `NavSection` in `frontend/src/state/urlSync.ts`), client-side sort toggle, `event_impact` studio handoff guard (`isStudioHandoffAvailable`, now live with `L-DID` merged), collapsible top-of-dashboard **What changed** brief (auto-collapsed during `?tour`), **Automated Root Cause** waterfall + drivers table, and HeaderBar session budget pill + drawer with one-click **Inspect full SQL audit trail** opening `SqlDrawer`.
    - Additive slots in `frontend/src/App.tsx` and `frontend/src/components/HeaderBar.tsx`.
  - Before/after UI screenshots at 1440px and 1024px in `docs/img/w6-insights-{before-dashboard-1440,after-dashboard-brief-1440,after-explore-1440,after-explore-1024,after-root-cause-1440,after-root-cause-1024,after-session-budget-1440}.png`.
- Verified:
  - Backend: `cd backend && uv run ruff check .` → `All checks passed!`; `uv run ruff format --check .` → clean; `uv run python -m pytest -q` → all green (0 failed, 0 skipped; merged with `L-DID` `e4f554b`).
  - Frontend: `cd frontend && npm ci && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` → clean (0 ESLint errors/warnings; `tsc -b` + production & mock Vite builds green).
  - E2E (uncommitted lane config on ports `8022`/`5192`, removed afterwards): `npx playwright test` → all green (including `event-impact.spec.ts` after `L-DID` merge).
  - Live UI check on `127.0.0.1:8022`/`5192`: What-changed MoM/QoQ + View SQL, Explore scan + sort toggle + small-cell dimming, Root Cause Simpson detection + Plotly waterfall, Session Budget pill + drawer + SQL audit trail + Reset session — 0 console/network errors, 0 horizontal overflow at 1440px and 1024px; all 7 screenshots visually inspected; all lane servers stopped and temporary configs deleted.
- Measured (live seeded NovaCart DB, `SEED = 20261203`):
  - Explore default scan (`2026-Q3 vs 2026-Q2`): `n_tests = 33`, `n_significant = 4` (`SAVE20` adjusted net margin `−$41.41/order` / `−$7.13k/mo`, `q < 0.001`; Paid Social mix shift `−0.9821 pp` / `−$6.64k/mo`, `q < 0.001`; Aug 12 mobile checkout latency step `+168.85 ms` / `+20.61%`, `q < 0.001`; Jan 01 daily sessions step `−21.1/day`, `q = 0.0046`), Q3 wholesale AOV `+$22.54` (`p = 0.0806` → `q = 0.2417`, not significant), `small_cells_suppressed = 1` (`Alumni Pilot`, `n = 18 < 30`, `adjusted_estimate = 14.75%`, `significant_after_fdr = False`), runtime `0.68 s` (< 3 s budget).
  - Null simulation (20 seeded runs, 5 dims × 4 groups): empirical FDR `≤ 0.10`.
  - Root Cause (`converted`, `2026-Q3 vs 2026-Q2`, `channel`): `simpson_detected = True`, `rate_effect = +0.5891 pp`, `mix_effect = −0.9821 pp`, `total_change = −0.3930 pp` (`rate + mix == total` to `< 1e-9` on every dimension), `segments_up = 6/6`, `sign_test_p = 0.03125`, `cmh_p = 0.127`.
  - What-changed (`Nov 2026 vs Oct 2026`, `mom`): all 3 findings strictly scoped to Oct/Nov 2026 (`gross_revenue −7.55%/day`, `net_margin −9.45%/day`, `converted −0.71 pp`, all inconclusive with `q = 0.729`).
- Deviations from brief / new deps: none (no new Python or JS dependencies; `docs/contracts/**` and `backend/app/schemas.py` untouched).
- Open questions / follow-ups:
  - Resolved by the Claude cross-review fixes below; `ui-qa` at 1440/1024 still pending on the PR.
- **Cross-review fixes (Claude Sonnet 5.5, 2026-12-09)**
  - Merge: finished the `origin/master` merge (L-SQL-UI): `W6_STUB_ENDPOINTS` keeps both removals (only `dashboard-channel-economics` is left), BOARD keeps both Handoff Log entries, `HeaderBar.tsx` keeps both the SQL Workbench button and the session-budget pill.
  - BLOCKER 1 (ledger dedupe): the key is now `(source, normalized_sql, params, label, metric)` on both sides (`services/insights_budget.py`, `state/sessionBudget.ts`), so distinct tests sharing one `SqlTrace` (four KPIs, Explore findings, What-changed cards) are no longer merged; only a true re-run collapses.
  - BLOCKER 2 (B4): for scan members `q_session = max(q_session, q_scan)`, where `q_scan` is the BH q inside the scan's own family (`scan_p_values` padded with 1.0 to `family_size`; a member missing from the vector is added in place of a padding slot). Test: p = 0.008 in a 10-test scan has scan q 0.08; two tiny-p tests (pooled q would be 0.032) cannot flip it.
  - BLOCKER 3 (changepoint): `analytic_level_shift` is now a sup-t over every split date at least 30 days from each edge, in the regression `y ~ 1 + trend + day-of-week + step_k` (trend and step fitted jointly, via Frisch–Waugh), with the p-value from 999 seeded (`SEED`) AR(1) simulations of the same scan (phi from the step-fit residuals, `n/(n-p)` scaling + 0.06 allowance), floored at `1/1000`. `p = max(p_cusum, p_hac)` is gone. The effect/CI still come from the HAC OLS step fit (its interval ignores the date search; stated in `verdict.method`). Seeded null rejection at 5% (300 runs, n = 150, `n_sim` 199, `tests/test_insights_calibration.py`): iid 3.3%, AR(0.3) 6.0%, AR(0.6) 5.7%, linear trend 3.3%, trend + AR(0.6) 5.7% (tests assert 1% to 8.5%); a planted central step with a trend is found (≥ 17 of 20) and dated within 3 days.
  - SHOULD 4: each Explore finding shows its scope (`Window: 2026-Q3 vs 2026-Q2` or `Whole date range`); daily-series findings have units (`sessions/day`, `usd/day`, `pp`) and an edge / New-Year caution (the Jan 01 sessions finding: 31 days from the start, holiday); changepoints within 30 days of an edge are no longer scanned.
  - SHOULD 5 (null simulation): `test_explore_null_simulation_controls_family_wise_error` runs 1000 pure-noise tables through the pure service functions (2 categorical dimensions, binary and numeric metrics, a date column, two numeric covariates: all four families), asserts every family ran and the empirical FWER/FDR ≤ 0.07 (measured 4.5%; ~25 s). The EB shrinkage is now computed only when a segment is below `min_n` (3x faster upload scans).
  - SHOULD 6 (recorder): multi-group hypothesis tests use `result.groups` with `family_size` = number of tests and a `scan_id` that includes the group-by and the query; regression p-values come from the treatment term of `adjusted[]` (not the intercept); the headline label now reads `interpretation.executive.headline`.
  - SHOULD 7/8/9: after the BH pass a raw `clear_change` that did not clear becomes `inconclusive` (no "Clear change" beside "Did not clear BH-FDR"; titles no longer embed the state); every verdict's method discloses BH-FDR over `n` tests (independent / positively dependent); Welch / binomial methods say rows are treated as independent (customer clustering ignored; the campaign scan has only aggregated counts) and the all-order AOV method notes wholesale orders can dominate the mean; What-changed ranks FDR-significant, then |$/month|, then evidence level.
  - NITs: dollar figures read "Associated with …/mo"; What-changed ledger rows use source `explore` (not `kpi`); jargon removed (headwind/tailwind, level-shift check, delta-method, CUSUM, the internal "L-DID" tooltip, now "not available for this dataset"); at 1024 px the header keeps its page title (pill reads "N tests · FDR" below xl; dataset select 176 px); Root Cause dimensions of one run are one scan (`scan_id`, `family_size`, `scan_p_values`) so they count once however often the panel re-fetches; new `frontend/e2e/insights.spec.ts` (Explore scan + scope labels + FDR honesty + Event Impact handoff, What-changed MoM/QoQ window, Root Cause Simpson, budget pill + audit trail + reset log).
  - `stats-verifier`: PASS on both changes (independent re-derivation matched split index, sup statistic, phi and p exactly; B4 floor held in 300 random scans). It found that detrending *before* the scan lost power for central steps (0.58 vs 0.97 for a 1-sigma step at day 200 of 365, date often wrong): fixed by the joint regression above (now 0.93, median date error 2 days). It also flagged that a scan member whose p is missing from `scan_p_values` skipped the floor: fixed with a fail-safe. Remaining NITs accepted: the HAC CI is conditional on the selected date (disclosed), the same seed is used for every series, the time axis is observation position.
  - Verified: `uv run python -m pytest -q` PASS_BACKEND; `ruff check` and `ruff format --check` clean; `npm ci`, lint, `npm run build` and `VITE_USE_MOCKS=1 npm run build` clean; e2e PASS_E2E.
