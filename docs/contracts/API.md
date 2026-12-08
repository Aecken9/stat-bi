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
`dashboard-chart-revenue_bridge` (CCR #16, 2026-12-08), `dashboard-channel-economics`,
`dashboard-blindspots`, `insights-explore`, `insights-what-changed`, `insights-root-cause`,
`insights-session-budget`, `statlab-hypothesis`, `statlab-regression`, `statlab-timeseries`,
`statlab-distribution`, `statlab-event-impact`, `datasets-upload_7f3a9c-overview`,
`statlab-options-novacart`, `statlab-options-upload_7f3a9c`, `sql-schema-novacart`,
`sql-schema-upload_7f3a9c`, `sql-query`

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


## Wave 6 pins (L-CONTRACT-W6, 2026-12-08): insight engine, core charts & SQL Workbench
These pin every shape the five W6b feature lanes need (`L-VIZ`, `L-INSIGHTS`, `L-DID`, `L-SQL-API`, `L-SQL-UI`) per
`docs/stats-audit.md` §6–§7 and `docs/DESIGN.md` §6.1, so no W6b lane edits `backend/app/schemas.py`. Every change to an
existing model is **additive and optional**. Existing Wave 1–5 endpoints, fixtures, and DATA_SPEC story numbers are
unchanged.

### 0. How to use these pins
- **Models and OpenAPI:** Every new endpoint and additive field is defined in `backend/app/schemas.py` and wired through
  stub routers in `backend/app/routers/` (registered in `main.py`), so `/openapi.json` and `frontend/src/api/types.ts`
  expose every Wave 6 type up front.
- **Stub behaviour:** Until its owning W6b lane replaces it, each new JSON stub route serves its matching main fixture
  from `frontend/src/mocks/` (validating the request body first; `POST /api/sql/query` and `POST /api/sql/export` also
  run `services/sql_guard.validate_sql()` before returning the stub response, and `GET /api/sql/schema/{dataset}`
  returns `404 dataset_not_found` for unknown datasets). `POST /api/sql/export` returns a stub `text/csv` payload.
- **Mock fixtures:** One main fixture per new JSON endpoint lives in `frontend/src/mocks/` and is listed in the mock
  list above: `dashboard-channel-economics`, `insights-explore`, `insights-what-changed`, `insights-root-cause`,
  `insights-session-budget`, `statlab-event-impact`, `sql-schema-novacart`, `sql-schema-upload_7f3a9c`, `sql-query`.
  Existing main fixtures are **not** modified so live W5 tests stay green; when `L-VIZ` or `L-DID` fills an additive
  field on an existing endpoint (`Kpi.sparkline`, `TrendLensAdditions.expected_range`, `StatLabOptionsResponse.event_impact`),
  it updates that endpoint's fixture in the same PR.
- **Reuse Wave 5 vocabulary:** Every statistical claim across Wave 6 reuses `Verdict`, `EvidenceLevel`, `Interpretation`,
  `DollarImpact`, and `StatLabPreset` rather than inventing parallel types. Two small enum widenings close Wave 5
  carry-overs and enable Wave 6 (`VerdictUnit` stays unchanged from Wave 5; ROAS changes use `"pct"` or `"units"`):
  - `StatLabModule` adds `"event_impact"`.
  - `VerdictBasis` adds `"rank"` (closes L-LAB-TESTS Mann-Whitney carry-over).
- **SqlTrace rule (unchanged and extended):**
  - Every BI, Insights, Stat Lab, and SQL Workbench query response carries `sql: SqlTrace` (`{label, sql, params}[]`).
  - Every finding inside `ExploreResponse.findings`, `WhatChangedResponse.findings`, and `RootCauseResponse.dimensions`
    carries its own `sql: SqlTrace` (the exact parameterized query that produced that finding), and the top-level `sql`
    lists the scan/summary queries.
  - Every entry in `SessionBudgetRequest.tests` and `SessionBudgetResponse.entries` carries its `sql: SqlTrace`; the
    response's top-level `sql` concatenates every logged test's trace into one session SQL audit trail.

### 1. Core charts, cross-filtering, expected-range band & channel economics (`L-VIZ`)

#### 1a. Cross-filtering onto global `Filters` (client contract, no new filter semantics)
Cross-filtering maps chart interactions directly onto the existing `Filters` model (`dataset`, `date_from`, `date_to`,
`channels`, `regions`, `devices`, `tiers`) — no new filter fields are added to `Filters`.
- **Brush on a time-series / trend chart:** sets `date_from` and `date_to` to the inclusive ISO calendar bounds of the
  brushed months/days (first day of first brushed month to last day of last brushed month when brushing monthly points).
  If `date_from > date_to`, ignore the brush.
- **Click on a channel bar / channel economics row / Simpson dot:** toggles that channel in `filters.channels` (single
  click selects or toggles; clicking the only active value clears `channels` back to all).
- **Click on a small-multiple panel (`device` or `region`):** toggles that value in `filters.devices` or
  `filters.regions`.
- **Click on a campaign row:** filters `filters.channels` to that campaign's channel (since `Filters` does not carry
  `campaign_ids` in v1–W6; clicking opens or highlights the campaign detail without adding a new backend filter key).
