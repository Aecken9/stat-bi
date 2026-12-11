"""Pydantic models for the StatLens BI API: the executable form of docs/contracts/API.md.

This module is the source of truth for `/openapi.json`, and therefore for
`frontend/src/api/types.ts`. Change it only through the contract lane.

Percent convention: values with `unit == "pct"`, their confidence bounds and every `*_pct`
field are expressed in percent (12.0 means 12%).
"""

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ApiModel(BaseModel):
    """Base model: unknown keys are errors, so a mistyped field never passes silently."""

    model_config = ConfigDict(extra="forbid")


# --- Shared types ---------------------------------------------------------------------------

Lens = Literal["traditional", "statistical"]
Badge = Literal["signal", "noise", "warning"]
Severity = Literal["info", "warn", "critical"]
BlindspotTarget = Literal["kpi", "trend", "channel", "campaigns", "aov"]
BlindspotKind = Literal[
    "phantom_crisis",
    "simpson",
    "small_sample",
    "whale_skew",
    "confounding",
    "changepoint",
    "multiple_testing",
]
StatLabModule = Literal["hypothesis", "regression", "timeseries", "distribution", "event_impact"]
ChartId = Literal["trend", "channel", "campaigns", "aov", "revenue_bridge"]
KpiId = Literal["sessions", "conversion", "revenue", "aov", "net_margin"]
KpiUnit = Literal["count", "pct", "usd"]
ErrorCode = Literal[
    "bad_filter",
    "dataset_not_found",
    "insufficient_data",
    "upload_invalid",
    "sql_forbidden",
    "sql_syntax_error",
    "sql_timeout",
    "sql_resource_limit",
]

Probability = Annotated[float, Field(ge=0, le=1)]

# --- Wave 5 shared types (API.md "Wave 5 pins" 1 and 4) -------------------------------------

VerdictState = Literal["clear_change", "inconclusive", "no_meaningful_change", "insufficient_data"]
VerdictUnit = Literal["pp", "pct", "usd", "count", "ms", "units"]
VerdictBasis = Literal["per_day", "total", "rate", "mean", "median", "rank"]
EvidenceLevel = Literal["randomized", "quasi_experimental", "adjusted_association", "descriptive"]
Segment = Literal["all", "retail", "wholesale"]
ContinuousMethod = Literal["welch_bca", "quantile", "mann_whitney"]
StudyDesign = Literal["randomized", "before_after", "observational_groups"]
ControlRole = Literal["pre_treatment", "post_treatment"]

# --- Wave 6 shared types (API.md "Wave 6 pins") ---------------------------------------------

ComparisonMode = Literal["mom", "qoq", "custom"]
TrendMetric = Literal["conversion_pct", "revenue", "orders", "aov", "sessions", "net_margin"]
SmallMultiplesDimension = Literal["device", "region"]
ExploreFamily = Literal["rate_mix", "segment_diff", "changepoint", "association"]
SessionTestSource = Literal[
    "hypothesis",
    "regression",
    "timeseries",
    "distribution",
    "event_impact",
    "explore",
    "root_cause",
    "kpi",
]
SqlColumnRole = Literal["numeric", "date", "categorical", "boolean", "id"]
# CCR #18 (2026-12-08): canonical hypothesis `result.test` identifiers (adds clustered t-variant).
HypothesisTestName = Literal[
    "two_proportion_z",
    "two_proportion_t_clustered",
    "welch_t",
    "quantile_diff",
    "mann_whitney_u",
    "bh_fdr_vs_pooled",
]


class Verdict(ApiModel):
    """The three-state answer to "did it change?", always about the *change*, never a level."""

    state: VerdictState = Field(
        description="no_meaningful_change: the CI lies inside ±threshold (TOST; wins even when "
        "the CI "
        "excludes 0) · clear_change: otherwise, the CI excludes 0 · inconclusive: neither · "
        "insufficient_data: too little data to test"
    )
    estimate: float | None = Field(description="The change (latest minus previous), in `unit`")
    ci_low: float | None = Field(description="CI of the change, in `unit`")
    ci_high: float | None
    ci_level: Probability = Field(description="Coverage of the interval, e.g. 0.95")
    relative_pct: float | None = Field(
        default=None, description="The change relative to the previous value, in percent"
    )
    unit: VerdictUnit
    threshold: float | None = Field(
        gt=0, description="Smallest change worth acting on, in `unit`; null: none set (no TOST)"
    )
    p_value: Probability | None
    tost_p: Probability | None = Field(description="TOST p against ±threshold; null without one")
    method: str = Field(description='Short text, e.g. "Newcombe score CI, cluster-robust"')
    basis: VerdictBasis


# Left open on purpose in v1 (see API.md); the Wave 2 lanes pin these down.
ChartData = dict[str, Any]
LensOverlay = dict[str, Any]
HypothesisResult = dict[str, Any]
Charts = dict[str, Any]


class Filters(ApiModel):
    dataset: str = Field(description='"novacart" or an uploaded dataset id')
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    channels: list[str] | None = None
    regions: list[str] | None = None
    devices: list[str] | None = None
    tiers: list[str] | None = None


class SqlTraceEntry(ApiModel):
    label: str
    sql: str
    params: list[Any]


SqlTrace = list[SqlTraceEntry]


class StatLabPreset(ApiModel):
    module: StatLabModule
    params: dict[str, Any]
    filters: Filters


class Blindspot(ApiModel):
    id: str
    kind: BlindspotKind
    severity: Severity
    target: BlindspotTarget = Field(description="Which dashboard card shows the badge")
    title: str
    summary: str
    evidence: dict[str, float | str]
    investigate: StatLabPreset
    evidence_level: EvidenceLevel | None = Field(
        default=None, description="What the design supports (Wave 5 pin 4); null until filled in"
    )


