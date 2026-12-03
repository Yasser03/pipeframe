"""
Compatibility helpers for the supported pandas versions (2.0 through 3.x).

Each helper keeps PipeFrame's public behaviour stable while using the API that
the installed pandas version supports without deprecation warnings.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, TypeVar

import pandas as pd

from .exceptions import PipeFrameValueError

PANDAS_VERSION: tuple[int, int] = tuple(  # type: ignore[assignment]
    int(part) for part in re.findall(r"\d+", pd.__version__)[:2]
)

NDFrameT = TypeVar("NDFrameT", pd.DataFrame, pd.Series)

_FORWARD = frozenset({"ffill", "pad"})
_BACKWARD = frozenset({"bfill", "backfill"})


def fill_missing(
    obj: NDFrameT,
    value: Any = None,
    method: str | None = None,
    axis: Any = None,
    limit: int | None = None,
    inplace: bool = False,
    downcast: Any = None,
) -> NDFrameT | None:
    """``fillna`` that still accepts ``method=`` (removed in pandas 3)."""
    if downcast is not None:
        raise PipeFrameValueError(
            "'downcast' is no longer supported by pandas; call .infer_objects() or "
            ".astype() on the result instead"
        )
    if method is None:
        return obj.fillna(value=value, axis=axis, limit=limit, inplace=inplace)
    if value is not None:
        raise PipeFrameValueError("Specify either 'value' or 'method', not both")
    if method in _FORWARD:
        return obj.ffill(axis=axis, limit=limit, inplace=inplace)
    if method in _BACKWARD:
        return obj.bfill(axis=axis, limit=limit, inplace=inplace)
    raise PipeFrameValueError(
        f"Invalid fill method {method!r}; expected one of 'ffill', 'pad', 'bfill', 'backfill'"
    )


def map_elements(
    frame: pd.DataFrame, func: Callable[[Any], Any], na_action: str | None, **kwargs: Any
) -> pd.DataFrame:
    """Element-wise map (``DataFrame.applymap`` was renamed ``map`` in pandas 2.1)."""
    if PANDAS_VERSION >= (2, 1):
        return frame.map(func, na_action=na_action, **kwargs)
    return frame.applymap(func, na_action=na_action, **kwargs)  # pragma: no cover


def stack(frame: pd.DataFrame, level: Any = -1, dropna: bool = True) -> pd.DataFrame | pd.Series:
    """``DataFrame.stack`` with the pre-2.1 ``dropna`` semantics on every version."""
    if PANDAS_VERSION < (2, 1):  # pragma: no cover
        return frame.stack(level=level, dropna=dropna)
    result = frame.stack(level=level, future_stack=True)
    if dropna:
        result = result.dropna(how="all") if isinstance(result, pd.DataFrame) else result.dropna()
    return result


def to_numeric_if_possible(series: pd.Series) -> pd.Series:
    """Convert to numbers when every value parses, else return unchanged.

    Replacement for ``pd.to_numeric(errors="ignore")`` (removed in pandas 3).
    """
    try:
        return pd.to_numeric(series)
    except (ValueError, TypeError):
        return series
