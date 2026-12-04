"""
Join conditions beyond equal keys: inequalities, ranges and rolling matches.

>>> trades >> left_join(prices, by=join_by("ticker", "closest(time >= quoted_at)"))
>>> events >> inner_join(periods, by=join_by("between(date, start, end)"))

:func:`join_by` takes conditions written as text. The left side of each
condition is a column of ``x`` (the data piped in) and the right side a column
of ``y``; ``x.`` and ``y.`` prefixes say so explicitly
(``"y.start <= x.date"``).
"""

from __future__ import annotations

import ast
import operator
import re
import warnings
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from ..core.verb import _add_note
from ..exceptions import PipeFrameColumnError, PipeFrameTypeError, PipeFrameValueError

_OPERATORS = {ast.Eq: "==", ast.GtE: ">=", ast.Gt: ">", ast.LtE: "<=", ast.Lt: "<"}
_FLIPPED = {"==": "==", ">=": "<=", ">": "<", "<=": ">=", "<": ">"}
_COMPARE: dict[str, Callable[[Any, Any], Any]] = {
    "==": operator.eq,
    ">=": operator.ge,
    ">": operator.gt,
    "<=": operator.le,
    "<": operator.lt,
}
_HELPERS = ("between", "within", "overlaps", "closest")
_BOUNDS = ("[]", "[)", "(]", "()")


@dataclass(frozen=True)
class _Condition:
    """``x[left] <op> y[right]``."""

    left: Hashable
    op: str
    right: Hashable


class JoinBy:
    """Join conditions made by :func:`join_by`; pass it as ``by=`` to a join."""

    __slots__ = ("_sources", "closest", "conditions", "max_gap")

    def __init__(
        self,
        conditions: tuple[_Condition, ...],
        closest: _Condition | None,
        sources: tuple[str, ...],
        max_gap: float | pd.Timedelta | None = None,
    ) -> None:
        self.conditions = conditions
        self.closest = closest
        self._sources = sources
        self.max_gap = max_gap

    @property
    def equal(self) -> list[_Condition]:
        return [cond for cond in self.conditions if cond.op == "=="]

    @property
    def only_equal(self) -> bool:
        return all(cond.op == "==" for cond in self.conditions) and self.closest is None

    @property
    def left_columns(self) -> list[Hashable]:
        return list(dict.fromkeys(cond.left for cond in self.conditions))

    def __repr__(self) -> str:
        return f"join_by({', '.join(map(repr, self._sources))})"