class ExecutiveSummary(ApiModel):
    headline: str
    takeaway: str
    action: str


class Assumption(ApiModel):
    name: str
    passed: bool
    note: str


class StatDetails(ApiModel):
    test: str
    statistics: dict[str, float]
    assumptions: list[Assumption]
    notes: str


class Interpretation(ApiModel):
    executive: ExecutiveSummary
    details: StatDetails
    evidence_level: EvidenceLevel | None = Field(
        default=None, description="What the design supports (Wave 5 pin 4); null until filled in"
    )


class KpiLens(ApiModel):
    """Deprecated by Wave 5 pin 2: L-KPI stops sending `lens` once the strip reads `verdict`."""

    ci_low: float
    ci_high: float
    median: float | None = None
    p_value: Probability
    badge: Badge


class SparklinePoint(ApiModel):
    period: str
    value: float


class ComparisonWindowSpec(ApiModel):
    """Explicit custom comparison periods (API.md Wave 6 pin 1b)."""

    current_from: dt.date
    current_to: dt.date
    previous_from: dt.date
    previous_to: dt.date


class Kpi(ApiModel):
    id: KpiId
    label: str
    value: float
    unit: KpiUnit
    previous: float
    delta_pct: float | None = Field(
        description="Relative change from `previous`, in percent; null when `previous` is 0"
    )
    lens: KpiLens | None = None
    # Wave 5 pin 2. Optional until L-KPI fills them in.
    verdict: Verdict | None = Field(
        default=None, description="Statistical lens only: the verdict on the change"
    )
    basis: VerdictBasis | None = Field(
        default=None, description="What the headline change compares: per_day for flows"
    )
    per_day_value: float | None = Field(default=None, description="Flows: `value` / days")
    per_day_previous: float | None = Field(default=None, description="Flows: `previous` / days")
    median: float | None = Field(default=None, description="AOV: median order value, latest")
    median_previous: float | None = Field(default=None, description="AOV: median, previous")
    segment_note: str | None = Field(
        default=None, description='e.g. "retail orders; 6 wholesale orders shown separately"'
    )
    comparison_window: str | None = Field(
        default=None, description='e.g. "Nov 2026 vs Oct 2026 · per day"'
    )
    # Wave 6 pin 1c (L-VIZ)
    sparkline: list[SparklinePoint] | None = Field(
        default=None, description="Optional monthly sparkline points over the filtered range"
    )


class KpiThresholds(ApiModel):
    """Smallest change worth acting on, per KPI, in its verdict unit (Wave 5 pin 2)."""

    sessions: float | None = Field(default=None, gt=0, description="% per day; default 5")
    conversion: float | None = Field(default=None, gt=0, description="pp; default 0.5")
    revenue: float | None = Field(default=None, gt=0, description="% per day; default 5")
    aov: float | None = Field(default=None, gt=0, description="USD; default 5")
    net_margin: float | None = Field(default=None, gt=0, description="% per day; default 5")


class Coef(ApiModel):
    term: str
    estimate: float
    ci_low: float
    ci_high: float
    p_value: Probability


class ErrorDetail(ApiModel):
    code: ErrorCode
    message: str
    # Wave 6 pin 4b: optional 1-based position for SQL Workbench syntax errors.
    line: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)


class ErrorResponse(ApiModel):
    error: ErrorDetail


# --- Health and datasets --------------------------------------------------------------------


class HealthResponse(ApiModel):
    status: Literal["ok"]
    dataset_version: str


class Dataset(ApiModel):
    id: str
    name: str
    source: Literal["builtin", "upload"]
    row_counts: dict[str, int]


class UploadedColumn(ApiModel):
    name: str
    dtype: str
    role: Literal["numeric", "date", "categorical", "id"]
    n_missing: int = Field(ge=0)
    n_unique: int = Field(ge=0)


class DatasetUploadResponse(ApiModel):
    dataset_id: str
    table: str
    columns: list[UploadedColumn]


# --- Uploaded-dataset overview (Wave 3, API.md "Wave 3 pins") ---------------------------------

OverviewCheckKind = Literal["skew", "small_n", "missing", "multiple_comparisons"]


class DatasetOverviewRequest(ApiModel):
    lens: Lens


class ColumnHistogram(ApiModel):
    bin_edges: list[float]
    counts: list[int]


class NumericSummary(ApiModel):
    n: int = Field(ge=0)
    n_missing: int = Field(ge=0)
    mean: float | None = None
    median: float | None = None
    sd: float | None = None
    min: float | None = None
    max: float | None = None
    skew: float | None = None


class NumericCard(ApiModel):
    column: str
    role: Literal["numeric"]
    summary: NumericSummary
    histogram: ColumnHistogram


class CategoryCount(ApiModel):
    value: str
    count: int = Field(ge=0)
    pct: float


class CategoricalCard(ApiModel):
    column: str
    role: Literal["categorical"]
    n_unique: int = Field(ge=0)
    top: list[CategoryCount] = Field(description="At most 10 values, most frequent first")


class PeriodCount(ApiModel):
    period: dt.date
    count: int = Field(ge=0)


class DateCard(ApiModel):
    column: str
    role: Literal["date"]
    min: dt.date | None = None
    max: dt.date | None = None
    granularity: Literal["day", "week", "month"]
    series: list[PeriodCount]


OverviewCard = Annotated[NumericCard | CategoricalCard | DateCard, Field(discriminator="role")]


class OverviewCheck(ApiModel):
    kind: OverviewCheckKind
    severity: Severity
    column: str
    title: str
    message: str
    evidence: dict[str, float | str]
    investigate: StatLabPreset | None = Field(
        description="Null when no Stat Lab module can run on the table; the message says why"
    )
    evidence_level: EvidenceLevel | None = Field(
        default=None, description="What the design supports (Wave 5 pin 4); null until filled in"
    )