- **Undo stack:** client-side state in `frontend/src/state/` pushes the prior `Filters` snapshot before each chart-driven
  filter mutation and renders an **Undo filter** chip in the sticky filter bar (plus Reset all). Re-clicking the same
  active slice or clicking Undo pops the previous `Filters`.

#### 1b. Global comparison mode (`D14`)
Optional on `KpisRequest`, `ChartOptions`, `ChannelEconomicsRequest`, `WhatChangedRequest`, and `RootCauseRequest`:
- `comparison_mode: "mom" | "qoq" | "custom" | null` (default `null`, which preserves the v1/W5 defaults: MoM for KPIs
  and revenue bridge, QoQ for channel and AOV).
- `comparison_window: { current_from, current_to, previous_from, previous_to } | null` (ISO dates; **required** when
  `comparison_mode == "custom"`, rejected with `400 bad_filter` if `from > to` or if `comparison_mode != "custom"`).
  Every card echoes the resolved human-readable label in `comparison_window: string` (e.g. `"Nov 2026 vs Oct 2026"`,
  `"2026-Q3 vs 2026-Q2"`, `"Aug 12 – Nov 30 vs Apr 23 – Aug 11"`).

#### 1c. KPI sparklines (`KpisRequest` / `Kpi`)
- `KpisRequest.include_sparklines: bool | None = None` (default `false` until L-VIZ enables it; when `true`, each `Kpi`
  carries `sparkline: { period: string, value: number }[]`).
- `Kpi.sparkline` holds monthly points over the filtered date range (same grain as the trend chart; `value` in the KPI's
  own `unit`: count for sessions, % for conversion, USD for revenue/retail AOV/net profit). `null` or omitted when fewer
  than 2 periods exist or `include_sparklines` is false.

#### 1d. Trend chart metric picker, expected-range band & small multiples (`POST /api/dashboard/chart/trend`)
- `ChartOptions` adds optional:
  - `metric: "conversion_pct" | "revenue" | "orders" | "aov" | "sessions" | "net_margin" | null` (default
    `"conversion_pct"`). The existing `data.points` already returns all monthly columns (`net_margin` added optionally
    per point); `options.metric` controls which metric `lens_overlay.expected_range` and `data.small_multiples` cover.
  - `split_by: "device" | "region" | null` (small multiples). When set, `data` adds `small_multiples: { group: string,
    points: { period, sessions, orders, conversion_pct, revenue, aov, net_margin? }[] }[]` (pinned in
    `TrendDataAdditions` in `schemas.py`; open dict like other v1 chart data).
- **`lens_overlay.expected_range`** (already pinned in `TrendLensAdditions` in Wave 5 pin 10, delivered by L-VIZ):
  `{ period: string, metric: string, low: number, high: number }[]`. Computed from a trailing rolling window of prior
  months (default trailing 6 months, minimum 3 prior months; earlier months omitted from the array) using a t-based
  prediction interval `mean ± t_{df, 0.975} × s × sqrt(1 + 1/k)` on the selected `metric` (using per-day normalized values
  multiplied by the month's calendar days for flow metrics `sessions`, `orders`, `revenue`, `net_margin` so 30- vs 31-day
  months do not trigger false alarms). Non-negative metrics are floored at `0`.

