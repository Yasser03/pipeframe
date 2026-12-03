"""
Counting, sampling, column dropping and missing-value verbs.

* :func:`drop` - remove columns
* :func:`pull` - extract one column as a Series
* :func:`count` - number of rows per combination of values
* :func:`sample` - random rows (per group on grouped data)
* :func:`drop_na` - remove rows with missing values
* :func:`fill_na` / :func:`replace_na` - replace missing values with constants
* :func:`fill` - carry the last (or next) known value into gaps, per group
"""

from __future__ import annotations

from collections.abc import Hashable
from typing import Any

import numpy as np
import pandas as pd

from ..core.dataframe import DataFrame
from ..core.expressions import group_codes
from ..core.series import Series
from ..core.verb import Verb
from ..exceptions import PipeFrameValueError
from ._common import _check_columns, _frame
from .groupby import GroupBy


def _rows(df: Any, operation: str) -> pd.DataFrame:
    """The rows behind a DataFrame or GroupBy."""
    return df._df._data if isinstance(df, GroupBy) else _frame(df, operation)


def _rebuild(df: Any, data: pd.DataFrame) -> Any:
    """Return ``data`` grouped like ``df`` (if it was grouped)."""
    return df._with_data(DataFrame(data)) if isinstance(df, GroupBy) else DataFrame(data)


def _columns(data: pd.DataFrame, selectors: tuple[Any, ...]) -> list[Hashable]:
    """Resolve names, ``'a:c'`` ranges, lists and selection helpers to column names."""
    from .manipulate import _select_impl

    return list(_select_impl(data, *selectors).columns)


# ---------------------------------------------------------------------------
# Columns
# ---------------------------------------------------------------------------


def drop(*columns: Any) -> Verb:
    """
    Remove columns (the opposite of :func:`select`).

    Accepts names, ``'first:last'`` ranges, lists and selection helpers.
    Grouping columns are kept on grouped data.

    Examples
    --------
    >>> df >> drop("temp_column")
    >>> df >> drop("col1", "col2", starts_with("tmp_"))
    """
    if not columns:
        raise PipeFrameValueError("drop() needs at least one column")

    def apply(df: Any) -> Any:
        data = _rows(df, "drop")
        protected = df.group_columns if isinstance(df, GroupBy) else []
        dropped = [col for col in _columns(data, columns) if col not in protected]
        return _rebuild(df, data.drop(columns=dropped))

    return Verb(apply, "drop", columns)


def pull(column: Hashable = -1) -> Verb:
    """
    Extract one column as a :class:`~pipeframe.Series` (ends a pipeline).

    ``column`` is a name or a position (``-1``, the default, is the last column).

    Examples
    --------
    >>> df >> filter("age > 30") >> pull("name")
    """

    def apply(df: Any) -> Series:
        data = _rows(df, "pull")
        if isinstance(column, int) and column not in data.columns:
            if not -len(data.columns) <= column < len(data.columns):
                raise PipeFrameValueError(
                    f"pull({column}): there are only {len(data.columns)} columns"
                )
            return Series(data.iloc[:, column])
        _check_columns(data, [column])
        return Series(data[column])

    return Verb(apply, "pull", (column,))


# ---------------------------------------------------------------------------
# Rows
# ---------------------------------------------------------------------------


def count(
    *columns: Hashable, name: str = "n", sort: bool = False, wt: Hashable | None = None
) -> Verb:
    """
    Count rows for each combination of values (missing values form their own group).

    Parameters
    ----------
    *columns : str
        Columns to count by. On grouped data the grouping columns come first.
        Without columns, the result is the total number of rows.
    name : str, default "n"
        Name of the count column.
    sort : bool, default False
        Largest counts first.
    wt : str, optional
        Sum this column instead of counting rows (a weighted count).

    Examples
    --------
    >>> df >> count("department")
    >>> df >> count("department", "city", sort=True)
    >>> df >> group_by("department") >> count()
    """

    def apply(df: Any) -> DataFrame:
        data = _rows(df, "count")
        keys = list(df.group_columns) if isinstance(df, GroupBy) else []
        keys += [col for col in columns if col not in keys]
        _check_columns(data, keys + ([wt] if wt is not None else []))
        if name in keys:
            raise PipeFrameValueError(
                f"count(): '{name}' is already a column; choose another name with name="
            )
        if not keys:
            total = data[wt].sum() if wt is not None else len(data)
            return DataFrame(pd.DataFrame({name: [total]}))
        grouped = data.groupby(keys, dropna=False, sort=True, observed=True)
        counts = grouped[wt].sum() if wt is not None else grouped.size()
        result = counts.rename(name).reset_index()
        if sort:
            result = result.sort_values(name, ascending=False, kind="stable")
            result = result.reset_index(drop=True)
        return DataFrame(result)

    options = {
        key: value for key, value in (("name", name), ("wt", wt)) if value not in ("n", None)
    }
    if sort:
        options["sort"] = True
    return Verb(apply, "count", columns, options)