class DatasetOverviewResponse(ApiModel):
    dataset_id: str
    table: str
    n_rows: int = Field(ge=0)
    date_column: str | None = None
    cards: list[OverviewCard] = Field(description="One per non-id column, in file order")
    checks: list[OverviewCheck] | None = Field(
        default=None, description="Statistical Lens only; omitted in traditional mode"
    )
    sql: SqlTrace


# --- Dashboard ------------------------------------------------------------------------------


class FilterOptionsResponse(ApiModel):
    channels: list[str]
    regions: list[str]
    devices: list[str]
    tiers: list[str]
    date_min: dt.date
    date_max: dt.date


class KpisRequest(ApiModel):
    filters: Filters
    lens: Lens
    thresholds: KpiThresholds | None = Field(
        default=None, description="Per-KPI thresholds; a missing KPI uses its default"
    )
    # Wave 6 pins 1b and 1c (L-VIZ)
    comparison_mode: ComparisonMode | None = Field(
        default=None, description="mom | qoq | custom; default preserves MoM"
    )
    comparison_window: ComparisonWindowSpec | None = Field(
        default=None, description="Required when comparison_mode is custom"
    )
    include_sparklines: bool | None = Field(
        default=None, description="True: include monthly sparkline series on each KPI"
    )


class KpisResponse(ApiModel):
    kpis: list[Kpi]
    sql: SqlTrace
    comparison_window: str | None = Field(default=None, description='e.g. "Nov 2026 vs Oct 2026"')


class ChartOptions(ApiModel):
    segment: Segment | None = Field(default=None, description="aov chart only; default all")
    target: Literal["revenue", "net_profit"] | None = Field(
        default=None, description="revenue_bridge only; default revenue"
    )
    # Wave 6 pins 1b and 1d (L-VIZ)
    metric: TrendMetric | None = Field(
        default=None, description="trend chart metric picker; default conversion_pct"
    )
    split_by: SmallMultiplesDimension | None = Field(
        default=None, description="trend chart small multiples by device or region"
    )
    comparison_mode: ComparisonMode | None = Field(
        default=None, description="Global comparison mode override (mom | qoq | custom)"
    )
    comparison_window: ComparisonWindowSpec | None = Field(
        default=None, description="Explicit date bounds when comparison_mode is custom"
    )


class ChartRequest(ApiModel):
    filters: Filters
    lens: Lens
    options: ChartOptions | None = None


# --- Revenue bridge (Wave 5 pin 3) ---

BridgeStepId = Literal["calendar_days", "traffic_per_day", "conversion", "aov", "margin_pct"]


class RevenueBridgeStep(ApiModel):
    id: BridgeStepId
    label: str
    previous: float = Field(description="The factor in the previous window, in `unit`")
    current: float
    unit: Literal["count", "pct", "usd"] = Field(
        description="days and sessions/day: count; conversion and margin: pct; AOV: usd"
    )
    log_change: float = Field(description="ln(current / previous); steps sum to the total")
    effect_pct: float = Field(description="100 × (exp(log_change) − 1)")
    effect_usd: float = Field(
        description="L(current_total, previous_total) × log_change, L the log mean (LMDI)"
    )


class RevenueBridgeData(ApiModel):
    target: Literal["revenue", "net_profit"]
    previous_total: float | None = Field(description="USD; null in the stub")
    current_total: float | None
    total_usd: float | None
    total_pct: float | None
    total_log_change: float | None
    steps: list[RevenueBridgeStep] = Field(description="Calendar, traffic, conversion, AOV, margin")
    segment_note: str | None = Field(
        default=None, description='e.g. "includes 6 wholesale orders" (the AOV tile is retail only)'
    )


class RevenueBridgeStepInterval(ApiModel):
    id: BridgeStepId
    ci_low_usd: float | None = Field(description="Null for calendar_days, which is exact")
    ci_high_usd: float | None
    ci_low_pct: float | None
    ci_high_pct: float | None


class RevenueBridgeOverlay(ApiModel):
    method: str
    resamples: int = Field(ge=0)
    ci_level: Probability
    steps: list[RevenueBridgeStepInterval]


class ChartResponse(ApiModel):
    chart_id: ChartId
    # The typed members are the revenue bridge's; the other charts stay open (API.md).
    data: RevenueBridgeData | ChartData
    lens_overlay: RevenueBridgeOverlay | LensOverlay | None = None
    sql: SqlTrace
    # Wave 5 pins 4 and 5 (D14, D15, D16). Optional until the W5b lanes fill them in.
    comparison_window: str | None = Field(
        default=None, description='Printed on every card, e.g. "2026-Q3 vs 2026-Q2"'
    )
    verdict: Verdict | None = Field(
        default=None, description="Statistical lens only: the card's one verdict pill"
    )
    evidence_level: EvidenceLevel | None = None


# --- Lens-card additions inside open dicts (Wave 5 pin 10) ---
# These pin the keys W5b adds inside `data` / `lens_overlay`, which stay open dicts. They are not
# in the OpenAPI document: builders may `model_dump()` them, and test_schemas validates the
# examples in frontend/src/mocks/w5/ against them. Other keys pass (`extra="allow"`).


class OpenAdditions(BaseModel):
    model_config = ConfigDict(extra="allow")


Interval = tuple[float, float]


class KitagawaAdditions(OpenAdditions):
    total_change_ci_pp: Interval | None
    rate_effect_ci_pp: Interval | None
    mix_effect_ci_pp: Interval | None


