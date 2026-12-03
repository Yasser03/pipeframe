"""
Changing which rows exist: completing combinations, nesting and unnesting.

* :func:`complete` - add the missing combinations of values (e.g. weeks
  without sales), optionally filling them in;
* :func:`full_seq` - every value from the smallest to the largest, for
  :func:`complete`;
* :func:`nest` - fold rows into one row per group, with a column of
  DataFrames;
* :func:`unnest` - expand a column of DataFrames or lists back into rows.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import functools
from collections.abc import Hashable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from ..core.dataframe import DataFrame
from ..core.verb import Verb
from ..exceptions import PipeFrameTypeError, PipeFrameValueError
from ._common import _check_columns, _frame
from .groupby import GroupBy

_MARK = "_pf_complete"

# ---------------------------------------------------------------------------
# complete / full_seq
# ---------------------------------------------------------------------------

_STEP_WORDS = {
    "second": "s",
    "minute": "min",
    "hour": "h",
    "day": "D",
    "week": "7D",
    "month": "MS",
    "quarter": "QS",
    "year": "YS",
}


class FullSeq:
    """Every value from a column's smallest to its largest, ``step`` apart."""

    __slots__ = ("step",)
    _full_repr = True

    def __init__(self, step: Any) -> None:
        if isinstance(step, bool) or not isinstance(
            step, int | float | np.number | str | _dt.timedelta | pd.DateOffset
        ):
            raise PipeFrameTypeError(
                f"full_seq() needs a number, a time unit such as 'month' or a pandas "
                f"frequency such as '7D', got {step!r}"
            )
        if isinstance(step, int | float | np.number) and not step > 0:
            raise PipeFrameValueError(f"full_seq() needs a positive step, got {step!r}")
        self.step = step

    def __call__(self, series: pd.Series) -> Any:
        values = series.dropna()
        if values.empty:
            return values
        low, high = values.min(), values.max()
        dates = pd.api.types.is_datetime64_any_dtype(values)
        if dates or pd.api.types.is_timedelta64_dtype(values):
            freq = (
                _STEP_WORDS.get(self.step, self.step) if isinstance(self.step, str) else self.step
            )
            if dates:
                seq = pd.date_range(low, high, freq=freq)
            else:
                seq = pd.timedelta_range(low, high, freq=freq)
            if not values.isin(seq).all():
                raise PipeFrameValueError(
                    f"full_seq({self.step!r}): the values of '{series.name}' are not "
                    f"{self.step!r} apart; round them first, e.g. with floor_date()"
                )
            return seq
        if isinstance(self.step, str | _dt.timedelta | pd.DateOffset):
            raise PipeFrameTypeError(
                f"full_seq({self.step!r}) is for dates; '{series.name}' holds {series.dtype} values"
            )
        if not pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values):
            raise PipeFrameTypeError(
                f"full_seq() needs numbers or dates; '{series.name}' holds {series.dtype} values"
            )
        offsets = (values.to_numpy(dtype=float) - low) / self.step
        if not np.allclose(offsets, np.round(offsets)):
            raise PipeFrameValueError(
                f"full_seq({self.step!r}): the values of '{series.name}' are not "
                f"{self.step!r} apart"
            )
        seq = low + self.step * np.arange(int(np.round(offsets.max())) + 1)
        return np.round(seq, 10) if np.issubdtype(seq.dtype, np.floating) else seq

    def __repr__(self) -> str:
        return f"full_seq({self.step!r})"


def full_seq(step: Any) -> FullSeq:
    """
    Every value from the smallest to the largest, ``step`` apart, for :func:`complete`.

    ``step`` is a number for numeric columns, and a time unit (``"day"``,
    ``"week"``, ``"month"``, ``"quarter"``, ``"year"``, ``"hour"``, ...) or a
    pandas frequency (``"7D"``, ``"MS"``, ``"15min"``) for dates. Every value
    in the column must be on that grid: round dates with ``floor_date()``
    first (``"month"`` steps from the first day of each month, ``"week"``
    from the earliest date in steps of 7 days).

    Examples
    --------
    >>> sales >> complete("store", week=full_seq("week"), fill={"revenue": 0})
    >>> scores >> complete("student", year=full_seq(1))
    """
    return FullSeq(step)


