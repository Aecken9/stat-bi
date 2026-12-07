# Statistics audit: consolidated findings and refinement plan

**Date:** 2026-12-07 · **Sources:** the user's review (2026-12-07), `Statistical Audit 1` and `Statistical Audit 2` (repo root).
This document replaces the planned L-STATS-AUDIT lane (DESIGN.md §6.2 Phase 1). Each finding has a verdict:
**keep**, **reframe** (different estimand or display), **remove**, **fix** (wrong method) or **add**. The lane that
owns each change is in brackets. The lanes are defined in §8.

The two audits agree on every major point, and both confirm that the arithmetic is correct. The problems are in
framing, test choice and explanation. **Rule for every lane: fix the claims before adding features.** A wrong verdict
damages trust more than a missing chart.

---

## 1. Facts checked in the code and data (answers to the audits' open questions)

| Question | Answer |
|---|---|
| Is conversion per session or per user? Can a session have more than one order? | Per session. At most one order per session (checked: max 1). |
| Can sessions be clustered by user? | Partly. 36,045 of 59,000 sessions (61%) carry a `customer_id` (4,478 customers). The other 39% are anonymous. Cluster-robust SEs treat each anonymous session as its own cluster. |
| Which attribution model drives "acquisition channel"? | Session source (the channel and campaign stamped on the session, last touch at session level). Print it on the cards. |
| How does auto-selection choose a continuous test? | It runs a skewness and Shapiro-Wilk pretest, then picks Welch or Mann-Whitney (`hypothesis._select_test`). Both audits flag conditional selection. **Fix** in §4.1. |
| Is there cost data? | Yes: `dim_campaigns.monthly_spend`, and `vw_channel_funnel.spend` per channel and month. Cost per order and ROAS are possible (§7). |
| Is wholesale identifiable by rule? | Yes: `dim_customers.is_wholesale` (exactly the 6 whale-order accounts). |
| How much history is there? | 12 months (Dec 2025 – Nov 2026). Year-over-year baselines and annual seasonality are **not** possible. The UI says so instead of pretending. |

## 2. The user's questions, answered

**"Why do sessions, conversion, revenue, AOV and net margin carry confidence intervals?"**
Each interval was meant to describe the *underlying process* ("what rate is the business running at?"), not the
month's booked number. Every session and every dollar of November was observed, so November's revenue has no sampling
uncertainty. The rationale holds only for rates (conversion, AOV), and even there the right interval is on the
**change**, because the change is the decision quantity. For totals the implementation is also weak: sessions use a
Poisson interval that ignores day-of-week swings, and revenue uses a daily-mean t-interval × days that assumes
independent days. **Verdict: remove level intervals from the tiles.**
- Flow metrics (sessions, orders, revenue, net profit) are compared **per day**, with an interval on the change.
- Rates (conversion, AOV) show an interval on the change.
- "Is this month unusual?" moves to an **expected range** band from the trailing months (§3).

**"EB shrinkage and Kitagawa decomposition are lost on me."**
They are the right tools, but they were named instead of explained.
- *Empirical-Bayes shrinkage* means a campaign with 18 sessions gets its rate pulled toward the typical rate, because
  18 sessions can't support a 22% claim on their own. UI name: **"small-sample adjusted rate"**.
- *Kitagawa decomposition* means splitting a change in the overall rate into "channels got better or worse" (rate) and
  "traffic moved to different channels" (mix). UI name: **"rate vs mix breakdown"**, drawn as a waterfall.

The technical names stay in Statistical Details and the glossary.

**"I struggle to draw useful conclusions from the Stat Lab."**
Two causes. Some tests answer a different question than they claim (period comparisons labelled A/B, a causal
reading of an associational model, observed power). And no module finds things for you: every analysis needs the
user to know where to look. §4 fixes the claims. §6 adds an *Explore* mode that scans a dataset (NovaCart or any
upload) for changes, drivers and segment differences, ranked by size and evidence and controlled for false
discoveries.

## 3. Dashboard: KPI tiles and cards