def join_by(*conditions: str) -> JoinBy:
    """
    Join conditions for ``by=``: equal keys, inequalities, ranges and rolling matches.

    Each condition compares a column of ``x`` (left) with a column of ``y``
    (right). A pair of rows matches when every condition holds:

    * ``"id"`` or ``"customer_id == id"`` - equal values;
    * ``"date >= start"``, ``">"``, ``"<="``, ``"<"`` - inequalities;
    * ``"between(date, start, end)"`` - ``start <= date <= end``;
    * ``"within(start, end, y_start, y_end)"`` - x's range inside y's;
    * ``"overlaps(start, end, y_start, y_end)"`` - the ranges overlap;
    * ``"closest(date >= quoted_at)"`` - a rolling (as-of) match: of the rows
      that satisfy the inequality (and the other conditions), only the closest
      one(s) are kept, e.g. the latest quote at or before each trade.
      ``max_gap=`` drops the match when it is further away than that:
      ``"closest(time >= quoted_at, max_gap='5min')"`` (a number for numeric
      columns, a time span such as ``'5min'`` or ``'2D'`` for dates and times).

    ``x.`` and ``y.`` prefixes name the table explicitly (``"y.start <= x.date"``),
    and backticks quote unusual column names. ``between``, ``within`` and
    ``overlaps`` include both ends; ``bounds='[)'`` (or ``'(]'``, ``'()'``)
    leaves ends out. For ``overlaps``, ranges that only touch overlap with
    ``'[]'`` alone: any open end makes the ranges need to share more than a point.

    Missing values never match in an inequality. Rows come in the order of
    ``x``, then of ``y``. Columns compared with an inequality are kept from both
    tables (with suffixes when the names clash); equal keys appear once.

    Examples
    --------
    >>> events >> inner_join(periods, by=join_by("between(date, start, end)"))
    >>> trades >> left_join(quotes, by=join_by("ticker", "closest(time >= quote_time)"))
    >>> trades >> left_join(
    ...     quotes, by=join_by("ticker", "closest(time >= quote_time, max_gap='5min')")
    ... )
    >>> bookings >> inner_join(bookings, by=join_by("room", "overlaps(start, end, start, end)"))
    >>> sales >> semi_join(promotions, by=join_by("store", "date >= promo_start"))
    """
    if not conditions:
        raise PipeFrameValueError("join_by() needs at least one condition")
    parsed: list[_Condition] = []
    closest: _Condition | None = None
    max_gap: float | pd.Timedelta | None = None
    for text in conditions:
        if not isinstance(text, str):
            raise PipeFrameTypeError(
                f"join_by() takes conditions as text, such as 'date >= start'; "
                f"got {type(text).__name__}"
            )
        reader = _parse(text)
        if reader.rolling:
            if closest is not None:
                raise PipeFrameValueError("join_by() takes at most one closest(...) condition")
            closest, max_gap = reader.found[0], reader.max_gap
        parsed.extend(reader.found)
    return JoinBy(tuple(parsed), closest, conditions, max_gap)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _parse(text: str) -> _Reader:
    """A reader holding the conditions in ``text`` (``found``), and whether it is a ``closest``."""
    quoted: dict[str, str] = {}

    def placeholder(match: re.Match[str]) -> str:
        name = f"_pf_q{len(quoted)}"
        quoted[name] = match.group(1)
        return name

    source = re.sub(r"`([^`]*)`", placeholder, text.strip())
    try:
        node = ast.parse(source, mode="eval").body
    except SyntaxError as exc:
        raise PipeFrameValueError(f"join_by(): cannot read {text!r}: {exc.msg}") from exc
    reader = _Reader(text, quoted)
    if isinstance(node, ast.Name | ast.Attribute):
        _, column = reader.operand(node, "x")
        reader.found = [_Condition(column, "==", column)]
        return reader
    if isinstance(node, ast.Compare):
        reader.found = [reader.compare(node)]
        return reader
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _HELPERS:
        reader.found = reader.helper(node.func.id, node)
        return reader
    raise PipeFrameValueError(
        f"join_by(): {text!r} is not a condition; write 'column', 'x_col >= y_col', "
        "'between(x_col, y_low, y_high)', 'within(...)', 'overlaps(...)' or 'closest(...)'"
    )