def _levels(series: pd.Series) -> pd.Series:
    """The values of a column to combine: categories, or the values seen, sorted."""
    if isinstance(series.dtype, pd.CategoricalDtype):
        levels = pd.Series(series.cat.categories, dtype=series.dtype)
        if series.isna().any():
            levels = pd.concat([levels, pd.Series([None], dtype=series.dtype)])
        return levels.reset_index(drop=True)
    unique = pd.Series(series.unique(), dtype=series.dtype)
    try:
        return unique.sort_values(na_position="last", kind="stable").reset_index(drop=True)
    except TypeError:  # values that cannot be compared (mixed types)
        return unique


def _given_values(series: pd.Series, spec: Any) -> pd.Series:
    """Values passed for a column (``week=full_seq('week')``, ``size=['S', 'M']``)."""
    given = spec(series) if callable(spec) else spec
    if isinstance(given, str) or not hasattr(given, "__iter__"):
        given = [given]
    elif not isinstance(given, pd.Series | pd.Index | np.ndarray):
        given = list(given)
    values = pd.Series(given).drop_duplicates().reset_index(drop=True)
    dtype = series.dtype
    if isinstance(dtype, pd.CategoricalDtype):
        unknown = [value for value in values.dropna() if value not in dtype.categories]
        if unknown:
            raise PipeFrameValueError(
                f"complete(): {unknown} are not categories of '{series.name}'; "
                "add them to the column with .cat.add_categories() first"
            )
    try:
        return values.astype(dtype)
    except (TypeError, ValueError):
        return values


def _complete_frame(
    data: pd.DataFrame,
    items: tuple[Any, ...],
    values: Mapping[str, Any],
    fill: Mapping[Hashable, Any],
    explicit: bool,
) -> pd.DataFrame:
    parts: list[pd.DataFrame] = []
    keys: list[Hashable] = []
    for item in items:
        if isinstance(item, list | tuple):  # only the combinations that exist
            cols = list(item)
            _check_columns(data, cols)
            part = data[cols].drop_duplicates()
            with contextlib.suppress(TypeError):
                part = part.sort_values(cols, na_position="last", kind="stable")
            parts.append(part.reset_index(drop=True))
        else:
            cols = [item]
            _check_columns(data, cols)
            parts.append(pd.DataFrame({item: _levels(data[item])}))
        keys += cols
    for name, spec in values.items():
        _check_columns(data, [name])
        parts.append(pd.DataFrame({name: _given_values(data[name], spec)}))
        keys.append(name)
    repeated = sorted({str(key) for key in keys if keys.count(key) > 1})
    if repeated:
        raise PipeFrameValueError(f"complete(): {repeated} given more than once")

    grid = functools.reduce(lambda left, right: left.merge(right, how="cross"), parts)
    try:
        result = grid.merge(data, how="left", on=keys, indicator=_MARK)
        outside = data.merge(grid, how="left", on=keys, indicator=_MARK)
    except ValueError as exc:  # e.g. values of another type than the column
        raise PipeFrameTypeError(f"complete(): {exc}") from exc
    added = (result.pop(_MARK) == "left_only").to_numpy()
    outside = outside[(outside.pop(_MARK) == "left_only").to_numpy()]
    if len(outside):  # rows whose values are not in the grid are kept, at the end
        result = pd.concat([result, outside], ignore_index=True)
        added = np.concatenate([added, np.zeros(len(outside), dtype=bool)])

    for col, value in fill.items():
        target = result[col].isna().to_numpy()
        if not explicit:
            target = target & added
        if not target.any():
            continue
        filled = result[col].astype(object)
        filled[target] = value
        try:  # back to the column's type, e.g. integers that had gaps
            dtype = data[col].dtype if not filled.hasnans else result[col].dtype
            result[col] = filled.astype(dtype)
        except (TypeError, ValueError):
            result[col] = filled.infer_objects()
    return result[list(data.columns)]