| # | Finding | Verdict | Change | Lane |
|---|---|---|---|---|
| D1 | Non-significant results get a "Noise" badge (Nov revenue −10.5% labelled noise) | **fix (critical)** | Three-state verdict: **Clear change** (CI excludes 0) · **Inconclusive** (CI spans 0 and a meaningful effect) · **No meaningful change** (CI inside ±threshold; TOST). The user sets the threshold ("smallest change worth acting on") per metric, with defaults: conversion 0.5 pp, per-day flows 5%, AOV $5. | L-KPI (logic in L-STATS-CORE) |
| D2 | Calendar-length confounding: Oct has 31 days, Nov 30; the tile shows −3.0% sessions while its test compares daily rates | **fix** | Flow KPIs show the per-day change as the headline, with the total beside it ("−3.0% total · +0.2% per day"). The delta and the test use the same basis. | L-KPI |
| D3 | Level CIs on census totals; a CI on the level next to a p-value on the change | **remove / reframe** | No level CI on tiles. One interval, on the change. Tooltip: what an interval on census data means. Expected-range band from the trailing months on the trend charts. | L-KPI |
| D4 | Conversion intervals assume independent sessions | **fix** | Cluster-robust (delta-method) SE by `customer_id`; anonymous sessions are singleton clusters. Uploads: an optional id column can serve as the cluster. | L-STATS-CORE → L-KPI, L-LAB-TESTS |
| D5 | KPIs tested independently though revenue = days × sessions/day × conversion × AOV | **add** | **Revenue bridge** (log decomposition into calendar, traffic per day, conversion and AOV, with bootstrap CIs) as a waterfall card beside the KPIs. | L-KPI |
| D6 | Revenue p = 0.31 equals conversion p = 0.31 | **verify** | Confirm that each tile runs its own test; add a regression test. | L-KPI |
| D7 | "Net margin" in dollars | **reframe** | Rename to **Net profit** ($). Margin % is a separate figure if shown. | L-KPI |
| D8 | AOV mean distorted by 6 wholesale orders; median useful | **reframe** | AOV tile: retail mean (wholesale split out by `is_wholesale`) with the median beside it. Never a trimmed mean as revenue. | L-KPI |
| D9 | Simpson card: separate Q2/Q3 CIs; "every channel improved" stated as certain; red/green bars | **reframe** | Rate vs mix **waterfall** with bootstrap CIs on both effects. Per-channel **change** dot plot with CIs against a zero line. Sign test (6/6 up, p ≈ 0.03) and a Cochran-Mantel-Haenszel test for the stratified rate change. Blue/orange palette. | L-LENS-CARDS |
| D10 | Campaign shrinkage toward one global mean; nearly zero between-campaign variance; sorted by raw rate | **fix** | Shrink **within channel** (hierarchical), report τ with its uncertainty, show credible intervals, sort by the adjusted rate in the Lens, add rank intervals ("rank 1–16"). Rank by revenue per session as well as conversion. Funnel plot as the default view. | L-LENS-CARDS |
| D11 | Aug 12 latency changepoint annotated on the monthly conversion chart | **reframe** | Label it "related event (mobile checkout latency)". No causal wording until the Event Impact studio (§6) measures it. | L-LENS-CARDS |
| D12 | Dual axis (sessions bars behind a conversion line) | **reframe** | Two stacked panels sharing an x-axis. | L-LENS-CARDS |
| D13 | Order value card's "Exclude top 1%" toggle deletes 14–19 legitimate retail orders | **replace** | Segment toggle: **All · Retail · Wholesale**. | L-LAB-DIST |
| D14 | Mixed time windows (tiles MoM, channels Q2→Q3, campaigns full year) | **fix** | Print the comparison window on every card in the same place ("Nov vs Oct · per day"). A global comparison mode (MoM / QoQ / custom) comes in W6. | L-KPI (tiles), L-LENS-CARDS (cards), L-VIZ (global mode) |
| D15 | Chip clutter: 2–4 coloured pills per card | **reframe** | One verdict pill per card plus "n more findings". A collapsible **What changed** brief at the top in W6. | L-LENS-CARDS, L-INSIGHTS |
| D16 | Causal verbs on associational findings | **add** | Language policy: associational verbs ("coincided with", "is associated with") unless the design supports more. An evidence badge on each insight: Randomized · Quasi-experimental · Adjusted association · Descriptive. | L-EXPLAIN (component and policy), all lanes (wording) |

