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