#### 1e. Channel economics (`POST /api/dashboard/channel-economics`)
Answers whether Paid Social growth (and every paid channel/campaign) paid off (`docs/stats-audit.md` §7).
- **Request (`ChannelEconomicsRequest`):** `{ filters, lens, level?: "channel" | "campaign", comparison_mode?,
  comparison_window? }`. Default `level` is `"channel"`. Uploads return `400 bad_filter`.
- **Response (`ChannelEconomicsResponse`):**
  - `level`: `"channel" | "campaign"`
  - `comparison_window`: human-readable window string (e.g. `"Dec 2025 – Nov 2026 · whole range"` or `"2026-Q3 vs 2026-Q2"`)
  - `rows: ChannelEconomicsRow[]`: each row has `name`, `channel` (populated for campaign level; equals `name` for
    channel level), `campaign_id` (null for channel level), `sessions`, `orders`, `spend` (USD, nullable), `revenue`
    (USD), `net_margin` (USD), `cost_per_order` (`spend / orders`, USD, null when `spend` is null/0 or `orders == 0`),
    `roas` (`revenue / spend`, ratio, null when `spend` is null or 0), `margin_per_session` (`net_margin / sessions`,
    USD, null when `sessions == 0`), `net_contribution_per_session` (`(net_margin - spend) / sessions`, USD, null when
    `spend` is null or `sessions == 0`), `small_cell` (`true` when `sessions < 30` or `orders < 5`), and in
    `lens == "statistical"` only: `ci: { cost_per_order_ci, roas_ci, margin_per_session_ci, net_contribution_per_session_ci }`
    (95% bootstrap `[low, high]` intervals, each null when its point estimate is null or `small_cell` is true).
  - `overall: ChannelEconomicsSummary`: totals and blended ratios across all rows in scope.
  - `spend_note: string | null`: enforces Wave 2 pin 2 spend-scope rule — when `filters.regions`, `filters.devices`, or
    `filters.tiers` is active, `spend`, `cost_per_order`, `roas`, and `net_contribution_per_session` are `null` and
    `spend_note` explains why (spend is only attributed by date and channel). When unfiltered, notes unpaid channels
    (`Organic Search`, `Direct` have $0 spend so CPO and ROAS are n/a).
  - `verdict: Verdict | null`: statistical lens only (null on a single whole-range snapshot; populated when comparing
    two periods).
  - `evidence_level: EvidenceLevel` (`"descriptive"`).
  - `sql: SqlTrace`.

### 2. Insight engine: Explore, What-changed, Root cause & Session budget (`L-INSIGHTS`)

All four endpoints work on **NovaCart and uploaded CSVs** (except dollar impact, which is null on uploads without a
known revenue column). Every statistical test uses `services/inference.py` and BH-FDR (`services/hypothesis.bh_fdr`).

#### 2a. Explore mode scan (`POST /api/insights/explore`)
Scans the dataset across every eligible dimension and metric for four finding families:
`ExploreFamily = "rate_mix" | "segment_diff" | "changepoint" | "association"`.
- **Request (`ExploreRequest`):** `{ filters, families?: ExploreFamily[], alpha?: 0.05, min_n?: 30, max_findings?: 20 }`.
  `alpha` strictly in `(0, 1)`; `min_n` in `[5, 1000]` (default 30); `max_findings` in `[1, 100]` (default 20). Omitting
  `families` scans all four.
- **Response (`ExploreResponse`):**
  - `dataset`, `comparison_window` (nullable), `fdr_method: "bh"`, `alpha`, `n_tests` (total hypotheses tested across
    the scan before truncation to `max_findings`), `n_significant` (count with `q_value < alpha`), `min_n`,
    `small_cells_suppressed` (count of slices below `min_n` that were flagged or held back from raw ranking).
  - `findings: ExploreFinding[]`: ranked by `effect_rank_score` descending (combining dollar impact / standardized effect
    size and FDR-adjusted evidence; `significant_after_fdr` findings rank ahead of non-significant ones). Each finding
    carries:
    - `id`, `family`, `title`, `summary` (plain language; associational verbs per D16), `metric`, `dimension` (nullable
      for whole-series changepoints), `segment` (nullable).
    - `verdict: Verdict` (reused from Wave 5 pin 1), `evidence_level: EvidenceLevel`.
    - `p_value`, `q_value` (BH-FDR across all `n_tests` in the scan), `significant_after_fdr: bool`.
    - `dollar_impact: DollarImpact | None` (reused from Wave 5 pin 6; USD/month at stake where computable).
    - `effect_rank_score: float` (non-negative ranking score; documented in `L-INSIGHTS`).
    - `small_cell: bool`, `adjusted_estimate: float | None` (when `small_cell` is true, the UI greys out the raw slice
      and shows the small-sample shrunk/adjusted estimate).
    - `investigate: StatLabPreset` (one-click "Open in studio" handoff; may target any of the 5 `StatLabModule` values
      including `"event_impact"`).
    - `sql: SqlTrace` (the exact parameterized SQL for this finding).
  - `sql: SqlTrace` (scan-level SQL summary).

