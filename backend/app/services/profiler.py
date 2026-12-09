"""Uploaded tables: column roles, the Stat Lab vocabulary, overview cards and lens checks.

Everything here is pure (frames and arrays in, dataclasses, models or dicts out); the SQL that
fetches the frames lives in `upload_queries`. Rules: docs/contracts/API.md "Wave 3 pins".
"""

import datetime as dt
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import stats

from app.schemas import (
    CategoricalCard,
    CategoryCount,
    ColumnHistogram,
    DateCard,
    EventImpactOptions,
    NumericCard,
    NumericSummary,
    OverviewCheck,
    PeriodCount,
    StatLabOptionsResponse,
    StatLabPreset,
)
from app.services import InsufficientDataError, bi_queries
from app.services.distributions import histogram_payload
from app.services.hypothesis import bh_fdr
from app.services.interpret import format_number, format_p

Role = Literal["numeric", "date", "categorical", "id"]
DatePart = Literal["month", "quarter"]

ROWS_METRIC = "rows"
DATE_PARTS: tuple[DatePart, ...] = ("month", "quarter")
GROUP_VALUES = (2, 50)  # distinct values a categorical column needs to group or predict by
COMPARISON_GROUPS = (3, 20)  # distinct values for the multiple-comparisons check
TOP_VALUES = 10
SMALL_N = 30
MIN_EACH = 5  # 0/1 metrics: ones and zeros each side needs for the Welch approximation
RELATIVE_SPREAD = 1e-12  # a smaller range, relative to the values, is below double precision
DESIGN_BUDGET = 2e10  # rows x terms^3, the cost of a regression with its VIFs
# Regression inputs: beyond these a fit in doubles loses digits (measured on the engine).
OFFSET_CONDITION = 1e7  # (mean^2 + sd^2) / sd of a column far from zero: move its origin
MAX_SCALE_RATIO = 1e12  # between the typical sizes of the numeric inputs and the intercept's 1
SEPARATED_AUC = 1 - 1e-13  # a logit that orders every pair correctly has no finite estimate
PRESET_BINARIES = 5  # 0/1 columns a check's preset may choose from
NOTHING_TO_RUN = (
    " No Stat Lab module can take this further: that needs a numeric column with some spread, "
    "or a date column covering two weeks or more."
)
MAX_SAFE_INTEGER = 2**53  # the largest integer a browser holds exactly
SKEW_WARN, SKEW_CRITICAL = 1.0, 3.0
MISSING_FLAG_PCT, MISSING_WARN_PCT = 1.0, 10.0
FDR_Q = 0.05
MIN_BINS, MAX_BINS = 10, 30
PERIODS = (12, 60)  # periods a date card aims for
MAX_FILLED_PERIODS = 1200  # beyond this a date card lists only the periods that have rows
MAX_PERIODS = 5000  # a longer daily or weekly series is refused
MIN_SERIES_DAYS = 14  # two weekly cycles, the least STL accepts
LAST_SERIES_YEAR = 9900  # leaves the forecast room before the calendar ends at 9999
MIN_VALUES = 3  # the least the distribution module accepts

_INTEGER_TYPES = frozenset(
    "TINYINT SMALLINT INTEGER BIGINT HUGEINT UTINYINT USMALLINT UINTEGER UBIGINT UHUGEINT".split()
)


# --- Column roles ---------------------------------------------------------------------------


def is_integer_type(dtype: str) -> bool:
    return dtype.upper() in _INTEGER_TYPES


def is_fraction_type(dtype: str) -> bool:
    return dtype.upper() in ("FLOAT", "DOUBLE") or dtype.upper().startswith("DECIMAL")


def is_numeric_type(dtype: str) -> bool:
    return is_integer_type(dtype) or is_fraction_type(dtype)


def is_date_type(dtype: str) -> bool:
    return dtype.upper() == "DATE" or dtype.upper().startswith("TIMESTAMP")


@dataclass(frozen=True)
class ColumnProfile:
    """One column. `binary` marks a numeric column whose values are all 0 or 1."""

    name: str
    dtype: str
    role: Role
    n_missing: int
    n_unique: int
    binary: bool = False

    def as_api(self) -> dict[str, Any]:
        """The `UploadedColumn` object."""
        fields = asdict(self)
        del fields["binary"]
        return fields


@dataclass(frozen=True)
class TableProfile:
    """An uploaded table and its columns in file order."""

    table: str
    n_rows: int
    columns: tuple[ColumnProfile, ...]

    @property
    def date_column(self) -> ColumnProfile | None:
        """The first date column: the one dates filter and time series run on."""
        return next((c for c in self.columns if c.role == "date"), None)

    @property
    def numeric(self) -> list[ColumnProfile]:
        return [c for c in self.columns if c.role == "numeric"]

    @property
    def groupable(self) -> list[ColumnProfile]:
        """Categorical columns with few enough values to group or predict by."""
        low, high = GROUP_VALUES
        return [c for c in self.columns if c.role == "categorical" and low <= c.n_unique <= high]

    def column(self, name: str) -> ColumnProfile:
        found = next((c for c in self.columns if c.name == name), None)
        if found is None:
            raise ValueError(f"unknown column {name!r}")
        return found

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TableProfile":
        columns = tuple(ColumnProfile(**column) for column in data["columns"])
        return cls(table=data["table"], n_rows=int(data["n_rows"]), columns=columns)


