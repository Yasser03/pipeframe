"""
Joining and combining DataFrames.

Mutating joins add columns from ``y`` to ``x``:

* :func:`left_join` keeps every row of ``x``;
* :func:`right_join` keeps every row of ``y``;
* :func:`inner_join` keeps rows with a match in both;
* :func:`full_join` keeps every row of both.

Filtering joins keep or drop rows of ``x`` without adding columns:

* :func:`semi_join` keeps rows of ``x`` that have a match in ``y``;
* :func:`anti_join` keeps rows of ``x`` that have no match.

:func:`cross_join` pairs every row of ``x`` with every row of ``y``.
:func:`bind_rows` and :func:`bind_cols` stack frames vertically or side by side.

Every join works piped (``orders >> left_join(customers, by="customer_id")``)
and eagerly (``left_join(orders, customers, by="customer_id")``), on PipeFrame
and plain pandas DataFrames alike.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from ..core.dataframe import DataFrame
from ..core.verb import Verb
from ..exceptions import PipeFrameColumnError, PipeFrameTypeError, PipeFrameValueError
from ._common import _check_columns, _frame
from .groupby import GroupBy
from .joinby import JoinBy, _matched_rows, _non_equi_join

_DATA_TYPES = (DataFrame, pd.DataFrame)
_JOINABLE = (DataFrame, pd.DataFrame, GroupBy)
_INDICATOR = "_pf_merge"
_HOW = {
    "left_join": "left",
    "right_join": "right",
    "inner_join": "inner",
    "full_join": "outer",
    "semi_join": "semi",
    "anti_join": "anti",
    "cross_join": "cross",
}


def _keys(
    x: pd.DataFrame,
    y: pd.DataFrame,
    by: Any,
    on: Any,
    left_on: Any,
    right_on: Any,
) -> tuple[list[Hashable], list[Hashable]]:
    """Resolve the join columns as ``(left_keys, right_keys)``."""
    if by is not None and on is not None:
        raise PipeFrameValueError("Use either by= or on= (they are the same), not both")
    by = on if by is None else by
    if (left_on is None) != (right_on is None):
        raise PipeFrameValueError("left_on= and right_on= must be given together")
    if left_on is not None:
        if by is not None:
            raise PipeFrameValueError("Use either by= or left_on=/right_on=, not both")
        left, right = _as_list(left_on), _as_list(right_on)
    elif by is None:
        left = [col for col in x.columns if col in y.columns]
        if not left:
            raise PipeFrameValueError(
                "No common columns to join on; pass by='column' or by={'left': 'right'}"
            )
        right = left
    elif isinstance(by, Mapping):
        left, right = list(by.keys()), list(by.values())
    else:
        left = right = _as_list(by)

    if len(left) != len(right):
        raise PipeFrameValueError(
            f"Need as many left keys as right keys, got {len(left)} and {len(right)}"
        )
    if not left:
        raise PipeFrameValueError("At least one join column is required")
    _check_columns(x, left)
    try:
        _check_columns(y, right)
    except PipeFrameColumnError as exc:
        raise PipeFrameColumnError(
            [col for col in right if col not in y.columns], list(y.columns)
        ) from exc
    return left, right


def _join_spec(by: Any, on: Any, left_on: Any, right_on: Any) -> JoinBy | None:
    """The :func:`join_by` conditions given as ``by=`` (or ``on=``), if any."""
    if not isinstance(by, JoinBy) and not isinstance(on, JoinBy):
        return None
    if by is not None and on is not None:
        raise PipeFrameValueError("Use either by= or on= (they are the same), not both")
    if left_on is not None or right_on is not None:
        raise PipeFrameValueError("join_by() conditions replace left_on=/right_on=; drop them")
    return by if isinstance(by, JoinBy) else on


def _as_list(value: Any) -> list[Hashable]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        return [value]
    return list(value)


def _lazy(value: Any) -> bool:
    """True for a lazy plan (``lazy(df) >> ...`` or a scan), read when the join runs."""
    from .lazy import LazyFrame

    return isinstance(value, LazyFrame)


def _data(value: Any, role: str) -> pd.DataFrame:
    if _lazy(value):
        value = value.collect()
    if isinstance(value, GroupBy):
        raise PipeFrameTypeError(f"The {role} table of a join must not be grouped; use ungroup()")
    return _frame(value, "join")


def _merge(left: pd.DataFrame, right: pd.DataFrame, how: str, **options: Any) -> pd.DataFrame:
    """
    ``left.merge(right)``, made the same on every pandas version.

    Inner joins keep the row order of ``left``, then of ``right`` for a row
    with several matches, as the pandas documentation says: pandas < 2.2
    groups the rows by key, and later versions still mix them up on some
    inputs (a filtered left table with repeated keys on the right). The
    columns come in the usual order even when ``left`` is empty, which
    pandas 2.0 handles differently.
    """
    if how != "inner":
        return _merge_columns(left.merge(right, how=how, **options), left, right, options)
    row, match = "_pf_row", "_pf_match"
    while {row, match} & {*left.columns, *right.columns}:  # pragma: no cover
        row, match = row + "_", match + "_"
    result = left.assign(**{row: np.arange(len(left))}).merge(
        right.assign(**{match: np.arange(len(right))}), how=how, **options
    )
    result = result.sort_values([row, match], kind="stable").drop(columns=[row, match])
    return _merge_columns(result.reset_index(drop=True), left, right, options)


def _merge_columns(
    result: pd.DataFrame, left: pd.DataFrame, right: pd.DataFrame, options: dict[str, Any]
) -> pd.DataFrame:
    """Put the columns of a merge in pandas' usual order: ``left``'s, then ``right``'s."""
    on = options.get("on")
    left_on = options.get("left_on", on) or []
    right_on = options.get("right_on", on) or []
    shared = {lk for lk, rk in zip(left_on, right_on, strict=False) if lk == rk}
    both = (set(left.columns) & set(right.columns)) - shared
    first, second = options.get("suffixes", ("_x", "_y"))
    expected = [f"{col}{first}" if col in both else col for col in left.columns] + [
        f"{col}{second}" if col in both else col for col in right.columns if col not in shared
    ]
    if list(result.columns) == expected or sorted(map(str, result.columns)) != sorted(
        map(str, expected)
    ):
        return result
    return result[expected]