## 4. Stat Lab

### 4.1 Hypothesis & A/B [L-LAB-TESTS]
- **Remove observed power** (both audits, critical). It is a one-to-one function of p (Hoenig & Heisey 2001). Keep the
  MDE in plain words ("at this volume a monthly comparison can reliably detect changes of 1.9 pp, about 15%"), and add
  **power at a target effect** with the n needed for 80%.
- **Time periods are not A/B arms.** When the grouping is a date part, label the comparison "Before/after (not
  randomized)" and replace the rationale "two independent groups". The A/B wording is kept for real assignment columns.
- **Stop pretest-driven test selection.** For continuous outcomes: Welch on the mean with a BCa bootstrap CI (heavy-tail
  aware), plus a quantile (median) difference when the median is the question. Mann-Whitney is offered explicitly
  and described as testing whether one group tends to be larger. It does not compare medians.
- **Make p and CI agree:** a Newcombe score CI with the score test for proportions, and a bootstrap or permutation pair
  for means.
- **Replace Cohen's h / d benchmarks** with dollar impact per month and its CI (kept in Statistical Details).
- **TOST and the three-state verdict** (as D1), with the user's threshold.
- **Clustering** by customer where an id exists (D4).
- SRM check when an assignment column is detected (W6 Experimentation, §7).

### 4.2 Driver & Confounding [L-LAB-DRIVER]
- **Wording:** "adjusted association", never "the effect of". Drop "Use the adjusted estimate" as advice; keep
  "run a randomized holdout" as the way to settle it.