def is_id_name(name: str) -> bool:
    """`id`, or ending in `_id`, `-id`, ` id` (in any case), or in `Id` or `ID` right after a
    lower-case letter (`orderId`, `CustomerID`).

    Letters alone do not count: `amount_paid`, `AmountPaid`, `PAID` and `UUID` are not id names.
    """
    text = name.strip()
    lowered = text.lower()
    if lowered == "id" or lowered.endswith(("_id", "-id", " id")):
        return True
    return len(text) > 2 and text[-2:] in ("Id", "ID") and text[-3].islower()


def profile_columns(frame: pd.DataFrame, dtypes: Mapping[str, str]) -> list[ColumnProfile]:
    """Give every column of `frame` a role, from its DuckDB type and its values.

    Dates come first; then `id` (a value in every row, all different, and an id name, see
    `is_id_name`); then numeric types; everything else is categorical. Missing values are nulls
    (the query that built the frame turns NaN and infinities into nulls).
    """
    columns = []
    n_rows = len(frame)
    for name in frame.columns:
        values = frame[name].dropna()
        dtype = dtypes[name]
        n_unique = int(values.nunique())
        n_missing = n_rows - len(values)
        binary = False
        if is_date_type(dtype):
            role: Role = "date"
        elif n_rows > 0 and n_missing == 0 and n_unique == n_rows and is_id_name(str(name)):
            role = "id"
        elif is_numeric_type(dtype):
            role = "numeric"
            binary = len(values) > 0 and bool(pd.to_numeric(values).isin([0, 1]).all())
        else:
            role = "categorical"
        columns.append(ColumnProfile(str(name), dtype, role, n_missing, n_unique, binary))
    return columns


def looks_headerless(names: Sequence[str]) -> bool:
    """True when every column name reads as a value, so the first row was probably data.

    Names DuckDB invents for empty header cells (`column0`, ...) are ignored. A header row that
    holds any word passes, so a headerless file with a text column is not caught.
    """

    def is_value(name: str) -> bool:
        text = name.strip()
        for parse in (float, dt.date.fromisoformat, dt.datetime.fromisoformat):
            try:
                parse(text)
                return True
            except ValueError:
                pass
        return text.lower() in ("true", "false")

    named = [n for i, n in enumerate(names) if not re.fullmatch(f"column0*{i}", n)]
    return bool(named) and all(is_value(n) for n in named)


# --- Stat Lab vocabulary --------------------------------------------------------------------


def numeric_metric(profile: TableProfile, name: str, what: str = "metric") -> ColumnProfile:
    found = next((c for c in profile.numeric if c.name == name), None)
    if found is None:
        raise ValueError(f"unknown {what} {name!r}: it must be a numeric column of this dataset")
    return found


def group_spec(profile: TableProfile, name: str) -> tuple[ColumnProfile, DatePart | None]:
    """Resolve a `group_by` to a categorical column, or to a part of the date column."""
    for column in profile.groupable:
        if column.name == name:
            return column, None
    date = profile.date_column
    if date is not None:
        for part in DATE_PARTS:
            if name == f"{date.name}:{part}":
                return date, part
    raise ValueError(f"unknown group_by {name!r} for this dataset")


def regression_terms(
    profile: TableProfile,
    outcome: str,
    predictors: Sequence[str],
    controls: Sequence[str],
    family: str,
) -> tuple[ColumnProfile, list[ColumnProfile]]:
    """Validate a regression request: the outcome and the predictor and control columns."""
    target = numeric_metric(profile, outcome, "outcome")
    expected = "logit" if target.binary else "ols"
    if family != expected:
        raise ValueError(f"outcome {outcome!r} needs family {expected!r}")
    allowed = {c.name: c for c in [*profile.numeric, *profile.groupable]}
    names = [*predictors, *controls]
    for name in names:
        if name not in allowed:
            raise ValueError(
                f"unknown predictor {name!r}: use a numeric column, or a categorical column with "
                f"{GROUP_VALUES[0]} to {GROUP_VALUES[1]} values"
            )
    if len({outcome, *names}) != len(names) + 1:
        raise ValueError("outcome, predictors and controls must be distinct columns")
    for name in names:
        if allowed[name].role == "categorical":
            clash = next((n for n in names if n != name and n.startswith(f"{name}[")), None)
            if clash is not None:
                raise ValueError(f"column {clash!r} reads like a level of {name!r}; rename it")
    if "Intercept" in (outcome, *names):
        raise ValueError("a column named 'Intercept' cannot be used in a regression; rename it")
    return target, [allowed[name] for name in names]


def timeseries_metrics(profile: TableProfile) -> dict[str, ColumnProfile | None]:
    """Each time-series metric and the column it averages; `rows`, the row count, has none.

    A numeric column that is itself called `rows` is listed as `rows:mean`.
    """
    if profile.date_column is None:
        return {}
    taken = {c.name for c in profile.columns}
    metrics: dict[str, ColumnProfile | None] = {ROWS_METRIC: None}
    for column in profile.numeric:
        name = column.name
        if name == ROWS_METRIC:
            name = f"{ROWS_METRIC}:mean"
            while name in taken:
                name += "_"
        metrics[name] = column
    return metrics