class _Reader:
    def __init__(self, text: str, quoted: dict[str, str]) -> None:
        self.text = text
        self.quoted = quoted
        self.found: list[_Condition] = []
        self.rolling = False
        self.max_gap: float | pd.Timedelta | None = None

    def fail(self, why: str) -> PipeFrameValueError:
        return PipeFrameValueError(f"join_by({self.text!r}): {why}")

    def name(self, identifier: str) -> str:
        return self.quoted.get(identifier, identifier)

    def operand(self, node: ast.AST, side: str) -> tuple[str, str]:
        """``(table, column)`` of a column reference; ``side`` is the default table."""
        if isinstance(node, ast.Name):
            return side, self.name(node.id)
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in ("x", "y")
        ):
            return node.value.id, self.name(node.attr)
        if isinstance(node, ast.Constant):
            raise self.fail(
                f"{node.value!r} is a value, but join conditions compare columns; "
                "filter() the table first to compare with a value"
            )
        raise self.fail("expected a column name (or x.column / y.column)")

    def pair(self, left: ast.AST, op: str, right: ast.AST) -> _Condition:
        left_side, left_col = self.operand(left, "x")
        right_side, right_col = self.operand(right, "y")
        if left_side == right_side:
            raise self.fail(
                f"both columns are from {left_side}; compare a column of x with one of y"
            )
        if left_side == "x":
            return _Condition(left_col, op, right_col)
        return _Condition(right_col, _FLIPPED[op], left_col)

    def compare(self, node: ast.Compare) -> _Condition:
        if len(node.ops) != 1 or type(node.ops[0]) not in _OPERATORS:
            raise self.fail("use one comparison: ==, >=, >, <= or <")
        return self.pair(node.left, _OPERATORS[type(node.ops[0])], node.comparators[0])

    def bounds(self, call: ast.Call, helper: str) -> str:
        bounds = "[]"
        for keyword in call.keywords:
            if keyword.arg != "bounds":
                raise self.fail(f"{helper}() takes only bounds= as a keyword")
            if not (isinstance(keyword.value, ast.Constant) and keyword.value.value in _BOUNDS):
                raise self.fail(f"bounds= must be one of {', '.join(map(repr, _BOUNDS))}")
            bounds = keyword.value.value
        return bounds

    def gap(self, call: ast.Call) -> float | pd.Timedelta | None:
        """The ``max_gap=`` of a ``closest(...)``: a number or a time span."""
        found: float | pd.Timedelta | None = None
        for keyword in call.keywords:
            if keyword.arg != "max_gap":
                raise self.fail("closest() takes only max_gap= as a keyword")
            node, sign = keyword.value, 1
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub | ast.UAdd):
                sign = -1 if isinstance(node.op, ast.USub) else 1
                node = node.operand
            value = node.value if isinstance(node, ast.Constant) else None
            if sign == -1 and isinstance(value, int | float) and not isinstance(value, bool):
                value = -value
            if isinstance(value, bool) or not isinstance(value, int | float | str):
                raise self.fail("max_gap= must be a number or a time span such as '5min'")
            if isinstance(value, str):
                try:
                    found = _time_span(value)
                except ValueError:
                    raise self.fail(
                        f"max_gap={value!r} is not a time span such as '5min'"
                    ) from None
            else:
                found = value
            if found < (pd.Timedelta(0) if isinstance(found, pd.Timedelta) else 0):
                raise self.fail(f"max_gap= cannot be negative; got {value!r}")
        return found

    def helper(self, helper: str, call: ast.Call) -> list[_Condition]:
        args = call.args
        if helper == "closest":
            if len(args) != 1 or not isinstance(args[0], ast.Compare):
                raise self.fail("closest() takes one inequality, such as closest(date >= start)")
            found = self.compare(args[0])
            if found.op == "==":
                raise self.fail("closest() needs an inequality (>=, >, <= or <), not ==")
            self.rolling, self.max_gap = True, self.gap(call)
            return [found]
        bounds = self.bounds(call, helper)
        low = ">=" if bounds[0] == "[" else ">"
        high = "<=" if bounds[1] == "]" else "<"
        if helper == "between":
            if len(args) != 3:
                raise self.fail("between() takes a column of x and the low and high columns of y")
            value, lower, upper = args
            return [self.pair(value, low, lower), self.pair(value, high, upper)]
        if len(args) != 4:
            raise self.fail(f"{helper}() takes x's start and end, then y's start and end")
        x_start, x_end, y_start, y_end = args
        if helper == "within":
            return [self.pair(x_start, low, y_start), self.pair(x_end, high, y_end)]
        # overlaps: each range starts before the other ends. As in dplyr, ranges that
        # only touch overlap with bounds="[]"; any open end makes both tests strict.
        before, after = ("<=", ">=") if bounds == "[]" else ("<", ">")
        return [self.pair(x_start, before, y_end), self.pair(x_end, after, y_start)]


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def _check(x: pd.DataFrame, y: pd.DataFrame, spec: JoinBy) -> None:
    for table, frame, columns in (
        ("x", x, [cond.left for cond in spec.conditions]),
        ("y", y, [cond.right for cond in spec.conditions]),
    ):
        missing = [col for col in dict.fromkeys(columns) if col not in frame.columns]
        if missing:
            error = PipeFrameColumnError(missing, list(frame.columns))
            _add_note(error, f"pipeframe: join_by() looked for them in {table}")
            raise error