class ChannelRowAdditions(OpenAdditions):
    change_pp: float = Field(description="q3 rate minus q2 rate, in points")
    change_ci_pp: Interval | None


class ChannelLensAdditions(OpenAdditions):
    kitagawa: KitagawaAdditions
    channels: list[ChannelRowAdditions]
    channels_up: int = Field(ge=0)
    sign_test_p: Probability | None
    cmh_p: Probability | None = Field(description="Cochran-Mantel-Haenszel, strata = channels")
    resamples: int = Field(ge=0, description="Bootstrap resamples behind the CIs")


class CampaignHierarchy(OpenAdditions):
    level: Literal["channel"]
    method: str
    tau_pp: float = Field(ge=0, description="Between-campaign SD of the true rate, in points")
    tau_ci_pp: Interval | None


class CampaignRowAdditions(OpenAdditions):
    adjusted_pct: float = Field(description="Within-channel (hierarchical) adjusted rate")
    cred_low_pct: float
    cred_high_pct: float
    rank_low: int = Field(ge=1)
    rank_high: int = Field(ge=1)
    revenue_per_session: float = Field(description="USD")


class CampaignsLensAdditions(OpenAdditions):
    hierarchy: CampaignHierarchy
    rows: list[CampaignRowAdditions]


class TrendAnnotationAdditions(OpenAdditions):
    kind: Literal["related_event", "changepoint"]
    label: str = Field(description='e.g. "related event (mobile checkout latency)"')


class ExpectedRangePoint(ApiModel):
    period: str
    metric: str
    low: float
    high: float


class TrendLensAdditions(OpenAdditions):
    changepoints: list[TrendAnnotationAdditions]
    expected_range: list[ExpectedRangePoint] | None


class SmallMultipleSeries(ApiModel):
    """One facet of the trend chart's small multiples (API.md Wave 6 pin 1d)."""

    group: str
    points: list[dict[str, Any]]


class TrendDataAdditions(OpenAdditions):
    small_multiples: list[SmallMultipleSeries] | None = None


class BlindspotsRequest(ApiModel):
    filters: Filters


class BlindspotsResponse(ApiModel):
    blindspots: list[Blindspot]
    sql: SqlTrace


# --- Stat Lab -------------------------------------------------------------------------------


class HypothesisRequest(ApiModel):
    filters: Filters
    metric: str
    group_by: str
    groups: tuple[str, str] | None = None
    # default_factory keeps `default` out of the JSON schema, so the generated TS field is optional.
    alpha: float = Field(default_factory=lambda: 0.05, gt=0, lt=1, description="Default 0.05")
    # Wave 5 pin 6
    threshold: float | None = Field(
        default=None, gt=0, description="Smallest change worth acting on, in the verdict's unit"
    )
    continuous_method: ContinuousMethod | None = Field(
        default=None, description="Continuous metrics only; default welch_bca"
    )
    cluster_by: str | None = Field(
        default=None, description="Uploads: an id column to cluster on; NovaCart: customer_id"
    )


class PowerAtTarget(ApiModel):
    target: float = Field(description="The effect to detect, in `unit`")
    unit: VerdictUnit
    power: Probability = Field(description="Power at this volume to detect `target`")
    n_needed: int | None = Field(ge=0, description="Per group, for 80% power")


class DollarImpact(ApiModel):
    per_month: float = Field(description="USD per month if the change holds")
    ci_low: float | None
    ci_high: float | None


class HypothesisResponse(ApiModel):
    result: HypothesisResult
    interpretation: Interpretation
    charts: Charts
    sql: SqlTrace
    # Wave 5 pin 6. Optional until L-LAB-TESTS fills them in.
    design: StudyDesign | None = Field(
        default=None, description="before_after when the grouping is a date part"
    )
    verdict: Verdict | None = Field(default=None, description="Null for the all-groups form")
    power_at_target: PowerAtTarget | None = None
    mde_text: str | None = Field(
        default=None,
        description='e.g. "At this volume a monthly comparison can reliably '
        'detect changes of 1.9 pp (about 15%)."',
    )
    dollar_impact: DollarImpact | None = None
    clustered_by: str | None = Field(default=None, description="Null: rows are independent")
    continuous_method: ContinuousMethod | None = Field(
        default=None, description="The method used; null for binary metrics"
    )


class RegressionRequest(ApiModel):
    filters: Filters
    outcome: str
    predictors: list[str] = Field(min_length=1)
    controls: list[str]
    family: Literal["ols", "logit"]
    # Wave 5 pin 7
    control_roles: dict[str, ControlRole] | None = Field(
        default=None, description="Per control: measured before or after the treatment"
    )
    outcome_basis: Literal["per_order", "per_customer"] | None = Field(
        default=None, description="per_customer: margin per exposed customer, zeros included"
    )
    exclude_segment: Literal["wholesale"] | None = None


class RegressionFit(ApiModel):
    r2: float | None = None
    auc: float | None = None
    n: int = Field(ge=0)


class Vif(ApiModel):
    term: str
    vif: float


class EValue(ApiModel):
    estimate: float = Field(ge=1, description="E-value of the point estimate")
    ci_limit: float | None = Field(ge=1, description="E-value of the CI limit nearer the null")


class InfluentialRow(ApiModel):
    row_id: int | str
    cooks_d: float = Field(ge=0)
    leverage: float | None = None
    outcome: float | None = None


class Influence(ApiModel):
    top_rows: list[InfluentialRow] = Field(description="Largest Cook's distance first")
    max_cooks_d: float = Field(ge=0)
    threshold: float = Field(description="The flag line, e.g. 4 / n")


class RegressionSensitivity(ApiModel):
    kind: Literal["main", "robust_huber", "without_wholesale", "per_customer"]
    label: str
    estimate: float = Field(description="The treatment coefficient")
    ci_low: float | None
    ci_high: float | None
    p_value: Probability | None
    n: int = Field(ge=0)


