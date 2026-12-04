"""
Changing which rows exist: combinations of values, nesting and unnesting.

* :func:`complete` - add the missing combinations of values (e.g. weeks
  without sales), optionally filling them in;
* :func:`full_seq` - every value from the smallest to the largest, for
  :func:`complete`;
* :func:`expand` / :func:`crossing` - the grid of combinations on its own,
  from the data or from given values;
* :func:`reframe` - summaries that return any number of rows per group;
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
from ..core.expressions import capture_scope, evaluate
from ..core.verb import Verb
from ..exceptions import PipeFrameTypeError, PipeFrameValueError
from ._common import _check_columns, _frame, _grouped_by, _unwrap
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


def _as_values(given: Any) -> pd.Series:
    """A list, array, range, Index, Series or single value as a Series."""
    if isinstance(given, str) or not hasattr(given, "__iter__"):
        given = [given]
    elif not isinstance(given, pd.Series | pd.Index | np.ndarray):
        given = list(given)
    return pd.Series(given).reset_index(drop=True)


def _given_values(series: pd.Series, spec: Any, verb: str = "complete") -> pd.Series:
    """Values passed for a column (``week=full_seq('week')``, ``size=['S', 'M']``)."""
    given = spec(series) if callable(spec) else spec
    values = _as_values(given).drop_duplicates().reset_index(drop=True)
    dtype = series.dtype
    if isinstance(dtype, pd.CategoricalDtype):
        unknown = [value for value in values.dropna() if value not in dtype.categories]
        if unknown:
            raise PipeFrameValueError(
                f"{verb}(): {unknown} are not categories of '{series.name}'; "
                "add them to the column with .cat.add_categories() first"
            )
    try:
        return values.astype(dtype)
    except (TypeError, ValueError):
        return values


def _grid(
    data: pd.DataFrame, items: tuple[Any, ...], values: Mapping[str, Any], verb: str
) -> tuple[pd.DataFrame, list[Hashable]]:
    """Every combination of the values of ``items`` and ``values``, and the columns used."""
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
        if verb == "expand" and name not in data.columns and not callable(spec):
            given = _as_values(spec).drop_duplicates().reset_index(drop=True)  # a new column
            parts.append(pd.DataFrame({name: given}))
        else:
            _check_columns(data, [name])
            parts.append(pd.DataFrame({name: _given_values(data[name], spec, verb)}))
        keys.append(name)
    return _cross(parts, keys, verb), keys


def _cross(parts: list[pd.DataFrame], keys: list[Hashable], verb: str) -> pd.DataFrame:
    repeated = sorted({str(key) for key in keys if keys.count(key) > 1})
    if repeated:
        raise PipeFrameValueError(f"{verb}(): {repeated} given more than once")
    return functools.reduce(lambda left, right: left.merge(right, how="cross"), parts)


def _complete_frame(
    data: pd.DataFrame,
    items: tuple[Any, ...],
    values: Mapping[str, Any],
    fill: Mapping[Hashable, Any],
    explicit: bool,
) -> pd.DataFrame:
    grid, keys = _grid(data, items, values, "complete")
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


def expand(*columns: Hashable | tuple[Hashable, ...], **values: Any) -> Verb:
    """
    Every combination of the values of ``columns``, without the other columns.

    The grid :func:`complete` fills in, on its own: useful to see which
    combinations exist or to build a frame to join against. Arguments work as
    in :func:`complete`: names combine all values (all categories of a
    categorical column), tuples keep only the combinations that exist, and
    ``column=values`` gives the values (a list, ``full_seq(...)``, ...), in
    their order; a name that is not a column adds a new one.

    Rows come out sorted by the values found in the data. On grouped data each group is expanded on its own,
    the grouping columns come first and the result stays grouped.

    Examples
    --------
    >>> sales >> expand("store", "week")
    >>> sales >> expand(("store", "region"), week=full_seq("week"))
    >>> stores_weeks = sales >> expand("store", "week")
    >>> stores_weeks >> anti_join(sales, by=["store", "week"])  # weeks without sales
    """
    if not columns and not values:
        raise PipeFrameValueError("expand() needs at least one column")

    def apply(df: Any) -> Any:
        if isinstance(df, GroupBy):
            keys = df.group_columns
            if not keys:
                raise PipeFrameValueError("expand() needs data grouped by columns")
            data = df._df._data
            parts = [
                _grid(part, (tuple(keys), *columns), values, "expand")[0]
                for _, part in data.groupby(keys, sort=True, dropna=False, observed=True)
            ]
            if not parts:
                parts = [_grid(data, (tuple(keys), *columns), values, "expand")[0]]
            result = pd.concat(parts, ignore_index=True)
            return df._with_data(DataFrame(result))
        grid, _ = _grid(_frame(df, "expand"), columns, values, "expand")
        return DataFrame(grid.reset_index(drop=True))

    return Verb(apply, "expand", columns, dict(values))


def crossing(*tables: Any, **values: Any) -> DataFrame:
    """
    A DataFrame with every combination of the values given, like tidyr's ``crossing()``.

    Each keyword gives a column and its values (a list, a range, an array, a
    ``pandas.date_range``...). Each table passed positionally takes part with
    its distinct rows. Values are deduplicated and sorted; the first column
    varies slowest.

    Examples
    --------
    >>> crossing(store=["a", "b"], week=pd.date_range("2024-01-01", periods=4, freq="7D"))
    >>> crossing(stores, size=["S", "M", "L"])  # every store row in every size
    """
    parts: list[pd.DataFrame] = []
    keys: list[Hashable] = []
    for table in tables:
        frame = _unwrap(table)
        if not isinstance(frame, pd.DataFrame):
            raise PipeFrameTypeError(
                f"crossing() takes tables positionally and column=values by keyword, "
                f"got {type(table).__name__}"
            )
        rows = frame.drop_duplicates()
        with contextlib.suppress(TypeError):
            rows = rows.sort_values(list(rows.columns), na_position="last", kind="stable")
        parts.append(rows.reset_index(drop=True))
        keys += list(frame.columns)
    for name, given in values.items():
        parts.append(pd.DataFrame({name: _levels(_as_values(given).rename(name))}))
        keys.append(name)
    if not parts:
        raise PipeFrameValueError("crossing() needs at least one column=values or table")
    return DataFrame(_cross(parts, keys, "crossing").reset_index(drop=True))


# ---------------------------------------------------------------------------
# reframe
# ---------------------------------------------------------------------------


def _reframe_values(part: pd.DataFrame, name: str, spec: Any, scope: dict[str, Any]) -> pd.Series:
    """The values of one ``reframe()`` output for one group, as a Series."""
    if isinstance(spec, str):
        value = _unwrap(evaluate(part, spec, scope))
    elif callable(spec):
        value = _unwrap(spec(DataFrame(part)))
    else:
        value = spec
    if isinstance(value, pd.DataFrame):
        raise PipeFrameTypeError(
            f"reframe(): '{name}' returned a table; return a value, a list or a Series"
        )
    if isinstance(value, dict):
        raise PipeFrameTypeError(f"reframe(): '{name}' returned a dict; return a list or a Series")
    if isinstance(value, pd.Series | pd.Index | np.ndarray | list | tuple | range) or (
        pd.api.types.is_list_like(value) and not isinstance(value, str)
    ):
        return pd.Series(np.asarray(value) if isinstance(value, range) else value).reset_index(
            drop=True
        )
    return pd.Series([value])


def _stack(pieces: list[pd.Series], data: pd.DataFrame, col: Hashable) -> pd.Series:
    """The pieces of one column, one after the other (an empty column if none)."""
    if pieces:
        return pd.concat(pieces, ignore_index=True)
    return data[col].iloc[0:0] if col in data.columns else pd.Series(dtype=object)


def reframe(*, by: Any = None, **outputs: Any) -> Verb:
    """
    Summaries that return any number of rows per group, like dplyr's ``reframe()``.

    Like :func:`summarize`, but each output may give several values: a list,
    an array or a Series (quantiles, the top values, the distinct values...).
    The outputs of a group must have the same length, or length 1 (repeated).
    The grouping columns are repeated on every row, and the result is
    ungrouped.

    Parameters
    ----------
    **outputs
        ``name=value`` where value is an expression evaluated on each group
        (``"x.nlargest(3)"``, ``"quantile(x, [0.25, 0.5, 0.75])"``,
        ``"mean(x)"``), a callable receiving each group as a DataFrame, or a
        constant list such as ``q=[0.25, 0.5, 0.75]`` that labels the rows.
    by : str or list of str, optional
        Group by these columns for this verb only (instead of :func:`group_by`).

    Examples
    --------
    >>> (
    ...     employees
    ...     >> group_by("dept")
    ...     >> reframe(q=[0.25, 0.5, 0.75], salary="quantile(salary, [0.25, 0.5, 0.75])")
    ... )
    >>> sales >> group_by("store") >> reframe(top_revenue="revenue.nlargest(3)")
    >>> sales >> reframe(top_revenue="revenue.nlargest(3)", by="store")  # the same
    >>> orders >> reframe(status="status.unique()")
    """
    if not outputs:
        raise PipeFrameValueError("reframe() needs at least one name=value output")
    scope = capture_scope(*[spec for spec in outputs.values() if isinstance(spec, str)])

    def apply(df: Any) -> DataFrame:
        if isinstance(df, GroupBy):
            keys = df.group_columns
            if not keys:
                raise PipeFrameValueError("reframe() needs data grouped by columns")
            data = df._df._data
            clash = [name for name in outputs if name in keys]
            if clash:
                raise PipeFrameValueError(f"reframe(): {clash} are grouping columns")
            groups: Any = data.groupby(keys, **df._options)
        else:
            keys, data = [], _frame(df, "reframe")
            groups = [((), data)]
        columns: dict[Hashable, list[pd.Series]] = {col: [] for col in [*keys, *outputs]}
        for _, part in groups:
            values = {
                name: _reframe_values(part, name, spec, scope) for name, spec in outputs.items()
            }
            lengths = {len(value) for value in values.values()} - {1}
            if len(lengths) > 1:
                where = ", ".join(f"{key}={part[key].iloc[0]!r}" for key in keys)
                sizes = ", ".join(f"'{name}' {len(value)}" for name, value in values.items())
                raise PipeFrameValueError(
                    f"reframe(): the outputs of a group must have the same length or length 1"
                    f"{f' (group {where})' if where else ''}; got {sizes}"
                )
            rows = lengths.pop() if lengths else 1
            for key in keys:
                columns[key].append(
                    part[key].iloc[np.zeros(rows, dtype=int)].reset_index(drop=True)
                )
            for name, value in values.items():
                columns[name].append(value.repeat(rows) if len(value) == 1 else value)
        if not any(columns.values()):  # no groups: types from the outputs on no rows
            for name, spec in outputs.items():
                # An output that needs rows stays untyped.
                with contextlib.suppress(Exception):
                    columns[name].append(_reframe_values(data.iloc[0:0], name, spec, scope)[0:0])
        result = pd.DataFrame({col: _stack(pieces, data, col) for col, pieces in columns.items()})
        return DataFrame(result.reset_index(drop=True))

    meta = {"op": "reframe", "kwargs": outputs, "scope": scope}
    return _grouped_by(Verb(apply, "reframe", (), outputs, meta=meta), by)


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
    frames = [_unwrap(value) for value in data[column]]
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


__all__ = ["complete", "crossing", "expand", "full_seq", "nest", "reframe", "unnest"]
