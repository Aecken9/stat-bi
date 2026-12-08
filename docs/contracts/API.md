# API contract — FastAPI ⇄ React

**Owner:** orchestrator. In Wave 0 this file is turned into Pydantic models in
`backend/app/schemas.py`, and `frontend/src/api/types.ts` is generated from `/openapi.json`
(`npm run gen:types`). After that, **`schemas.py` is the source of truth** and this file is the human summary.
Frontend lanes build against JSON fixtures in `frontend/src/mocks/` that match these shapes exactly,
so they never wait on the backend.

## Mock fixture file names
`frontend/src/mocks/<name>.json`, one per endpoint. `<name>` is the path without `/api/`, with path
parameters filled in, the query string dropped, and `/` replaced by `-`. Each file holds the response body.

`health`, `datasets`, `datasets-upload`, `dashboard-filter-options`, `dashboard-kpis`,
`dashboard-chart-trend`, `dashboard-chart-channel`, `dashboard-chart-campaigns`, `dashboard-chart-aov`,
`dashboard-chart-revenue_bridge` (CCR #16, 2026-12-08),
`dashboard-blindspots`, `statlab-hypothesis`, `statlab-regression`, `statlab-timeseries`,
`statlab-distribution`, `datasets-upload_7f3a9c-overview`, `statlab-options-novacart`,
`statlab-options-upload_7f3a9c`

There is no per-lens variant: fixtures include the statistical-lens fields (`lens`, `lens_overlay`).

## Shared types
```ts
type Filters = {
  dataset: string;                 // "novacart" | uploaded dataset id
  date_from?: string; date_to?: string;   // ISO dates
  channels?: string[]; regions?: string[]; devices?: string[]; tiers?: string[];
};
type Lens = "traditional" | "statistical";
type SqlTrace = { label: string; sql: string; params: unknown[] }[];   // feeds the SQL Inspector
type Badge = "signal" | "noise" | "warning";

type BlindspotKind = "phantom_crisis" | "simpson" | "small_sample" | "whale_skew" | "confounding" | "changepoint" | "multiple_testing";
type StatLabModule = "hypothesis" | "regression" | "timeseries" | "distribution";
type StatLabPreset = { module: StatLabModule; params: Record<string, unknown>; filters: Filters };

type Blindspot = {
  id: string; kind: BlindspotKind; severity: "info" | "warn" | "critical";
  target: "kpi" | "trend" | "channel" | "campaigns" | "aov";   // which card shows the badge
  title: string; summary: string;               // plain English
  evidence: Record<string, number | string>;    // e.g. { p_value: 0.31, z: -1.02 }
  investigate: StatLabPreset;                   // drives the "Investigate in Stat Lab →" button
};

type Interpretation = {
  executive: { headline: string; takeaway: string; action: string };
  details: { test: string; statistics: Record<string, number>; assumptions: { name: string; passed: boolean; note: string }[]; notes: string };
};
```

## Endpoints
| Method & path | Body / query | Response |
|---|---|---|
| `GET /api/health` | | `{ status: "ok", dataset_version: string }` |
| `GET /api/datasets` | | `{ id, name, source: "builtin"\|"upload", row_counts: Record<string, number> }[]` |
| `POST /api/datasets/upload` | multipart `file` (CSV ≤ 50 MB) | `{ dataset_id, table, columns: { name, dtype, role: "numeric"\|"date"\|"categorical"\|"id", n_missing, n_unique }[] }` |
| `GET /api/dashboard/filter-options?dataset=` | | `{ channels, regions, devices, tiers, date_min, date_max }` |
| `POST /api/dashboard/kpis` | `{ filters, lens }` | `{ kpis: Kpi[], sql: SqlTrace }` |
| `POST /api/dashboard/chart/{chart_id}` | `{ filters, lens, options? }`; `chart_id ∈ trend\|channel\|campaigns\|aov` | `{ chart_id, data: ChartData, lens_overlay?: LensOverlay, sql: SqlTrace }` |
| `POST /api/dashboard/blindspots` | `{ filters }` | `{ blindspots: Blindspot[], sql: SqlTrace }` |
| `POST /api/statlab/hypothesis` | `{ filters, metric, group_by, groups?: [string,string], alpha?: 0.05 }` | `{ result: HypothesisResult, interpretation, charts, sql }` |
| `POST /api/statlab/regression` | `{ filters, outcome, predictors, controls, family: "ols"\|"logit" }` | `{ naive: Coef[], adjusted: Coef[], fit: { r2?, auc?, n }, vif: {term, vif}[], interpretation, charts, sql }` |
| `POST /api/statlab/timeseries` | `{ filters, metric, freq: "D"\|"W", horizon: 30 }` | `{ stl: {date, observed, trend, seasonal, resid}[], changepoints: {date, magnitude, p_value}[], forecast: {date, mean, lo80, hi80, lo95, hi95}[], interpretation, sql }` |
| `POST /api/statlab/distribution` | `{ filters, metric, trim_pct: 0..5 }` | `{ summary: {mean, median, trimmed_mean, skew, kurtosis, n}, histogram, kde, qq, outliers: {id, value}[], sensitivity: {trim_pct, mean}[], interpretation, sql }` |

```ts
type Kpi = { id: "sessions"|"conversion"|"revenue"|"aov"|"net_margin"; label: string; value: number; unit: "count"|"pct"|"usd";
  previous: number; delta_pct: number;
  lens?: { ci_low: number; ci_high: number; median?: number; p_value: number; badge: Badge } };
type Coef = { term: string; estimate: number; ci_low: number; ci_high: number; p_value: number };
```
`ChartData`, `LensOverlay`, `HypothesisResult`, and `charts` are left open on purpose (`Record<string, unknown>`)
in v1. The Wave 2 lanes pin them down via Contract Change Requests once the real shapes exist.

## Errors
`{ error: { code: string, message: string } }` with HTTP 4xx/5xx. `code` values: `bad_filter`,
`dataset_not_found`, `insufficient_data` (e.g. n < 30 for a test), `upload_invalid`.

## v1 conventions (clarifications added with `schemas.py`)
- **Percent values are in percent:** `12.0` means 12%. This covers `unit: "pct"` values, their
  `previous` and CI bounds, every `*_pct` field, and `trim_pct`. `*_pp` fields are percentage points.
  `delta_pct` is the *relative* change from `previous`. `alpha`, `p_value` and `q_value` are 0–1.
- **Bounds (enforced):** `trim_pct` 0–5 (required); `alpha` strictly between 0 and 1, default 0.05;
  `horizon` 1–365 periods, default 30; p-values 0–1; `predictors` non-empty. Unknown keys are rejected.
- **Optional fields** that are absent may also arrive as `null`.
- **Request validation failures** return HTTP 422 with the error shape above: `upload_invalid` on the
  upload route, otherwise `bad_filter`.
- **Changepoints:** `date` is the first day of the new level; `magnitude` is the signed level shift
  (after − before) in the metric's own units (ms for `checkout_latency_ms`).
- **SQL traces in fixtures are illustrative.** They use the DATA_SPEC view names, but their column
  names are not a contract.

## Fixture shapes for the open types (informative, not enforced)
What the v1 fixtures contain, so frontend lanes have something concrete to render. The fixture files
are the detail; Wave 2 lanes may change any of this through a Contract Change Request.

Totals agree across the KPI, trend, channel, AOV and dataset fixtures. **Campaign rows don't add up
to them:** they are a smaller sample of attributed sessions and orders, so don't cross-total them
with the channel fixture.

| Fixture | `data` / `result` | `lens_overlay` / `charts` / other open fields |
|---|---|---|
| `dashboard-chart-trend` | `{ granularity, points: {period, sessions, orders, conversion_pct, revenue, aov}[] }` | `{ conversion_ci: {period, ci_low, ci_high}[], changepoints: {metric, device, date, magnitude, p_value}[] }` |
| `dashboard-chart-channel` | `{ periods, rows: {channel, q2, q3}[], overall: {q2, q3} }`; each quarter is `{sessions, orders, conversion_pct, spend}` | `{ simpson_detected, kitagawa: {total_change_pp, rate_effect_pp, mix_effect_pp}, channels: {channel, q2_share_pct, q3_share_pct, q2_ci_pct, q3_ci_pct, rate_effect_pp, mix_effect_pp}[] }` |
| `dashboard-chart-campaigns` | `{ rows: {campaign_id, campaign_name, channel, start_date, end_date, sessions, orders, conversion_pct, spend, revenue, roi}[] }`; `roi` is a ratio, `(revenue − spend) / spend` | `{ pooled_rate_pct, prior: {alpha, beta}, fdr_q, n_significant, rows: {campaign_id, ci_low, ci_high, shrunk_pct, raw_rank, shrunk_rank, p_value, q_value, significant}[], funnel: {n, lo95_pct, hi95_pct, lo998_pct, hi998_pct} }` |
| `dashboard-chart-aov` | `{ quarters: {period, orders, revenue, mean_order_value, median_order_value}[], promo: {group, customers, orders, mean_ltv, mean_net_margin}[] }` | `{ distributions: {period, skew, mean_excl_top1pct, values}[], wholesale_values, promo_adjusted: Coef }` |
| `statlab-hypothesis` | `{ test, reason, groups: {name, n, successes, rate_pct, ci_low, ci_high}[], diff_pp, relative_lift_pct, ci_low, ci_high, z, p_value, alpha, significant, cohens_h, power, mde_pp }`; differences are second group minus first, `ci_low`/`ci_high` of `diff_pp` in points | `charts: { group_rates, bootstrap_diff_pp: {bin_edges, counts} }` |
| `statlab-regression` | | `charts: { promo_share_pct_by_tier, residuals: {fitted, resid} }` |
| `statlab-distribution` | | `histogram: {bin_edges, counts}` (last bin is an overflow bin above the 99th percentile), `kde: {x, density}`, `qq: {theoretical, sample}`. `trimmed_mean` and `sensitivity[].mean` cut `trim_pct` from **each** tail; `outliers` are above the upper 1.5 × IQR fence |

## Wave 2 pins (orchestrator, 2026-12-04)
These make the v1 open types concrete enough for the real API and the frontend to meet without waiting
on each other. Changes go through a Contract Change Request in BOARD.md as before.

### 1. Fixture shapes are binding
For `novacart`, every real response carries **every key of its fixture**, at the same nesting, with the
same JSON type (number, string, boolean, array, object, or null where the fixture has null). Extra keys
are allowed. Array lengths and values differ with the data. L-API tests check this key-by-key against
`frontend/src/mocks/*.json`. The frontend may rely on any fixture key.
Exception: `statlab-hypothesis` for continuous metrics and for multi-group requests (sections 3 and 4).
Also nullable: campaign `roi` (see spend scope below).

### 2. Dashboard semantics
- **Lens:** with `lens: "traditional"`, `kpi.lens` and `lens_overlay` are omitted; with `"statistical"` they are present.
- **KPI period:** "latest" is the last full calendar month inside the filtered date range; "previous" is
  the month before it. Default filters ⇒ 2026-11 vs 2026-10. Fewer than two months in range ⇒ `insufficient_data`.
- **KPI badge:** `signal` when the latest-vs-previous test has p < 0.05, else `noise`; `warning` is for
  a KPI whose n is too small to test (`p_value` then 1.0).
- **Filters:** omitted or empty lists mean "all". Unknown filter values are not errors; they just match
  nothing. `date_from > date_to` ⇒ `bad_filter`. Dates filter the session date (an order shares its session's date).
- **`options`** on chart requests is ignored in v1. The "Exclude top 1%" toggle and the Top 10 / All 18
  toggle are client-side, from data already in the response.
- **Spend scope:** campaign spend can only be attributed by date and channel. `spend` follows the date and
  channel filters only; with any region, device or tier filter it stays the channel's full spend, and campaign
  `roi` is `null` (revenue is filtered, spend is not, so a ratio would mislead). Spend is month-granular, as in DATA_SPEC.
- **Channel and AOV charts with other date ranges:** they compare the last two full quarters inside the date
  range (default Q2 vs Q3 2026); fewer than two full quarters ⇒ `insufficient_data`.
- **Datasets in Wave 2:** only `novacart` is served; any other id ⇒ `dataset_not_found` (404). Uploads arrive in Wave 3 (L-CSV).
- **Blindspots:** computed for the request's filters; a blindspot appears only when its condition holds
  on that data. With default filters all 7 kinds appear.

### 3. Stat Lab vocabulary (`novacart`)
Unknown values ⇒ HTTP 400 `bad_filter`. Too little data ⇒ HTTP 422 `insufficient_data`.

| Module | Field | Allowed values |
|---|---|---|
| hypothesis | `metric` | `converted` (per session, binary) · `checkout_latency_ms` (per session) · `gross_revenue`, `net_margin` (per order) |
| hypothesis | `group_by` | `month` (`"2026-10"`) · `quarter` (`"2026-Q3"`) · `channel` · `region` · `device` · `tier` · `promo` (`"SAVE20"` / `"none"`; per-order metrics only, else `bad_filter`) · `campaign_name` |
| regression | `outcome` | `net_margin`, `gross_revenue` (per order, `family: "ols"`) · `converted` (per session, `family: "logit"`) |
| regression | `predictors`, `controls` | `promo`, `tenure_days`, `tier`, `channel`, `device`, `region`, `is_wholesale` (per-order outcomes only for `promo` and `is_wholesale`) |
| timeseries | `metric` | `sessions`, `orders`, `conversion_pct`, `revenue`, `net_margin`, `aov`, `checkout_latency_ms` (use `filters.devices` to pick mobile) |
| distribution | `metric` | `gross_revenue`, `net_margin`, `checkout_latency_ms` |

Categorical predictors are dummy-coded with the most frequent level as reference; a `Coef.term` reads
`tier[VIP]`, `promo` (SAVE20 = 1) and so on. A wrong `family` for the outcome ⇒ `bad_filter`.

### 4. Hypothesis `result` shapes
- **Two groups, binary metric:** the fixture shape (`two_proportion_z`).
- **Two groups, continuous metric** (`welch_t` or `mann_whitney_u`): `{ test, reason, estimand, groups:
  {name, n, mean, median, sd, ci_low, ci_high}[], diff, relative_lift_pct, ci_low, ci_high, t | u, df,
  p_value, alpha, significant, cohens_d | rank_biserial, power, mde, mde_units }`; `diff` is in metric
  units (second group minus first). `charts` is `{ group_summaries, bootstrap_diff: {bin_edges, counts} }`.
  Any of `relative_lift_pct`, the statistic, `df`, `p_value`, the effect size, `power`, `mde` may be null.
  This is exactly `ComparisonResult.as_api_result()` / `as_api_charts()` in `services/hypothesis.py`.
- **`groups` omitted** (requires a binary metric; otherwise `bad_filter`): each group against the pooled
  rate of all groups, BH-FDR at `alpha`: `{ test: "bh_fdr_vs_pooled", reason, pooled_rate_pct, alpha,
  n_significant, groups: {name, n, successes, rate_pct, ci_low, ci_high, shrunk_pct, p_value, q_value,
  significant}[] }`, groups sorted by `rate_pct` descending; `shrunk_pct` is the beta-binomial EB estimate
  (`services/modeling.py`). `charts` is `{ funnel: {n, lo95_pct, hi95_pct, lo998_pct, hi998_pct} }`
  (same as the campaigns `lens_overlay.funnel`).

### 5. Additions from L-API (CCR #6, #7, 2026-12-04)
- Two-group binary `power` and `mde_pp` may be null (sparse cells fall back to Fisher's exact test).
- `interpretation.details.statistics` is a free-form map; its keys depend on the request (for example `auc` instead of `r2` for logit fits, `shift_ms` only when a latency shift is found). The frontend shows whatever keys arrive.
- **Lens on small cohorts:** when a chart's lens overlay can't be computed (campaigns: fewer than two campaigns; AOV: fewer than 3 orders in a quarter, or no promo comparison), the response still carries `data` and simply omits `lens_overlay`. It is not an error; Traditional data must never disappear when the lens is switched on.
- KPI `delta_pct` with a zero previous value: deferred (stays 0 for now; tracked for Wave 3/4).

## Wave 3 pins (orchestrator, 2026-12-04): BYO CSV
Models are in `schemas.py` (`DatasetOverview*`, `StatLabOptionsResponse`); the routes are stubs answering
from fixtures until L-CSV-API replaces them.

### 1. Upload
`POST /api/datasets/upload`, multipart `file`, UTF-8 CSV with a header row, at most 50 MB (larger ⇒ HTTP 413
`upload_invalid`; unreadable, empty or binary ⇒ 400 `upload_invalid`, message never echoes server paths).
The server picks `dataset_id` (`upload_` + 6 hex chars) and `table` (the file stem, lower-cased, non
`[a-z0-9_]` characters replaced by `_`, prefixed `t_` if it starts with a digit). Column `role`: `id` (no nulls,
all values distinct, and the name is an id name: `id`, or ending in `_id`, `-id`, ` id` (any case), or `Id`/`ID`
right after a lower-case letter, as in `orderId` or `CustomerID`; see pin 4e), `date` (DuckDB detects DATE/TIMESTAMP), `numeric`, else
`categorical`. Uploads then appear in `GET /api/datasets` with `source: "upload"` and `name` = the original file name.

### 2. Overview: `POST /api/datasets/{dataset_id}/overview` with `{ lens }`
The dashboard view for an uploaded dataset (the NovaCart dashboard endpoints answer `bad_filter` for uploads).
One card per non-id column in file order: numeric (summary + histogram, 10–30 bins), categorical (top 10 values),
date (counts per day, week or month, whichever gives 12–60 periods). `date_column` is the first date column.
With `lens: "statistical"` the response adds `checks`, each with a runnable `investigate` preset:
| kind | fires when | severity |
|---|---|---|
| `skew` | numeric with \|skew\| > 1 | `warn`; `critical` above 3 |
| `small_n` | a categorical value with fewer than 30 rows (only for columns with ≤ 50 unique values) | `warn` |
| `missing` | a column with more than 1% missing | `info`; `warn` above 10% |
| `multiple_comparisons` | first numeric × each categorical with 3–20 groups: each group vs the rest (Welch), BH at 0.05 | `info` if none significant after BH, else `warn` |
Filters other than `dataset`, `date_from` and `date_to` don't apply to uploads; dates filter `date_column`.

### 3. Stat Lab options: `GET /api/statlab/options/{dataset}`
The vocabulary for the four modules, so the Stat Lab forms work on any dataset. For `novacart` it is exactly
"Wave 2 pins" §3. For an upload: every numeric column is a metric (`kind: "binary"` if it only holds 0/1,
else `continuous`; `grain: "row"`); `group_by` = categorical columns with 2–50 values plus `<date_column>:month`
and `<date_column>:quarter`; regression outcomes = numeric columns (`logit` for binary), predictors = numeric and
categorical columns; timeseries metrics = `rows` (row count per period) plus numeric columns (needs a date column,
else empty); distribution = numeric columns. `filters` lists which global filters apply.
The four Stat Lab endpoints accept upload datasets with this vocabulary; same error codes as NovaCart.

### 4. Decisions from CCR #10 (L-CSV-API, 2026-12-04)
a. `multiple_comparisons` tests a group only when it and the rest each have ≥ 30 values and vary; for a 0/1 metric
   each side also needs ≥ 5 ones and ≥ 5 zeros. `evidence` adds `groups_skipped`. With fewer than 2 testable groups the
   check is not emitted.
b. A `hypothesis` preset on a continuous metric carries `groups` (two groups with ≥ 30 values each, per Wave 2 pin 4);
   a binary metric's preset has no `groups`. Clients pass preset `params` through unchanged.
c. A numeric time-series metric on an upload is the **mean** per period; `rows` is the row count per period. A numeric
   column that is itself named `rows` is listed as `rows:mean` (more `_` appended if that name is taken).
d. Regression predictors list categorical columns with 2–50 values only; `small_n` is one check per column.
e. The `id` role needs an id *name* (pin 1). An all-distinct integer measure (revenue in whole units) stays `numeric`,
   and a name merely ending in the letters "id" (`amount_paid`, `AmountPaid`, `PAID`) does not count. Text-only uploads:
   see CCR #13 (W4).


## Wave 4 pins (orchestrator, 2026-12-05): polish contract changes
L-POLISH applies these in `schemas.py`, regenerates `frontend/src/api/types.ts`, updates the mocks and both sides in one PR.

1. **KPI `delta_pct` is nullable (CCR #6c).** `Kpi.delta_pct: number | null`; `null` when `previous` is 0 (today it is sent
   as 0, which reads as "no change"). The KPI card shows "new" (or an em dash) instead of a percentage, and no up/down colour.
2. **Grouping values in the Stat Lab options (CCR #12).** `GroupOption` gains `values: string[] | null`. For every
   `hypothesis.group_by` entry, `values` lists what that grouping can take on the whole dataset (filters ignored):
   categorical columns by row count, largest first (at most 50, the pin 3 limit); date parts (`<date>:month`,
   `<date>:quarter`) in chronological order over the data's range, formatted exactly as the hypothesis endpoint names
   its groups; NovaCart groupings likewise (channels, regions, devices, tiers, campaigns, months, quarters).
   `regression.predictors` entries send `null`. The two-group form offers exactly these values.
3. **Optional Investigate on overview checks (CCR #13).** `OverviewCheck.investigate: StatLabPreset | null`; `null`
   when no Stat Lab module can run on the table (for example, a text-only upload without a usable date column). The
   check's message says why, and the UI hides its Investigate button.


## Wave 5 pins (L-CONTRACT-W5, 2026-12-07): honest numbers
These pin every shape the W5b lanes need for `docs/stats-audit.md` (§3 D1–D16, §4, §5), so no W5b lane edits
`schemas.py`. Every new field is **optional or nullable**. Until its owning lane fills it in, the live API leaves it out
(absent means null, v1 conventions). No v1 field changes meaning in this lane, and no number moves.

### 0. How to use these pins
- **Models** are in `schemas.py`. A field of a typed model (KPI, Stat Lab responses, `ChartResponse`, `Blindspot`,
  `Interpretation`, `OverviewCheck`) is generated into `frontend/src/api/types.ts`.
- **Open dicts stay open:** a v1 chart's `data` and `lens_overlay`, and the hypothesis `result` and `charts`. The keys W5b
  adds *inside* them are pinned as the `*Additions` models in `schemas.py` (`ChannelLensAdditions`,
  `CampaignsLensAdditions`, `TrendLensAdditions`). Those models allow other keys, are not in the OpenAPI document, and
  may be built with `model_dump()`. The frontend hand-types them in `components/lens/types.ts` as it does today, using
  `components['schemas']['Verdict']` for verdicts.
- **Examples:** `frontend/src/mocks/w5/<fixture>.json` is a merge patch on `frontend/src/mocks/<fixture>.json` (RFC 7386:
  objects merge and any other value replaces, so arrays are replaced whole. One exception: a `null` removes a key only
  where the fixture has that key; anywhere else it is a null value). `w5/dashboard-chart-revenue_bridge.json` is a whole
  response, and `w5/requests.json` holds one request body per changed request (independent of the response
  examples, e.g. its hypothesis request is a continuous metric). `test_schemas.py` validates each patched
  example strictly against its model, and asserts the numbers that follow from the v1 fixtures (per-day values, the
  bridge sums, the channel changes and sign test, the Q3 concentration, Lorenz and tail figures, and the three-state rule
  for every verdict). Every other number in them is illustrative, like the SQL traces.
  The examples are `w5/dashboard-kpis.json`, `w5/dashboard-chart-revenue_bridge.json`, `w5/dashboard-chart-trend.json`,
  `w5/dashboard-chart-channel.json`, `w5/dashboard-chart-campaigns.json`, `w5/dashboard-chart-aov.json`,
  `w5/dashboard-blindspots.json`, `w5/datasets-upload_7f3a9c-overview.json`, `w5/statlab-hypothesis.json`,
  `w5/statlab-regression.json`, `w5/statlab-timeseries.json`, `w5/statlab-distribution.json` and `w5/requests.json`.
- **Fixtures stay binding (Wave 2 pin 1).** The main fixtures keep matching the live API. The lane that fills a field in
  applies its part of the patch to the main fixture **in the same PR** (with live numbers where the tests compare them),
  removes that part from the `w5/` patch, and keeps `test_schemas.py` green. W5b lanes may edit their own endpoints'
  fixture and `w5/` patch for this.

### 1. `Verdict` (shared, D1, §5)
One model for every "did it change?" answer, always about the **change**, never a level.
| Field | Meaning |
|---|---|
| `state` | `no_meaningful_change` (the CI lies strictly inside ±`threshold`; TOST) · `clear_change` (otherwise, when the CI excludes 0) · `inconclusive` (neither) · `insufficient_data` (too little data to test; then `estimate`, `ci_*` and `p_value` may be null) |
| `estimate`, `ci_low`, `ci_high` | The change (latest minus previous, or second group minus first) and its interval, in `unit` |
| `ci_level` | The interval's coverage, e.g. `0.95` (1 − alpha in the Stat Lab) |
| `relative_pct` | Optional: the change relative to the previous value, in percent, so the UI shows pp and % together ("−0.69 pp (−5.6%)") |
| `unit` | `pp` (rates) · `pct` (relative change of a flow) · `usd` · `count` · `ms` · `units` (an upload's own units) |
| `threshold` | Smallest change worth acting on, in `unit`; `null` when none applies (then no TOST, and the state is never `no_meaningful_change`) |
| `p_value`, `tost_p` | The test of no change; the TOST p against ±`threshold` (`null` without a threshold) |
| `method` | Short text for Statistical Details, e.g. "Newcombe score CI, clustered by customer" |
| `basis` | `per_day` · `total` · `rate` · `mean` · `median` |
**The state reads the reported interval** (`ci_level`, 95% by default), so equivalence is a TOST at (1 − `ci_level`) / 2
per side: `no_meaningful_change` exactly when `tost_p` < (1 − `ci_level`) / 2 (0.025 at 95%), and `tost_p` ≥ 0.5 whenever
|`estimate`| ≥ `threshold`. A pill never shows "Inconclusive" beside a TOST p that would call it equivalent. When the CI
both excludes 0 and lies inside ±`threshold`, **`no_meaningful_change` wins** (orchestrator, 2026-12-07: a change that is real but smaller than
the smallest change worth acting on is not worth acting on; both audits define a real change as one that reaches the
threshold; the UI may add "small but measurable" in the detail text). A 0 that sits
exactly on a CI bound counts as "spans 0". The verdict logic lives in `services/inference.py` (L-STATS-CORE).

### 2. KPI strip (D1–D3, D7, D8; L-KPI)
- **Request:** `thresholds?: KpiThresholds` with an optional value per KPI id, in that KPI's verdict unit, > 0. Defaults
  (`docs/stats-audit.md` §9.2): `conversion` 0.5 pp; `sessions`, `revenue`, `net_margin` 5 (% per day); `aov` 5 USD.
  Unknown ids are `bad_filter` (422).
- **Per KPI (new, optional):** `verdict` (statistical lens only, like `lens`); `basis`; `per_day_value` and
  `per_day_previous` (flows: `value` and `previous` divided by the calendar days of their month); `median` and
  `median_previous` (AOV, both lenses); `segment_note`; `comparison_window`. The response also gets `comparison_window`.
- **Flows** (`sessions`, `revenue`, `net_margin`): the verdict is on the per-day change (`unit: "pct"`,
  `basis: "per_day"`, `estimate` = 100 × (per-day latest / per-day previous − 1)). `delta_pct` stays the change of the
  totals, so the tile can read "−3.0% total · +0.2% per day". **Conversion:** `unit: "pp"`, `basis: "rate"`. **AOV:**
  `unit: "usd"`, `basis: "mean"`; `value`/`previous`/`median*` are retail orders (`is_wholesale` false), and
  `segment_note` says what was split out (e.g. "retail orders; 6 wholesale orders shown separately"). On the default
  filters Oct and Nov 2026 hold no wholesale orders, so the AOV numbers do not move.
- **Labels:** `net_margin` is shown as "Net profit" (L-KPI changes the label; the id stays `net_margin`). Margin % is not a KPI.
- **`lens` (`KpiLens`) is kept unchanged, not mapped**, until `KpiStrip` reads `verdict`. In that PR L-KPI stops sending
  `lens` (it is optional), and with it the level intervals (D3) and the old `badge`. Its AOV `median` moves to `Kpi.median`.

### 3. Revenue bridge (D5; L-KPI)
`POST /api/dashboard/chart/revenue_bridge` (new `ChartId`), same request as the other charts. `options.target`:
`"revenue"` (default) or `"net_profit"`, which appends a `margin_pct` step. Same window as the KPIs; the window
itself is `ChartResponse.comparison_window` (pin 5).
- `data: RevenueBridgeData` = `{ target, previous_total, current_total, total_usd, total_pct, total_log_change,
  steps: RevenueBridgeStep[] }`, both lenses. **All orders, wholesale included:** the bridge's AOV is total revenue /
  total orders, so that days × sessions per day × conversion × AOV equals revenue exactly. It can differ from the retail
  AOV tile (pin 2); the card says so when it does.
- `RevenueBridgeStep` = `{ id: "calendar_days" | "traffic_per_day" | "conversion" | "aov" | "margin_pct", label, previous,
  current, unit, log_change, effect_pct, effect_usd }`. `previous`/`current` are the factor (days, sessions per day,
  conversion %, AOV USD, margin %). `log_change` = ln(current / previous), and the steps' `log_change` sum exactly to
  `total_log_change` = ln(current_total / previous_total). `effect_pct` = 100 × (exp(log_change) − 1). `effect_usd` =
  L(current_total, previous_total) × `log_change`, with the log mean L(a, b) = (a − b) / (ln a − ln b) and L(a, a) = a
  (LMDI), so the steps sum to `total_usd` and an unchanged total still splits. A non-positive factor (≤ 0, e.g. a
  negative margin % on a filtered slice) in either window cannot be logged: the route answers 422 `insufficient_data`.
- `segment_note` (optional): says when the bridge's all-order AOV differs from the retail AOV tile, e.g. "includes 6
  wholesale orders".
- `lens_overlay: RevenueBridgeOverlay` (statistical lens) = `{ method, resamples, ci_level, steps: {id, ci_low_usd,
  ci_high_usd, ci_low_pct, ci_high_pct}[] }`. `calendar_days` is exact, so its interval is null.
- The card's `verdict` (pin 5) is the revenue KPI's per-day verdict (the net profit KPI's when `target` is `net_profit`).
- **Build both with the models** (`RevenueBridgeData(...).model_dump(mode="json")`, likewise the overlay): `data` is an
  untagged union with the open `ChartData`, so a mistyped key would otherwise pass route validation as a plain dict.
  L-KPI's API test validates both strictly.
- **Stub until L-KPI** (`backend/app/routers/bridge.py`): `data` with `steps: []` and null totals, no overlay, and an
  empty `sql` trace. L-KPI adds `dashboard-chart-revenue_bridge` to the mock list, `test_schemas.py` and
  `test_api_endpoints.py` when it serves real numbers.

### 4. Evidence level (D16)
`evidence_level: "randomized" | "quasi_experimental" | "adjusted_association" | "descriptive"` on `Blindspot`,
`Interpretation` (every Stat Lab result), `OverviewCheck` and `ChartResponse` (the card's callouts). It is named
`evidence_level` because `Blindspot.evidence` already holds the statistics map. Defaults: period comparisons, Simpson,
small samples, whale skew, changepoints and upload checks are `descriptive`; the driver regression is
`adjusted_association`; difference-in-differences (W6 L-DID) is `quasi_experimental`; `randomized` only for a real
assignment column. Wording follows the level: associational verbs ("coincided with", "is associated with") below
`randomized`. L-EXPLAIN's `<EvidenceBadge level>` renders it.

### 5. Comparison window and the card verdict (D14, D15)
- `comparison_window: string | null` on `ChartResponse`, `KpisResponse` and each `Kpi`, printed in the same place on
  every card. Format: `"<latest> vs <previous>"` plus `" · per day"` where the basis is per day. Months read
  `"Nov 2026"`, quarters `"2026-Q3"`, a whole range `"Dec 2025 – Nov 2026 · monthly"`.
- `ChartResponse.verdict: Verdict | null` (statistical lens only): the card's single verdict pill (D15). `null` for a
  card with no change to judge.

### 6. Hypothesis (§4.1; L-LAB-TESTS)
- **Request (new, optional):** `threshold` (> 0, in the verdict's unit: pp for a binary metric, metric units for a
  continuous one). Defaults: `converted` 0.5 pp, `gross_revenue` 5 USD; none for every other metric and for uploads
  (then `verdict.threshold`, `tost_p` and `power_at_target` are null). `continuous_method`:
  `"welch_bca"` (default: Welch on the mean with a BCa bootstrap CI) · `"quantile"` (median difference with a bootstrap
  CI) · `"mann_whitney"` (explicit only; it tests whether one group tends to be larger, not medians);
  `cluster_by` (uploads: an id column; NovaCart clusters by `customer_id`, anonymous sessions are singletons).
  The options response (`GET /api/statlab/options/{dataset}`) gets optional `hypothesis.cluster_columns: string[]`, the
  upload's id-role columns, to fill the cluster picker.
  No pretest picks the method any more.
- **Response (new, top level, optional):** `design` (`before_after` when `group_by` is a date part: `month`, `quarter`,
  `<date>:month`, `<date>:quarter`; `randomized` only for an assignment column (W6); else `observational_groups`);
  `verdict`; `power_at_target {target, unit, power, n_needed}` (power at this volume to detect `target`, which is the
  threshold, and the n per group for 80%; null without a threshold); `mde_text` ("At this volume a monthly comparison
  can reliably detect changes of 1.9 pp (about 15%)."); `dollar_impact {per_month, ci_low, ci_high}`: the difference
  and its CI bounds times the second group's monthly volume (its rows divided by the months it spans in range) times
  the value per unit: `converted` → Δpp / 100 × sessions per month × AOV (all orders, same filters); `gross_revenue`,
  `net_margin` → Δ USD × orders per month; null for every other metric (latency, uploads); `clustered_by` (null:
  independent rows); `continuous_method` (null for binary metrics).
  The all-groups form (Wave 2 pin 4) has `verdict: null`.
- **Removed:** observed power. `result.power` and `interpretation.details.statistics.power` go (the patch nulls them).
  `mde_pp` / `mde` stay. `cohens_h`, `cohens_d`, `rank_biserial` stay in `result` for Statistical Details, without
  small/medium/large labels. `result.test` adds `"quantile_diff"` for the quantile method.
- Proportions: Newcombe score CI with the matching score test, so p and CI agree.

### 7. Regression (§4.2; L-LAB-DRIVER)
- **Request (new, optional):** `control_roles: Record<control, "pre_treatment" | "post_treatment">` (unlisted controls
  count as `pre_treatment`); `outcome_basis: "per_order" | "per_customer"` (per exposed customer, zeros included; NovaCart
  `net_margin` and `gross_revenue` only, else `bad_filter`); `exclude_segment: "wholesale"`.
- **Response (new, optional):** `wording: "adjusted association"` (fixed); `treatment` (the first predictor's term, which
  every diagnostic below is about); `e_value {estimate, ci_limit}` (VanderWeele & Ding; for a continuous outcome via
  d = estimate / SD(outcome) and RR ≈ exp(0.91 d); `ci_limit` is the E-value of the CI bound nearer the null, 1 when the CI
  spans it); `treatment_vif`; `vif` entries for multi-level factors report GVIF^(1/(2·df)) squared, so the `< 5` rule
  applies uniformly; `rows_dropped` (missing values); `standardized: Coef[]` (the adjusted model with numeric
  inputs per 2 SD, Gelman 2008); `influence {top_rows: {row_id, cooks_d, leverage?, outcome?}[], max_cooks_d, threshold}`
  (threshold 4/n); `sensitivity: {kind: "main" | "robust_huber" | "without_wholesale" | "per_customer", label, estimate,
  ci_low, ci_high, p_value, n}[]` with the treatment estimate of each refit, `main` first; `plausibility_warning`
  (e.g. an effect larger than the code's face value); `control_warnings: {control, role, message}[]` for each
  `post_treatment` control (a mediator or collider). The `interpretation` gets `evidence_level: "adjusted_association"`.
  Echoes (optional): `outcome_basis`, `exclude_segment`, `clustered_by` (null: unclustered SEs), so the UI says which
  model is shown.

### 8. Distribution and the Order value card (§4.4, D13; L-LAB-DIST)
- **Request (new, optional):** `segment: "all" | "retail" | "wholesale"` (NovaCart, by `is_wholesale`; default `all`;
  on an upload anything but `all` is `bad_filter`); `qq: "normal" | "lognormal"` (default `lognormal` for a positive money
  metric, else `normal`; `lognormal` plots log values against normal quantiles).
- **Response (new, optional):** `segment`, `qq_kind` (echoes); `fence_method: "iqr" | "medcouple" | "log_iqr"` (what
  `outliers` use; the medcouple-adjusted boxplot for skewed money); `clipped_points: {theoretical, sample}[]` (Q-Q points
  the drawn range leaves out, annotated, never dropped silently); `concentration {top_0_1_pct_share, top_1_pct_share}`
  (percent of the total held by the largest ceil(0.001 × n) and ceil(0.01 × n) rows, so at least one row each;
  the label keeps "top 0.1%" and the UI may add the row count); `lorenz: {population_pct,
  value_pct}[]` (smallest values first, 0 to 100 in steps of 5); `tail_sensitivity: {top_pct, n_removed, mean, median}[]`
  (largest values removed: 0, 0.1, 0.5, 1, 2, 5%; labelled "robustness check", not an alternative answer).
- `trim_pct`, `summary.trimmed_mean` and `sensitivity` (both tails) stay until the module moves to `tail_sensitivity`.
- **Order value chart:** `ChartRequest.options.segment` (same values) filters its orders in `data` and the overlay. It
  replaces the "Exclude top 1%" toggle; `distributions[].mean_excl_top1pct` may then go (update the fixture with it).
  `options` is now a typed `ChartOptions`, so unknown option keys are `bad_filter`. An option a chart does not use
  (`segment` outside `aov`, `target` outside `revenue_bridge`) is ignored, so the UI may send one set to every card.

### 9. Time series (§4.3; L-LAB-TS)
- **Request (new, optional):** `statistic: "mean" | "p75" | "p95"` (`checkout_latency_ms` only, else `bad_filter`;
  default `mean`; from an additive latency-percentile view in `sql/`).
- **Response (new, optional):** `statistic` (echo); `level_shift {date, size, ci_low, ci_high, removed_from_stl}`
  (an explicit level-shift fit at the first changepoint; `removed_from_stl: true` means `stl` decomposes the series with
  the step removed, so it no longer smears backward); `cusum_p {value, resamples, floor_hit, block_length?}`
  (moving-block bootstrap; when `floor_hit`, print "p < 0.001, 999 resamples", not the value; `changepoints[0].p_value`
  carries the same value); `variance_change {detected, date, ratio, p_value}` (`ratio` = SD after / SD before);
  `backtest {coverage_80, coverage_95, windows, horizon?}` (rolling-origin share of held-out points inside each band,
  0–1); `forecast_fit_from` (first date the ETS fit uses: the post-break segment); `forecast_caveats: string[]`
  (e.g. "12 months of data: no annual or holiday seasonality is modelled.").

### 10. Lens cards (D9–D12; L-LENS-CARDS)
Keys added inside the open `lens_overlay` (models in `schemas.py`; arrays `[low, high]` as in v1):
- **Channel (Simpson):** `kitagawa.{total_change_ci_pp, rate_effect_ci_pp, mix_effect_ci_pp}` (bootstrap);
  `channels[].{change_pp, change_ci_pp}` (q3 rate − q2 rate per channel, in points); `channels_up` (channels whose rate
  rose); `sign_test_p` (two-sided binomial on `channels_up` of the channels; 6 of 6 gives 0.031); `cmh_p`
  (Cochran-Mantel-Haenszel, strata = channels); `resamples`.
- **Campaigns:** `hierarchy {level: "channel", method, tau_pp, tau_ci_pp}` (τ = between-campaign SD of the true rate
  within a channel, in points); `rows[].{adjusted_pct, cred_low_pct, cred_high_pct, rank_low, rank_high,
  revenue_per_session}` (within-channel adjusted rate, its credible interval, the rank interval by simulation, USD per
  session). `shrunk_pct`, `shrunk_rank` and the funnel (global EB, trap T3) stay, so the story numbers do not move.
- **Trend:** `changepoints[].{kind, label}` with `kind: "related_event"` for an event in another metric (the mobile
  latency step, labelled "related event (mobile checkout latency)") or `"changepoint"` in the charted metric;
  `expected_range: {period, metric, low, high}[] | null` (the band from the trailing months, D3).
- D12 (two stacked panels) and D15's "n more findings" are presentation only.

### 11. Plumbing and ownership
The routes already carry every new input to the code that will use it, so no W5b lane edits `routers/dashboard.py`:
- **Charts:** every builder takes `(queries, filters, lens, options)` (`options: ChartOptions | None`) and returns
  `(data, overlay)` or `(data, overlay, card)`. `card` is a dict of the response's card fields (`comparison_window`,
  `verdict`, `evidence_level`); null entries are left out.
- **KPIs:** `kpis.kpis_response(queries, body)` builds the response (add `comparison_window` there), and
  `build_kpis(..., thresholds)` receives `body.thresholds`.
- **Who edits what:** L-KPI owns `routers/kpis.py` and `routers/bridge.py` (the revenue bridge). L-LENS-CARDS owns the
  `trend`, `channel` and `campaigns` builders in `routers/charts.py`, and L-LAB-DIST the `aov` builder there (the Order
  value card); edits stay inside each lane's own functions. The Stat Lab lanes fill their response fields in their
  own handlers in `routers/statlab.py` (additive, stats-audit §8).
W5b lanes keep `schemas.py` untouched; anything these pins leave open is the lane's decision inside an open dict or
the `*Additions` models' extra keys, written into its handoff. A change to a typed field still needs a Contract Change
Request.