class ControlWarning(ApiModel):
    control: str
    role: ControlRole
    message: str = Field(description="Why conditioning on it can bias the estimate")


class RegressionResponse(ApiModel):
    naive: list[Coef]
    adjusted: list[Coef]
    fit: RegressionFit
    vif: list[Vif]
    interpretation: Interpretation
    charts: Charts
    sql: SqlTrace
    # Wave 5 pin 7. Optional until L-LAB-DRIVER fills them in.
    wording: Literal["adjusted association"] | None = None
    treatment: str | None = Field(default=None, description="The term the diagnostics are about")
    e_value: EValue | None = None
    treatment_vif: float | None = None
    rows_dropped: int | None = Field(default=None, ge=0, description="Missing values")
    standardized: list[Coef] | None = Field(
        default=None, description="Adjusted model, numeric inputs per 2 SD (Gelman)"
    )
    influence: Influence | None = None
    sensitivity: list[RegressionSensitivity] | None = None
    plausibility_warning: str | None = None
    control_warnings: list[ControlWarning] | None = None
    outcome_basis: Literal["per_order", "per_customer"] | None = Field(
        default=None, description="Echo of the request; null: per_order"
    )
    exclude_segment: Literal["wholesale"] | None = Field(
        default=None, description="Echo of the request; null: nothing excluded"
    )
    clustered_by: str | None = Field(default=None, description="Null: unclustered SEs")


class TimeseriesRequest(ApiModel):
    filters: Filters
    metric: str
    freq: Literal["D", "W"]
    horizon: int = Field(default_factory=lambda: 30, ge=1, le=365, description="Default 30")
    statistic: Literal["mean", "p75", "p95"] | None = Field(
        default=None, description="checkout_latency_ms only; default mean"
    )


class StlPoint(ApiModel):
    date: dt.date
    observed: float
    trend: float
    seasonal: float
    resid: float


class Changepoint(ApiModel):
    date: dt.date
    magnitude: float = Field(
        description=(
            "Signed level shift (after minus before), metric units; for a step found riding on a "
            "trend, the step net of the slope"
        )
    )
    p_value: Probability


class ForecastPoint(ApiModel):
    date: dt.date
    mean: float
    lo80: float
    hi80: float
    lo95: float
    hi95: float


class LevelShift(ApiModel):
    date: dt.date = Field(description="First day of the new level")
    size: float = Field(description="Signed step (after minus before), metric units")
    ci_low: float | None
    ci_high: float | None
    removed_from_stl: bool = Field(description="True: `stl` decomposes the series minus the step")


class CusumP(ApiModel):
    value: Probability = Field(description="Block-bootstrap p; the floor is 1 / (resamples + 1)")
    resamples: int = Field(ge=1)
    floor_hit: bool = Field(description='True: print "p < floor", not the value')
    block_length: int | None = Field(default=None, ge=1, description="Periods per block")


class VarianceChange(ApiModel):
    detected: bool
    date: dt.date | None
    ratio: float | None = Field(description="SD after / SD before")
    p_value: Probability | None


class Backtest(ApiModel):
    coverage_80: float = Field(ge=0, le=1, description="Share of held-out points inside the 80%")
    coverage_95: float = Field(ge=0, le=1)
    windows: int = Field(ge=0, description="Rolling origins")
    horizon: int | None = Field(default=None, ge=1, description="Periods ahead per window")


class TimeseriesResponse(ApiModel):
    stl: list[StlPoint]
    changepoints: list[Changepoint]
    forecast: list[ForecastPoint]
    interpretation: Interpretation
    sql: SqlTrace
    # Wave 5 pin 9. Optional until L-LAB-TS fills them in.
    statistic: Literal["mean", "p75", "p95"] | None = None
    level_shift: LevelShift | None = None
    cusum_p: CusumP | None = None
    variance_change: VarianceChange | None = None
    backtest: Backtest | None = None
    forecast_fit_from: dt.date | None = Field(
        default=None, description="First date the forecast model is fitted on (post-break)"
    )
    forecast_caveats: list[str] | None = Field(
        default=None, description='e.g. "12 months of data: no annual or holiday seasonality"'
    )


class DistributionRequest(ApiModel):
    filters: Filters
    metric: str
    trim_pct: float = Field(ge=0, le=5)
    # Wave 5 pin 8
    segment: Segment | None = Field(default=None, description="NovaCart only; default all")
    qq: Literal["normal", "lognormal"] | None = Field(
        default=None, description="Default lognormal for positive money, else normal"
    )


class DistributionSummary(ApiModel):
    mean: float
    median: float
    trimmed_mean: float
    skew: float
    kurtosis: float
    n: int = Field(ge=0)


class Outlier(ApiModel):
    id: int | str
    value: float


class SensitivityPoint(ApiModel):
    trim_pct: float = Field(ge=0, le=5)
    mean: float


class QqPoint(ApiModel):
    theoretical: float
    sample: float


class Concentration(ApiModel):
    top_0_1_pct_share: float = Field(description="Percent of the total held by the top 0.1%")
    top_1_pct_share: float


class LorenzPoint(ApiModel):
    population_pct: float = Field(ge=0, le=100, description="Smallest values first")
    value_pct: float


class TailSensitivityPoint(ApiModel):
    top_pct: float = Field(ge=0, description="Share of the largest values removed")
    n_removed: int = Field(ge=0)
    mean: float
    median: float