def complete(
    *columns: Hashable | tuple[Hashable, ...],
    fill: Mapping[Hashable, Any] | None = None,
    explicit: bool = True,
    **values: Any,
) -> Verb:
    """
    Add the missing combinations of values, like tidyr's ``complete()``.

    Every combination of the values of ``columns`` gets a row. Rows that were
    missing are added with ``NA`` in the other columns (or the ``fill`` value).

    Parameters
    ----------
    *columns : str or tuple of str
        Columns whose values are combined (all categories of a categorical
        column). A tuple such as ``("city", "country")`` only uses the
        combinations of those columns that already exist.
    fill : dict, optional
        ``{column: value}`` to use instead of ``NA``.
    explicit : bool, default True
        Fill every missing value of the ``fill`` columns. ``False`` fills only
        the rows ``complete()`` adds.
    **values
        ``column=values`` to use other values than those in the data: a list,
        an array, a ``pandas.date_range``, or :func:`full_seq` to fill in the
        gaps between the smallest and the largest value.

    Returns
    -------
    Verb
        Rows sorted by the completed columns (rows whose values are not among
        the ``values`` given come last). On grouped data, each group is
        completed on its own and the result stays grouped.

    Examples
    --------
    >>> weekly >> complete("store", "week", fill={"revenue": 0})
    >>> weekly >> complete("store", week=full_seq("week"), fill={"revenue": 0})
    >>> stock >> complete(("product", "category"), size=["S", "M", "L"])
    >>> visits >> group_by("patient") >> complete(day=full_seq(1))
    """
    fills = dict(fill or {})
    if not columns and not values:
        raise PipeFrameValueError("complete() needs at least one column")
    for name, spec in values.items():
        if spec is None:
            raise PipeFrameValueError(f"complete(): no values given for '{name}'")

    def apply(df: Any) -> Any:
        if isinstance(df, GroupBy):
            keys = df.group_columns
            if not keys:
                raise PipeFrameValueError("complete() needs data grouped by columns")
            data = df._df._data
            _check_columns(data, list(fills))
            parts = [
                _complete_frame(part, (tuple(keys), *columns), values, fills, explicit)
                for _, part in data.groupby(keys, sort=True, dropna=False, observed=True)
            ]
            result = pd.concat(parts, ignore_index=True) if parts else data.iloc[0:0]
            return df._with_data(DataFrame(result.reset_index(drop=True)))
        data = _frame(df, "complete")
        _check_columns(data, list(fills))
        result = _complete_frame(data, columns, values, fills, explicit)
        return DataFrame(result.reset_index(drop=True))

    options: dict[str, Any] = dict(values)
    if fills:
        options["fill"] = fills
    if not explicit:
        options["explicit"] = False
    return Verb(apply, "complete", columns, options)


# ---------------------------------------------------------------------------
# nest / unnest
# ---------------------------------------------------------------------------


def _object_column(values: list[Any]) -> pd.Series:
    """A Series holding ``values`` as they are (numpy would stack equal-shaped frames)."""
    column = np.empty(len(values), dtype=object)
    for position, value in enumerate(values):
        column[position] = value
    return pd.Series(column, dtype=object)


def nest(*columns: Any, name: str = "data") -> Verb:
    """
    Fold rows into one row per group, with a column holding each group's rows.

    On grouped data, every column but the grouping columns is nested. On
    ungrouped data, ``columns`` are nested and the remaining columns form the
    groups. Each cell of the new column is a PipeFrame DataFrame, so it can be
    piped (``cell >> summarize(...)``) or handed to a model; :func:`unnest`
    turns it back into rows.

    Parameters
    ----------
    *columns
        Columns to nest (names, ranges or selection helpers); ungrouped data only.
    name : str, default "data"
        Name of the new column of DataFrames.

    Examples
    --------
    >>> per_store = sales >> group_by("store") >> nest()
    >>> per_store >> define(days=lambda d: d["data"].map(len))
    >>> sales >> nest("date", "revenue", name="history")
    """

    def apply(df: Any) -> DataFrame:
        if isinstance(df, GroupBy):
            if columns:
                raise PipeFrameValueError(
                    "nest() on grouped data nests every non-grouping column; "
                    "select() the columns first instead of naming them"
                )
            keys = df.group_columns
            if not keys:
                raise PipeFrameValueError("nest() needs data grouped by columns")
            data = df._df._data
            inner = [col for col in data.columns if col not in keys]
        else:
            from .tidy import _columns

            data = _frame(df, "nest")
            if not columns:
                raise PipeFrameValueError(
                    "nest() needs the columns to nest, or grouped data (group_by() first)"
                )
            inner = _columns(data, columns)
            keys = [col for col in data.columns if col not in inner]
            if not keys:
                raise PipeFrameValueError(
                    "nest(): no columns are left to group by; nest fewer columns"
                )
        if name in keys:
            raise PipeFrameValueError(f"nest(): '{name}' is already a column; pass name=")
        codes = data.groupby(keys, sort=True, dropna=False, observed=True).ngroup().to_numpy()
        order = np.argsort(codes, kind="stable")
        chunks = np.split(order, np.flatnonzero(np.diff(codes[order])) + 1) if len(data) else []
        frames = [DataFrame(data.iloc[rows][inner].reset_index(drop=True)) for rows in chunks]
        result = data.iloc[[rows[0] for rows in chunks]][keys].reset_index(drop=True)
        result[name] = _object_column(frames)
        return DataFrame(result)

    return Verb(apply, "nest", columns, {"name": name} if name != "data" else {})