def timeseries_metric(profile: TableProfile, name: str) -> ColumnProfile | None:
    """The numeric column behind a time-series metric, or None for the row count."""
    if profile.date_column is None:
        raise ValueError("this dataset has no date column, so it has no time series")
    metrics = timeseries_metrics(profile)
    return metrics[name] if name in metrics else numeric_metric(profile, name)


def hypothesis_groups(profile: TableProfile) -> list[str]:
    """What an upload can be grouped by: its groupable columns, then the parts of its date."""
    groups = [c.name for c in profile.groupable]
    date = profile.date_column
    if date is not None:
        groups += [n for part in DATE_PARTS if (n := f"{date.name}:{part}") not in groups]
    return groups


def cluster_columns(profile: TableProfile) -> list[str]:
    """Candidate `cluster_by` columns for an upload: id-role and repeated id-named columns."""
    return [
        c.name
        for c in profile.columns
        if c.role == "id" or (is_id_name(c.name) and c.role != "date")
    ]


def statlab_options(
    dataset_id: str, profile: TableProfile, group_values: Mapping[str, Sequence[str]]
) -> StatLabOptionsResponse:
    """The four modules' vocabulary for an upload (Wave 3 pin 3).

    `group_values` holds, for each of `hypothesis_groups`, the groups it takes (Wave 4 pin 2).
    """
    numeric = profile.numeric
    date = profile.date_column
    return StatLabOptionsResponse.model_validate(
        {
            "dataset": dataset_id,
            "filters": [] if date is None else ["date"],
            "hypothesis": {
                "metrics": [
                    {
                        "name": c.name,
                        "label": c.name,
                        "kind": "binary" if c.binary else "continuous",
                        "grain": "row",
                    }
                    for c in numeric
                ],
                "group_by": [
                    {"name": name, "grains": ["row"], "values": list(group_values[name])}
                    for name in hypothesis_groups(profile)
                ],
                "cluster_columns": cluster_columns(profile),
            },
            "regression": {
                "outcomes": [
                    {"name": c.name, "family": "logit" if c.binary else "ols", "grain": "row"}
                    for c in numeric
                ],
                "predictors": [
                    {"name": c.name, "grains": ["row"], "values": None}
                    for c in [*profile.groupable, *numeric]
                ],
            },
            "timeseries": {"metrics": list(timeseries_metrics(profile))},
            "distribution": {"metrics": [c.name for c in numeric]},
        }
    )


_NOVACART_METRIC_LABELS = {
    "converted": ("Conversion rate", "binary"),
    "checkout_latency_ms": ("Checkout latency (ms)", "continuous"),
    "gross_revenue": ("Order value (USD)", "continuous"),
    "net_margin": ("Net margin (USD)", "continuous"),
}


def novacart_options(group_values: Mapping[str, Sequence[str]]) -> StatLabOptionsResponse:
    """NovaCart's vocabulary (Wave 2 pin 3), built from the lists the queries enforce.

    `group_values` holds the groups each grouping takes in the database (Wave 4 pin 2).
    """
    both = ["session", "order"]
    return StatLabOptionsResponse.model_validate(
        {
            "dataset": "novacart",
            "filters": ["date", "channels", "regions", "devices", "tiers"],
            "hypothesis": {
                "metrics": [
                    {
                        "name": name,
                        "label": _NOVACART_METRIC_LABELS[name][0],
                        "kind": _NOVACART_METRIC_LABELS[name][1],
                        "grain": grain,
                    }
                    for name, grain in bi_queries.HYPOTHESIS_METRICS.items()
                ],
                "group_by": [
                    {
                        "name": name,
                        "grains": ["order"] if name == "promo" else both,
                        "values": list(group_values[name]),
                    }
                    for name in bi_queries.HYPOTHESIS_GROUP_BY
                ],
            },
            "regression": {
                "outcomes": [
                    {"name": name, "family": family, "grain": grain}
                    for name, (grain, family) in bi_queries.REGRESSION_OUTCOMES.items()
                ],
                "predictors": [
                    {
                        "name": name,
                        "grains": both
                        if name in bi_queries.REGRESSION_SESSION_FEATURES
                        else ["order"],
                        "values": None,
                    }
                    for name in bi_queries.REGRESSION_ORDER_FEATURES
                ],
            },
            "timeseries": {"metrics": list(bi_queries.TIMESERIES_METRICS)},
            "distribution": {"metrics": list(bi_queries.DISTRIBUTION_METRICS)},
        }
    )


# --- Event Impact options (L-DID; API.md Wave 6 pin 3) --------------------------------------

EVENT_IMPACT_WEEKS = 8  # default pre and post window
_EVENT_IMPACT_NOVACART_METRICS: dict[str, tuple[str, str, str]] = {
    "checkout_latency_ms": ("Checkout latency (ms)", "continuous", "session"),
    "converted": ("Conversion rate", "binary", "session"),
    "gross_revenue": ("Order value (USD)", "continuous", "order"),
    "net_margin": ("Net margin (USD)", "continuous", "order"),
    "sessions": ("Sessions per day", "continuous", "session"),
    "orders": ("Orders per day", "continuous", "order"),
}