class DistributionResponse(ApiModel):
    summary: DistributionSummary
    histogram: dict[str, Any]
    kde: dict[str, Any]
    qq: dict[str, Any]
    outliers: list[Outlier]
    sensitivity: list[SensitivityPoint]
    interpretation: Interpretation
    sql: SqlTrace
    # Wave 5 pin 8. Optional until L-LAB-DIST fills them in.
    segment: Segment | None = None
    qq_kind: Literal["normal", "lognormal"] | None = None
    fence_method: Literal["iqr", "medcouple", "log_iqr"] | None = None
    clipped_points: list[QqPoint] | None = Field(
        default=None, description="Q-Q points outside the drawn range, to annotate"
    )
    concentration: Concentration | None = None
    lorenz: list[LorenzPoint] | None = None
    tail_sensitivity: list[TailSensitivityPoint] | None = Field(
        default=None, description='Top tail only: a "robustness check", not an answer'
    )


# --- Stat Lab options (Wave 3) --------------------------------------------------------------

Grain = Literal["session", "order", "row"]


class MetricOption(ApiModel):
    name: str
    label: str
    kind: Literal["binary", "continuous"]
    grain: Grain


class GroupOption(ApiModel):
    name: str
    grains: list[Grain]
    values: list[str] | None = Field(
        description="The groups this grouping can take on the whole dataset; null for predictors"
    )


class OutcomeOption(ApiModel):
    name: str
    family: Literal["ols", "logit"]
    grain: Grain


class HypothesisOptions(ApiModel):
    metrics: list[MetricOption]
    group_by: list[GroupOption]
    cluster_columns: list[str] | None = Field(
        default=None, description="Candidate `cluster_by` columns (id-role columns of an upload)"
    )


class RegressionOptions(ApiModel):
    outcomes: list[OutcomeOption]
    predictors: list[GroupOption]


class MetricList(ApiModel):
    metrics: list[str]


class EventImpactOptions(ApiModel):
    """Vocabulary for the Event Impact (DiD) studio (API.md Wave 6 pin 3)."""

    metrics: list[MetricOption]
    segment_by: list[GroupOption]
    date_min: dt.date | None = None
    date_max: dt.date | None = None
    default_preset: StatLabPreset | None = None


class StatLabOptionsResponse(ApiModel):
    dataset: str
    filters: list[Literal["date", "channels", "regions", "devices", "tiers"]] = Field(
        description="Which global filters apply to this dataset"
    )
    hypothesis: HypothesisOptions
    regression: RegressionOptions
    timeseries: MetricList
    distribution: MetricList
    # Wave 6 pin 3 (L-DID). Optional until L-DID populates it; null on datasets without a date col.
    event_impact: EventImpactOptions | None = None


# --- Wave 6: Channel economics (API.md Wave 6 pin 1e; L-VIZ) --------------------------------


class ChannelEconomicsRequest(ApiModel):
    filters: Filters
    lens: Lens
    level: Literal["channel", "campaign"] | None = Field(
        default=None, description="Aggregation level; default channel"
    )
    comparison_mode: ComparisonMode | None = None
    comparison_window: ComparisonWindowSpec | None = None


class ChannelEconomicsCi(ApiModel):
    """95% bootstrap intervals for channel/campaign economics (statistical lens only)."""

    cost_per_order_ci: Interval | None = None
    roas_ci: Interval | None = None
    margin_per_session_ci: Interval | None = None
    net_contribution_per_session_ci: Interval | None = None


class ChannelEconomicsRow(ApiModel):
    name: str
    channel: str | None = None
    campaign_id: int | None = None
    sessions: int = Field(ge=0)
    orders: int = Field(ge=0)
    spend: float | None = Field(description="USD; null when spend-scope filters hide spend")
    revenue: float = Field(description="USD")
    net_margin: float = Field(description="USD")
    cost_per_order: float | None = Field(description="spend / orders in USD; null if unpaid/0")
    roas: float | None = Field(description="revenue / spend ratio; null if unpaid/0")
    margin_per_session: float | None = Field(description="net_margin / sessions in USD")
    net_contribution_per_session: float | None = Field(
        description="(net_margin - spend) / sessions in USD; null if spend is hidden"
    )
    small_cell: bool = Field(default=False, description="True when sessions < 30 or orders < 5")
    ci: ChannelEconomicsCi | None = Field(
        default=None, description="Statistical lens only; null in traditional mode or small cells"
    )


class ChannelEconomicsSummary(ApiModel):
    sessions: int = Field(ge=0)
    orders: int = Field(ge=0)
    spend: float | None
    revenue: float
    net_margin: float
    cost_per_order: float | None = Field(
        description="Paid-channels-only (spend > 0) spend / orders in USD"
    )
    roas: float | None = Field(description="Paid-channels-only (spend > 0) revenue / spend ratio")
    margin_per_session: float | None
    net_contribution_per_session: float | None
    paid_only_ratios: bool = Field(
        default=True,
        description="True: overall cost_per_order and roas cover paid channels (spend > 0) only",
    )


class ChannelEconomicsResponse(ApiModel):
    level: Literal["channel", "campaign"]
    comparison_window: str | None = None
    rows: list[ChannelEconomicsRow]
    overall: ChannelEconomicsSummary
    spend_note: str | None = None
    verdict: Verdict | None = None
    evidence_level: EvidenceLevel
    sql: SqlTrace


# --- Wave 6: Insight engine (API.md Wave 6 pin 2; L-INSIGHTS) -------------------------------


class ExploreRequest(ApiModel):
    filters: Filters
    families: list[ExploreFamily] | None = Field(
        default=None, description="Finding families to scan; omitted means all four"
    )
    alpha: float = Field(default_factory=lambda: 0.05, gt=0, lt=1, description="Default 0.05")
    min_n: int = Field(
        default_factory=lambda: 30,
        ge=5,
        le=1000,
        description="Small-cell floor; slices below this are flagged and shrunk",
    )
    max_findings: int = Field(
        default_factory=lambda: 20, ge=1, le=100, description="Max ranked findings returned"
    )
    comparison_mode: ComparisonMode | None = Field(
        default=None, description="Period-comparison mode for rate_mix and segment_diff checks"
    )
    comparison_window: ComparisonWindowSpec | None = Field(
        default=None, description="Explicit date bounds when comparison_mode is custom"
    )