#### 2b. What-changed brief (`POST /api/insights/what-changed`)
Powers the collapsible **What changed** brief at the top of the dashboard (`docs/stats-audit.md` §3 D15, §6).
- **Request (`WhatChangedRequest`):** `{ filters, limit?: 3, comparison_mode?, comparison_window? }` (`limit` in `1..10`,
  default `3`).
- **Response (`WhatChangedResponse`):**
  - `dataset`, `comparison_window`, `headline` (one plain sentence summarizing the window), `n_total_scanned`.
  - `findings: WhatChangedFinding[]` (at most `limit`, ranked by dollar impact and evidence level): `id`, `rank` (1-based),
    `category: ExploreFamily`, `title`, `summary`, `metric`, `verdict: Verdict`, `evidence_level: EvidenceLevel`,
    `dollar_impact: DollarImpact | None`, `q_value: Probability | None`, `investigate: StatLabPreset`, `sql: SqlTrace`.
  - `sql: SqlTrace`.

#### 2c. Automated root cause (`POST /api/insights/root-cause`)
Generalizes Kitagawa rate-and-mix decomposition across every eligible dimension (`channel`, `device`, `region`, `tier` on
NovaCart; categorical columns with 2–50 values on uploads).
- **Request (`RootCauseRequest`):** `{ filters, metric?: "converted", dimensions?: string[], comparison_mode?,
  comparison_window? }`. Default `metric` is `"converted"` on NovaCart (also accepts `"aov"`, `"gross_revenue"`,
  `"net_margin"`, `"checkout_latency_ms"`, or any numeric column on uploads). Unknown metric/dimension ⇒ `400 bad_filter`.
- **Response (`RootCauseResponse`):**
  - `dataset`, `metric`, `unit: VerdictUnit` (`"pp"` for binary conversion, else `"usd"` / `"ms"` / `"units"`),
    `comparison_window`, `overall_previous`, `overall_current`, `total_change`.
  - `dimensions: RootCauseDimension[]` (ordered by `abs(mix_effect)` + `abs(rate_effect)` / explanatory strength):
    `dimension`, `total_change`, `total_change_ci: Interval | None`, `rate_effect`, `rate_effect_ci: Interval | None`,
    `mix_effect`, `mix_effect_ci: Interval | None`, `mix_share_pct: float | None` (percent of `|rate_effect| + |mix_effect|`
    attributable to mix), `simpson_detected: bool`, `segments_up: int`, `segments_total: int`, `sign_test_p`, `cmh_p`
    (binary metrics only; null for continuous), `small_cells: int`, `drivers: RootCauseSegmentDriver[]` (per-segment
    `segment`, `n_previous`, `n_current`, `previous_value`, `current_value`, `change`, `change_ci`, `previous_share_pct`,
    `current_share_pct`, `rate_effect`, `mix_effect`, `small_cell`, `adjusted_value`), `verdict: Verdict`,
    `evidence_level: EvidenceLevel` (`"descriptive"`), `investigate: StatLabPreset`, `sql: SqlTrace`.
  - `sql: SqlTrace`.

#### 2d. Session multiplicity budget (`POST /api/insights/session-budget`)
Stateless FDR controller and SQL audit trail for all tests run during a user's browser session. The frontend maintains
the session test list in client state (every Stat Lab run, Explore finding opened/run, and root-cause/KPI check appends
an entry with its `p_value` and `sql`) and posts it here whenever a test is added or `alpha` changes.
- **Request (`SessionBudgetRequest`):** `{ alpha?: 0.05, tests: SessionTestRecord[] }`. Each `SessionTestRecord` has
  `id`, `ran_at` (ISO-8601 timestamp), `source` (`"hypothesis" | "regression" | "timeseries" | "distribution" |
  "event_impact" | "explore" | "root_cause" | "kpi"`), `label`, `metric`, `p_value: Probability | None`,
  `verdict_state: VerdictState | None`, `sql: SqlTrace`.
