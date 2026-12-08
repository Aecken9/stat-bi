"""Confounding models, rate-mix decomposition and empirical Bayes shrinkage."""

import math
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import optimize, special, stats
from sklearn.metrics import roc_auc_score
from statsmodels.stats.diagnostic import het_breuschpagan
from statsmodels.stats.outliers_influence import variance_inflation_factor
from statsmodels.tools.sm_exceptions import ConvergenceWarning, PerfectSeparationWarning

from app.schemas import (
    Assumption,
    Coef,
    ControlWarning,
    EValue,
    Influence,
    InfluentialRow,
    Interpretation,
    RegressionFit,
    RegressionSensitivity,
    Vif,
)
from app.services import SEED, InsufficientDataError, to_float_array
from app.services.hypothesis import bh_fdr, wilson_bounds
from app.services.inference import cooks_distance, e_value
from app.services.interpret import Unit, assumption, build_interpretation, format_number, format_p

Family = Literal["ols", "logit"]
SensitivityKind = Literal["main", "robust_huber", "without_wholesale", "per_customer"]

INTERCEPT = "Intercept"
VIF_LIMIT = 5.0
# Treatment VIF at which the controls explain 60% of the treatment's variation (R2 = 1 - 1/VIF):
# the adjusted estimate then leans on the few rows where treatment and controls disagree.
TREATMENT_VIF_WARN = 2.5
MIN_CLUSTERS = 30  # cluster-robust errors are unreliable below roughly 30-50 clusters
INFLUENCE_TOP = 10  # influential rows listed, largest Cook's distance first
COMMON_OUTCOME = 0.15  # a 0/1 outcome this common converts odds ratios with sqrt(OR)
PROMO_DISCOUNT = 0.20  # SAVE20 takes 20% off gross revenue (DATA_SPEC)
MINUS = "−"
RANDOMIZED_HOLDOUT = (
    "Settle it with a randomized holdout: apply the change to a random share of eligible "
    "customers, hold the rest back, and compare."
)
MAX_LEVELS = 50
RESIDUAL_SAMPLE = 500
PRIOR_STRENGTH_BOUNDS = (1e-2, 1e6)  # bounds on kappa = alpha + beta (DATA_SPEC, T3)
STIRLING_FROM = 16.0
LEVERAGE_ONE = 1 - 1e-8


@dataclass(frozen=True)
class ResidualSample:
    fitted: list[float]
    resid: list[float]


@dataclass(frozen=True)
class ModelComparison:
    """Naive (predictors only) against adjusted (predictors plus controls), on the same rows.

    When `robust_errors` is set, OLS intervals and p-values are heteroskedasticity-robust (HC3,
    or HC1 when a row has leverage 1) because the Breusch-Pagan test rejected constant variance,
    or clustered when `clustered` is set. Logit estimates are log-odds.
    `fit` describes the adjusted model. `primary_term` is the first term of the first predictor:
    the association the interpretation talks about, and every diagnostic below is about.

    `vif` has one entry per input: a numeric or binary column's VIF, or a multi-level factor's
    GVIF^(1/df) (Fox & Monette 1992), which is (GVIF^(1/(2 df)))^2, so one `< 5` rule fits all.
    `treatment_vif` is the entry of the first predictor. `standardized` is `adjusted` with each
    numeric non-binary input per 2 SD (Gelman 2008). `influence` (OLS only) lists the rows with
    the largest Cook's distance; `kept` are the positions in the input of the complete rows.
    `huber` (OLS, on request) is the primary term in a Huber M-estimator refit.
    """

    family: Family
    outcome: str
    primary_term: str
    naive: list[Coef]
    adjusted: list[Coef]
    naive_fit: RegressionFit
    fit: RegressionFit
    vif: list[Vif]
    residuals: ResidualSample
    n_dropped: int
    dropped_controls: list[str]
    robust_errors: bool
    interpretation: Interpretation
    kept: np.ndarray
    treatment_vif: float
    standardized: list[Coef]
    e_value: EValue | None
    influence: Influence | None
    clustered: bool = False
    n_clusters: int | None = None
    huber: Coef | None = None

    @property
    def treatment(self) -> Coef:
        return next(c for c in self.adjusted if c.term == self.primary_term)

    def sensitivity_row(self, kind: SensitivityKind, label: str) -> RegressionSensitivity:
        """The primary term of this fit as one row of a sensitivity table."""
        return _sensitivity(kind, label, self.treatment, self.fit.n)


@dataclass(frozen=True)
class SegmentEffect:
    segment: str
    share_a_pct: float
    share_b_pct: float
    rate_a_pct: float
    rate_b_pct: float
    rate_effect_pp: float
    mix_effect_pp: float


@dataclass(frozen=True)
class KitagawaResult:
    total_a_pct: float
    total_b_pct: float
    total_change_pp: float
    rate_effect_pp: float
    mix_effect_pp: float
    segments: list[SegmentEffect]
    simpson_detected: bool
    interpretation: Interpretation


@dataclass(frozen=True)
class ShrunkRate:
    """One group. `ci_*` is the 95% Wilson interval of the raw rate; rank 1 is the highest."""

    label: str
    successes: int
    trials: int
    raw_pct: float
    shrunk_pct: float
    ci_low_pct: float
    ci_high_pct: float
    raw_rank: int
    shrunk_rank: int
    p_value: float
    q_value: float
    significant: bool


@dataclass(frozen=True)
class FunnelLimits:
    """Normal-approximation control limits around the pooled rate, in percent."""

    n: list[int]
    lo95_pct: list[float]
    hi95_pct: list[float]
    lo998_pct: list[float]
    hi998_pct: list[float]


@dataclass(frozen=True)
class ShrinkageResult:
    pooled_rate_pct: float
    prior_alpha: float
    prior_beta: float
    rows: list[ShrunkRate]
    funnel: FunnelLimits
    fdr_q: float
    n_significant: int
    interpretation: Interpretation


# --- Regression -----------------------------------------------------------------------------


def _is_numeric(column: pd.Series) -> bool:
    if pd.api.types.is_numeric_dtype(column) or pd.api.types.is_bool_dtype(column):
        return True
    numeric = {"boolean", "integer", "floating", "mixed-integer-float", "decimal"}
    return pd.api.types.infer_dtype(column, skipna=True) in numeric


