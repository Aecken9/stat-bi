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
StatLabModule = Literal["hypothesis", "regression", "timeseries", "distribution"]
ChartId = Literal["trend", "channel", "campaigns", "aov"]
KpiId = Literal["sessions", "conversion", "revenue", "aov", "net_margin"]
KpiUnit = Literal["count", "pct", "usd"]
ErrorCode = Literal["bad_filter", "dataset_not_found", "insufficient_data", "upload_invalid"]

Probability = Annotated[float, Field(ge=0, le=1)]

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


class KpiLens(ApiModel):
    ci_low: float
    ci_high: float
    median: float | None = None
    p_value: Probability
    badge: Badge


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


class Coef(ApiModel):
    term: str
    estimate: float
    ci_low: float
    ci_high: float
    p_value: Probability


class ErrorDetail(ApiModel):
    code: ErrorCode
    message: str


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


class KpisResponse(ApiModel):
    kpis: list[Kpi]
    sql: SqlTrace


class ChartRequest(ApiModel):
    filters: Filters
    lens: Lens
    options: dict[str, Any] | None = None


class ChartResponse(ApiModel):
    chart_id: ChartId
    data: ChartData
    lens_overlay: LensOverlay | None = None
    sql: SqlTrace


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


class HypothesisResponse(ApiModel):
    result: HypothesisResult
    interpretation: Interpretation
    charts: Charts
    sql: SqlTrace


class RegressionRequest(ApiModel):
    filters: Filters
    outcome: str
    predictors: list[str] = Field(min_length=1)
    controls: list[str]
    family: Literal["ols", "logit"]


class RegressionFit(ApiModel):
    r2: float | None = None
    auc: float | None = None
    n: int = Field(ge=0)


class Vif(ApiModel):
    term: str
    vif: float


class RegressionResponse(ApiModel):
    naive: list[Coef]
    adjusted: list[Coef]
    fit: RegressionFit
    vif: list[Vif]
    interpretation: Interpretation
    charts: Charts
    sql: SqlTrace


class TimeseriesRequest(ApiModel):
    filters: Filters
    metric: str
    freq: Literal["D", "W"]
    horizon: int = Field(default_factory=lambda: 30, ge=1, le=365, description="Default 30")


class StlPoint(ApiModel):
    date: dt.date
    observed: float
    trend: float
    seasonal: float
    resid: float


class Changepoint(ApiModel):
    date: dt.date
    magnitude: float = Field(description="Signed level shift (after minus before), metric units")
    p_value: Probability


class ForecastPoint(ApiModel):
    date: dt.date
    mean: float
    lo80: float
    hi80: float
    lo95: float
    hi95: float


class TimeseriesResponse(ApiModel):
    stl: list[StlPoint]
    changepoints: list[Changepoint]
    forecast: list[ForecastPoint]
    interpretation: Interpretation
    sql: SqlTrace


class DistributionRequest(ApiModel):
    filters: Filters
    metric: str
    trim_pct: float = Field(ge=0, le=5)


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


class DistributionResponse(ApiModel):
    summary: DistributionSummary
    histogram: dict[str, Any]
    kde: dict[str, Any]
    qq: dict[str, Any]
    outliers: list[Outlier]
    sensitivity: list[SensitivityPoint]
    interpretation: Interpretation
    sql: SqlTrace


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


class RegressionOptions(ApiModel):
    outcomes: list[OutcomeOption]
    predictors: list[GroupOption]


class MetricList(ApiModel):
    metrics: list[str]


class StatLabOptionsResponse(ApiModel):
    dataset: str
    filters: list[Literal["date", "channels", "regions", "devices", "tiers"]] = Field(
        description="Which global filters apply to this dataset"
    )
    hypothesis: HypothesisOptions
    regression: RegressionOptions
    timeseries: MetricList
    distribution: MetricList