- **Response (`SessionBudgetResponse`):**
  - `n_tests`, `n_with_p` (count of tests with non-null `p_value` included in BH adjustment), `alpha`, `fdr_method: "bh"`,
    `n_raw_significant` (`p_value < alpha`), `n_fdr_significant` (`q_value < alpha`).
  - `badge_text` (e.g. `"7 tests this session · FDR-adjusted"`).
  - `warning: string | None` (populated when `n_raw_significant > n_fdr_significant`, explaining how many raw findings no
    longer clear FDR).
  - `entries: SessionBudgetEntry[]` (input records enriched with `q_value`, `raw_significant`, `fdr_significant`,
    `flipped_by_fdr`).
  - `sql: SqlTrace`: flattened audit trail of every logged test's SQL entries (prefixed with `[<test id>]` in `label` if
    needed), ready for the SQL Inspector.

### 3. Event Impact studio — 5th Stat Lab module (`L-DID`)

Difference-in-differences (DiD) for a dated intervention with a treated and a control segment, an event-study plot
(pre-trend check), week-clustered standard errors, and monthly revenue at stake (`docs/stats-audit.md` §6). First
flagship NovaCart case: the **2026-08-12** mobile checkout latency step (`device = "mobile"` treated vs `"desktop"`
control; DATA_SPEC T6 step `+168.85 ms`).

- **Options (`GET /api/statlab/options/{dataset}`):** adds optional `event_impact: EventImpactOptions | null`:
  `{ metrics: MetricOption[], segment_by: GroupOption[], date_min: date | null, date_max: date | null, default_preset:
  StatLabPreset | null }`. For NovaCart, `metrics` lists `checkout_latency_ms`, `converted`, `gross_revenue`,
  `net_margin`, `sessions`, `orders`; `segment_by` lists `device`, `channel`, `region`, `tier`; `default_preset` points
  at `2026-08-12`, `device`, `mobile` vs `desktop`, `checkout_latency_ms`. For uploads without a date column or eligible
  categorical column, `event_impact` is `null`.
- **Endpoint:** `POST /api/statlab/event-impact`
- **Request (`EventImpactRequest`):**
  - `filters: Filters` (note: if the user's global filter narrows `segment_by` to a single value, e.g. `devices: ["mobile"]`,
    the studio ignores that single dimension's global filter when fetching the control arm and notes it in the SQL trace
    and assumptions, or the frontend strips it from the DiD request — pin: `L-DID` backend validates that both `treated`
    and `control` have rows; `treated == control` ⇒ `400 bad_filter`).
  - `metric: str` (unknown metric ⇒ `400 bad_filter`).
  - `event_date: dt.date` (first day of the post-event window; must leave at least 2 pre-event and 2 post-event periods,
    else `422 insufficient_data`).
  - `segment_by: str`, `treated: str`, `control: str`.
  - `pre_weeks: int` (optional, default `8`, range `2..52`) and `post_weeks: int` (optional, default `8`, range `2..52`):
    symmetric or asymmetric event-study window around `event_date`.
  - `freq: "W" | "D"` (optional, default `"W"`): period aggregation for the event-study plot and parallel-trends chart.
    Clustering is **always** by week (`cluster_unit: "week"`), even when `freq == "D"`, so daily serial correlation
    within weeks does not understate SEs.
  - `alpha: float` (optional, default `0.05`, strictly `(0, 1)`).
  - `threshold: float | None` (optional, `> 0`, in `unit`; defaults: `converted` `0.5` pp, `checkout_latency_ms` `25` ms,
    `gross_revenue` / `net_margin` `5` USD; `null` for uploads).