class ExploreFinding(ApiModel):
    id: str
    family: ExploreFamily
    title: str
    summary: str
    metric: str
    dimension: str | None = None
    segment: str | None = None
    verdict: Verdict
    evidence_level: EvidenceLevel
    p_value: Probability | None
    q_value: Probability | None = Field(description="BH-FDR adjusted across the entire scan")
    significant_after_fdr: bool
    dollar_impact: DollarImpact | None = None
    effect_rank_score: float = Field(ge=0)
    small_cell: bool = False
    adjusted_estimate: float | None = Field(
        default=None, description="Small-sample adjusted estimate when small_cell is true"
    )
    investigate: StatLabPreset
    sql: SqlTrace = Field(description="Exact parameterized SQL that produced this finding")


class ExploreResponse(ApiModel):
    dataset: str
    comparison_window: str | None = None
    fdr_method: Literal["bh"]
    alpha: Probability
    n_tests: int = Field(ge=0)
    n_significant: int = Field(ge=0)
    min_n: int = Field(ge=5)
    small_cells_suppressed: int = Field(ge=0)
    findings: list[ExploreFinding]
    sql: SqlTrace


class WhatChangedRequest(ApiModel):
    filters: Filters
    limit: int = Field(default_factory=lambda: 3, ge=1, le=10, description="Default 3 findings")
    comparison_mode: ComparisonMode | None = None
    comparison_window: ComparisonWindowSpec | None = None


class WhatChangedFinding(ApiModel):
    id: str
    rank: int = Field(ge=1)
    category: ExploreFamily
    title: str
    summary: str
    metric: str
    verdict: Verdict
    evidence_level: EvidenceLevel
    dollar_impact: DollarImpact | None = None
    q_value: Probability | None = None
    investigate: StatLabPreset
    sql: SqlTrace


class WhatChangedResponse(ApiModel):
    dataset: str
    comparison_window: str
    headline: str
    findings: list[WhatChangedFinding]
    n_total_scanned: int = Field(ge=0)
    sql: SqlTrace


class RootCauseRequest(ApiModel):
    filters: Filters
    metric: str = Field(default_factory=lambda: "converted", description="Default converted")
    dimensions: list[str] | None = Field(
        default=None, description="Dimensions to decompose; omitted means all eligible"
    )
    comparison_mode: ComparisonMode | None = None
    comparison_window: ComparisonWindowSpec | None = None


class RootCauseSegmentDriver(ApiModel):
    segment: str
    n_previous: int = Field(ge=0)
    n_current: int = Field(ge=0)
    previous_value: float
    current_value: float
    change: float
    change_ci: Interval | None = None
    previous_share_pct: float = Field(ge=0, le=100)
    current_share_pct: float = Field(ge=0, le=100)
    rate_effect: float
    mix_effect: float
    small_cell: bool = False
    adjusted_value: float | None = None


class RootCauseDimension(ApiModel):
    dimension: str
    total_change: float
    total_change_ci: Interval | None = None
    rate_effect: float
    rate_effect_ci: Interval | None = None
    mix_effect: float
    mix_effect_ci: Interval | None = None
    mix_share_pct: float | None = Field(
        default=None, ge=0, le=100, description="Share of |rate| + |mix| attributable to mix"
    )
    simpson_detected: bool
    segments_up: int = Field(ge=0)
    segments_total: int = Field(ge=0)
    sign_test_p: Probability | None = None
    cmh_p: Probability | None = None
    small_cells: int = Field(ge=0)
    drivers: list[RootCauseSegmentDriver]
    verdict: Verdict
    evidence_level: EvidenceLevel
    investigate: StatLabPreset
    sql: SqlTrace


class RootCauseResponse(ApiModel):
    dataset: str
    metric: str
    unit: VerdictUnit
    comparison_window: str
    overall_previous: float
    overall_current: float
    total_change: float
    dimensions: list[RootCauseDimension]
    sql: SqlTrace


class SessionTestRecord(ApiModel):
    id: str
    ran_at: str = Field(description="ISO-8601 UTC timestamp")
    source: SessionTestSource
    label: str
    metric: str
    p_value: Probability | None = None
    verdict_state: VerdictState | None = None
    sql: SqlTrace
    # Wave 6 pin 2d (B4): account for multi-test scans (e.g. Explore n_tests) cleanly in BH-FDR.
    family_size: int | None = Field(
        default=None,
        ge=1,
        description="Total hypotheses tested by a scan (default 1); expands BH-FDR family size",
    )
    scan_id: str | None = Field(
        default=None, description="Optional identifier grouping findings from one Explore scan"
    )
    scan_p_values: list[Probability] | None = Field(
        default=None,
        description="Optional full p-value vector of a multi-test scan for exact BH-FDR",
    )


class SessionBudgetRequest(ApiModel):
    alpha: float = Field(default_factory=lambda: 0.05, gt=0, lt=1, description="Default 0.05")
    tests: list[SessionTestRecord]


class SessionBudgetEntry(ApiModel):
    id: str
    ran_at: str
    source: SessionTestSource
    label: str
    metric: str
    p_value: Probability | None
    q_value: Probability | None
    raw_significant: bool
    fdr_significant: bool
    flipped_by_fdr: bool
    verdict_state: VerdictState | None = None
    sql: SqlTrace