def _event_impact_params(
    metric: str, event_date: dt.date, segment_by: str, treated: str, control: str, weeks: int
) -> dict[str, Any]:
    return {
        "metric": metric,
        "event_date": event_date.isoformat(),
        "segment_by": segment_by,
        "treated": treated,
        "control": control,
        "pre_weeks": weeks,
        "post_weeks": weeks,
        "freq": "W",
        "alpha": 0.05,
    }


def novacart_event_impact_options(
    group_values: Mapping[str, Sequence[str]], date_min: dt.date | None, date_max: dt.date | None
) -> EventImpactOptions:
    """NovaCart's Event Impact vocabulary; the preset is the Aug 12 mobile latency step."""
    segments = tuple(bi_queries.EVENT_IMPACT_SEGMENTS)
    params = _event_impact_params(
        "checkout_latency_ms", dt.date(2026, 8, 12), "device", "mobile", "desktop",
        EVENT_IMPACT_WEEKS,
    )  # fmt: skip
    return EventImpactOptions.model_validate(
        {
            "metrics": [
                {"name": name, "label": label, "kind": kind, "grain": grain}
                for name, (label, kind, grain) in _EVENT_IMPACT_NOVACART_METRICS.items()
            ],
            "segment_by": [
                {"name": name, "grains": ["session", "order"], "values": list(group_values[name])}
                for name in segments
            ],
            "date_min": date_min,
            "date_max": date_max,
            "default_preset": {
                "module": "event_impact",
                "params": params,
                "filters": {"dataset": "novacart"},
            },
        }
    )