def _time_span(text: str) -> pd.Timedelta:
    """``pd.Timedelta(text)``, without the numpy deprecation pandas 2 triggers on numpy 2.4+."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", "The 'generic' unit", DeprecationWarning)
        return pd.Timedelta(text)


def _values(series: pd.Series) -> np.ndarray:
    """Values that numpy can sort and compare (missing values stay missing)."""
    if isinstance(series.dtype, pd.DatetimeTZDtype):
        series = series.dt.tz_convert("UTC").dt.tz_localize(None)
    elif isinstance(series.dtype, pd.CategoricalDtype):
        series = series.astype(object)
    elif pd.api.types.is_extension_array_dtype(series.dtype) and pd.api.types.is_numeric_dtype(
        series.dtype
    ):
        series = series.astype("float64")
    return series.to_numpy()


def _comparable(x: pd.Series, y: pd.Series, cond: _Condition) -> tuple[np.ndarray, np.ndarray]:
    x_tz = isinstance(x.dtype, pd.DatetimeTZDtype)
    if x_tz != isinstance(y.dtype, pd.DatetimeTZDtype):
        raise _cannot_compare(x, y, cond)
    return _values(x), _values(y)


def _cannot_compare(x: pd.Series, y: pd.Series, cond: _Condition) -> PipeFrameTypeError:
    return PipeFrameTypeError(
        f"join_by(): cannot compare x.{cond.left} ({x.dtype}) with y.{cond.right} ({y.dtype})"
    )


def _equal_pairs(
    x: pd.DataFrame, y: pd.DataFrame, conditions: list[_Condition]
) -> tuple[np.ndarray, np.ndarray]:
    keys = [f"_pf_key{number}" for number in range(len(conditions))]
    left = pd.DataFrame(
        {
            key: x[cond.left].reset_index(drop=True)
            for key, cond in zip(keys, conditions, strict=True)
        }
    )
    right = pd.DataFrame(
        {
            key: y[cond.right].reset_index(drop=True)
            for key, cond in zip(keys, conditions, strict=True)
        }
    )
    left["_pf_i"] = np.arange(len(x))
    right["_pf_j"] = np.arange(len(y))
    pairs = left.merge(right, on=keys, how="inner")
    return pairs["_pf_i"].to_numpy(dtype=np.int64), pairs["_pf_j"].to_numpy(dtype=np.int64)


def _range_pairs(
    x: pd.DataFrame, y: pd.DataFrame, cond: _Condition
) -> tuple[np.ndarray, np.ndarray]:
    """Pairs satisfying one inequality, found by sorting ``y`` (no cross product)."""
    x_all, y_all = _comparable(x[cond.left], y[cond.right], cond)
    x_ok, y_ok = pd.notna(x_all), pd.notna(y_all)
    y_rows = np.flatnonzero(y_ok)
    try:
        order = np.argsort(y_all[y_ok], kind="stable")
        ordered = y_all[y_ok][order]
        x_rows = np.flatnonzero(x_ok)
        values = x_all[x_ok]
        size = len(ordered)
        if cond.op in (">=", ">"):  # y below x: from the start of y
            low = np.zeros(len(values), dtype=np.int64)
            high = np.searchsorted(ordered, values, side="right" if cond.op == ">=" else "left")
        else:  # y above x: to the end of y
            low = np.searchsorted(ordered, values, side="left" if cond.op == "<=" else "right")
            high = np.full(len(values), size, dtype=np.int64)
    except TypeError as exc:
        raise _cannot_compare(x[cond.left], y[cond.right], cond) from exc
    counts = (high - low).astype(np.int64)
    before = np.cumsum(counts) - counts
    positions = np.arange(counts.sum()) - np.repeat(before, counts) + np.repeat(low, counts)
    return np.repeat(x_rows, counts), y_rows[order][positions]


def _holds(left: np.ndarray, op: str, right: np.ndarray) -> np.ndarray:
    """``left <op> right`` element-wise, false where either side is missing."""
    result = np.zeros(len(left), dtype=bool)
    valid = pd.notna(left) & pd.notna(right)
    if valid.any():
        result[valid] = np.asarray(_COMPARE[op](left[valid], right[valid]), dtype=bool)
    return result


def _matches(x: pd.DataFrame, y: pd.DataFrame, spec: JoinBy) -> tuple[np.ndarray, np.ndarray]:
    """Positions ``(i, j)`` of the matching rows of x and y, ordered by ``i`` then ``j``."""
    _check(x, y, spec)
    equal = spec.equal
    unequal = [cond for cond in spec.conditions if cond.op != "=="]
    if equal:
        left_rows, right_rows = _equal_pairs(x, y, equal)
        rest = unequal
    else:
        left_rows, right_rows = _range_pairs(x, y, unequal[0])
        rest = unequal[1:]
    keep = np.ones(len(left_rows), dtype=bool)
    for cond in rest:
        x_all, y_all = _comparable(x[cond.left], y[cond.right], cond)
        try:
            keep &= _holds(x_all[left_rows], cond.op, y_all[right_rows])
        except TypeError as exc:
            raise _cannot_compare(x[cond.left], y[cond.right], cond) from exc
    left_rows, right_rows = left_rows[keep], right_rows[keep]
    if spec.closest is not None and len(left_rows):
        # The closest y value: the largest one below x (>=, >) or the smallest above (<=, <).
        chosen = pd.Series(_values(y[spec.closest.right])[right_rows])
        best = chosen.groupby(left_rows).transform(
            "max" if spec.closest.op in (">=", ">") else "min"
        )
        nearest = (chosen == best).to_numpy()
        left_rows, right_rows = left_rows[nearest], right_rows[nearest]
        if spec.max_gap is not None:
            near = _within_gap(x, y, spec.closest, spec.max_gap, left_rows, right_rows)
            left_rows, right_rows = left_rows[near], right_rows[near]
    order = np.lexsort((right_rows, left_rows))
    return left_rows[order], right_rows[order]


def _within_gap(
    x: pd.DataFrame,
    y: pd.DataFrame,
    cond: _Condition,
    gap: float | pd.Timedelta,
    left_rows: np.ndarray,
    right_rows: np.ndarray,
) -> np.ndarray:
    """A mask of the pairs whose ``closest`` columns are at most ``gap`` apart."""
    x_col, y_col = x[cond.left], y[cond.right]
    left = _values(x_col)[left_rows]
    right = _values(y_col)[right_rows]
    timed = left.dtype.kind in "mM"
    if not timed and not (left.dtype.kind in "iuf" and right.dtype.kind in "iuf"):
        raise PipeFrameTypeError(
            f"join_by(): max_gap= needs numbers, dates or times, but x.{cond.left} is "
            f"{x_col.dtype} and y.{cond.right} is {y_col.dtype}"
        )
    if timed != isinstance(gap, pd.Timedelta):
        kind = "a time span such as '5min'" if timed else "a number"
        raise PipeFrameTypeError(
            f"join_by(): max_gap= for x.{cond.left} ({x_col.dtype}) must be {kind}; got {gap!r}"
        )
    distance = np.abs(left - right)
    limit = np.timedelta64(gap.value, "ns") if isinstance(gap, pd.Timedelta) else gap
    return np.asarray(distance <= limit, dtype=bool)


def _non_equi_join(
    how: str,
    x: pd.DataFrame,
    y: pd.DataFrame,
    spec: JoinBy,
    suffix: tuple[str, str],
    keep: bool,
) -> pd.DataFrame:
    """A mutating join on :func:`join_by` conditions."""
    left_rows, right_rows = _matches(x, y, spec)
    none = np.int64(-1)
    if how in ("left", "outer"):
        alone = np.setdiff1d(np.arange(len(x)), left_rows)
        left_rows = np.concatenate([left_rows, alone])
        right_rows = np.concatenate([right_rows, np.full(len(alone), none)])
        order = np.lexsort((right_rows, left_rows))
        left_rows, right_rows = left_rows[order], right_rows[order]
    if how in ("right", "outer"):
        alone = np.setdiff1d(np.arange(len(y)), right_rows)
        left_rows = np.concatenate([left_rows, np.full(len(alone), none)])
        right_rows = np.concatenate([right_rows, alone])
        if how == "right":  # in the order of y, like the other right joins
            order = np.lexsort((left_rows, right_rows))
            left_rows, right_rows = left_rows[order], right_rows[order]

    equal = spec.equal
    dropped = {cond.right for cond in equal if cond.left == cond.right or not keep}
    right_columns = [col for col in y.columns if col not in dropped]
    clash = set(x.columns) & set(right_columns)
    first, second = suffix
    left_part = x.reset_index(drop=True).reindex(left_rows)
    right_part = y[right_columns].reset_index(drop=True).reindex(right_rows)
    left_part.columns = pd.Index([f"{col}{first}" if col in clash else col for col in x.columns])
    right_part.columns = pd.Index(
        [f"{col}{second}" if col in clash else col for col in right_columns]
    )
    result = pd.concat(
        [left_part.reset_index(drop=True), right_part.reset_index(drop=True)], axis=1
    )
    if how in ("right", "outer"):
        only_y = left_rows == none
        for cond in equal:  # rows only in y take their key from y, unless y's is kept
            if cond.right not in dropped:
                continue
            target = f"{cond.left}{first}" if cond.left in clash else cond.left
            from_y = y[cond.right].reset_index(drop=True).reindex(right_rows).to_numpy()
            result[target] = result[target].where(~only_y, from_y)
    return result


def _matched_rows(x: pd.DataFrame, y: pd.DataFrame, spec: JoinBy) -> np.ndarray:
    """A mask of the rows of x with at least one match in y."""
    left_rows, _ = _matches(x, y, spec)
    found = np.zeros(len(x), dtype=bool)
    found[left_rows] = True
    return found


__all__ = ["JoinBy", "join_by"]