class SessionBudgetResponse(ApiModel):
    n_tests: int = Field(ge=0)
    n_with_p: int = Field(ge=0)
    alpha: Probability
    fdr_method: Literal["bh"]
    n_raw_significant: int = Field(ge=0)
    n_fdr_significant: int = Field(ge=0)
    badge_text: str = Field(description='e.g. "7 tests this session · FDR-adjusted"')
    warning: str | None = None
    entries: list[SessionBudgetEntry]
    sql: SqlTrace = Field(description="Aggregated SQL audit trail of every logged session test")


# --- Wave 6: Event Impact / Difference-in-Differences (API.md Wave 6 pin 3; L-DID) ----------


class EventImpactRequest(ApiModel):
    filters: Filters
    metric: str
    event_date: dt.date = Field(description="First day of the post-event window (ISO date)")
    segment_by: str = Field(description='Grouping dimension, e.g. "device"')
    treated: str = Field(description='Treated segment, e.g. "mobile"')
    control: str = Field(description='Control segment, e.g. "desktop"')
    pre_weeks: int = Field(default_factory=lambda: 8, ge=2, le=52, description="Default 8 weeks")
    post_weeks: int = Field(default_factory=lambda: 8, ge=2, le=52, description="Default 8 weeks")
    freq: Literal["W", "D"] = Field(default_factory=lambda: "W", description="Default W")
    alpha: float = Field(default_factory=lambda: 0.05, gt=0, lt=1, description="Default 0.05")
    threshold: float | None = Field(
        default=None, gt=0, description="Action threshold in `unit`; omitted uses metric default"
    )


class PreTrendCheck(ApiModel):
    joint_p_value: Probability | None = Field(
        description="p-value from pre-gap slope t-test (df = pre_weeks - 2) or equal-gap F-test"
    )
    passed: bool
    lead_periods: int = Field(ge=0)
    max_abs_lead: float | None = None
    slope: float | None = Field(
        default=None, description="Linear slope per relative week across pre-event gaps, in `unit`"
    )
    slope_se: float | None = Field(default=None, ge=0)
    test: Literal["slope_t", "gap_f"] | None = Field(
        default=None, description="Pre-trend test method on the weekly treated-minus-control gaps"
    )
    note: str


class DidGroupMeans(ApiModel):
    treated_pre: float
    treated_post: float
    control_pre: float
    control_post: float
    treated_diff: float
    control_diff: float
    n_treated_pre: int = Field(ge=0)
    n_treated_post: int = Field(ge=0)
    n_control_pre: int = Field(ge=0)
    n_control_post: int = Field(ge=0)


class EventStudyPoint(ApiModel):
    rel_period: int = Field(description="Periods relative to event_date (-1 is omitted reference)")
    period_start: dt.date
    estimate: float
    ci_low: float | None = None
    ci_high: float | None = None
    p_value: Probability | None = None
    is_reference: bool = False


class ParallelTrendPoint(ApiModel):
    rel_period: int
    period_start: dt.date
    treated_value: float
    control_value: float
    treated_n: int = Field(ge=0)
    control_n: int = Field(ge=0)


class EventImpactResponse(ApiModel):
    metric: str
    event_date: dt.date
    segment_by: str
    treated: str
    control: str
    freq: Literal["W", "D"]
    att: float = Field(description="Difference-in-differences ATT estimate, in `unit`")
    se: float = Field(ge=0, description="Week-clustered standard error, in `unit`")
    ci_low: float
    ci_high: float
    p_value: Probability
    unit: VerdictUnit
    cluster_unit: Literal["week"]
    n_clusters: int = Field(ge=1)
    # CCR #24: Welch-Satterthwaite df is fractional for G < 12
    df: float | None = Field(default=None, ge=1)
    verdict: Verdict
    pre_trend: PreTrendCheck
    group_means: DidGroupMeans
    event_study: list[EventStudyPoint]
    parallel_trends: list[ParallelTrendPoint]
    dollar_impact: DollarImpact | None = None
    interpretation: Interpretation
    sql: SqlTrace


# --- Wave 6: SQL Workbench (API.md Wave 6 pin 4; L-SQL-API / L-SQL-UI) ----------------------


class SqlSchemaColumn(ApiModel):
    name: str
    dtype: str
    role: SqlColumnRole
    nullable: bool = True


class SqlSchemaObject(ApiModel):
    name: str
    kind: Literal["view", "table"]
    row_count: int = Field(ge=0)
    columns: list[SqlSchemaColumn]


class SqlSchemaResponse(ApiModel):
    dataset: str
    dataset_name: str
    source: Literal["builtin", "upload"]
    total_rows: int = Field(ge=0)
    objects: list[SqlSchemaObject] = Field(description="Governed vw_* views first, then tables")


class SqlQueryRequest(ApiModel):
    dataset: str
    sql: str = Field(min_length=1, max_length=20_000)
    params: list[Any] | None = Field(
        default=None, description="Optional bound ? parameters (e.g. from SQL Inspector)"
    )
    limit: int = Field(
        default_factory=lambda: 1000,
        ge=1,
        le=10_000,
        description="Display row cap; default 1000, max 10000",
    )


class SqlResultColumn(ApiModel):
    name: str
    dtype: str
    role: SqlColumnRole


class SqlQueryResponse(ApiModel):
    dataset: str
    columns: list[SqlResultColumn]
    rows: list[list[Any]]
    row_count: int = Field(ge=0)
    truncated: bool
    limit: int = Field(ge=1, le=10_000)
    elapsed_ms: float = Field(ge=0)
    sql: SqlTrace


class SqlExportRequest(ApiModel):
    dataset: str
    sql: str = Field(min_length=1, max_length=20_000)
    params: list[Any] | None = None