- **Implausible size:** −$41.41 per order exceeds a 20% code's face value (about $26). Investigate before any UI work:
  wholesale leverage (wholesale is not a control), a promo × tier interaction, or the generator. Then add a
  plausibility bound and an influence check (Cook's distance), and refit without wholesale and with a robust (Huber)
  regression as a sensitivity row. Report the finding in the handoff; a generator change needs a CCR (trap T3 acceptance).
- **Post-treatment conditioning:** the outcome is margin per *order*, so only buyers are modelled. Offer margin per
  exposed customer (zeros included) as an alternative outcome where the data allows, and say which one is shown.
- **Bad controls:** warn when a chosen control can be moved by the treatment (a mediator or collider). Use a simple
  declared role per column: before treatment / after treatment.
- **Diagnostics:** E-value for unmeasured confounding; VIF on the treatment as an overlap warning; generalized VIF for
  factors; rows dropped for missing values reported; customer-clustered SEs; R² moved out of the headline.
- **Display:** standardized coefficients toggle (per 2 SD, Gelman) so `tenure_days` is not pinned at 0; Cook's-distance
  plot; covariate balance (love plot) for the treatment.
- Later (W6+): propensity weighting / AIPW, Promo × Tier heterogeneous effects.

### 4.3 Time Series [L-LAB-TS]
- STL smears the Aug 12 step backward. Fit an explicit **level-shift intervention** for the detected changepoint, and show
  the decomposition with the step removed.
- CUSUM p ignores autocorrelation. Use a **block-bootstrap** p, print the floor honestly ("p < 0.001, 999 resamples"),
  and add a variance-change test.
- **Tail latency:** offer p75 / p95 alongside the daily mean (additive `sql/` view column).
- **Forecast:** no annual or holiday seasonality is possible with 12 months of data, so state that on the chart.
  Fit ETS on the post-break segment only, and show **rolling-origin backtest coverage** for the 80% and 95% intervals.
- Tailored recommendation text per metric (no "pricing" for latency).
- Remove the duplicated device filter; show it as a linked global-filter chip.

### 4.4 Distribution [L-LAB-DIST]
- **Wholesale is a segment, not an outlier.** Add an All / Retail / Wholesale segment control, and use it for the Order value card (D13).
- **Fences on skewed money:** the medcouple-adjusted boxplot (or fences on log values) instead of 1.5×IQR, so that 533
  normal orders are not flagged.
- **Q-Q plot:** never clip silently. Add a log-normal Q-Q (log values against normal quantiles) as the default for
  positive money, and annotate any clipped points.
- **Trimming:** top-tail-only sensitivity, labelled "robustness check", not an alternative answer. Add revenue
  concentration ("top 0.1% of orders = X% of revenue") and a Lorenz curve.
- Skewness and kurtosis: 3 significant figures, labelled "driven by a few orders" when a handful of rows dominate.

## 5. Explanation and plain language (user: "lost on non-technical users"; loves the setup and assumptions checklist) [L-EXPLAIN]
- **Glossary and `Term` popovers:** every technical term in the UI (p-value, CI, MDE, power, TOST, Wilson, BH-FDR,
  shrinkage, rate vs mix, VIF, Cook's distance, STL, CUSUM, changepoint, confounder, driver, mediator…) gets a
  "What does this mean?" popover: one plain sentence, why it matters here, and a NovaCart example.
- **Concept cards in the Stat Lab:** "What does a hypothesis test do?", "Driver vs confounder", "What is a
  changepoint?", "Why the median?". They open from a ⓘ next to each module title and each input.
- **One uncertainty vocabulary everywhere:** Clear change / Inconclusive / No meaningful change, each with a
  one-sentence hover. Always show pp and % together ("−0.71 pp (−5.5%)").
- **Verdict-first cards:** one plain sentence, then the chart, then the statistics on demand. The Stat Lab already
  does this with its Executive Summary / Statistical Details tabs.
- **Semantic colour system** (colourblind-safe). Red and green show direction only. Certainty is shown by fill: solid for a
  clear change, outlined for inconclusive, grey for no meaningful change. Fixed roles: slate = raw / unadjusted,
  indigo = adjusted / model, amber = caution, plus a blue/orange diverging pair.
- **Number formatting:** 3 significant figures on tiles and cards; full precision in Statistical Details.
- **Keep the assumptions checklist.** The user loves it. Extend it into the unified pre-flight gate (independence /
  clustering, sample size, outliers and leverage, overlap, autocorrelation) on every studio.

## 6. Making the Stat Lab the core: finding insights (W6)
- **Explore mode** [L-INSIGHTS]: on any dataset, scan every dimension for (a) rate and mix changes between two
  periods, (b) segment differences, (c) changepoints in each metric, and (d) the strongest associations. Rank the
  findings by size and evidence, apply BH-FDR across the scan, and give each finding a one-click "open in studio" handoff.
- **What changed brief** [L-INSIGHTS]: the top 3 findings for the current period, at the top of the dashboard, ranked by
  dollar impact and evidence level.
- **Automated root cause** [L-INSIGHTS]: rate and mix decomposition across every dimension, generalizing the Simpson feature.
- **Event Impact studio (5th module)** [L-DID]: difference-in-differences for a dated event, with a treated and a control segment.
  First case: the Aug 12 mobile latency step against desktop. It includes an event-study plot (the pre-trend check),
  week-clustered SEs, and revenue at stake per month.
- **Session multiplicity budget** [L-INSIGHTS]: count the tests run this session, show BH-adjusted results ("7 tests
  this session; FDR-adjusted"), and log every test to the SQL audit trail. Small-cell protection: grey out slices below
  a minimum n and show adjusted estimates.

## 7. Visualizations, SQL and later items
- **Core charts** [L-VIZ, W6]: monthly trend for revenue, orders, AOV and sessions (metric picker), KPI sparklines,
  small multiples by device or region, and the expected-range band. **Select within a graph**: brushing a date range or
  clicking a bar or segment sets the global filters (cross-filtering), with an undo chip. A fluid full-width grid,
  13 px minimum text, and a sticky filter bar.
- **Channel economics** [L-VIZ]: cost per order, ROAS and margin per session by channel and campaign, with CIs. This answers
  whether the Paid Social growth paid off.
- **SQL Workbench** [L-SQL-API, L-SQL-UI, W6]: unchanged from DESIGN.md §6.1.
- **Validation harness** [L-VALIDATE, W7]: simulate datasets with known truth for every module and check false-positive
  rates (4–6% at α = 0.05), CI coverage (93–97%), power curves, clustering, heavy tails, the Simpson and changepoint
  detectors, confounding recovery, and forecast coverage, in CI. Publish the results as a "Methods validation" page.
- **Later, not scheduled:** an Experimentation studio (SRM, CUPED, sequential tests), a Bayesian view
  (P(change > threshold), expected loss), cohorts, retention and LTV with right-censoring, a data-quality layer
  (freshness, duplicates, bots, tracking breaks), and returns.

## 8. Lanes and sequencing

| Wave | Lane | Provider | Owns (summary) | Depends on |
|---|---|---|---|---|
| **W5a** | L-CONTRACT-W5 | Claude | `docs/contracts/API.md` (Wave 5 pins), `backend/app/schemas.py`, `backend/tests/test_schemas.py`, `frontend/src/mocks/**`, `frontend/src/api/types.ts` (regenerated) | — |
| W5a | L-STATS-CORE | Claude | new `backend/app/services/inference.py` + `backend/tests/test_stats_inference.py` (three-state verdict + TOST, Newcombe score CI, cluster-robust ratio SE, BCa bootstrap, power at target, dollar impact, E-value, medcouple fences, block bootstrap) | — |
| W5a | L-EXPLAIN | Gemini | `frontend/src/components/explain/**`, `frontend/src/explain/**` (glossary), `frontend/src/theme.ts` (semantic colours) | — |
| **W5b** | L-KPI | Claude | `routers/kpis.py`, the revenue bridge (backend + card), `KpiStrip.tsx` | W5a |
| W5b | L-LAB-TESTS | Gemini | `services/hypothesis.py`, the hypothesis parts of `routers/statlab.py`, `StatLab/Hypothesis*` | W5a |
| W5b | L-LAB-DRIVER | Claude | `services/modeling.py`, the regression parts of `routers/statlab.py`, `StatLab/Regression*` | W5a |
| W5b | L-LAB-DIST | Gemini | `services/distributions.py`, the distribution parts of `routers/statlab.py`, `StatLab/Distribution*`, the Order value card | W5a |
| W5b | L-LAB-TS | Gemini | `services/timeseries.py`, the time-series parts of `routers/statlab.py`, `StatLab/TimeSeries*`, an additive latency-percentile view in `sql/` | W5a |
| W5b | L-LENS-CARDS | Claude | `services/blindspots.py`, `routers/charts.py`, `components/lens/**`, `charts/**` (except the Order value card) | W5a |
| **W6** | L-VIZ · L-INSIGHTS · L-DID · L-SQL-API · L-SQL-UI | mixed | §6, §7 | W5 |
| **W7** | L-VALIDATE · E2E · README · ui-qa · accessibility | mixed | §7 | W6 |

Shared files in W5b (`routers/statlab.py`, `services/interpret.py`, `App.tsx`) take **additive** edits only, inside each
lane's own functions. The orchestrator resolves rebase conflicts. The default-filter story numbers in DATA_SPEC (the
traps) must not change unless a CCR is approved.

## 9. Decisions for the user
1. **Default view.** Audit 1 suggests keeping Traditional only as a teaching toggle ("what a normal dashboard would
   tell you") and opening in the Statistical Lens. Today Traditional is the default.
2. **Threshold defaults** (D1): conversion 0.5 pp, per-day flows 5%, AOV $5. These are adjustable in the UI.
3. **Data generator.** If L-LAB-DRIVER finds that the −$41 promo estimate comes from the generator, changing the data
   needs a CCR and the user's approval, because the planted-trap numbers would move.