def _encode(column: pd.Series) -> pd.DataFrame:
    """Numeric and boolean columns pass through; others become `name[level]` dummies.

    The reference level is the first category of an ordered categorical, otherwise the most
    frequent level (ties: first alphabetically). The matrix is built by hand rather than from a
    formula string, so column names from uploaded files are never evaluated.
    """
    name = str(column.name)
    if column.dtype.kind in "mM":
        raise ValueError(f"column {name!r} is a date; derive a numeric column first")
    if _is_numeric(column):
        return pd.DataFrame({name: to_float_array(column, name)}, index=column.index)
    ordered = isinstance(column.dtype, pd.CategoricalDtype) and column.dtype.ordered
    text = column.astype(str)
    if ordered:
        levels = [str(c) for c in column.dtype.categories if (text == str(c)).any()]
    else:
        levels = sorted(text.unique())
    if len(levels) > MAX_LEVELS:
        raise ValueError(f"column {name!r} has {len(levels)} levels (limit {MAX_LEVELS})")
    if len(levels) < 2:
        return pd.DataFrame(index=column.index)
    counts = text.value_counts()
    reference = levels[0] if ordered else max(levels, key=lambda level: counts[level])
    return pd.DataFrame(
        {
            f"{name}[{level}]": (text == level).astype(float)
            for level in levels
            if level != reference
        }
    )


def _check_rank(design: pd.DataFrame) -> None:
    matrix = design.to_numpy()
    matrix = matrix / np.linalg.norm(matrix, axis=0)
    if np.linalg.matrix_rank(matrix) == matrix.shape[1]:
        return
    for width in range(2, matrix.shape[1] + 1):
        if np.linalg.matrix_rank(matrix[:, :width]) < width:
            raise InsufficientDataError(
                f"term {design.columns[width - 1]!r} is perfectly collinear with earlier terms"
            )


def _fit(y: np.ndarray, design: pd.DataFrame, family: Family):
    if family == "ols":
        return sm.OLS(y, design).fit()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            result = sm.Logit(y, design).fit(disp=0, method="newton", maxiter=100)
        except np.linalg.LinAlgError as error:
            raise InsufficientDataError("the logistic model could not be estimated") from error
    separated = any(issubclass(w.category, PerfectSeparationWarning) for w in caught)
    failed = any(issubclass(w.category, ConvergenceWarning) for w in caught)
    if separated or failed or not result.mle_retvals.get("converged", False):
        raise InsufficientDataError(
            "the logistic model did not converge; a predictor probably separates the outcome"
        )
    return result


def _coefficients(result, terms: Sequence[str], alpha: float) -> list[Coef]:
    estimates = np.asarray(result.params, dtype=float)
    bounds = np.asarray(result.conf_int(alpha=alpha), dtype=float)
    p_values = np.asarray(result.pvalues, dtype=float)
    coefficients = []
    for term, estimate, (low, high), p in zip(terms, estimates, bounds, p_values, strict=True):
        if not math.isfinite(p):  # zero standard error: an exact fit
            p = 1.0 if abs(estimate) < 1e-12 else 0.0
        coefficients.append(
            Coef(
                term=term,
                estimate=float(estimate),
                ci_low=float(low) if math.isfinite(low) else float(estimate),
                ci_high=float(high) if math.isfinite(high) else float(estimate),
                p_value=float(min(max(p, 0.0), 1.0)),
            )
        )
    return coefficients


def _model_fit(result, y: np.ndarray, family: Family) -> RegressionFit:
    if family == "ols":
        return RegressionFit(r2=float(result.rsquared), n=int(y.size))
    return RegressionFit(auc=float(roc_auc_score(y, result.predict())), n=int(y.size))


def _effect_text(coef: Coef, family: Family, unit: Unit | None = None) -> str:
    if family == "ols" and unit == "usd":
        sign, size = "+" if coef.estimate >= 0 else "-", abs(coef.estimate)
        return f"{sign}${size:,.2f}" if round(size, 2) >= 0.1 or size == 0 else f"{sign}${size:.2g}"
    if family == "ols":
        return f"{coef.estimate:+.3g}"
    return f"an odds ratio of {format_number(math.exp(min(coef.estimate, 700)))}"


def _prose_term(term: str, names: Mapping[str, str]) -> str:
    """A model term as prose says it: the column's name if one is given, plus any `[level]`."""
    column, bracket, level = term.partition("[")
    return names.get(column, column) + bracket + level


def _listed(words: Sequence[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]])) if words else ""


def _interpret_models(
    *,
    family: Family,
    outcome: str,
    predictors: list[str],
    controls: list[str],
    naive: Coef,
    adjusted: Coef,
    others: list[Coef],
    alpha: float,
    covariance: str | None,
    statistics: dict[str, float | None],
    assumptions: list[Assumption],
    formula: str,
    unit: Unit | None,
    names: Mapping[str, str],
) -> Interpretation:
    term = _prose_term(adjusted.term, names)
    outcome = names.get(outcome, outcome)
    significant = adjusted.p_value < alpha
    naive_significant = naive.p_value < alpha
    flipped = naive_significant and naive.estimate * adjusted.estimate < 0
    held = _listed([names.get(c, c) for c in controls])
    verb = "is" if len(controls) == 1 else "are"
    # Wording follows the evidence (LANGUAGE.md, D16): an adjusted association, never an effect.
    if not controls:
        headline = f"No usable controls: the {term} association with {outcome} is unadjusted"
        action = "Add controls for likely confounders before reading anything into it."
    elif significant and flipped:
        side = "lower" if adjusted.estimate < 0 else "higher"
        headline = (
            f"{term} is associated with {side} {outcome} once {held} {verb} held equal, "
            "the reverse of the raw gap"
        )
        action = (
            "Do not decide from the raw comparison, and do not read the adjusted number as "
            f"what {term} does either: it is an adjusted association. {RANDOMIZED_HOLDOUT}"
        )
    elif significant and not naive_significant:
        headline = f"A {term} association with {outcome} appears once {held} {verb} held equal"
        action = f"The raw comparison hides this association. {RANDOMIZED_HOLDOUT}"
    elif significant:
        headline = f"{term} remains associated with {outcome} after holding {held} equal"
        action = (
            "Quote the adjusted association, not the raw gap, and treat it as a lead, not a "
            f"measured effect. {RANDOMIZED_HOLDOUT}"
        )
    elif naive_significant:
        headline = f"The raw {term} gap does not hold up after holding {held} equal"
        action = "Do not credit the raw gap to this driver; the controls can account for it."
    else:
        headline = f"No reliable {term} association with {outcome}, with or without controls"
        action = "Do not act on this driver without more evidence."
    if controls and not significant and any(c.p_value < alpha for c in others):
        strongest = min(others, key=lambda c: c.p_value)
        other = _prose_term(strongest.term, names)
        headline = f"{other} is associated with {outcome} after controls; {term} is not"
        action = "Look at each predictor term separately before acting."
    if names:  # NovaCart's words may open a sentence; an upload's column names keep their case
        headline = headline[:1].upper() + headline[1:]
    takeaway = (
        f"Unadjusted, {term} shows {_effect_text(naive, family, unit)} "
        f"({format_p(naive.p_value)}). "
    )
    if controls:
        takeaway += (
            f"Holding {held} equal, it shows {_effect_text(adjusted, family, unit)} "
            f"({format_p(adjusted.p_value)})."
        )
    else:
        takeaway += "No controls were applied."
    if others:
        listed = "; ".join(
            f"{_prose_term(c.term, names)} {_effect_text(c, family, unit)} ({format_p(c.p_value)})"
            for c in others[:4]
        )
        model = "adjusted model" if controls else "model"
        takeaway += f" Other predictor terms in the {model}: {listed}."
    name = "OLS" if family == "ols" else "Logistic regression"
    return build_interpretation(
        headline=headline,
        takeaway=takeaway,
        action=action,
        test=f"{name}: {formula}",
        statistics=statistics,
        assumptions=assumptions,
        notes=(
            f"Adjusted association, not a measured effect: it holds only the listed controls "
            f"equal, not every driver of {', '.join(names.get(p, p) for p in predictors)}."
            + (" Coefficients are log-odds." if family == "logit" else "")
            + (
                f" Intervals and p-values use {covariance} robust standard errors."
                if covariance
                else ""
            )
        ),
    ).model_copy(update={"evidence_level": "adjusted_association"})