- **Response (`EventImpactResponse`):**
  - Echoes: `metric`, `event_date`, `segment_by`, `treated`, `control`, `freq`.
  - Headline DiD estimate: `att` (average treatment effect on the treated, in `unit`), `se`, `ci_low`, `ci_high`,
    `p_value`, `unit: VerdictUnit` (`"ms"` for latency, `"pp"` for `converted`, `"usd"` for revenue/margin, `"count"` for
    sessions/orders, `"units"` for uploads).
  - Clustering metadata: `cluster_unit: "week"`, `n_clusters` (number of calendar weeks in the estimation window;
    `n_clusters < 12` triggers a small-cluster caveat in `interpretation.details.assumptions`), `df` (`n_clusters - 1`
    for cluster-robust t inference).
  - `verdict: Verdict` (reusing Wave 5 pin 1; `basis: "rate"` for `converted`, `"mean"` for continuous/latency, `"per_day"`
    for flow counts).
  - `pre_trend: PreTrendCheck`: `{ joint_p_value, passed, lead_periods, max_abs_lead, note }`. Joint Wald / F test that
    all event-study lead coefficients (`rel_period <= -2`, with `rel_period == -1` omitted as reference) equal 0;
    `passed = (joint_p_value >= alpha)`. A failed pre-trend check fails the `"Parallel pre-trends"` assumption in
    `interpretation.details.assumptions` and adds a prominent caution to `interpretation.executive.takeaway`.
  - `group_means: DidGroupMeans`: `{ treated_pre, treated_post, control_pre, control_post, treated_diff, control_diff,
    n_treated_pre, n_treated_post, n_control_pre, n_control_post }`, where `att` matches `(treated_post - treated_pre) -
    (control_post - control_pre)` for unweighted cell means (or the two-way fixed-effects estimate, disclosed in `method`).
  - `event_study: EventStudyPoint[]`: one point per relative period `rel_period` (`-pre_weeks .. +post_weeks - 1`), with
    `rel_period == -1` as the omitted reference (`estimate = 0.0`, `ci_low = ci_high = p_value = null`,
    `is_reference = true`), plus `period_start: dt.date`, `estimate`, `ci_low`, `ci_high`, `p_value`.
  - `parallel_trends: ParallelTrendPoint[]`: raw period means/rates for both arms (`rel_period`, `period_start`,
    `treated_value`, `control_value`, `treated_n`, `control_n`).
  - `dollar_impact: DollarImpact | None` (reusing Wave 5 pin 6): monthly USD at stake (`per_month`, `ci_low`, `ci_high`).
    For `converted`: `(att / 100) × treated post-event sessions/month × AOV`; for `gross_revenue` / `net_margin`:
    `att × treated post-event orders/month`; for `checkout_latency_ms` or uploads: `null` unless a direct dollar
    conversion is estimated (pin: `null` for `checkout_latency_ms` — never invent a latency-to-revenue elasticity;
    users run `metric="converted"` on the same Aug 12 mobile-vs-desktop event to measure conversion/revenue at stake).
  - `interpretation: Interpretation` with `evidence_level: "quasi_experimental"`.
  - `sql: SqlTrace`.

### 4. SQL Workbench (`L-SQL-API`, `L-SQL-UI`)

Follows `docs/DESIGN.md` §6.1. Dataset listing reuses `GET /api/datasets`.

#### 4a. Endpoints
| Method & path | Body / params | Response |
|---|---|---|
| `GET /api/sql/schema/{dataset}` | path `dataset` | `SqlSchemaResponse`: `{ dataset, dataset_name, source, total_rows, objects: { name, kind: "view"\|"table", row_count, columns: { name, dtype, role, nullable }[] }[] }` (governed `vw_*` views first, then base tables; `404 dataset_not_found` if unknown) |
| `POST /api/sql/query` | `SqlQueryRequest`: `{ dataset, sql, params?, limit? }` (`limit` default 1,000, range `1..10_000`) | `SqlQueryResponse`: `{ dataset, columns: { name, dtype, role }[], rows: unknown[][], row_count, truncated, limit, elapsed_ms, sql: SqlTrace }` |
| `POST /api/sql/export` | `SqlExportRequest`: `{ dataset, sql, params? }` | `200 text/csv; charset=utf-8`, `Content-Disposition: attachment; filename="<dataset>_<yyyymmdd-hhmm>.csv"`, headers `X-StatLens-Row-Count`, `X-StatLens-Truncated` (`true`\|`false`), streaming up to **1,000,000** rows |

- **`params`:** optional list of bound `?` parameters, so "Open in SQL Workbench" from the SQL Inspector can load and
  execute parameterized queries verbatim without string interpolation. If `params` is supplied, its length must match
  the query's `?` placeholder count (mismatch ⇒ `400 bad_filter`).