def _mutating_join(
    how: str,
    x: Any,
    y: Any,
    by: Any = None,
    *,
    on: Any = None,
    left_on: Any = None,
    right_on: Any = None,
    suffix: tuple[str, str] = ("_x", "_y"),
    validate: str | None = None,
    keep: bool = False,
) -> DataFrame:
    left_frame, right_frame = _data(x, "left"), _data(y, "right")
    spec = _join_spec(by, on, left_on, right_on)
    if spec is not None:
        if spec.only_equal:  # plain keys: the usual join
            equal = spec.equal
            return _mutating_join(
                how,
                left_frame,
                right_frame,
                left_on=[cond.left for cond in equal],
                right_on=[cond.right for cond in equal],
                suffix=suffix,
                validate=validate,
                keep=keep,
            )
        if validate is not None:
            raise PipeFrameValueError(
                f"{how}_join: validate= only applies to joins on equal keys, not to {spec!r}"
            )
        return DataFrame(_non_equi_join(how, left_frame, right_frame, spec, suffix, keep))
    left, right = _keys(left_frame, right_frame, by, on, left_on, right_on)
    try:
        if left == right:
            result = _merge(
                left_frame, right_frame, how, on=left, suffixes=suffix, validate=validate
            )
            return DataFrame(result)
        result = _merge(
            left_frame,
            right_frame,
            how,
            left_on=left,
            right_on=right,
            suffixes=suffix,
            validate=validate,
        )
    except pd.errors.MergeError as exc:
        raise PipeFrameValueError(f"{how}_join: {exc}") from exc

    if not keep:
        # Like dplyr: one key column named after x's key. Rows that only exist
        # in y (right/full joins) take their key from y.
        for left_key, right_key in zip(left, right, strict=True):
            if left_key == right_key or right_key in left:
                continue
            right_col = right_key if right_key in result.columns else f"{right_key}{suffix[1]}"
            if right_col not in result.columns:
                continue
            if how in ("right", "outer"):
                result[left_key] = result[left_key].fillna(result[right_col])
            result = result.drop(columns=right_col)
    return DataFrame(result)