def _single_row_terms(design: pd.DataFrame) -> list[str] | None:
    """Terms that depend on a row with leverage 1, or None when no row has leverage 1.

    Such a row (a level seen only once) is fitted exactly: HC3 divides by 1 - h = 0, which in
    floating point yields finite nonsense, and any robust error ignores that row's own noise.
    """
    matrix = design.to_numpy(dtype=float)
    leverage = (np.linalg.qr(matrix)[0] ** 2).sum(axis=1)
    exact = leverage > LEVERAGE_ONE
    if not exact.any():
        return None
    weights = np.linalg.pinv(matrix)  # beta = weights @ y
    share = np.abs(weights[:, exact]).max(axis=1) / np.linalg.norm(weights, axis=1)
    return [term for term, used in zip(design.columns, share > 1e-6, strict=True) if used]


def _sensitivity(kind: SensitivityKind, label: str, coef: Coef, n: int) -> RegressionSensitivity:
    return RegressionSensitivity(
        kind=kind,
        label=label,
        estimate=coef.estimate,
        ci_low=coef.ci_low,
        ci_high=coef.ci_high,
        p_value=coef.p_value,
        n=n,
    )


def _cluster_codes(ids: Sequence, size: int) -> np.ndarray:
    """Integer codes per cluster id; a missing id (anonymous) is a cluster of its own."""
    codes, _ = pd.factorize(pd.Series(list(ids), dtype=object), use_na_sentinel=True)
    if codes.size != size:
        raise ValueError("clusters must have one id per row")
    missing = codes < 0
    start = int(codes.max()) + 1 if not missing.all() else 0
    codes = codes.copy()
    codes[missing] = start + np.arange(int(missing.sum()))
    return codes


def _input_vifs(design: pd.DataFrame, blocks: Mapping[str, Sequence[str]]) -> dict[str, float]:
    """VIF per input; a factor's GVIF^(1/df) (Fox & Monette 1992).

    With R the correlation matrix of every non-intercept column, GVIF = det(R_11) det(R_22) /
    det(R) for the input's columns (1) against the rest (2). For one column this is 1/(1 - R2_j),
    the classical VIF.
    """
    columns = [c for c in design.columns if c != INTERCEPT]
    corr = np.corrcoef(design[columns].to_numpy(dtype=float), rowvar=False)

    def logdet(index: list[int]) -> float:
        if not index:
            return 0.0
        sign, value = np.linalg.slogdet(corr[np.ix_(index, index)])
        return float(value) if sign > 0 else -math.inf

    total = logdet(list(range(len(columns))))
    result = {}
    for name, block in blocks.items():
        inside = [columns.index(c) for c in block]
        outside = [i for i in range(len(columns)) if i not in inside]
        log_gvif = logdet(inside) + logdet(outside) - total
        result[name] = math.exp(log_gvif / len(inside)) if math.isfinite(total) else math.inf
    return result


def _standardized(adjusted: list[Coef], design: pd.DataFrame, scaled: Sequence[str]) -> list[Coef]:
    """Coefficients of numeric non-binary inputs per 2 SD (Gelman 2008); the rest unchanged.

    The fit is linear in each input, so scaling an input by 1 / (2 SD) multiplies its estimate
    and interval by 2 SD and leaves its p-value alone.
    """
    factors = {term: 2 * float(design[term].std(ddof=1)) for term in scaled}
    return [
        c.model_copy(
            update={
                "estimate": c.estimate * factors[c.term],
                "ci_low": c.ci_low * factors[c.term],
                "ci_high": c.ci_high * factors[c.term],
            }
        )
        if c.term in factors
        else c
        for c in adjusted
    ]


def _e_value(coef: Coef, family: Family, y: np.ndarray) -> EValue | None:
    """E-value of the treatment's estimate and CI (VanderWeele & Ding 2017).

    OLS: d = estimate / SD(outcome), RR = exp(0.91 d). Logit: the odds ratio, square-rooted when
    the outcome is common (prevalence between 15% and 85%).
    """
    try:
        if family == "ols":
            sd = float(np.std(y, ddof=1))
            result = e_value(coef.estimate, coef.ci_low, coef.ci_high, scale="difference", sd=sd)
        else:
            rate = float(y.mean())
            common = COMMON_OUTCOME <= rate <= 1 - COMMON_OUTCOME
            ratios = [
                math.exp(min(max(v, -700.0), 700.0))
                for v in (coef.estimate, coef.ci_low, coef.ci_high)
            ]
            result = e_value(*ratios, scale="or_common" if common else "or")
    except (ValueError, OverflowError):  # e.g. a tiny-scale predictor: exp(0.91 d) overflows
        return None
    if not math.isfinite(result.e_value):
        return None
    ci_limit = result.e_value_ci
    if ci_limit is not None and not math.isfinite(ci_limit):
        ci_limit = None
    return EValue(estimate=result.e_value, ci_limit=ci_limit)


