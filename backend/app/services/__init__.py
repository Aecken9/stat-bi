"""Statistical engines: pure functions (arrays or DataFrames in, dataclasses out).

Nothing in this package may import FastAPI. Percent convention (docs/contracts/API.md): result
fields named `*_pct` are in percent, `*_pp` in percentage points; p- and q-values are 0 to 1.
"""

from typing import Any

import numpy as np
import pandas as pd

SEED = 20261203


class InsufficientDataError(ValueError):
    """The data cannot support the requested analysis (API error code `insufficient_data`)."""

    code = "insufficient_data"


def to_float_array(values: Any, name: str = "values") -> np.ndarray:
    """One-dimensional float array; missing and infinite entries become NaN.

    Accepts lists, arrays and Series (including nullable dtypes and booleans). Raises ValueError
    for non-numeric data.
    """
    series = pd.Series(values)
    if series.dtype.kind in "mM":
        raise ValueError(f"{name} must be numeric, not dates or durations")
    try:
        array = pd.to_numeric(series).to_numpy(dtype=float, na_value=np.nan)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be numeric") from error
    return np.where(np.isfinite(array), array, np.nan)


def finite_values(values: Any, name: str = "values", minimum: int = 1) -> np.ndarray:
    """The finite entries of `values`; raises InsufficientDataError below `minimum` of them."""
    array = to_float_array(values, name)
    array = array[~np.isnan(array)]
    if array.size < minimum:
        raise InsufficientDataError(
            f"{name} needs at least {minimum} non-missing values, got {array.size}"
        )
    return array
