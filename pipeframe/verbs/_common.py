"""Helpers shared by the verb modules."""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from typing import Any

import pandas as pd

from ..core.dataframe import DataFrame
from ..exceptions import PipeFrameColumnError, PipeFrameTypeError, PipeFrameValueError
from .groupby import GroupBy


def _frame(df: Any, operation: str) -> pd.DataFrame:
    """Return the pandas DataFrame behind ``df`` or raise a helpful error."""
    if isinstance(df, DataFrame):
        return df._data
    if isinstance(df, pd.DataFrame):
        return df
    if df is None:
        raise PipeFrameValueError(f"Cannot perform '{operation}' on None")
    if isinstance(df, GroupBy):
        raise PipeFrameTypeError(
            f"'{operation}' does not support grouped data yet: insert ungroup() before it, "
            "or aggregate the groups with summarize()"
        )
    raise PipeFrameTypeError(f"'{operation}' expects a DataFrame, got {type(df).__name__}")


def _unwrap(value: Any) -> Any:
    """Return the pandas object behind a PipeFrame Series/DataFrame."""
    if type(value).__module__.startswith("pipeframe.core"):
        return getattr(value, "_data", value)
    return value


def _check_columns(data: pd.DataFrame, columns: Sequence[Hashable]) -> None:
    missing = [col for col in columns if col not in data.columns]
    if missing:
        raise PipeFrameColumnError(missing, list(data.columns))