def sample(
    n: int | None = None,
    frac: float | None = None,
    *,
    replace: bool = False,
    weights: Any = None,
    random_state: Any = None,
) -> Verb:
    """
    Random rows: ``n`` of them or a fraction ``frac`` (per group on grouped data).

    Examples
    --------
    >>> df >> sample(n=10, random_state=0)
    >>> df >> sample(frac=0.1)
    >>> df >> group_by("dept") >> sample(n=2)  # two rows from every department
    """
    options = {
        "n": n,
        "frac": frac,
        "replace": replace,
        "weights": weights,
        "random_state": random_state,
    }

    def apply(df: Any) -> DataFrame:
        if isinstance(df, GroupBy):
            return DataFrame(df._grouped.sample(**options))
        return DataFrame(_frame(df, "sample").sample(**options))

    shown = {key: value for key, value in options.items() if value not in (None, False)}
    return Verb(apply, "sample", (), shown)


# ---------------------------------------------------------------------------
# Missing values
# ---------------------------------------------------------------------------


def drop_na(*columns: Any, how: str = "any") -> Verb:
    """
    Remove rows with missing values (in ``columns``, or in any column).

    Parameters
    ----------
    how : {"any", "all"}, default "any"
        Drop a row when any (or all) of the checked values are missing.

    Examples
    --------
    >>> df >> drop_na()
    >>> df >> drop_na("customer_id", "product_id")
    """

    def apply(df: Any) -> Any:
        data = _rows(df, "drop_na")
        subset = _columns(data, columns) if columns else None
        return _rebuild(df, data.dropna(subset=subset, how=how))

    return Verb(apply, "drop_na", columns, {"how": how} if how != "any" else {})


def _accepts(series: pd.Series, value: Any) -> bool:
    """Whether ``value`` can fill gaps in ``series`` without changing its type."""
    dtype = series.dtype
    if pd.api.types.is_object_dtype(dtype):  # text before pandas 3, or mixed values
        text = pd.api.types.infer_dtype(series, skipna=True) == "string"
        return isinstance(value, str) or not text
    if isinstance(value, str):
        return pd.api.types.is_string_dtype(dtype)
    if isinstance(value, bool | int | float | np.number):
        return pd.api.types.is_numeric_dtype(dtype)
    return True


def fill_na(value: Any = None, /, **columns: Any) -> Verb:
    """
    Replace missing values with constants.

    A single ``value`` fills every column that can hold it: numbers fill
    numeric columns, strings fill text columns. ``column=value`` pairs fill
    specific columns.

    Examples
    --------
    >>> df >> fill_na(0)  # numeric columns
    >>> df >> fill_na(age=0, city="unknown")  # per column
    """
    if value is None and not columns:
        raise PipeFrameValueError("fill_na() needs a value or column=value pairs")

    def apply(df: Any) -> Any:
        data = _rows(df, "fill_na")
        _check_columns(data, list(columns))
        values = dict(columns)
        if value is not None:
            values.update(
                (col, value)
                for col in data.columns
                if col not in columns and data[col].hasnans and _accepts(data[col], value)
            )
        return _rebuild(df, data.fillna(values) if values else data.copy())

    return Verb(apply, "fill_na", () if value is None else (value,), columns)


#: tidyr's name for :func:`fill_na`.
replace_na = fill_na

_FILL_STEPS = {
    "down": ("ffill",),
    "up": ("bfill",),
    "downup": ("ffill", "bfill"),
    "updown": ("bfill", "ffill"),
}


def fill(*columns: Any, direction: str = "down") -> Verb:
    """
    Fill missing values with the previous (or next) value, within groups.

    Useful for time series and for reports where a value is only written on
    the first row of a block.

    Parameters
    ----------
    *columns : str
        Columns to fill (all non-grouping columns if none are given).
    direction : {"down", "up", "downup", "updown"}, default "down"
        ``"down"`` carries values forward, ``"up"`` backward; the combined
        forms do one and then the other.

    Examples
    --------
    >>> readings >> arrange("time") >> fill("temperature")
    >>> readings >> group_by("sensor") >> fill("temperature", direction="downup")
    """
    if direction not in _FILL_STEPS:
        raise PipeFrameValueError(
            f"direction must be one of {sorted(_FILL_STEPS)}, got {direction!r}"
        )

    def apply(df: Any) -> Any:
        data = _rows(df, "fill")
        protected = df.group_columns if isinstance(df, GroupBy) else []
        targets = [
            col
            for col in (_columns(data, columns) if columns else list(data.columns))
            if col not in protected
        ]
        result = data.copy()
        if not targets:
            return _rebuild(df, result)
        codes = group_codes(df._grouped) if isinstance(df, GroupBy) else None
        for step in _FILL_STEPS[direction]:
            if codes is None:
                result[targets] = getattr(result[targets], step)()
                continue
            filled = getattr(result[targets].groupby(codes, sort=False), step)()
            outside = np.isnan(codes)
            if outside.any():  # rows without a group keep their values
                filled.loc[outside] = result.loc[outside, targets]
            result[targets] = filled
        return _rebuild(df, result)

    return Verb(apply, "fill", columns, {"direction": direction} if direction != "down" else {})


__all__ = [
    "count",
    "drop",
    "drop_na",
    "fill",
    "fill_na",
    "pull",
    "replace_na",
    "sample",
]