- **Column `role`:** `"numeric" | "date" | "categorical" | "boolean" | "id"` (powers the schema panel & results grid
  type icons).
- **JSON value serialization in `rows`:** numbers as JSON numbers (non-finite `NaN`/`±Inf` serialized as `null`),
  booleans as JSON booleans, `DATE`/`TIMESTAMP` as ISO-8601 strings, `DECIMAL` as float (or string if precision loss),
  `NULL` as JSON `null`.

#### 4b. Security model (non-negotiable — enforced by `services/sql_guard.py` + `L-SQL-API`)
Every user-submitted query on `POST /api/sql/query` and `POST /api/sql/export` passes through **all six** layers:
1. **Read-only isolated connection:** opened via `app.db.database.get_conn(dataset, read_only=True)` with
   `enable_external_access = False` and `allow_unsigned_extensions = False` (plus `lock_configuration = True` once
   configured). The database file is opened strictly read-only; error messages never echo server filesystem paths.
2. **Single statement only:** validated with DuckDB's own statement parser (`conn.extract_statements(sql)`), **not**
   regex splitting. Empty / comment-only input ⇒ `400 sql_syntax_error`; `len(statements) > 1` (multi-statement batches
   such as `SELECT 1; DROP TABLE ...`) ⇒ `400 sql_forbidden`.
3. **Statement allow-list:** only the following statement forms are permitted:
   - `SELECT ...`, `WITH ... SELECT ...`, `DESCRIBE ...` (`DESC`), and `SHOW ...` (`StatementType.SELECT` whose
     leading keyword is in `{SELECT, WITH, DESCRIBE, DESC, SHOW}`; DuckDB's `FROM ...`, `TABLE ...`, and
     `SUMMARIZE ...` shorthands are rejected at the top level).
   - `EXPLAIN <statement>` (`StatementType.EXPLAIN`) **only** when the explained inner statement is itself an allowed
     read-only `SELECT`/`WITH`/`DESCRIBE`/`SHOW` (never `EXPLAIN COPY ...`, `EXPLAIN INSERT ...`, or `EXPLAIN ANALYZE`
     of any mutating statement).
   - `PRAGMA table_info(...)` (`StatementType.PRAGMA`) **only** for `table_info` (case-insensitive) with a single table
     or view identifier argument; every other `PRAGMA` (`PRAGMA database_list`, `PRAGMA version`, `PRAGMA memory_limit`,
     `PRAGMA enable_*`, `PRAGMA import_database`, etc.) is rejected with `400 sql_forbidden`.
   - Every other `StatementType` (`INSERT`, `UPDATE`, `DELETE`, `MERGE_INTO`, `CREATE`, `CREATE_FUNC`, `DROP`, `ALTER`,
     `COPY`, `COPY_DATABASE`, `ATTACH`, `DETACH`, `LOAD` (covers `INSTALL`/`LOAD`), `EXTENSION`, `SET`, `VARIABLE_SET`,
     `CALL`, `EXECUTE`, `PREPARE`, `TRANSACTION`, `VACUUM`, `EXPORT`, `ANALYZE`) is rejected with `400 sql_forbidden`.
4. **Forbidden functions, extensions, and file/HTTP replacement scans:** scanned on a comment- and string-stripped token
   stream (never naive substring matching that would break on string literals, while still inspecting `FROM`/`JOIN`
   string literals):
   - Rejected function/extension identifiers (case-insensitive): `read_csv`, `read_csv_auto`, `read_parquet`,
     `parquet_scan`, `parquet_metadata`, `parquet_schema`, `parquet_file_metadata`, `read_json`, `read_json_auto`,
     `read_ndjson`, `read_ndjson_auto`, `read_ndjson_objects`, `read_json_objects`, `read_text`, `read_blob`,
     `read_xlsx`, `sniff_csv`, `glob`, `httpfs`, `http_get`, `http_post`, `sqlite_scan`, `sqlite_attach`,
     `postgres_scan`, `postgres_attach`, `mysql_scan`, `iceberg_scan`, `delta_scan`, `duckdb_secrets`, `which_secret`,
     `duckdb_databases`, `duckdb_extensions`, `duckdb_settings`, `duckdb_temporary_files`, `duckdb_logs`,
     `pragma_database_list`, `pragma_storage_info`, `pragma_version`, `current_setting`, `getenv`, `query`,
     `query_table`, `copy_database`.
   - Rejected replacement scans: string literals immediately following `FROM` or `JOIN` (e.g. `SELECT * FROM 'secret.csv'`
     or `FROM 'https://...'`), which DuckDB otherwise resolves as file/HTTP reads.
   - Any match ⇒ `400 sql_forbidden` before the query ever executes.