def _influence(
    design: pd.DataFrame, y: np.ndarray, row_ids: Sequence[int | str]
) -> Influence | None:
    """The rows with the largest Cook's distance on the adjusted OLS design (threshold 4 / n)."""
    matrix = design.drop(columns=INTERCEPT).to_numpy(dtype=float)
    try:
        cooks = cooks_distance(matrix, y, add_intercept=True)
    except (InsufficientDataError, ValueError):
        return None
    distances = np.asarray(cooks.distances)
    finite = np.flatnonzero(np.isfinite(distances))  # leverage-1 rows have no defined distance
    if finite.size == 0:
        return None
    top = finite[np.argsort(-distances[finite], kind="stable")][:INFLUENCE_TOP]
    rows = [
        InfluentialRow(
            row_id=row_ids[i],
            cooks_d=float(distances[i]),
            leverage=float(cooks.leverage[i]),
            outcome=float(y[i]),
        )
        for i in top
    ]
    return Influence(top_rows=rows, max_cooks_d=rows[0].cooks_d, threshold=cooks.threshold)


def _huber(y: np.ndarray, design: pd.DataFrame, term: str, alpha: float) -> Coef | None:
    """The term in a Huber M-estimator refit (k = 1.345, MAD scale, statsmodels' H1 errors)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            result = sm.RLM(y, design, M=sm.robust.norms.HuberT()).fit()
        except (np.linalg.LinAlgError, ValueError):
            return None
    coef = next(c for c in _coefficients(result, list(design.columns), alpha) if c.term == term)
    return coef if math.isfinite(coef.estimate) else None


def naive_vs_adjusted(
    df: pd.DataFrame,
    outcome: str,
    treatment: str | Sequence[str],
    controls: Sequence[str],
    family: Family = "ols",
    *,
    alpha: float = 0.05,
    seed: int = SEED,
    unit: Unit | None = None,
    names: Mapping[str, str] | None = None,
    clusters: Sequence | None = None,
    cluster_name: str = "group",
    row_ids: Sequence[int | str] | None = None,
    huber: bool = False,
) -> ModelComparison:
    """Fit `outcome ~ treatment` and `outcome ~ treatment + controls` on complete rows.

    OLS reports R-squared; logit reports AUC. If Breusch-Pagan rejects constant variance on the
    adjusted OLS model (p < 0.05), both coefficient tables use HC3 robust standard errors. When a
    row has leverage 1, HC3 is undefined: HC1 is used instead, or classical errors if a predictor
    term depends on that row. With `clusters` (one id per row of `df`; a missing id is a cluster
    of one), OLS tables use cluster-robust (CR1) errors instead, which also allow unequal
    variance; logit ignores them. `row_ids` (one per row of `df`) name the influential rows, by
    default their 1-based position. `huber` adds a Huber refit of the primary term (OLS).
    VIFs are computed on the adjusted design (see ModelComparison). Constant controls (for
    example after filtering to one tier) are dropped and reported; a constant or perfectly
    collinear term raises InsufficientDataError.
    """
    if family not in ("ols", "logit"):
        raise ValueError(f"unknown family {family!r}")
    if not 0 < alpha < 1:
        raise ValueError("alpha must be strictly between 0 and 1")
    predictors = [treatment] if isinstance(treatment, str) else list(treatment)
    controls = list(controls)
    columns = [outcome, *predictors, *controls]
    if not predictors:
        raise ValueError("at least one predictor is required")
    if len(set(columns)) != len(columns):
        raise ValueError("outcome, predictors and controls must be distinct columns")
    missing = [c for c in columns if c not in df.columns]
    if missing:
        raise ValueError(f"unknown columns: {', '.join(missing)}")

    complete = df[columns].replace([np.inf, -np.inf], np.nan).notna().all(axis=1).to_numpy()
    kept = np.flatnonzero(complete)
    frame = df.loc[complete, columns].reset_index(drop=True)
    n_dropped = len(df) - len(frame)
    if clusters is not None and len(clusters) != len(df):
        raise ValueError("clusters must have one id per row")
    if row_ids is not None and len(row_ids) != len(df):
        raise ValueError("row_ids must have one id per row")
    if len(frame) < 3:
        raise InsufficientDataError(f"only {len(frame)} complete rows")
    if not _is_numeric(frame[outcome]):
        raise ValueError(f"outcome {outcome!r} must be numeric or boolean")
    y = to_float_array(frame[outcome], outcome)
    if np.ptp(y) == 0:
        raise InsufficientDataError(f"outcome {outcome!r} does not vary")
    if family == "logit" and not np.isin(y, (0.0, 1.0)).all():
        raise ValueError("logistic regression needs a 0/1 outcome")

    constant = pd.DataFrame({INTERCEPT: np.ones(len(frame))})
    treatment_blocks = []
    for name in predictors:
        block = _encode(frame[name])
        if block.empty or (block.nunique() < 2).all():
            raise InsufficientDataError(f"predictor {name!r} does not vary")
        treatment_blocks.append(block)
    control_blocks, used, dropped = [], [], []
    for name in controls:
        block = _encode(frame[name])
        block = block.loc[:, block.nunique() > 1]
        if block.shape[1] == 0:
            dropped.append(name)
        else:
            control_blocks.append(block)
            used.append(name)

    naive_design = pd.concat([constant, *treatment_blocks], axis=1)
    design = pd.concat([naive_design, *control_blocks], axis=1)
    if len(frame) < design.shape[1] + 2:
        raise InsufficientDataError(
            f"{len(frame)} rows cannot support {design.shape[1]} parameters"
        )
    _check_rank(design)

    naive_result = _fit(y, naive_design, family)
    result = _fit(y, design, family)
    matrix = design.to_numpy()
    bp_p, covariance, hc3, single_row = math.nan, None, None, None
    errors_note = "Classical standard errors are used."
    tables = (naive_result, result)
    codes = (
        _cluster_codes([clusters[i] for i in kept], len(kept))
        if clusters is not None and family == "ols"
        else None
    )
    n_clusters = None if codes is None else int(np.unique(codes).size)
    clustered = False
    if family == "ols":
        bp_p = float(het_breuschpagan(np.asarray(result.resid), matrix)[1])
        single_row = _single_row_terms(design)
        if single_row is None:
            hc3 = tuple(r.get_robustcov_results(cov_type="HC3") for r in tables)
        treated = {c for block in treatment_blocks for c in block.columns}
        exposed = [term for term in single_row or [] if term in treated]
        if codes is not None:
            if n_clusters is None or n_clusters < 2:
                raise InsufficientDataError("clustered errors need at least two clusters")
            if exposed:
                # A leverage-1 row is fitted exactly: its residual is 0, so any sandwich
                # estimator, clustered ones included, ignores that row's own noise.
                errors_note = (
                    "A row has leverage 1 (for example a level seen once) and "
                    f"{', '.join(exposed)} depends on it, so clustered errors would understate "
                    "its uncertainty; classical standard errors are used and are not reliable "
                    "here."
                )
            else:
                clustered = True
                covariance = f"{cluster_name}-clustered"
                tables = tuple(
                    r.get_robustcov_results(cov_type="cluster", groups=codes) for r in tables
                )
                errors_note = (
                    f"Intervals and p-values use standard errors clustered by {cluster_name} "
                    f"({n_clusters:,} clusters), which also allow unequal variance."
                )
                if single_row:
                    errors_note += (
                        f" The errors for {', '.join(single_row)} rest on a single row and are "
                        "not reliable."
                    )
        elif single_row is None:
            if bp_p < 0.05:
                covariance, tables = "HC3", hc3
                errors_note = "Intervals and p-values use HC3 robust standard errors."
        elif bp_p < 0.05:
            why = "HC3 is undefined because a row has leverage 1 (for example a level seen once)."
            if exposed:
                errors_note = (
                    f"{why} {', '.join(exposed)} depends on that row, so robust errors would "
                    "understate its uncertainty; classical standard errors are used and are "
                    "not reliable here."
                )
            else:
                covariance = "HC1"
                tables = tuple(r.get_robustcov_results(cov_type="HC1") for r in tables)
                errors_note = (
                    f"{why} HC1 robust standard errors are used instead. The errors for "
                    f"{', '.join(single_row)} rest on that single row and are not reliable."
                )
    naive = _coefficients(tables[0], list(naive_design.columns), alpha)
    adjusted = _coefficients(tables[1], list(design.columns), alpha)
    naive_fit = _model_fit(naive_result, y, family)
    fit = _model_fit(result, y, family)
    inputs = dict(zip(predictors, treatment_blocks, strict=True))
    inputs |= dict(zip(used, control_blocks, strict=True))
    blocks = {name: list(block.columns) for name, block in inputs.items()}
    factors = any(len(b) > 1 for b in blocks.values())
    if design.shape[1] == 2:  # one slope: nothing to be collinear with
        input_vifs = {next(iter(blocks)): 1.0}
    elif factors:
        input_vifs = _input_vifs(design, blocks)
    else:  # the classical VIF, as before
        terms = list(design.columns)
        input_vifs = {
            name: float(variance_inflation_factor(matrix, terms.index(b[0])))
            for name, b in blocks.items()
        }
    vif = [
        Vif(term=name if len(blocks[name]) > 1 else blocks[name][0], vif=value)
        for name, value in input_vifs.items()
    ]
    scaled = [
        b[0]
        for name, b in blocks.items()
        if b == [name] and np.unique(design[name]).size > 2  # numeric, not 0/1 or a dummy
    ]

    primary = treatment_blocks[0].columns[0]
    at = list(design.columns).index(primary)
    naive_primary = next(c for c in naive if c.term == primary)
    adjusted_primary = adjusted[at]
    treatment_vif = input_vifs[predictors[0]]
    max_vif = max(entry.vif for entry in vif)
    n_parameters = design.shape[1] - 1
    checks = [
        assumption(
            f"Low multicollinearity (VIF < {VIF_LIMIT:g})",
            max_vif < VIF_LIMIT,
            f"Largest VIF is {max_vif:.2f}"
            + ("; a factor counts as GVIF^(1/df)." if factors else "."),
        )
    ]
    if used:
        share = 100 * max(0.0, 1 - 1 / treatment_vif)
        checks.append(
            assumption(
                f"Treatment not explained by the controls (treatment VIF < {TREATMENT_VIF_WARN:g})",
                treatment_vif < TREATMENT_VIF_WARN,
                f"The controls explain {share:.0f}% of the variation in "
                f"{_prose_term(predictors[0], names or {})} (VIF {treatment_vif:.2f}); the "
                "higher this is, the fewer comparable rows the adjusted estimate rests on. VIF "
                "measures collinearity only: it cannot see a group that never gets the "
                "treatment.",
            )
        )
    if clustered and n_clusters is not None:
        checks.append(
            assumption(
                f"At least {MIN_CLUSTERS} clusters",
                n_clusters >= MIN_CLUSTERS,
                f"{n_clusters:,} {cluster_name} clusters; clustered errors are unreliable with "
                "few clusters.",
            )
        )
    statistics: dict[str, float | None] = {
        "naive_estimate": naive_primary.estimate,
        "adjusted_estimate": adjusted_primary.estimate,
        "naive_p_value": naive_primary.p_value,
        "adjusted_p_value": adjusted_primary.p_value,
        "max_vif": max_vif,
        "treatment_vif": treatment_vif,
        "n": len(frame),
    }
    if clustered:  # only a clustered fit has a cluster count to report
        statistics["clusters"] = n_clusters
    if family == "ols":
        residuals = np.asarray(result.resid, dtype=float)
        fitted = np.asarray(result.fittedvalues, dtype=float)
        checks.append(
            assumption(
                "Homoscedastic residuals",
                math.isfinite(bp_p) and bp_p >= 0.05,
                f"Breusch-Pagan {format_p(bp_p)}. {errors_note}",
            )
        )
        checks.append(
            assumption(
                "At least 10 observations per parameter",
                len(frame) >= 10 * n_parameters,
                f"{len(frame)} rows for {n_parameters} slopes.",
            )
        )
        statistics |= {
            "r2": fit.r2,
            "naive_r2": naive_fit.r2,
            "breusch_pagan_p": bp_p,
            "classical_p_value": float(np.asarray(result.pvalues)[at]),
            "hc3_p_value": None if hc3 is None else float(np.asarray(hc3[1].pvalues)[at]),
        }
    else:
        fitted = np.asarray(result.predict(), dtype=float)
        residuals = y - fitted
        events = int(min(y.sum(), y.size - y.sum()))
        checks.append(
            assumption(
                "At least 10 events per parameter",
                events >= 10 * n_parameters,
                f"{events} observations in the rarer outcome for {n_parameters} slopes.",
            )
        )
        statistics |= {
            "auc": fit.auc,
            "naive_auc": naive_fit.auc,
            "mcfadden_r2": float(result.prsquared),
            "naive_odds_ratio": math.exp(min(naive_primary.estimate, 700)),
            "adjusted_odds_ratio": math.exp(min(adjusted_primary.estimate, 700)),
        }
    if n_dropped:
        checks.append(assumption("Complete rows", False, f"Dropped {n_dropped} incomplete rows."))
    if dropped:
        checks.append(
            assumption(
                "Controls vary in this cohort",
                False,
                f"Dropped constant controls: {', '.join(dropped)}.",
            )
        )

    sample = np.arange(len(frame))
    if sample.size > RESIDUAL_SAMPLE:
        sample = np.sort(np.random.default_rng(seed).choice(sample, RESIDUAL_SAMPLE, replace=False))
    interpretation = _interpret_models(
        unit=unit,
        names=names or {},
        family=family,
        outcome=outcome,
        predictors=predictors,
        controls=used,
        naive=naive_primary,
        adjusted=adjusted_primary,
        others=[
            c
            for c in adjusted
            if c.term != primary and any(c.term in b.columns for b in treatment_blocks)
        ],
        alpha=alpha,
        covariance=covariance,
        statistics=statistics,
        assumptions=checks,
        formula=f"{outcome} ~ {' + '.join([*predictors, *used])}",
    )
    ids = [row_ids[i] for i in kept] if row_ids is not None else [int(i) + 1 for i in kept]
    return ModelComparison(
        family=family,
        outcome=outcome,
        primary_term=primary,
        naive=naive,
        adjusted=adjusted,
        naive_fit=naive_fit,
        fit=fit,
        vif=vif,
        residuals=ResidualSample(fitted[sample].tolist(), residuals[sample].tolist()),
        n_dropped=n_dropped,
        dropped_controls=dropped,
        robust_errors=covariance is not None,
        interpretation=interpretation,
        kept=kept,
        treatment_vif=treatment_vif,
        standardized=_standardized(adjusted, design, scaled),
        e_value=_e_value(adjusted_primary, family, y),
        influence=_influence(design, y, ids) if family == "ols" else None,
        clustered=clustered,
        n_clusters=n_clusters if clustered else None,
        huber=_huber(y, design, primary, alpha) if huber and family == "ols" else None,
    )


def _usd(value: float) -> str:
    """Dollars to about three significant digits, with a real minus sign (LANGUAGE.md)."""
    return f"{MINUS if value < 0 else '+'}${format_number(abs(value))}"


def _sentence_start(column: str, names: Mapping[str, str]) -> str:
    """A column as the first word of a sentence: NovaCart's prose name capitalized, an upload's
    column name as it is."""
    if column not in names:
        return column
    name = names[column]
    return name[:1].upper() + name[1:]


def control_warnings(
    roles: Mapping[str, str] | None,
    controls: Sequence[str],
    names: Mapping[str, str] | None = None,
) -> list[ControlWarning]:
    """One warning per control declared `post_treatment` (a possible mediator or collider).

    Unlisted controls count as measured before the treatment. A role for a column that is not a
    control is a ValueError.
    """
    roles = dict(roles or {})
    stray = [c for c in roles if c not in controls]
    if stray:
        raise ValueError(f"control_roles names columns that are not controls: {', '.join(stray)}")
    names = names or {}
    return [
        ControlWarning(
            control=control,
            role="post_treatment",
            message=(
                f"{_sentence_start(control, names)} is marked as measured after the treatment. If "
                "the treatment can move it (a mediator), holding it equal hides part of the "
                "association; if the treatment and the outcome both move it (a collider), "
                "holding it equal can create an association that is not there. Compare the fit "
                "with and without it."
            ),
        )
        for control in controls
        if roles.get(control) == "post_treatment"
    ]


def promo_plausibility(
    estimate: float,
    face_value: float,
    *,
    per: Literal["order", "customer"],
    before_discount: bool = False,
    without_wholesale: float | None = None,
    n_wholesale: int = 0,
) -> str | None:
    """A warning when the promo's adjusted association is a cost larger than the code's face value.

    `face_value` is the average discount a promo row received: 20% of the gross revenue of the
    average SAVE20 order (`per="order"`), or of a SAVE20 customer's SAVE20 orders
    (`per="customer"`). A code cannot cost more than it takes off, so a larger association comes
    from the model or from a few rows, not from the discount. `before_discount` marks an outcome
    recorded before the discount (gross revenue), which the code does not lower directly.
    """
    # Only a cost can be checked against the discount; a gain may come from larger baskets.
    if not (math.isfinite(estimate) and face_value > 0) or -estimate <= face_value:
        return None
    where = "the average SAVE20 order" if per == "order" else "the average SAVE20 customer"
    text = (
        f"The adjusted association ({_usd(estimate)} per {per}) is larger than the SAVE20 "
        f"discount itself (20% off, about ${format_number(face_value)} on {where}). A code "
        "cannot cost more than it takes off, so part of this number comes from the model or a "
        "few rows, not from the discount."
    )
    if before_discount:
        text += (
            " Order value is recorded before the discount, so the code does not lower it "
            "directly; the association reflects who uses the code."
        )
    if without_wholesale is not None and n_wholesale:
        rows = "wholesale orders" if per == "order" else "wholesale customers"
        text += (
            f" {n_wholesale} {rows} carry the most influence; without them it is "
            f"{_usd(without_wholesale)} per {per}."
        )
    return text


# --- Rate-mix decomposition -----------------------------------------------------------------


def kitagawa_decomposition(
    rates_a: Sequence[float],
    mix_a: Sequence[float],
    rates_b: Sequence[float],
    mix_b: Sequence[float],
    *,
    segments: Sequence[str] | None = None,
    names: tuple[str, str] = ("A", "B"),
) -> KitagawaResult:
    """Split the change in an overall proportion into rate and composition effects.

    Kitagawa (1955), symmetric form, with segment shares s and rates r (fractions 0-1):
    R_b - R_a = sum (r_b - r_a)(s_a + s_b)/2  [rate]  +  sum (s_b - s_a)(r_a + r_b)/2  [mix].
    Mixes may be counts or shares. A segment absent from one period (zero mix, rate may be NaN)
    borrows the other period's rate, so its whole contribution is a mix effect.
    """
    r_a, r_b = to_float_array(rates_a, "rates_a"), to_float_array(rates_b, "rates_b")
    m_a, m_b = to_float_array(mix_a, "mix_a"), to_float_array(mix_b, "mix_b")
    size = r_a.size
    if size == 0 or not (m_a.size == r_b.size == m_b.size == size):
        raise ValueError("rates and mixes need the same, non-zero number of segments")
    if segments is not None and len(segments) != size:
        raise ValueError("segments must name every segment")
    labels = (
        [str(s) for s in segments] if segments is not None else [str(i + 1) for i in range(size)]
    )
    for mix in (m_a, m_b):
        if np.isnan(mix).any() or (mix < 0).any():
            raise ValueError("mixes must be non-negative and complete")
        if mix.sum() <= 0:
            raise InsufficientDataError("a period has no observations")
    if (np.isnan(r_a) & (m_a > 0)).any() or (np.isnan(r_b) & (m_b > 0)).any():
        raise ValueError("every populated segment needs a rate")
    present_a, present_b = m_a > 0, m_b > 0
    r_a = np.where(present_a, r_a, np.where(present_b, r_b, 0.0))
    r_b = np.where(present_b, r_b, r_a)
    if ((r_a < 0) | (r_a > 1) | (r_b < 0) | (r_b > 1)).any():
        raise ValueError("rates must be fractions between 0 and 1")

    s_a, s_b = m_a / m_a.sum(), m_b / m_b.sum()
    rate_effect = (r_b - r_a) * (s_a + s_b) / 2
    mix_effect = (s_b - s_a) * (r_a + r_b) / 2
    total_a, total_b = float(s_a @ r_a), float(s_b @ r_b)
    change_pp = 100 * (total_b - total_a)
    rate_pp, mix_pp = 100 * float(rate_effect.sum()), 100 * float(mix_effect.sum())

    both = present_a & present_b
    moves = (r_b - r_a)[both]
    tolerance = 1e-12
    # "Every segment" needs the same segments in both periods; one empty in both is ignored.
    same_segments = bool((present_a == present_b).all())
    comparable = same_segments and moves.size >= 2
    all_up = comparable and bool((moves > tolerance).all())
    all_down = comparable and bool((moves < -tolerance).all())
    simpson = bool((all_up and change_pp < -1e-10) or (all_down and change_pp > 1e-10))

    rows = [
        SegmentEffect(
            segment=labels[i],
            share_a_pct=100 * float(s_a[i]),
            share_b_pct=100 * float(s_b[i]),
            rate_a_pct=100 * float(r_a[i]),
            rate_b_pct=100 * float(r_b[i]),
            rate_effect_pp=100 * float(rate_effect[i]),
            mix_effect_pp=100 * float(mix_effect[i]),
        )
        for i in range(size)
    ]
    a_name, b_name = names
    unchanged = abs(change_pp) < 1e-9
    direction = "rose" if change_pp > 0 else "fell"
    shifted = rows[int(np.argmax(np.abs(s_b - s_a)))]
    if simpson:
        within = "rose" if all_up else "fell"
        headline = f"Simpson's paradox: every segment {within}, yet the overall rate {direction}"
        action = "Judge performance segment by segment, and manage the shift in mix separately."
    elif unchanged:
        headline = "The overall rate did not change"
        action = "Check the segment effects: rate and mix movements may be offsetting each other."
    elif abs(mix_pp) > abs(rate_pp):
        headline = f"The overall rate {direction} mainly because the mix changed"
        action = "Look at why the volume mix moved before changing what happens inside segments."
    else:
        headline = f"The overall rate {direction} mainly because segment rates changed"
        action = "Investigate the segments with the largest rate effects."
    interpretation = build_interpretation(
        headline=headline,
        takeaway=(
            f"From {a_name} to {b_name} the rate moved {change_pp:+.2f} points: {rate_pp:+.2f} "
            f"from rates within segments and {mix_pp:+.2f} from mix. {shifted.segment} had the "
            f"largest share change, {shifted.share_b_pct - shifted.share_a_pct:+.1f} points."
        ),
        action=action,
        test="Kitagawa rate-mix decomposition",
        statistics={
            "total_change_pp": change_pp,
            "rate_effect_pp": rate_pp,
            "mix_effect_pp": mix_pp,
            "segments_rate_up": int((moves > tolerance).sum()),
            "segments_rate_down": int((moves < -tolerance).sum()),
        },
        assumptions=[
            assumption(
                "Same segments in both periods",
                same_segments,
                "Every populated segment appears in both periods."
                if same_segments
                else "A segment missing from one period is treated as pure mix effect.",
            )
        ],
        notes="Descriptive decomposition of observed rates; it carries no sampling uncertainty.",
    )
    return KitagawaResult(
        total_a_pct=100 * total_a,
        total_b_pct=100 * total_b,
        total_change_pp=change_pp,
        rate_effect_pp=rate_pp,
        mix_effect_pp=mix_pp,
        segments=rows,
        simpson_detected=simpson,
        interpretation=interpretation,
    )


# --- Empirical Bayes shrinkage --------------------------------------------------------------


def _stirling_tail(z):
    """ln Gamma(z) - (z - 1/2) ln z + z - ln(2 pi) / 2, accurate to 1e-13 for z >= 16."""
    w = 1 / (z * z)
    return (1 / 12 - w * (1 / 360 - w * (1 / 1260 - w / 1680))) / z


def _log_rising_excess(x: float, m: np.ndarray) -> np.ndarray:
    """sum_{i<m} ln(1 + i/x) = ln Gamma(x + m) - ln Gamma(x) - m ln x, for each count in m.

    For large x the two log-gamma values agree in almost every digit, so their difference is taken
    analytically with Stirling's series instead. Memory does not grow with the counts.
    """
    if x < STIRLING_FROM:
        return special.gammaln(x + m) - special.gammaln(x) - m * math.log(x)
    return (x + m - 0.5) * np.log1p(m / x) - m + _stirling_tail(x + m) - _stirling_tail(x)


def _fit_beta_prior(k: np.ndarray, n: np.ndarray) -> tuple[float, float]:
    """Maximize the Beta-Binomial marginal likelihood over mean mu and strength kappa = a + b.

    With g(x, m) = sum_{i<m} ln(1 + i/x), one group's log-likelihood is, up to a constant,
    k ln mu + (n - k) ln(1 - mu) + g(a, k) + g(b, n - k) - g(kappa, n). The ln kappa terms cancel
    exactly, so nothing large is subtracted when kappa is large.
    """
    successes, failures = k.sum(), (n - k).sum()
    pooled = successes / n.sum()

    def negative_log_likelihood(theta: np.ndarray) -> float:
        mu, rest = special.expit(theta[0]), special.expit(-theta[0])
        strength = math.exp(theta[1])
        spread = (
            _log_rising_excess(mu * strength, k)
            + _log_rising_excess(rest * strength, n - k)
            - _log_rising_excess(strength, n)
        )
        # Measured from the pooled binomial fit, so the objective stays small and precise.
        centre = successes * (special.log_expit(theta[0]) - math.log(pooled)) + failures * (
            special.log_expit(-theta[0]) - math.log1p(-pooled)
        )
        return -float(centre + np.sum(spread))

    bounds = [(-20.0, 20.0), tuple(math.log(v) for v in PRIOR_STRENGTH_BOUNDS)]
    # The likelihood can be flat in kappa, so start from several strengths and keep the best.
    fits = [
        optimize.minimize(
            negative_log_likelihood,
            [special.logit(pooled), math.log(start)],
            method="Nelder-Mead",
            bounds=bounds,
            options={"xatol": 1e-9, "fatol": 1e-11, "maxiter": 4000},
        )
        for start in (2.0, 50.0, 2000.0, 1e5)
    ]
    best = min(fits, key=lambda f: f.fun)
    mu, strength = special.expit(best.x[0]), math.exp(best.x[1])
    return float(mu * strength), float((1 - mu) * strength)


def _funnel(pooled: float, trials: np.ndarray) -> FunnelLimits:
    """p +/- z * sqrt(p(1-p)/n) for z at 95% and 99.8% coverage, clipped to 0-100%."""
    low, high = float(trials.min()), float(trials.max())
    if low == high:
        low, high = max(1.0, low / 2), high * 2
    grid = np.unique(np.round(np.geomspace(low, high, 40)).astype(int))
    se = np.sqrt(pooled * (1 - pooled) / grid)
    limit = lambda z: (100 * np.clip(pooled + z * se, 0, 1)).tolist()  # noqa: E731
    z95, z998 = stats.norm.isf(0.025), stats.norm.isf(0.001)
    return FunnelLimits(grid.tolist(), limit(-z95), limit(z95), limit(-z998), limit(z998))


def eb_beta_binomial_shrink(
    successes: Sequence[int],
    trials: Sequence[int],
    *,
    labels: Sequence[str] | None = None,
    fdr_q: float = 0.05,
) -> ShrinkageResult:
    """Shrink group rates toward the pooled rate with an empirical Bayes Beta-Binomial model.

    With a Beta(a, b) prior fitted by marginal maximum likelihood, a + b bounded to
    `PRIOR_STRENGTH_BOUNDS`, the posterior mean is (k + a) / (n + a + b). Each group is also
    tested against the pooled rate (sum k / sum n) with a two-sided exact binomial test, adjusted
    by Benjamini-Hochberg at `fdr_q`. Funnel limits are the normal approximation around the
    pooled rate.
    """
    k, n = to_float_array(successes, "successes"), to_float_array(trials, "trials")
    if k.size != n.size:
        raise ValueError("successes and trials must have the same length")
    if k.size < 2:
        raise InsufficientDataError("shrinkage needs at least two groups")
    if np.isnan(k).any() or np.isnan(n).any() or (k % 1 != 0).any() or (n % 1 != 0).any():
        raise ValueError("successes and trials must be whole numbers")
    if (n < 1).any():
        raise InsufficientDataError("every group needs at least one trial")
    if ((k < 0) | (k > n)).any():
        raise ValueError("successes must lie between 0 and trials")
    if labels is not None and len(labels) != k.size:
        raise ValueError("labels must name every group")
    names = [str(v) for v in labels] if labels is not None else [str(i + 1) for i in range(k.size)]

    pooled = float(k.sum() / n.sum())
    raw = k / n
    degenerate = pooled in (0.0, 1.0)
    if degenerate:
        strength = PRIOR_STRENGTH_BOUNDS[1]
        a, b = pooled * strength, (1 - pooled) * strength
    else:
        a, b = _fit_beta_prior(k, n)
    shrunk = (k + a) / (n + a + b)
    p_values = [
        1.0 if degenerate else float(stats.binomtest(int(ki), int(ni), pooled).pvalue)
        for ki, ni in zip(k, n, strict=True)
    ]
    fdr = bh_fdr(p_values, fdr_q)
    low, high = wilson_bounds(k, n)
    rank = lambda values, i: int((values > values[i] + 1e-12).sum()) + 1  # noqa: E731
    rows = [
        ShrunkRate(
            label=names[i],
            successes=int(k[i]),
            trials=int(n[i]),
            raw_pct=100 * float(raw[i]),
            shrunk_pct=100 * float(shrunk[i]),
            ci_low_pct=100 * float(low[i]),
            ci_high_pct=100 * float(high[i]),
            raw_rank=rank(raw, i),
            shrunk_rank=rank(shrunk, i),
            p_value=p_values[i],
            q_value=fdr.q_values[i],
            significant=fdr.rejected[i],
        )
        for i in range(k.size)
    ]
    top = rows[int(np.argmax(raw))]
    # Pearson chi-square test that all groups share one rate.
    homogeneity_p = 1.0
    if not degenerate:
        chi_square = float(np.sum(n * (raw - pooled) ** 2) / (pooled * (1 - pooled)))
        homogeneity_p = float(stats.chi2.sf(chi_square, k.size - 1))
    headline = (
        "No group is distinguishable from the average after multiple-testing correction"
        if fdr.n_rejected == 0
        else f"{fdr.n_rejected} of {k.size} groups "
        f"{'differs' if fdr.n_rejected == 1 else 'differ'} from the average after correction"
    )
    capped = a + b >= 0.999 * PRIOR_STRENGTH_BOUNDS[1]
    strength_note = f"Prior strength is equivalent to {a + b:,.0f} trials" + (
        ", the upper limit of the fit." if capped else "."
    )
    interpretation = build_interpretation(
        headline=headline,
        takeaway=(
            f"{top.label} tops the raw ranking at {top.raw_pct:.1f}% from {top.trials:,} trials. "
            f"After shrinkage it is {top.shrunk_pct:.1f}%, rank {top.shrunk_rank} of {k.size} "
            f"(pooled rate {100 * pooled:.1f}%)."
        ),
        action=(
            "Do not move budget on the raw leaderboard; gather more data on small groups."
            if fdr.n_rejected == 0
            else "Act on the groups that survive correction, ranked by their shrunk rates."
        ),
        test="Beta-Binomial empirical Bayes shrinkage with exact binomial tests and BH-FDR",
        statistics={
            "pooled_rate_pct": 100 * pooled,
            "prior_alpha": a,
            "prior_beta": b,
            "n_groups": int(k.size),
            "n_significant": fdr.n_rejected,
            "min_q_value": min(row.q_value for row in rows),
            "fdr_q": fdr_q,
            "homogeneity_p_value": homogeneity_p,
        },
        assumptions=[
            assumption(
                "Groups are exchangeable",
                True,
                "Assumed: every group's rate is drawn from one common Beta distribution.",
            ),
            assumption(
                "Between-group variation detected",
                homogeneity_p < 0.05,
                f"Chi-square test of one common rate, {format_p(homogeneity_p)}. {strength_note}",
            ),
            assumption(
                "At least 10 groups to estimate the prior",
                k.size >= 10,
                f"{k.size} groups.",
            ),
        ],
        notes="Funnel limits use the normal approximation, which is rough for very small n.",
    )
    return ShrinkageResult(
        pooled_rate_pct=100 * pooled,
        prior_alpha=a,
        prior_beta=b,
        rows=rows,
        funnel=_funnel(pooled, n),
        fdr_q=fdr_q,
        n_significant=fdr.n_rejected,
        interpretation=interpretation,
    )
