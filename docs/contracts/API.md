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
`statlab-distribution`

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