def _filtering_join(anti: bool, x: Any, y: Any, by: Any = None, **options: Any) -> DataFrame:
    left_frame, right_frame = _data(x, "left"), _data(y, "right")
    spec = _join_spec(by, options.get("on"), options.get("left_on"), options.get("right_on"))
    if spec is not None and not spec.only_equal:
        options.pop("on", None)
        if options:
            raise PipeFrameTypeError(
                f"Unexpected argument(s) for a filtering join: {', '.join(options)}"
            )
        found = _matched_rows(left_frame, right_frame, spec)
        return DataFrame(left_frame[~found if anti else found])
    if spec is not None:
        options.pop("on", None)
        by = {cond.left: cond.right for cond in spec.equal}
        if len(by) < len(spec.equal):  # one x column compared with several y columns
            options.update(
                left_on=[cond.left for cond in spec.equal],
                right_on=[cond.right for cond in spec.equal],
            )
            by = None
    left, right = _keys(
        left_frame,
        right_frame,
        by,
        options.pop("on", None),
        options.pop("left_on", None),
        options.pop("right_on", None),
    )
    if options:
        raise PipeFrameTypeError(
            f"Unexpected argument(s) for a filtering join: {', '.join(options)}"
        )
    keys = right_frame[right].drop_duplicates()
    keys.columns = pd.Index(left)
    matches = left_frame[left].merge(keys, how="left", on=left, indicator=_INDICATOR)
    found = (matches[_INDICATOR] == "both").to_numpy()
    return DataFrame(left_frame[~found if anti else found])


