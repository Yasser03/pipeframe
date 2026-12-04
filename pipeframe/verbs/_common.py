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


def _by_columns(by: Any, verb: str) -> tuple[Hashable, ...] | None:
    """The columns of a ``by=`` argument (``None``: not given)."""
    if by is None:
        return None
    columns = (by,) if isinstance(by, str) or not isinstance(by, Sequence) else tuple(by)
    if not columns:
        raise PipeFrameValueError(f"{verb}(by=...) needs at least one column")
    return columns


def _grouped_by(step: Any, by: Any) -> Any:
    """
    ``step`` run per group of ``by``, returning ungrouped data (dplyr's ``.by``).

    ``data >> verb(..., by='g')`` is ``data >> group_by('g') >> verb(...) >> ungroup()``.
    """
    from ..core.verb import Verb, _apply

    columns = _by_columns(by, step.name)
    if columns is None:
        return step

    def apply(df: Any) -> Any:
        if isinstance(df, GroupBy):
            raise PipeFrameValueError(
                f"{step.name}(by=...) cannot be used on grouped data (grouped by "
                f"{list(df.group_columns)}); leave out by= or ungroup() first"
            )
        data = df if isinstance(df, DataFrame) else DataFrame(_frame(df, step.name))
        _check_columns(data._data, columns)
        result = _apply(data.groupby(list(columns)), step)  # type: ignore[arg-type]
        return result.ungroup() if isinstance(result, GroupBy) else result

    meta = None if step.meta is None else {**step.meta, "by": columns}
    return Verb(apply, step.name, step._args, {**step._kwargs, "by": by}, meta=meta)