5. **Row caps and query timeout:**
   - `/api/sql/query`: server fetches at most `limit + 1` rows (default `limit = 1,000`, max `10,000`); if `limit + 1` rows
     exist, returns `limit` rows with `truncated: true`. `limit < 1` or `limit > 10_000` ⇒ `422 bad_filter`.
   - `/api/sql/export`: streams at most `1,000,000` rows as UTF-8 CSV (`X-StatLens-Truncated: true` if row 1,000,001 exists).
   - **Timeout:** `10` seconds per query (watchdog calls `conn.interrupt()`), returning `408 sql_timeout`.
6. **Error shape (extends `ErrorResponse`):**
   - Uses `{ error: { code, message, line?, column? } }`.
   - New `ErrorCode` values: `"sql_forbidden"` (HTTP 400), `"sql_syntax_error"` (HTTP 400, with optional 1-based `line`
     and `column` parsed from DuckDB's error when available), `"sql_timeout"` (HTTP 408).
   - `line` and `column` are optional on `ErrorDetail` and omitted when null so existing error payloads do not change.

#### 4c. Frontend modal contract (`L-SQL-UI`)
- New dependencies (installed by `L-SQL-UI` only, **not** by `L-CONTRACT-W6`): `codemirror`, `@codemirror/lang-sql`,
  `@codemirror/autocomplete`, `@codemirror/view`, `@codemirror/state`, `@codemirror/commands` (note in `L-SQL-UI` handoff).
- Opened from a **SQL** button in `HeaderBar` and from an **"Open in SQL Workbench"** button inside `SqlDrawer` (passing
  `{ dataset, sql, params }`).
- Consumes `GET /api/datasets`, `GET /api/sql/schema/{dataset}`, `POST /api/sql/query`, and `POST /api/sql/export`.

### 5. Plumbing and ownership (W6b)
- `L-VIZ`: owns `backend/app/routers/channel_economics.py`, trend `expected_range` + `small_multiples` + `metric`
  handling in `routers/charts.py`, `sparkline` & `comparison_mode` in `routers/kpis.py`, new `services/viz_*.py`,
  dashboard chart/cross-filtering UI (`frontend/src/components/{DashboardGrid,KpiStrip,HeaderBar,ChannelEconomics*}.tsx`,
  `frontend/src/state/**`, `frontend/src/charts/**`), and `dashboard-channel-economics` fixture.
- `L-INSIGHTS`: owns `backend/app/routers/insights.py`, new `backend/app/services/insights*.py`,
  `frontend/src/components/insights/**` (Explore view, What-changed brief, Root Cause panel, Session multiplicity budget
  drawer/pill), additive nav/slot wiring in `App.tsx`, and `insights-*` fixtures.
- `L-DID`: owns `backend/app/routers/event_impact.py` (or the event-impact handler in `routers/statlab.py` — stubbed in
  `routers/event_impact.py` to avoid merge conflicts with `routers/statlab.py`!), new `backend/app/services/did.py`,
  additive `event_impact` options in `services/profiler.py`, `frontend/src/components/StatLab/EventImpactModule.tsx`,
  additive 5th tab in `StatLabWorkbench.tsx` + `urlSync.ts`, and `statlab-event-impact` fixture.
- `L-SQL-API`: owns `backend/app/routers/sql_workbench.py`, `backend/app/services/sql_workbench.py`, extensions to
  `backend/app/services/sql_guard.py`, `backend/tests/test_sql_*.py`, and `sql-*` fixtures.
- `L-SQL-UI`: owns `frontend/src/components/SqlWorkbench/**`, additive trigger buttons in `HeaderBar.tsx` and
  `SqlDrawer.tsx`, and CodeMirror dependencies in `frontend/package*.json`.
- W6b lanes keep `backend/app/schemas.py` and `docs/contracts/**` untouched; any typed-field change needs a Contract
  Change Request in `BOARD.md`.