def upload_event_impact_options(
    dataset_id: str,
    profile: TableProfile,
    group_values: Mapping[str, Sequence[str]],
    date_min: dt.date | None,
    date_max: dt.date | None,
) -> EventImpactOptions | None:
    """An upload's Event Impact vocabulary: None without a date column or a groupable column.

    Metrics are the time-series ones (`rows` per day, then each numeric column's mean). The
    preset splits the date range in the middle and compares the first two values of the first
    groupable column, when both halves hold at least two weeks.
    """
    groups = [c for c in profile.groupable if len(group_values.get(c.name, ())) >= 2]
    metrics = timeseries_metrics(profile)
    if profile.date_column is None or not groups or not metrics:
        return None
    preset = None
    if date_min is not None and date_max is not None:
        half = (date_max - date_min).days // 2
        weeks = min(EVENT_IMPACT_WEEKS, half // 7)
        if weeks >= 2:
            first = groups[0]
            values = list(group_values[first.name])
            numeric = [name for name, column in metrics.items() if column is not None]
            params = _event_impact_params(
                numeric[0] if numeric else ROWS_METRIC, date_min + dt.timedelta(days=half),
                first.name, values[0], values[1], weeks,
            )  # fmt: skip
            preset = {
                "module": "event_impact",
                "params": params,
                "filters": {"dataset": dataset_id},
            }
    return EventImpactOptions.model_validate(
        {
            "metrics": [
                {
                    "name": name,
                    "label": "Rows per day" if column is None else name,
                    "kind": "binary" if column is not None and column.binary else "continuous",
                    "grain": "row",
                }
                for name, column in metrics.items()
            ],
            "segment_by": [
                {"name": c.name, "grains": ["row"], "values": list(group_values[c.name])}
                for c in groups
            ],
            "date_min": date_min,
            "date_max": date_max,
            "default_preset": preset,
        }
    )


# --- Model inputs ---------------------------------------------------------------------------


def below_precision(low: float, high: float) -> bool:
    """Distinct values so close together, for their size, that moments are rounding noise."""
    return 0 < high - low <= RELATIVE_SPREAD * max(abs(low), abs(high))


def check_spread(values: pd.Series, name: str) -> None:
    present = values.dropna()
    if len(present) and below_precision(float(present.min()), float(present.max())):
        raise InsufficientDataError(f"{name!r} differs only in its last digits; nothing to analyse")


def check_regression_frame(frame: pd.DataFrame, columns: Sequence[ColumnProfile]) -> None:
    """Refuse a regression that doubles cannot resolve or that would run for minutes."""
    terms = 1
    for column in columns:
        if column.role == "numeric":
            check_spread(frame[column.name], column.name)
        terms += 1 if column.role == "numeric" else max(column.n_unique - 1, 1)
    if len(frame) * terms**3 > DESIGN_BUDGET:
        raise ValueError(
            f"this model ({len(frame):,} rows, up to {terms} terms) is too large; use fewer or "
            "smaller categorical columns, or narrow the dates"
        )


def condition_inputs(
    frame: pd.DataFrame, columns: Sequence[ColumnProfile]
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Make the numeric inputs of a regression safe to fit, or refuse.

    `columns` is the outcome followed by the inputs. A column far from zero for its spread, such
    as a timestamp in milliseconds or a long serial number, is measured from a round number near
    its mean: left alone, the least-squares solver silently drops it. Only the intercept changes
    meaning. Returns the frame and the origin of every column that moved. Inputs whose sizes are
    too far from 1 or from each other raise ValueError.
    """
    complete = frame[[c.name for c in columns]].dropna()
    shifted, origins, sizes = frame.copy(), {}, {}
    for column in columns[1:]:
        if column.role != "numeric" or len(complete) < 2:
            continue
        values = complete[column.name].to_numpy(dtype=float)
        mean, sd = float(values.mean()), float(values.std())
        if np.ptp(values) == 0 or sd == 0:
            continue
        origin = 0.0
        if abs(mean) > sd and (mean * mean + sd * sd) / sd > OFFSET_CONDITION:
            unit = 10.0 ** math.floor(math.log10(sd))
            origin = round(mean / unit) * unit
            shifted[column.name] = frame[column.name] - origin
            origins[column.name] = origin
        sizes[column.name] = math.sqrt(float(np.mean((values - origin) ** 2)))
    if sizes and max(1.0, *sizes.values()) / min(1.0, *sizes.values()) > MAX_SCALE_RATIO:
        worst = max(sizes, key=lambda name: abs(math.log10(sizes[name])))
        raise ValueError(
            f"column {worst!r} is on a scale too far from the other terms for a reliable fit; "
            "express it in larger or smaller units"
        )
    return shifted, origins


def origin_note(origins: Mapping[str, float]) -> str:
    """What `condition_inputs` moved, in words."""

    def shown(value: float) -> str:
        return f"{int(value):,}" if value.is_integer() else f"{value:.12g}"

    moved = ", ".join(f"{name} from {shown(origin)}" for name, origin in origins.items())
    return (
        f"To keep the fit accurate, these columns are measured from a nearby origin: {moved}. "
        "Their coefficients are unchanged; the intercept is the value at that origin."
    )


def safe_ids(ids: pd.Series) -> np.ndarray:
    """Row ids as they can be sent: integers a browser would round become text."""
    if (
        ids.dtype.kind in "iu"
        and len(ids)
        and max(abs(int(ids.min())), int(ids.max())) > (MAX_SAFE_INTEGER)
    ):
        return ids.astype(str).to_numpy()
    return ids.to_numpy()


# --- Time series ----------------------------------------------------------------------------


def whole_weeks(start: dt.date, end: dt.date) -> pd.DatetimeIndex:
    """Every day of the complete Monday-to-Sunday weeks inside the range."""
    first = start + dt.timedelta(days=(7 - start.weekday()) % 7)
    weeks = max(((end - first).days + 1) // 7, 0)
    if weeks < 1:
        raise InsufficientDataError("the date range holds no complete week")
    return pd.date_range(first, periods=7 * weeks)


def period_series(
    daily: pd.DataFrame, start: dt.date, end: dt.date, *, counting: bool, freq: str
) -> pd.Series:
    """One value per day or complete week from per-day `date, n_rows[, n, total]` rows.

    `counting` is the row count (a day without rows is a true zero); otherwise the value is the
    mean over the period's rows, and a period without values stays missing.
    """
    if end.year > LAST_SERIES_YEAR:
        raise ValueError(f"dates after the year {LAST_SERIES_YEAR} cannot be forecast; filter them")
    if (end - start).days + 1 > MAX_PERIODS * (1 if freq == "D" else 7):
        unit = "days" if freq == "D" else "weeks"
        raise ValueError(
            f"the date range spans more than {MAX_PERIODS:,} {unit}; narrow it with "
            "date_from and date_to" + (", or use weekly periods" if freq == "D" else "")
        )
    indexed = daily.set_index(pd.DatetimeIndex(daily["date"]))
    columns = ["n_rows"] if counting else ["n", "total"]
    days = pd.date_range(start, end) if freq == "D" else whole_weeks(start, end)
    sums = indexed[columns].astype(float).reindex(days).fillna(0.0)
    if freq == "W":
        sums = sums.resample("7D", origin="start").sum()
    if counting:
        return sums["n_rows"]
    return sums["total"] / sums["n"].where(sums["n"] > 0)


# --- Overview cards -------------------------------------------------------------------------


def _histogram(values: np.ndarray) -> ColumnHistogram:
    """10 to 30 bins; the last one gathers the tail above the 99th percentile when there is one."""
    if values.size == 0:
        return ColumnHistogram(bin_edges=[], counts=[])
    if np.ptp(values) == 0:
        half = max(0.5, abs(float(values[0])) * 1e-9)
        counts, edges = np.histogram(
            values, bins=np.linspace(values[0] - half, values[0] + half, MIN_BINS + 1)
        )
        return ColumnHistogram(bin_edges=edges.tolist(), counts=counts.tolist())
    bins = min(max(math.ceil(math.log2(values.size)) + 1, MIN_BINS), MAX_BINS - 1)
    payload = histogram_payload(values, bins)
    return ColumnHistogram(bin_edges=payload.bin_edges, counts=payload.counts)


def numeric_card(column: str, values: pd.Series) -> NumericCard:
    """Summary and histogram of one numeric column; `values` holds one entry per row."""
    array = values.to_numpy(dtype=float, na_value=np.nan)
    present = array[~np.isnan(array)]
    n = int(present.size)
    summary: dict[str, Any] = {"n": n, "n_missing": int(array.size) - n}
    if n:
        summary |= {
            "mean": float(present.mean()),
            "median": float(np.median(present)),
            "min": float(present.min()),
            "max": float(present.max()),
        }
    if n >= 2:
        summary["sd"] = float(present.std(ddof=1))
    if n >= MIN_VALUES and not below_precision(summary["min"], summary["max"]):
        summary["skew"] = 0.0 if np.ptp(present) == 0 else float(stats.skew(present))
    for key in ("mean", "median", "sd", "min", "max", "skew"):
        value = summary.get(key)
        summary[key] = value if value is not None and math.isfinite(value) else None
    return NumericCard(
        column=column,
        role="numeric",
        summary=NumericSummary(**summary),
        histogram=_histogram(present),
    )


def categorical_card(column: ColumnProfile, counts: pd.DataFrame, n_rows: int) -> CategoricalCard:
    """The most frequent values; `counts` is `value, count`, most frequent first."""
    top = [
        CategoryCount(
            value=str(r.value), count=int(r.count_), pct=round(100 * r.count_ / n_rows, 2)
        )
        for r in counts.rename(columns={"count": "count_"}).head(TOP_VALUES).itertuples()
    ]
    return CategoricalCard(
        column=column.name, role="categorical", n_unique=column.n_unique, top=top
    )


def _periods(days: pd.DatetimeIndex, granularity: str) -> pd.DatetimeIndex:
    """The first day of each day's period (weeks start on Monday)."""
    if granularity == "day":
        return days
    if granularity == "week":
        return days - pd.to_timedelta(days.day_of_week, unit="D")
    return days - pd.to_timedelta(days.day - 1, unit="D")


def _period_count(first: dt.date, last: dt.date, granularity: str) -> int:
    if granularity == "day":
        return (last - first).days + 1
    if granularity == "week":
        monday = first - dt.timedelta(days=first.weekday())
        return (last - monday).days // 7 + 1
    return 12 * (last.year - first.year) + last.month - first.month + 1


def date_granularity(first: dt.date, last: dt.date) -> str:
    """The coarsest of month, week and day giving 12 to 60 periods.

    Ranges no granularity fits: under 12 days stays daily; otherwise the finest granularity with
    at most 60 periods (61 to 77 days are weekly), and monthly beyond that.
    """
    counts = {g: _period_count(first, last, g) for g in ("month", "week", "day")}
    low, high = PERIODS
    for granularity, count in counts.items():
        if low <= count <= high:
            return granularity
    if counts["day"] < low:
        return "day"
    return next((g for g in ("day", "week") if counts[g] <= high), "month")


def date_card(column: str, daily: pd.DataFrame) -> DateCard:
    """Rows per day, week or month; `daily` is `date, n_rows` for the days that have rows."""
    if daily.empty:
        return DateCard(
            column=column, role="date", min=None, max=None, granularity="day", series=[]
        )
    days = pd.DatetimeIndex(daily["date"]).as_unit("s")
    first, last = days.min().date(), days.max().date()
    granularity = date_granularity(first, last)
    counts = pd.Series(daily["n_rows"].to_numpy(), index=_periods(days, granularity))
    counts = counts.groupby(level=0).sum().sort_index()
    if _period_count(first, last, granularity) <= MAX_FILLED_PERIODS:
        step = {"day": "D", "week": "W-MON", "month": "MS"}[granularity]
        grid = pd.date_range(counts.index[0], counts.index[-1], freq=step, unit="s")
        counts = counts.reindex(grid, fill_value=0)
    return DateCard(
        column=column,
        role="date",
        min=first,
        max=last,
        granularity=granularity,
        series=[PeriodCount(period=day.date(), count=int(n)) for day, n in counts.items()],
    )


# --- Statistical lens checks ----------------------------------------------------------------


def check_metrics(profile: TableProfile) -> list[ColumnProfile]:
    """The metrics the checks read: the first numeric column, then up to five 0/1 columns."""
    picked = profile.numeric[:1]
    binaries = [c for c in profile.numeric if c.binary and c not in picked]
    return picked + binaries[:PRESET_BINARIES]


@dataclass(frozen=True)
class CheckInputs:
    """What the checks read.

    `summaries` holds each numeric column's summary; `counts` each categorical column's
    `value, count` rows (all values for columns of at most 50); `pairs` for each groupable column
    a `group` column plus one column per `check_metrics` entry, named `m0`, `m1`; `date_span` the
    days between the first and last date, inclusive.
    """

    dataset_id: str
    profile: TableProfile
    summaries: Mapping[str, NumericSummary]
    counts: Mapping[str, pd.DataFrame]
    pairs: Mapping[str, pd.DataFrame]
    date_span: int = 0


def _preset(inputs: CheckInputs, module: str, params: dict[str, Any]) -> StatLabPreset:
    return StatLabPreset(module=module, params=params, filters={"dataset": inputs.dataset_id})


def _varies(values: pd.Series) -> bool:
    if values.empty:
        return False
    low, high = float(values.min()), float(values.max())
    return high > low and not below_precision(low, high)


def _comparison_preset(
    inputs: CheckInputs, group: str, metric_index: int, standout: str | None = None
) -> StatLabPreset | None:
    """A hypothesis preset that the API accepts and that has something to compare, or None.

    The metric must vary over the rows that have a group (a rate that is zero everywhere says
    nothing). A binary metric runs every group against the pooled rate. A continuous one needs
    two named groups of at least 30 values: `standout` (or the largest group that varies, else
    the largest) against the largest other, at least one of the two varying.
    """
    frame = inputs.pairs.get(group)
    metrics = check_metrics(inputs.profile)
    if frame is None or metric_index >= len(metrics):
        return None
    metric = metrics[metric_index]
    value = f"m{metric_index}"
    rows = frame.dropna(subset=["group", value])
    if not _varies(rows[value]):
        return None
    labels = rows["group"].astype(str)
    sizes = labels.value_counts()
    params: dict[str, Any] = {"metric": metric.name, "group_by": group}
    if metric.binary:
        return _preset(inputs, "hypothesis", params) if len(sizes) >= 2 else None
    large = [str(g) for g, n in sizes.items() if n >= SMALL_N]
    if len(large) < 2:
        return None
    varying = {g for g in large if _varies(rows[value][labels == g])}
    large.sort(key=lambda g: (g not in varying, -sizes[g], g))
    second = standout if standout in large else large[1]
    first = next(g for g in large if g != second)
    if not varying & {first, second}:
        return None
    return _preset(inputs, "hypothesis", params | {"groups": [first, second]})


def _first_comparison(inputs: CheckInputs, group: str) -> StatLabPreset | None:
    """A comparison of the column's groups on a 0/1 metric that varies among them, else on the
    first numeric column.
    """
    metrics = check_metrics(inputs.profile)
    order = sorted(range(len(metrics)), key=lambda i: not metrics[i].binary)
    candidates = (_comparison_preset(inputs, group, i) for i in order)
    return next(filter(None, candidates), None)


def _describable(summary: NumericSummary) -> bool:
    """Whether the distribution module accepts the column."""
    return summary.n >= MIN_VALUES and not below_precision(summary.min, summary.max)


def _fallback_preset(inputs: CheckInputs) -> StatLabPreset | None:
    """Something runnable when the natural preset is not: a distribution, else the row count."""
    for column in inputs.profile.numeric:
        if _describable(inputs.summaries[column.name]):
            return _preset(inputs, "distribution", {"metric": column.name, "trim_pct": 0})
    if MIN_SERIES_DAYS <= inputs.date_span <= MAX_PERIODS * 7:
        freq = "D" if inputs.date_span <= MAX_PERIODS else "W"
        return _preset(inputs, "timeseries", {"metric": ROWS_METRIC, "freq": freq})
    return None


def _skew_checks(inputs: CheckInputs) -> list[OverviewCheck]:
    found = []
    for column in inputs.profile.numeric:
        summary = inputs.summaries[column.name]
        skew = summary.skew
        if skew is None or abs(skew) <= SKEW_WARN or not _describable(summary):
            continue
        name = column.name
        side = "right" if skew > 0 else "left"
        if column.binary:
            rare = 1 if skew > 0 else 0
            share = 100 * (summary.mean if rare else 1 - summary.mean)
            title = f"{name} is rarely {rare}"
            message = (
                f"{name} is {rare} in only {share:.1f}% of rows (skew {skew:.2f}), so a small "
                "group can swing its rate. Quote the counts next to the rate."
            )
        else:
            if (summary.mean - summary.median) * skew > 0:
                direction = "up" if skew > 0 else "down"
                title = f"The average {name} is pulled {direction} by a few extreme values"
            else:  # a long tail on one side of a lopsided bulk
                title = f"{name} has a long tail of extreme values"
            message = (
                f"{name} is strongly {side}-skewed (skew {skew:.2f}): the mean is "
                f"{format_number(summary.mean)} and the median {format_number(summary.median)}. "
                "Report the median, or a trimmed mean next to the mean."
            )
        found.append(
            OverviewCheck(
                investigate=_preset(inputs, "distribution", {"metric": name, "trim_pct": 1}),
                kind="skew",
                severity="critical" if abs(skew) > SKEW_CRITICAL else "warn",
                column=name,
                title=title,
                message=message,
                evidence={"skew": skew, "mean": summary.mean, "median": summary.median},
            )
        )
    return found


def _small_n_checks(inputs: CheckInputs) -> list[OverviewCheck]:
    """One check per categorical column that has a value with fewer than 30 rows."""
    found = []
    for column in inputs.profile.columns:
        if column.role != "categorical" or column.n_unique > GROUP_VALUES[1]:
            continue
        counts = inputs.counts[column.name]
        small = counts[counts["count"] < SMALL_N]
        if small.empty:
            continue
        smallest = small.sort_values(["count", "value"]).iloc[0]
        value, n, others = str(smallest["value"]), int(smallest["count"]), len(small) - 1
        more = f" {others} more of its values also have fewer than {SMALL_N}." if others else ""
        preset = _first_comparison(inputs, column.name) or _fallback_preset(inputs)
        stuck = "" if preset else NOTHING_TO_RUN
        found.append(
            OverviewCheck(
                investigate=preset,
                kind="small_n",
                severity="warn",
                column=column.name,
                title=f"{column.name} has values with too few rows to compare",
                message=(
                    f"{column.name} = {value} has only {n} rows; any rate or average for it is "
                    f"very noisy.{more}{stuck}"
                ),
                evidence={"value": value, "n": n, "n_small_values": len(small)},
            )
        )
    return found


def _missing_checks(inputs: CheckInputs) -> list[OverviewCheck]:
    found = []
    n_rows = inputs.profile.n_rows
    for column in inputs.profile.columns:
        pct = 100 * column.n_missing / n_rows
        if column.role == "id" or pct <= MISSING_FLAG_PCT:
            continue
        name = column.name
        preset = None
        if column.role == "numeric" and _describable(inputs.summaries[name]):
            preset = _preset(inputs, "distribution", {"metric": name, "trim_pct": 0})
        elif column.role == "categorical":
            preset = _first_comparison(inputs, name)
        preset = preset or _fallback_preset(inputs)
        stuck = "" if preset else NOTHING_TO_RUN
        found.append(
            OverviewCheck(
                investigate=preset,
                kind="missing",
                severity="warn" if pct > MISSING_WARN_PCT else "info",
                column=name,
                title=f"Some {name} values are missing",
                message=(
                    f"{column.n_missing:,} of {n_rows:,} rows ({pct:.1f}%) have no {name}; they "
                    f"are left out of any statistic that uses it.{stuck}"
                ),
                evidence={"n_missing": column.n_missing, "pct_missing": round(pct, 2)},
            )
        )
    return found


def welch_against_rest(frame: pd.DataFrame, metric: str) -> dict[str, float]:
    """Two-sided Welch p-value of each group against all other rows, where Welch holds.

    `frame` has `group` and `metric` columns. A comparison is left out when the group or the rest
    has under 30 values or does not vary, or, for a 0/1 metric, holds under 5 ones or 5 zeros:
    there the t approximation can report near-certainty from noise. These guards do not make
    Welch exact: on skewed, zero-heavy or rare-event metrics with many groups its p-values can
    still be too small.
    """
    rows = frame.dropna(subset=["group", metric])
    groups = rows["group"].astype(str).to_numpy()
    values = rows[metric].to_numpy(dtype=float)
    zero_one = bool(np.isin(values, (0.0, 1.0)).all())
    p_values = {}
    for name in sorted(set(groups)):
        inside, outside = values[groups == name], values[groups != name]
        if min(inside.size, outside.size) < SMALL_N:
            continue
        if zero_one and any(min(s.sum(), s.size - s.sum()) < MIN_EACH for s in (inside, outside)):
            continue
        if any(below_precision(s.min(), s.max()) or np.ptp(s) == 0 for s in (inside, outside)):
            continue
        p = float(stats.ttest_ind(inside, outside, equal_var=False).pvalue)
        if math.isfinite(p):
            p_values[name] = p
    return p_values


def _multiple_comparison_checks(inputs: CheckInputs) -> list[OverviewCheck]:
    metrics = check_metrics(inputs.profile)
    if not metrics:
        return []
    metric = metrics[0].name
    skew = inputs.summaries[metric].skew
    skewed = skew is not None and abs(skew) > SKEW_WARN
    low, high = COMPARISON_GROUPS
    found = []
    for column in inputs.profile.groupable:
        if not low <= column.n_unique <= high:
            continue
        p_values = welch_against_rest(inputs.pairs[column.name], "m0")
        if len(p_values) < 2:
            continue
        names = list(p_values)
        adjusted = bh_fdr([p_values[n] for n in names], FDR_Q)
        tested, significant = adjusted.n_tests, adjusted.n_rejected
        skipped = column.n_unique - tested
        standout = min(names, key=lambda n: p_values[n])
        min_p, min_q = p_values[standout], min(q for q in adjusted.q_values if q is not None)
        if significant:
            verb = "differs" if significant == 1 else "differ"
            title = f"{significant} of {tested} {column.name} groups {verb} in {metric}"
            remain = "remains" if significant == 1 else "remain"
            outcome = f"{significant} {remain} significant (min q = {min_q:.2g})"
        else:
            scope = f"once {tested} are tested" if skipped else f"once all {tested} are tested"
            title = f"No {column.name} group stands out {scope}"
            outcome = f"none is significant (min q = {min_q:.2g})"
        preset = _comparison_preset(inputs, column.name, 0, standout) or _fallback_preset(inputs)
        caution = ""
        if significant and skewed:
            caution = (
                f" {metric} is strongly skewed, so these p-values can be too small; confirm "
                "the difference in the Stat Lab before acting."
            )
        untested = ""
        if skipped:
            untested = f" Not tested, having too few or unvarying values: {skipped} of the groups."
        found.append(
            OverviewCheck(
                investigate=preset,
                kind="multiple_comparisons",
                severity="warn" if significant else "info",
                column=column.name,
                title=title,
                message=(
                    f"Comparing {metric} in each of {tested} {column.name} groups with the rest: "
                    f"the smallest raw {format_p(min_p)} ({standout}), and after "
                    f"Benjamini-Hochberg correction {outcome}.{untested}{caution}"
                ),
                evidence={
                    "groups_tested": tested,
                    "groups_skipped": skipped,
                    "significant_after_bh": significant,
                    "min_p_value": min_p,
                    "min_q_value": min_q,
                },
            )
        )
    return found


def overview_checks(inputs: CheckInputs) -> list[OverviewCheck]:
    """All Statistical Lens checks of Wave 3 pin 2, grouped by kind, columns in file order.

    On a table no Stat Lab module can run on (no numeric column and no usable date column), the
    `small_n` and `missing` checks still fire, with no `investigate` and a message saying why.
    """
    return [
        *_skew_checks(inputs),
        *_small_n_checks(inputs),
        *_missing_checks(inputs),
        *_multiple_comparison_checks(inputs),
    ]
