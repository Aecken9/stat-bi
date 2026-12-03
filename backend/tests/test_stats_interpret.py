"""Shared interpretation builders and input cleaning."""

import decimal
import math

import numpy as np
import pandas as pd
import pytest

from app.schemas import Interpretation
from app.services import SEED, InsufficientDataError, finite_values, to_float_array
from app.services.interpret import assumption, build_interpretation, format_number, format_p


@pytest.mark.parametrize(
    ("p", "text"),
    [
        (1e-9, "p < 0.001"),
        (0.0312, "p = 0.031"),
        (0.0501, "p = 0.050"),
        (0.309827, "p = 0.31"),
        (None, "p not defined"),
        (math.nan, "p not defined"),
    ],
)
def test_format_p(p, text):
    assert format_p(p) == text


@pytest.mark.parametrize(
    ("value", "text"),
    [(12345.6, "12,346"), (170.45, "170"), (29.87, "29.9"), (0.5, "0.50"), (0.00123, "0.0012"),
     (0, "0.00"), (None, "n/a")],
)  # fmt: skip
def test_format_number(value, text):
    assert format_number(value) == text


def test_build_interpretation_drops_missing_statistics_and_serializes():
    built = build_interpretation(
        headline="h",
        takeaway="t",
        action="a",
        test="x",
        statistics={
            "ok": np.float64(1.5),
            "count": 3,
            "gone": None,
            "bad": math.nan,
            "i": math.inf,
        },
        assumptions=[assumption("n", np.bool_(True), "note")],
    )
    assert built.details.statistics == {"ok": 1.5, "count": 3.0}
    assert built.details.assumptions[0].passed is True
    assert Interpretation.model_validate_json(built.model_dump_json()) == built


def test_seed_matches_the_project_seed():
    assert SEED == 20261203


@pytest.mark.parametrize(
    "values",
    [
        [1.5, None],
        [decimal.Decimal("1.5"), None],
        pd.Series([1.5, pd.NA], dtype="Float64"),
        np.array([1.5, np.inf]),
    ],
)
def test_to_float_array_marks_missing_and_infinite_values(values):
    result = to_float_array(values)
    assert result[0] == 1.5 and np.isnan(result[1])


def test_to_float_array_rejects_text_and_dates():
    with pytest.raises(ValueError, match="numeric"):
        to_float_array(["a", "b"])
    with pytest.raises(ValueError, match="not dates"):
        to_float_array(pd.date_range("2026-01-01", periods=2))


def test_finite_values_enforces_a_minimum():
    assert finite_values([1.0, np.nan, 2.0], minimum=2).tolist() == [1.0, 2.0]
    with pytest.raises(InsufficientDataError, match="at least 2") as error:
        finite_values([1.0, np.nan], minimum=2)
    assert error.value.code == "insufficient_data"
