"""
Counting, sampling, column dropping and missing-value verbs.

* :func:`drop` - remove columns
* :func:`pull` - extract one column as a Series
* :func:`count` - number of rows per combination of values
* :func:`sample` - random rows (per group on grouped data)
* :func:`slice_max` / :func:`slice_min` - the rows with the largest / smallest values
* :func:`drop_na` - remove rows with missing values
* :func:`fill_na` / :func:`replace_na` - replace missing values with constants
* :func:`fill` - carry the last (or next) known value into gaps, per group
"""

from __future__ import annotations

import contextlib
from collections.abc import Hashable
from typing import Any

import numpy as np
import pandas as pd

from ..core.dataframe import DataFrame
from ..core.expressions import capture_scope, evaluate, group_codes
from ..core.series import Series
from ..core.verb import Verb
from ..exceptions import PipeFrameValueError
from ._common import _check_columns, _frame, _grouped_by, _unwrap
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

    return Verb(apply, "pull", (column,), meta={"op": "pull", "column": column})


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
        for key in keys:  # pandas 2 turns an all-missing key into float64
            if result[key].dtype != data[key].dtype:
                with contextlib.suppress(TypeError, ValueError):
                    result[key] = result[key].astype(data[key].dtype)
        if sort:
            result = result.sort_values(name, ascending=False, kind="stable")
            result = result.reset_index(drop=True)
        return DataFrame(result)

    options = {
        key: value for key, value in (("name", name), ("wt", wt)) if value not in ("n", None)
    }
    if sort:
        options["sort"] = True
    meta = {"op": "count", "columns": columns, "wt": wt, "name": name, "sort": sort}
    return Verb(apply, "count", columns, options, meta=meta)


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


def _slice_by(
    df: Any,
    order_by: Hashable,
    n: int | None,
    prop: float | None,
    with_ties: bool,
    largest: bool,
    scope: dict[str, Any],
) -> Any:
    verb = "slice_max" if largest else "slice_min"
    data = _rows(df, verb)
    grouped = isinstance(df, GroupBy)
    codes = group_codes(df._grouped) if grouped else np.zeros(len(data))
    if order_by in data.columns:
        values: Any = data[order_by]
    elif isinstance(order_by, str):
        values = _unwrap(evaluate(data, order_by, scope, groups=codes if grouped else None))
    else:
        raise PipeFrameValueError(
            f"{verb}() needs a column name or an expression, got {order_by!r}"
        )
    if not isinstance(values, pd.Series):
        values = pd.Series(values, index=data.index)
    positions = pd.RangeIndex(len(data))
    ranked = values.reset_index(drop=True)
    keys = pd.Series(codes, index=positions)
    rank = ranked.groupby(keys, sort=False).rank(
        method="min" if with_ties else "first", ascending=not largest
    )
    if prop is None:
        limit: Any = n
    else:
        limit = np.floor(prop * keys.map(keys.value_counts()))
    rank_values = rank.to_numpy(dtype=float, na_value=np.nan)  # nullable dtypes give NA
    keep = rank_values <= np.asarray(limit, dtype=float)  # NaN (missing value) never kept
    order = np.lexsort((rank_values[keep], codes[keep]))
    return _rebuild(df, data.iloc[np.flatnonzero(keep)[order]])


def _slice_options(n: int | None, prop: float | None, verb: str) -> int | None:
    if n is not None and prop is not None:
        raise PipeFrameValueError(f"{verb}() takes n= or prop=, not both")
    if prop is not None:
        if not 0 <= prop <= 1:
            raise PipeFrameValueError(f"{verb}(prop=...) must be between 0 and 1, got {prop!r}")
        return None
    n = 1 if n is None else n
    if not isinstance(n, int | np.integer) or isinstance(n, bool) or n < 0:
        raise PipeFrameValueError(f"{verb}(n=...) must be a whole number >= 0, got {n!r}")
    return int(n)


def slice_max(
    order_by: Hashable,
    n: int | None = None,
    *,
    prop: float | None = None,
    with_ties: bool = True,
    by: Any = None,
) -> Verb:
    """
    The rows with the largest values of ``order_by`` (per group on grouped data).

    Parameters
    ----------
    order_by : str
        A column, or an expression such as ``'revenue / cost'``.
    n : int, default 1
        Rows to keep (per group).
    prop : float, optional
        Fraction of the rows to keep instead (per group), rounded down.
    with_ties : bool, default True
        Keep every row tied with the last one kept, so more than ``n`` rows can
        be returned. ``False`` breaks ties by row order.
    by : str or list of str, optional
        Pick the rows per group of these columns and return ungrouped data.

    Rows come out largest first (group by group), keep their index, and stay
    grouped. Rows where ``order_by`` is missing are never kept.

    Examples
    --------
    >>> df >> slice_max("salary", n=3)  # three best-paid employees
    >>> df >> group_by("dept") >> slice_max("salary")  # best paid per department
    >>> df >> slice_max("salary", by="dept")  # the same, ungrouped
    >>> df >> slice_max("revenue / cost", prop=0.1)  # top 10% by margin
    """
    n = _slice_options(n, prop, "slice_max")
    scope = capture_scope(order_by)
    shown = {key: value for key, value in (("n", n), ("prop", prop)) if value is not None}
    if not with_ties:
        shown["with_ties"] = False
    step = Verb(
        lambda df: _slice_by(df, order_by, n, prop, with_ties, True, scope),
        "slice_max",
        (order_by,),
        shown,
        meta={"op": "slice", "order_by": order_by, "scope": scope, "n": n, "prop": prop},
    )
    return _grouped_by(step, by)


def slice_min(
    order_by: Hashable,
    n: int | None = None,
    *,
    prop: float | None = None,
    with_ties: bool = True,
    by: Any = None,
) -> Verb:
    """
    The rows with the smallest values of ``order_by`` (per group on grouped data).

    Takes the same arguments as :func:`slice_max`; rows come out smallest first.

    Examples
    --------
    >>> df >> slice_min("price", n=5)
    >>> df >> group_by("route") >> slice_min("duration", with_ties=False)
    """
    n = _slice_options(n, prop, "slice_min")
    scope = capture_scope(order_by)
    shown = {key: value for key, value in (("n", n), ("prop", prop)) if value is not None}
    if not with_ties:
        shown["with_ties"] = False
    step = Verb(
        lambda df: _slice_by(df, order_by, n, prop, with_ties, False, scope),
        "slice_min",
        (order_by,),
        shown,
        meta={"op": "slice", "order_by": order_by, "scope": scope, "n": n, "prop": prop},
    )
    return _grouped_by(step, by)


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
    "slice_max",
    "slice_min",
]