def _join_verb(name: str, impl: Any, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    """Eager when two tables are given (``join(x, y, ...)``), otherwise a verb."""
    if len(args) >= 2 and (isinstance(args[1], _JOINABLE) or _lazy(args[1])):
        return impl(*args, **kwargs)
    if not args:
        raise PipeFrameTypeError(f"{name}() needs the table to join with")
    if not (isinstance(args[0], _JOINABLE) or _lazy(args[0])):
        raise PipeFrameTypeError(
            f"{name}() expects a DataFrame to join with, got {type(args[0]).__name__}"
        )
    y, rest = args[0], args[1:]
    shown = {key: value for key, value in kwargs.items() if value is not None}
    verb_args = (_TableRepr(y), *rest)
    meta = {"op": "join", "how": _HOW[name], "y": y, "args": rest, "kwargs": kwargs}
    return Verb(lambda x: impl(x, y, *rest, **kwargs), name, verb_args, shown, meta=meta)


class _TableRepr:
    """Short stand-in for a table in a verb's repr."""

    def __init__(self, table: Any) -> None:
        self.shape = getattr(table, "shape", None)
        self.lazy = None
        if _lazy(table):
            from .lazy import _Scan

            source = table._data
            if isinstance(source, _Scan):
                self.lazy = source.describe()
            else:
                shape = getattr(source, "shape", None)
                self.lazy = f"table {shape[0]}x{shape[1]}" if shape else "table"
            if table._steps:
                self.lazy += f" >> {len(table._steps)} step" + "s" * (len(table._steps) > 1)

    def __repr__(self) -> str:
        if self.lazy is not None:
            return f"<lazy {self.lazy}>"
        return f"<table {self.shape[0]}x{self.shape[1]}>" if self.shape else "<table>"


_JOIN_DOC = """
    {summary}

    Parameters
    ----------
    y : DataFrame
        The table to join with (``x`` is the data piped in).
    by : str, list of str, dict or join_by(...), optional
        Join columns. A dict maps columns of ``x`` to columns of ``y``
        (``{{"customer_id": "id"}}``). By default all columns with the same
        name in both tables are used. ``on=`` is an alias, and
        ``left_on=``/``right_on=`` name the columns separately.
        :func:`join_by` gives inequality, range and rolling conditions
        (``join_by("ticker", "closest(time >= quote_time)")``).
    suffix : tuple of str, default ("_x", "_y")
        Added to non-key columns that exist in both tables.
    validate : {{"1:1", "1:m", "m:1", "m:m"}}, optional
        Raise if the relationship between the keys is not the expected one.
    keep : bool, default False
        Keep ``y``'s key columns when they are named differently from ``x``'s.

    Examples
    --------
    >>> orders >> {name}(customers, by="customer_id")
    >>> orders >> {name}(customers, by={{"cust_id": "id"}})
    >>> {name}(orders, customers, by="customer_id")  # eager form
    >>> events >> {name}(periods, by=join_by("between(date, start, end)"))
"""


def left_join(*args: Any, **kwargs: Any) -> Any:
    return _join_verb("left_join", lambda *a, **k: _mutating_join("left", *a, **k), args, kwargs)


def right_join(*args: Any, **kwargs: Any) -> Any:
    return _join_verb("right_join", lambda *a, **k: _mutating_join("right", *a, **k), args, kwargs)


def inner_join(*args: Any, **kwargs: Any) -> Any:
    return _join_verb("inner_join", lambda *a, **k: _mutating_join("inner", *a, **k), args, kwargs)


def full_join(*args: Any, **kwargs: Any) -> Any:
    return _join_verb("full_join", lambda *a, **k: _mutating_join("outer", *a, **k), args, kwargs)


left_join.__doc__ = _JOIN_DOC.format(name="left_join", summary="Keep all rows of x.")
right_join.__doc__ = _JOIN_DOC.format(name="right_join", summary="Keep all rows of y.")
inner_join.__doc__ = _JOIN_DOC.format(name="inner_join", summary="Keep rows matched in both.")
full_join.__doc__ = _JOIN_DOC.format(name="full_join", summary="Keep all rows of x and y.")


def semi_join(*args: Any, **kwargs: Any) -> Any:
    """
    Keep the rows of x that have a match in y (no columns are added).

    Rows are never duplicated, and the original row order and index are kept.

    Examples
    --------
    >>> customers >> semi_join(orders, by="customer_id")  # customers who ordered
    """
    return _join_verb("semi_join", lambda *a, **k: _filtering_join(False, *a, **k), args, kwargs)


def anti_join(*args: Any, **kwargs: Any) -> Any:
    """
    Keep the rows of x that have no match in y (no columns are added).

    Examples
    --------
    >>> customers >> anti_join(orders, by="customer_id")  # customers who never ordered
    """
    return _join_verb("anti_join", lambda *a, **k: _filtering_join(True, *a, **k), args, kwargs)


def _cross_join(x: Any, y: Any, *, suffix: tuple[str, str] = ("_x", "_y")) -> DataFrame:
    left_frame, right_frame = _data(x, "left"), _data(y, "right")
    return DataFrame(left_frame.merge(right_frame, how="cross", suffixes=suffix))


def cross_join(*args: Any, **kwargs: Any) -> Any:
    """
    Every combination of a row of x with a row of y.

    Examples
    --------
    >>> sizes >> cross_join(colours)
    """
    return _join_verb("cross_join", _cross_join, args, kwargs)


# ---------------------------------------------------------------------------
# Binding
# ---------------------------------------------------------------------------


def bind_rows(*others: Any, id: str | None = None) -> Verb:
    """
    Append the rows of other tables below the data.

    Columns are matched by name; columns missing from a table are filled with
    missing values. The result has a fresh ``0..n-1`` index.

    Parameters
    ----------
    *others : DataFrame
        Tables to append, in order.
    id : str, optional
        Name of a column recording which table each row came from
        (1 for the piped data, 2 for the first of ``others``, ...).

    Examples
    --------
    >>> january >> bind_rows(february, march, id="month")
    """
    for other in others:
        _data(other, "appended")

    def apply(data: Any) -> DataFrame:
        frames = [_data(data, "left"), *(_data(other, "appended") for other in others)]
        if id is not None:
            frames = [
                frame.assign(**{id: position}) for position, frame in enumerate(frames, start=1)
            ]
            frames = [frame[[id, *frame.columns.drop(id)]] for frame in frames]
        frames = [frame for frame in frames if not frame.empty] or frames[:1]
        return DataFrame(pd.concat(frames, ignore_index=True, sort=False))

    shown = {"id": id} if id is not None else {}
    return Verb(apply, "bind_rows", tuple(_TableRepr(o) for o in others), shown)


def bind_cols(*others: Any) -> Verb:
    """
    Put the columns of other tables next to the data, matching rows by position.

    All tables must have the same number of rows and distinct column names.

    Examples
    --------
    >>> features >> bind_cols(predictions)
    """
    for other in others:
        _data(other, "appended")

    def apply(data: Any) -> DataFrame:
        frames = [_data(data, "left"), *(_data(other, "appended") for other in others)]
        lengths = {len(frame) for frame in frames}
        if len(lengths) > 1:
            raise PipeFrameValueError(
                f"bind_cols() needs tables with the same number of rows, got {sorted(lengths)}"
            )
        names = [col for frame in frames for col in frame.columns]
        duplicates = sorted({str(col) for col in names if names.count(col) > 1})
        if duplicates:
            raise PipeFrameValueError(
                f"bind_cols() would create duplicate columns {duplicates}; rename them first"
            )
        index = frames[0].index
        aligned = [frames[0], *(frame.set_axis(index) for frame in frames[1:])]
        return DataFrame(pd.concat(aligned, axis=1))

    return Verb(apply, "bind_cols", tuple(_TableRepr(o) for o in others))


__all__ = [
    "anti_join",
    "bind_cols",
    "bind_rows",
    "cross_join",
    "full_join",
    "inner_join",
    "left_join",
    "right_join",
    "semi_join",
]