def _is_table(value: Any) -> bool:
    return isinstance(value, DataFrame | pd.DataFrame)


def _is_sequence(value: Any) -> bool:
    return isinstance(value, list | tuple | np.ndarray | pd.Series | pd.Index)


def _is_empty(value: Any) -> bool:
    """A missing value, or an empty list or DataFrame."""
    if _is_table(value) or _is_sequence(value):
        return len(value) == 0
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def unnest(*columns: Hashable, keep_empty: bool = False) -> Verb:
    """
    Expand a column of DataFrames (from :func:`nest`) or of lists into rows.

    A column of DataFrames is replaced by their columns, with the other
    columns repeated for each of their rows. A column of lists (or other
    sequences) gets one row per element. Several list columns are expanded
    side by side, so their lists must have the same lengths.

    Parameters
    ----------
    *columns : str
        Columns to expand.
    keep_empty : bool, default False
        Keep rows whose list or DataFrame is empty (or missing), with ``NA``.

    Examples
    --------
    >>> per_store >> unnest("data")
    >>> orders >> unnest("items")  # one row per item
    >>> orders >> unnest("items", "quantities")  # lists of the same lengths
    """
    if not columns:
        raise PipeFrameValueError("unnest() needs the column(s) to expand")

    def apply(df: Any) -> Any:
        data = df._df._data if isinstance(df, GroupBy) else _frame(df, "unnest")
        _check_columns(data, list(columns))
        tables = [col for col in columns if data[col].map(_is_table).any()]
        if tables and len(columns) > 1:
            raise PipeFrameValueError("unnest() expands one column of DataFrames at a time")
        if tables:
            result = _unnest_tables(data, columns[0], keep_empty)
        else:
            result = _unnest_lists(data, list(columns), keep_empty)
        if isinstance(df, GroupBy) and all(key in result.columns for key in df.group_columns):
            return df._with_data(DataFrame(result))
        return DataFrame(result)

    return Verb(apply, "unnest", columns, {"keep_empty": True} if keep_empty else {})


def _unnest_lists(data: pd.DataFrame, columns: list[Hashable], keep_empty: bool) -> pd.DataFrame:
    empty = data[columns[0]].map(_is_empty).to_numpy(dtype=bool)
    try:
        result = data.explode(columns, ignore_index=True)
    except ValueError as exc:
        raise PipeFrameValueError(
            f"unnest(): the lists in {columns} must have the same length in each row"
        ) from exc
    if not keep_empty and empty.any():
        sizes = [max(len(value), 1) if _is_sequence(value) else 1 for value in data[columns[0]]]
        result = result[~np.repeat(empty, sizes)].reset_index(drop=True)
    for col in columns:
        result[col] = result[col].infer_objects()
    return result


def _unnest_tables(data: pd.DataFrame, column: Hashable, keep_empty: bool) -> pd.DataFrame:
    position = data.columns.get_loc(column)
    before, after = list(data.columns[:position]), list(data.columns[position + 1 :])
    frames = [getattr(value, "_data", value) for value in data[column]]
    sizes = np.array(
        [len(frame) if isinstance(frame, pd.DataFrame) else 0 for frame in frames], dtype=int
    )
    repeats = np.maximum(sizes, 1) if keep_empty else sizes
    starts = np.concatenate([[0], np.cumsum(repeats)[:-1]]).astype(int)
    pieces = []
    for start, size, frame in zip(starts, sizes, frames, strict=True):
        if size:
            piece = frame.reset_index(drop=True)
            piece.index = pd.RangeIndex(start, start + size)
            pieces.append(piece)
    outer = data[before + after].iloc[np.repeat(np.arange(len(data)), repeats)]
    outer = outer.reset_index(drop=True)
    if not pieces:
        return outer
    inner = pd.concat(pieces, sort=False).reindex(pd.RangeIndex(int(repeats.sum())))
    clash = [col for col in inner.columns if col in outer.columns]
    if clash:
        raise PipeFrameValueError(
            f"unnest('{column}'): the nested columns {clash} already exist outside it"
        )
    return pd.concat([outer[before], inner, outer[after]], axis=1)


__all__ = ["complete", "full_seq", "nest", "unnest"]
