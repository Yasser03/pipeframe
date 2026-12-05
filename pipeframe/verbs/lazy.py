"""
Lazy pipelines: collect the steps first, then run an optimised plan.

>>> uk_segments = (
...     lazy(orders)
...     >> left_join(customers, by="customer_id")
...     >> filter("amount > 100", "country == 'UK'")
...     >> group_by("segment")
...     >> summarize(total="sum(amount)")
...     >> collect()
... )

:func:`lazy` records the verbs piped into it instead of running them.
:func:`collect` (or ``.collect()``) plans and runs them; ``.explain()``
shows the plan. The rewrites keep the result the same:

* **Filters move earlier.** A condition that only looks at each row on its
  own (no ``mean()``, ``lag()``, ``rank``...) runs before the ``arrange``,
  ``group_by``, other filters, row-wise ``define`` and ``select`` steps and
  joins in front of it, as long as it only uses columns of the left table
  (or, for an inner join, of the right table, which is then filtered before
  the join). One that only reads the grouping columns also moves before
  grouped steps (``summarize``, ``count``, ``reframe``, grouped ``define``...).
* **``arrange() >> head(n)`` runs as a top-n**, sorting only the rows that
  can be among the first ``n``.
* **Unused columns are dropped before joins.** When the pipeline ends with a
  ``select``, ``summarize``, ``count`` or ``pull``, the columns that no
  later step reads are left out of both tables before they are joined.

:func:`scan_csv` and :func:`scan_parquet` start a plan from files (one, a
pattern, a partitioned folder or a list) and read only the files, columns and
row groups it needs; ``collect(streaming=True)`` reads them chunk by chunk.

Steps it does not understand (custom verbs, callables, ...) are run as they
are and nothing moves across them. One visible difference: when a filter
moves before a join, the rows are numbered ``0..n-1`` as the join numbers
them, where running the steps in order leaves gaps.
"""

from __future__ import annotations

import ast
import contextlib
import contextvars
import functools
import glob
import os
import queue
import re
import threading
from collections import deque
from collections.abc import Callable, Generator, Hashable, Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

import numpy as np
import pandas as pd

from ..core.dataframe import DataFrame
from ..core.expressions import _VAR_PREFIX, _vectorizable, parse
from ..core.functions import AGGREGATES, FUNCTION_NAMES, WINDOW_FUNCTIONS
from ..core.verb import Pipeline, Verb, _add_note, _apply, _short_repr, is_data
from ..exceptions import PipeFrameExpressionError, PipeFrameIOError, PipeFrameTypeError
from ._common import _unwrap
from .groupby import GroupBy
from .join import _keys, _mutating_join, _TableRepr
from .joinby import JoinBy
from .manipulate import _filter_impl

_ACROSS_ROWS = frozenset(AGGREGATES) | WINDOW_FUNCTIONS
_NOT_COLUMNS = frozenset({"np", "pd"}) | FUNCTION_NAMES
_MUTATING = ("left", "inner", "right", "outer")
# Steps a row-wise filter commutes with (not head/tail: they pick rows by position).
_PASS_THROUGH = ("arrange", "group_by")

# ---------------------------------------------------------------------------
# Reading expressions
# ---------------------------------------------------------------------------


def _columns_of(expression: Any) -> set[str] | None:
    """Column names an expression reads, or ``None`` if it cannot be read."""
    if not isinstance(expression, str):
        return None
    try:
        parsed = parse(expression)
    except PipeFrameExpressionError:
        return None
    names = {name for name in parsed.names if not name.startswith("_pf_")}
    return (names - _NOT_COLUMNS) | set(parsed.backtick_columns)


def _row_wise(condition: Any) -> bool:
    """True for a condition that looks at each row on its own."""
    if not isinstance(condition, str):
        return False
    try:
        parsed = parse(condition)
    except PipeFrameExpressionError:
        return False
    calls = {
        node.func.id
        for node in ast.walk(parsed.tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    return not (calls & _ACROSS_ROWS) and _vectorizable(parsed.tree)


_LIST_LITERALS = (list, tuple, set, frozenset)


def _position_free(expression: Any, scope: dict[str, Any]) -> bool:
    """
    False when an ``@variable`` holding several values is combined with the rows
    position by position (``x > @limits``): moving such a step changes which
    value meets which row. Sets of values (``x in @codes``, ``x.isin(@codes)``,
    ``x == @codes`` with a list) are fine.
    """
    if not isinstance(expression, str):
        return False
    try:
        tree = parse(expression).tree
    except PipeFrameExpressionError:
        return False
    sets: set[int] = set()  # nodes used as a set of values
    lists: set[int] = set()  # nodes compared with == / != (membership for lists)
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for position, op in enumerate(node.ops):
                if isinstance(op, ast.In | ast.NotIn):
                    sets.add(id(operands[position + 1]))
                elif isinstance(op, ast.Eq | ast.NotEq):
                    lists.update(id(side) for side in operands[position : position + 2])
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "isin"
        ):
            sets.update(id(arg) for arg in node.args)
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Name) and node.id.startswith(_VAR_PREFIX)):
            continue
        value = scope.get(node.id[len(_VAR_PREFIX) :])
        if value is None or pd.api.types.is_scalar(value) or id(node) in sets:
            continue
        if id(node) in lists and isinstance(value, _LIST_LITERALS):
            continue
        return False
    return True


def _meta(step: Any) -> dict[str, Any]:
    return (step.meta or {}) if isinstance(step, Verb) else {}


# ---------------------------------------------------------------------------
# Plans
# ---------------------------------------------------------------------------


@dataclass
class _Step:
    """One step of a plan: a verb, plus what the planner decided about it."""

    verb: Callable[[Any], Any]
    condition: str | None = None  # a single filter condition that may move
    scope: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    right_filters: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    needed: set[str] | None = None  # columns read after this join (``None``: all)
    label: str | None = None  # how the step is shown, when it is not its verb's repr
    right: Any = None  # a lazy right table of a join, once read

    @property
    def meta(self) -> dict[str, Any]:
        return _meta(self.verb)

    def describe(self) -> str:
        if self.label is not None:
            return self.label
        if self.condition is not None:
            return f"filter({self.condition!r})"
        return _short_repr(self.verb)


def _condition_step(condition: str, scope: dict[str, Any]) -> _Step:
    verb = Verb(
        lambda df: _filter_impl(df, scope, (condition,)),
        "filter",
        (condition,),
        meta={"op": "filter", "conditions": (condition,), "scope": scope},
    )
    return _Step(verb, condition=condition, scope=scope)


def _split(steps: Iterable[Callable[[Any], Any]]) -> list[_Step]:
    """One step per verb; filters whose conditions all look at single rows are split up."""
    plan: list[_Step] = []
    for verb in steps:
        meta = _meta(verb)
        conditions = meta.get("conditions", ())
        scope = meta.get("scope", {})
        movable = meta.get("by") is None and all(
            _row_wise(condition) and _position_free(condition, scope) for condition in conditions
        )
        if meta.get("op") == "filter" and conditions and movable:
            plan.extend(_condition_step(condition, meta["scope"]) for condition in conditions)
        else:
            plan.append(_Step(verb))
    return plan


def _join_by(meta: dict[str, Any]) -> Any:
    """The ``by=`` (or ``on=``) of a join step."""
    rest, options = meta["args"], meta["kwargs"]
    return rest[0] if rest else options.get("by", options.get("on"))


def _same_named_keys(meta: dict[str, Any]) -> set[Hashable] | None:
    """Join columns named alike in both tables, if the join names them (``None``: unknown)."""
    options = meta["kwargs"]
    by = _join_by(meta)
    if options.get("left_on") is not None:
        left, right = options["left_on"], options["right_on"]
        left = [left] if isinstance(left, str) else list(left)
        right = [right] if isinstance(right, str) else list(right)
        return {lk for lk, rk in zip(left, right, strict=False) if lk == rk}
    if by is None:
        return None
    if isinstance(by, dict):
        return {lk for lk, rk in by.items() if lk == rk}
    return {by} if isinstance(by, str) else set(by)


def _right_frame(meta: dict[str, Any]) -> Any:
    """
    The right table of a join step; for a lazy one, no rows with the columns of
    its result (``None``: unknown).
    """
    table = meta["y"]
    if isinstance(table, LazyFrame):
        return table._sample
    return _unwrap(table._df if isinstance(table, GroupBy) else table)


def _right_columns(meta: dict[str, Any]) -> set[Hashable] | None:
    frame = _right_frame(meta)
    return None if frame is None else set(getattr(frame, "columns", []))


def _suffixed(names: set[str], meta: dict[str, Any], right: set[Hashable]) -> bool:
    """True if a name looks like ``column_x`` / ``column_y`` made by the join."""
    for suffix in meta["kwargs"].get("suffix", ("_x", "_y")):
        for name in names:
            if suffix and name.endswith(suffix) and name[: -len(suffix)] in right:
                return True
    return False


def _passes(step: _Step, other: _Step, state: _State | None = None) -> str | None:
    """
    How the row-wise condition of ``step`` gets past ``other``, which runs before it.

    ``"left"`` - it can run before ``other``; ``"group"`` - likewise, because it
    only reads the grouping columns of a step that works group by group;
    ``"right"`` - it can filter the right table of an inner join; ``None`` - it
    has to stay after ``other``. ``state`` is what is known about the data
    reaching ``other``.
    """
    meta = other.meta
    op = meta.get("op")
    if other.condition is not None or op in _PASS_THROUGH:
        return "left"
    if _per_group(step, meta, state or _State()):
        return "group"
    if op == "define":
        return "left" if _passes_define(step, meta) else None
    if op == "select":
        return "left" if _passes_select(step, meta) else None
    if op != "join":
        return None
    how = meta["how"]
    if how in ("semi", "anti"):
        return "left"  # keeps x's rows, order and index
    if how not in ("left", "inner") or meta["kwargs"].get("validate") is not None:
        return None
    names = _columns_of(step.condition)
    if names is None:
        return None
    right = _right_columns(meta)
    if right is None or _suffixed(names, meta, right):
        return None
    if isinstance(_join_by(meta), JoinBy):  # inequalities: only filters on x's own columns
        return None if names & right else "left"
    keys = _same_named_keys(meta) or set()
    from_right = names & right - keys
    if not from_right:
        return "left"
    if how == "inner" and from_right == names:
        return "right"
    return None


def _passes_define(step: _Step, meta: dict[str, Any]) -> bool:
    """A row-wise define that makes no column the filter reads gives the same rows either way."""
    names = _columns_of(step.condition)
    if names is None or meta.get("by") is not None or meta["items"]:
        return False
    if names & set(meta["kwargs"]):
        return False
    scope = meta.get("scope", {})
    for spec in meta["kwargs"].values():
        if isinstance(spec, str):
            if not (_row_wise(spec) and _position_free(spec, scope)):
                return False
        elif callable(spec) or not (spec is None or pd.api.types.is_scalar(spec)):
            return False  # callables see the whole table; arrays line up by position
    return True


# How data is grouped before a step: the grouping columns, ``()`` for ungrouped
# data, or ``None`` when the planner cannot tell.
_Grouping = tuple[str, ...] | None
_KEEP_GROUPING = ("filter", "define", "arrange", "select", "slice")
_UNGROUPING = ("ungroup", "summarize", "count", "reframe", "rows", "top_n", "join")


@dataclass(frozen=True)
class _State:
    """What the planner knows about the data reaching a step."""

    grouping: _Grouping = None
    # Columns known not to be categorical. Grouped summaries give a row for every
    # category, used or not, so removing a category's rows first would not remove
    # its row from the summary.
    plain: frozenset[Hashable] = frozenset()


def _not_categorical(frame: Any) -> frozenset[Hashable]:
    dtypes = getattr(_unwrap(frame), "dtypes", None)
    if dtypes is None:
        return frozenset()
    return frozenset(
        col for col, dtype in dtypes.items() if not isinstance(dtype, pd.CategoricalDtype)
    )


def _state_of(data: Any) -> _State:
    """What is known about the data a plan starts from."""
    if isinstance(data, _Scan):
        return _State((), data.plain_columns())
    if isinstance(data, GroupBy):
        columns = tuple(data.group_columns)
        grouping = columns if all(isinstance(col, str) for col in columns) else None
        return _State(grouping, _not_categorical(data._df))
    return _State(() if is_data(data) else None, _not_categorical(data))


def _states(plan: list[_Step], start: _State) -> list[_State]:
    """What is known about the data reaching each step of ``plan``."""
    found: list[_State] = []
    current, plain = start.grouping, set(start.plain)
    for step in plan:
        found.append(_State(current, frozenset(plain)))
        meta = step.meta
        op = meta.get("op")
        if step.condition is not None:
            continue
        if op in ("define", "summarize", "reframe"):
            plain -= set(meta["kwargs"])  # new columns may be categorical
            if meta.get("items"):
                plain = set()
        elif op == "join":
            plain = _plain_after_join(meta, plain)
        elif op not in ("filter", "arrange", "select", "slice", "group_by", "ungroup", "rows"):
            plain = set()
        if meta.get("by") is not None:  # by= steps take ungrouped data and return it
            current = ()
        elif op == "group_by":
            columns = tuple(meta["columns"])
            current = columns if all(isinstance(col, str) for col in columns) else None
        elif op in _UNGROUPING:
            current = ()
        elif op in _KEEP_GROUPING:
            if op == "define" and current and set(current) & set(meta["kwargs"]):
                current = None  # a grouping column was replaced
        else:
            current = None
    return found


def _plain_after_join(meta: dict[str, Any], plain: set[Hashable]) -> set[Hashable]:
    if meta["how"] in ("semi", "anti"):
        return plain
    right_frame, right_columns = _right_frame(meta), _right_columns(meta)
    if right_frame is None or right_columns is None:
        return set()
    y_plain = _not_categorical(right_frame)
    keys = _left_keys(meta) or set()
    by = _join_by(meta)
    right_keys = (
        {cond.right for cond in by.conditions} if isinstance(by, JoinBy) else _right_keys(meta)
    )
    if right_keys is None:
        return set()
    kept = {col for col in plain if col in y_plain or col not in right_columns}
    added = {col for col in y_plain if col not in right_keys}
    # A key stays known if it is not categorical in either table.
    return (kept - (keys - y_plain)) | added


def _right_keys(meta: dict[str, Any]) -> set[Hashable] | None:
    options = meta["kwargs"]
    if options.get("right_on") is not None:
        right = options["right_on"]
        return {right} if isinstance(right, str) else set(right)
    by = _join_by(meta)
    if by is None:
        return None
    if isinstance(by, dict):
        return set(by.values())
    return {by} if isinstance(by, str) else set(by)


def _per_group(step: _Step, meta: dict[str, Any], state: _State) -> bool:
    """
    True when ``step``'s condition only reads columns that are constant within the
    groups of a step that works group by group, so it removes whole groups and the
    other groups come out the same.
    """
    grouping = state.grouping
    names = _columns_of(step.condition)
    op = meta.get("op")
    if not names or op not in (
        "summarize",
        "reframe",
        "count",
        "define",
        "filter",
        "slice",
        "rows",
    ):
        return False
    if op == "count":  # its output has the grouping columns and the counted ones
        columns = meta["columns"]
        if not all(isinstance(col, str) for col in columns):
            return False
        keys = set(columns) | set(grouping or ())
        return names <= keys and meta.get("name", "n") not in names
    by = meta.get("by")
    if by is not None:
        groups = set(by) if all(isinstance(col, str) for col in by) else set()
    else:
        groups = set(grouping or ())
    if not groups or not names <= groups:
        return False
    scope = meta.get("scope", {})
    if op == "rows":  # head()/tail() of each group
        return True
    if op == "filter":
        return all(
            isinstance(condition, str) and _position_free(condition, scope)
            for condition in meta["conditions"]
        )
    if op == "slice":
        return isinstance(meta["order_by"], str) and _position_free(meta["order_by"], scope)
    if meta.get("items") or names & set(meta["kwargs"]):
        return False
    if op in ("summarize", "reframe") and not groups <= state.plain:
        return False  # a categorical grouping column: every category gets a row
    for spec in meta["kwargs"].values():
        if isinstance(spec, str):
            if not _position_free(spec, scope):
                return False
        elif op == "define" and not (spec is None or pd.api.types.is_scalar(spec)):
            return False  # define's callables and arrays see the whole table
    return True  # summarize/reframe callables receive one group at a time


def _plain_names(args: Iterable[Any]) -> bool:
    return all(isinstance(arg, str) and ":" not in arg and not arg.startswith("-") for arg in args)


def _passes_select(step: _Step, meta: dict[str, Any]) -> bool:
    """Selecting named columns keeps the rows; a filter on kept columns can come first."""
    names = _columns_of(step.condition)
    args = meta["args"]
    return names is not None and _plain_names(args) and names <= set(args)


def _push_filters(plan: list[_Step], start: _State | None = None) -> list[_Step]:
    position = 0
    while position < len(plan):
        step = plan[position]
        if step.condition is None:
            position += 1
            continue
        inputs = _states(plan, start or _State())
        target, into = position, None
        per_group: set[int] = set()
        while target > 0:
            way = _passes(step, plan[target - 1], inputs[target - 1])
            if way is None:
                break
            if way == "right":
                into = plan[target - 1]
                break
            if way == "group":
                per_group.add(id(plan[target - 1]))
            target -= 1
        if into is not None:
            plan.pop(position)
            into.right_filters.append((step.condition, step.scope))
            into.notes.append(f"filters the right table first: {step.condition!r}")
            continue
        # Conditions keep their order among themselves: only steps of other
        # kinds are worth getting past.
        while target < position and plan[target].condition is not None:
            target += 1
        steps = [plan[index] for index in reversed(range(target, position))]
        passed = [other.describe() for other in steps]
        if target < position:
            plan.pop(position)
            joins = [name for name in passed if "_join(" in name]
            defines = [name for name in passed if name.startswith("define(")]
            grouped = any(id(other) in per_group for other in steps)
            reason = f"moved before {passed[-1]}"
            if joins and grouped:
                reason += ": it only reads columns of the left table and the grouping columns"
            elif joins:
                reason += ": it only reads columns of the left table"
            elif grouped:
                reason += ": it only reads the grouping columns"
            elif defines:
                reason += ": it does not read the new columns"
            step.notes.append(reason)
            plan.insert(target, step)
        position += 1
    return plan


def _reads(step: _Step) -> tuple[set[str], bool] | None:
    """``(columns read, ends with a projection)`` for a step, or ``None`` if unknown."""
    found = _reads_of(step)
    by = step.meta.get("by")
    if found is None or by is None:
        return found
    if not all(isinstance(column, str) for column in by):
        return None
    return found[0] | set(by), found[1]


def _reads_of(step: _Step) -> tuple[set[str], bool] | None:
    if step.condition is not None:
        names = _columns_of(step.condition)
        return None if names is None else (names, False)
    meta = step.meta
    op = meta.get("op")
    if op == "filter":
        per_condition = [_columns_of(condition) for condition in meta["conditions"]]
        if any(names is None for names in per_condition):
            return None
        return set().union(*per_condition), False  # type: ignore[arg-type]
    if op == "rows":
        return set(), False
    if op in ("arrange", "group_by", "top_n"):
        columns = meta["columns"]
        names = set()
        for column in columns:
            if isinstance(column, tuple) and len(column) == 2 and column[0] == "desc":
                column = column[1]
            if not isinstance(column, str):
                return None
            names |= {column, column.lstrip("-")}
        return names, False
    if op in ("define", "summarize"):
        if meta["items"]:
            return None
        names = set()
        for spec in meta["kwargs"].values():
            if isinstance(spec, str):
                found = _columns_of(spec)
                if found is None:
                    return None
                names |= found
            elif callable(spec) or isinstance(spec, Verb):
                return None
        return names, op == "summarize"
    if op == "select":
        args = meta["args"]
        if not _plain_names(args):
            return None
        return set(args), True
    if op == "reframe":
        names = set()
        for spec in meta["kwargs"].values():
            if isinstance(spec, str):
                found = _columns_of(spec)
                if found is None:
                    return None
                names |= found
            elif callable(spec):
                return None
        return names, True
    if op == "count":
        columns = [*meta["columns"], *([meta["wt"]] if meta["wt"] is not None else [])]
        return (set(columns), True) if all(isinstance(col, str) for col in columns) else None
    if op == "pull":
        column = meta["column"]
        return ({column}, True) if isinstance(column, str) else None
    if op == "slice":
        names = _columns_of(meta["order_by"])
        return None if names is None else (names, False)
    if op == "join":
        keys = _left_keys(meta)
        if keys is None:
            return None
        names = {str(key) for key in keys}
        for condition, _ in step.right_filters:  # may run after the join, on its columns
            found = _columns_of(condition)
            if found is None:
                return None
            names |= found
        return names, False
    return None


def _left_keys(meta: dict[str, Any]) -> set[Hashable] | None:
    """The join columns of the left table, if the join names them (``None``: unknown)."""
    options = meta["kwargs"]
    if options.get("left_on") is not None:
        left = options["left_on"]
        return {left} if isinstance(left, str) else set(left)
    by = _join_by(meta)
    if isinstance(by, JoinBy):
        return set(by.left_columns)
    if by is None:
        return None
    if isinstance(by, dict):
        return set(by)
    return {by} if isinstance(by, str) else set(by)


def _needed_after(plan: list[_Step]) -> set[str] | None:
    """Columns the steps read before the first projection (``None``: every column)."""
    needed: set[str] = set()
    suffixes: set[str] = set()
    for step in plan:
        found = _reads(step)
        if found is None:
            return None
        names, projection = found
        needed |= names
        if step.meta.get("op") == "join":
            suffixes.update(step.meta["kwargs"].get("suffix", ("_x", "_y")))
        if projection:
            # ``amount_x`` made by a later join needs ``amount`` now.
            stems = {
                name[: -len(suffix)]
                for name in needed
                for suffix in suffixes
                if suffix and name.endswith(suffix)
            }
            return needed | stems
    return None


def _prune(plan: list[_Step]) -> list[_Step]:
    for position, step in enumerate(plan):
        meta = step.meta
        if meta.get("op") == "join" and meta["how"] in _MUTATING:
            step.needed = _needed_after(plan[position + 1 :])
            if step.needed is not None:
                shown = ", ".join(sorted(step.needed)) or "none"
                step.notes.append(f"joins only the columns used later (and the keys): {shown}")
    return plan


# ---------------------------------------------------------------------------
# arrange() >> head(): the first rows without sorting them all
# ---------------------------------------------------------------------------


def _sort_key(columns: tuple[Any, ...], kwargs: dict[str, Any]) -> tuple[str, bool] | None:
    """``(column, ascending)`` when an arrange sorts by one column, missing values last."""
    if len(columns) != 1 or set(kwargs) - {"na_position"}:
        return None
    if kwargs.get("na_position", "last") != "last":
        return None
    column = columns[0]
    if isinstance(column, tuple) and len(column) == 2 and column[0] == "desc":
        return (column[1], False) if isinstance(column[1], str) else None
    return (column, True) if isinstance(column, str) else None


def _top_positions(values: pd.Series, n: int, ascending: bool) -> np.ndarray | None:
    """
    Positions of the first ``n`` rows of a stable sort by ``values`` (missing last).

    Only the rows up to the n-th value (found with a partial sort) are sorted;
    ``None`` for values numpy cannot rank this way.
    """
    array = values.to_numpy()
    kind = array.dtype.kind
    if kind not in "iufM":
        return None
    if kind == "f":
        missing = np.isnan(array)
    elif kind == "M":
        missing = np.isnat(array)
    else:
        missing = np.zeros(len(array), dtype=bool)
    present = np.flatnonzero(~missing)
    take = min(n, len(present))
    chosen = present[:0]
    if take:
        found = array[present]
        if ascending:
            within = found <= np.partition(found, take - 1)[take - 1]
        else:
            within = found >= np.partition(found, len(found) - take)[len(found) - take]
        candidates = present[within]
        ranked = pd.Series(array[candidates]).sort_values(ascending=ascending, kind="stable")
        chosen = candidates[ranked.index.to_numpy()[:take]]
    return np.concatenate([chosen, np.flatnonzero(missing)[: n - take]])


def _top_n_verb(sort: Verb, first: Verb, column: str, ascending: bool, n: int) -> Verb:
    def run(df: Any) -> Any:
        frame = _unwrap(df) if not isinstance(df, GroupBy) else None
        if isinstance(frame, pd.DataFrame) and 0 < n < len(frame):
            name = column
            if column.startswith("-") and column not in frame.columns:
                name = column[1:]
                ascending_now = False
            else:
                ascending_now = ascending
            if name in frame.columns:
                positions = _top_positions(frame[name], n, ascending_now)
                if positions is not None:
                    return DataFrame(frame.iloc[positions])
        return _apply(_apply(df, sort), first)  # grouped data, other types, small n

    meta = {"op": "top_n", "columns": _meta(sort)["columns"], "n": n}
    return Verb(run, "top_n", meta=meta)


def _top_n(plan: list[_Step]) -> list[_Step]:
    position = 0
    while position < len(plan) - 1:
        sort, first = plan[position], plan[position + 1]
        sort_meta, first_meta = sort.meta, first.meta
        key = (
            _sort_key(sort_meta["columns"], sort_meta.get("kwargs", {}))
            if sort_meta.get("op") == "arrange" and sort.condition is None
            else None
        )
        n = first_meta.get("n")
        if (
            key is not None
            and first_meta.get("end") == "head"
            and isinstance(n, int | np.integer)
            and not isinstance(n, bool)
            and n >= 0
        ):
            column, ascending = key
            label = f"{sort.describe()} >> {first.describe()}"
            merged = _Step(
                _top_n_verb(sort.verb, first.verb, column, ascending, int(n)),  # type: ignore[arg-type]
                notes=[
                    *sort.notes,
                    f"runs as a top-{n}: sorts only the rows that can be among the first {n}",
                ],
                label=label,
            )
            plan[position : position + 2] = [merged]
        position += 1
    return plan


def _optimise(steps: Iterable[Callable[[Any], Any]], start: _State | None = None) -> list[_Step]:
    return _prune(_top_n(_push_filters(_lazy_right(_split(steps)), start)))


def _lazy_right(plan: list[_Step]) -> list[_Step]:
    """
    Joins with a lazy right table (a scan): learn the columns of its result
    from no rows, so the planner can push filters and column choices into it.
    """
    for step in plan:
        meta = step.meta
        table = meta.get("y") if meta.get("op") == "join" else None
        if isinstance(table, LazyFrame):
            table._sample = _sample_of(table)
            step.notes.append(f"reads the right table, {_TableRepr(table)!r}, once when it runs")
    return plan


# While a right table's columns are found from no rows, lazy tables it joins
# stand in by their own empty samples rather than being read.
_SAMPLING: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "pipeframe_sampling", default=False
)


def _sample_of(table: LazyFrame) -> pd.DataFrame | None:
    """No rows, with the columns (and types, as far as known) of ``table``'s result."""
    data = table._data
    token = _SAMPLING.set(True)
    try:
        if isinstance(data, _Scan):
            start: Any = DataFrame(data.sample())
        else:
            frame = _unwrap(data._df if isinstance(data, GroupBy) else data)
            start = (
                data._with_data(DataFrame(frame.iloc[0:0]))
                if isinstance(data, GroupBy)
                else DataFrame(frame.iloc[0:0])
            )
        result = _execute(start, _optimise(table._steps, _state_of(data)))
    except Exception:
        return None  # planned without knowing its columns; read whole when the join runs
    finally:
        _SAMPLING.reset(token)
    value = _unwrap(result)
    return value if isinstance(value, pd.DataFrame) else None


# ---------------------------------------------------------------------------
# Running a plan
# ---------------------------------------------------------------------------


def _run_lazy_join(data: Any, step: _Step) -> Any:
    """
    A join whose right table is lazy: read it once - with the filters planned
    for it and only the columns the join and later steps use - then join.
    """
    meta = step.meta
    if isinstance(data, GroupBy) or not is_data(data):
        return _apply(data, step.verb)  # the join itself raises the right error
    if _SAMPLING.get():  # finding columns from no rows: nothing is read
        sample = meta["y"]._sample
        if sample is None:
            raise PipeFrameTypeError("the columns of a lazy right table are not known")
        table, done = DataFrame(sample), set(range(len(step.right_filters)))
    else:
        if step.right is None:
            step.right = _read_right(_unwrap(data), step)
        table, done = step.right
    how = meta["how"]
    if how in _MUTATING:
        return _run_join(data, step, table=table, done=done)
    from . import join as joins

    verb = getattr(joins, {"semi": "semi_join", "anti": "anti_join", "cross": "cross_join"}[how])
    return _apply(data, verb(table, *meta["args"], **meta["kwargs"]))


def _read_right(x: pd.DataFrame, step: _Step) -> tuple[Any, set[int]]:
    """
    The lazy right table of a join step, read with what the join needs of it,
    and which of the step's right filters were applied while reading.
    """
    from .manipulate import select

    meta = step.meta
    table: LazyFrame = meta["y"]
    sample = table._sample
    steps = list(table._steps)
    done: set[int] = set()
    if sample is not None:
        how, rest, options = meta["how"], meta["args"], dict(meta["kwargs"])
        by = rest[0] if rest else options.pop("by", None)
        right: set[Hashable] | None
        same: set[Hashable] = set()
        if how == "cross":
            right = None
        elif isinstance(by, JoinBy):
            right = {cond.right for cond in by.conditions}
        else:
            on, left_on, right_on = (
                options.pop(key, None) for key in ("on", "left_on", "right_on")
            )
            try:
                left_keys, right_keys = _keys(x, sample, by, on, left_on, right_on)
            except Exception:
                right = None  # the join raises the error itself
            else:
                right = set(right_keys)
                same = {lk for lk, rk in zip(left_keys, right_keys, strict=True) if lk == rk}
        for number, (condition, scope) in enumerate(step.right_filters):
            if not (_columns_of(condition) or set()) & (set(x.columns) - same):
                steps.append(_condition_step(condition, scope).verb)  # applied while reading
                done.add(number)
        columns: list[Hashable] | None = None
        if right is not None and how in ("semi", "anti"):
            columns = [col for col in sample.columns if col in right]
        elif right is not None and step.needed is not None:
            suffixes = options.get("suffix", ("_x", "_y"))
            both = set(x.columns) & set(sample.columns) - same
            needed = step.needed
            columns = [
                col
                for col in sample.columns
                if col in right
                or col in needed
                or (col in both and any(f"{col}{s}" in needed for s in suffixes))
            ]
        if (
            columns is not None
            and columns != list(sample.columns)
            and all(isinstance(col, str) for col in columns)
        ):
            steps.append(select(*columns))
    return LazyFrame(table._data, tuple(steps)).collect(), done


def _run_join(data: Any, step: _Step, table: Any = None, done: Iterable[int] = ()) -> Any:
    """A mutating join with filters on the right table and unused columns left out."""
    meta = step.meta
    table = meta["y"] if table is None else table
    if isinstance(data, GroupBy) or isinstance(table, GroupBy) or not is_data(data):
        return _apply(data, step.verb)  # the join itself raises the right error
    x, y = _unwrap(data), _unwrap(table)
    rest, options = meta["args"], dict(meta["kwargs"])
    by = rest[0] if rest else options.pop("by", None)
    if isinstance(by, JoinBy):
        return _run_join_by(x, y, by, step, meta["how"], options)
    on, left_on, right_on = (options.pop(key, None) for key in ("on", "left_on", "right_on"))
    left, right = _keys(x, y, by, on, left_on, right_on)
    same = {lk for lk, rk in zip(left, right, strict=True) if lk == rk}

    later = []
    skipped = set(done)  # applied while reading a lazy right table
    for number, (condition, scope) in enumerate(step.right_filters):
        if number in skipped:
            continue
        names = _columns_of(condition) or set()
        if names & set(x.columns) - same:  # names a column of both tables: filter afterwards
            later.append((condition, scope))
        else:
            y = _filter_impl(DataFrame(y), scope, (condition,))._data

    if step.needed is not None:
        suffixes = options.get("suffix", ("_x", "_y"))
        both = (set(x.columns) & set(y.columns)) - same

        def used(column: Hashable) -> bool:
            if column in step.needed:  # type: ignore[operator]
                return True
            return column in both and any(f"{column}{s}" in step.needed for s in suffixes)  # type: ignore[operator]

        x = x[[col for col in x.columns if col in left or used(col)]]
        y = y[[col for col in y.columns if col in right or used(col)]]

    keys: Any = left if left == right else dict(zip(left, right, strict=True))
    result: Any = _mutating_join(meta["how"], x, y, keys, **options)
    for condition, scope in later:
        result = _filter_impl(result, scope, (condition,))
    return result


def _run_join_by(
    x: pd.DataFrame,
    y: pd.DataFrame,
    spec: JoinBy,
    step: _Step,
    how: str,
    options: dict[str, Any],
) -> Any:
    """A :func:`join_by` join carrying only the condition columns and those used later."""
    options.pop("on", None)
    if step.needed is not None:
        needed = step.needed
        suffixes = options.get("suffix", ("_x", "_y"))
        left = set(spec.left_columns)
        right = {cond.right for cond in spec.conditions}
        dropped = {
            cond.right
            for cond in spec.equal
            if cond.left == cond.right or not options.get("keep", False)
        }
        both = set(x.columns) & (set(y.columns) - dropped)

        def used(column: Hashable) -> bool:
            if column in needed:
                return True
            return column in both and any(f"{column}{s}" in needed for s in suffixes)

        x = x[[col for col in x.columns if col in left or used(col)]]
        y = y[[col for col in y.columns if col in right or used(col)]]
    return _mutating_join(how, x, y, spec, **options)


def _conditions_from(plan: list[_Step], start: int) -> tuple[list[_Step], dict[str, Any]]:
    """The run of condition steps starting at ``start`` that can be checked in one pass."""
    run = [plan[start]]
    scope = dict(plan[start].scope)
    for step in plan[start + 1 :]:
        if step.condition is None:
            break
        if any(name in scope and scope[name] is not value for name, value in step.scope.items()):
            break  # the same @name captured with two different values
        scope.update(step.scope)
        run.append(step)
    return run, scope


def _execute(data: Any, plan: list[_Step]) -> Any:
    done = 0
    size = 1
    try:
        while done < len(plan):
            step = plan[done]
            size = 1
            if step.condition is not None:  # one pass for consecutive conditions
                run, scope = _conditions_from(plan, done)
                size = len(run)
                conditions = tuple(item.condition for item in run)
                data = _apply(
                    data, functools.partial(_filter_impl, scope=scope, conditions=conditions)
                )
            elif step.meta.get("op") == "join" and isinstance(step.meta["y"], LazyFrame):
                data = _run_lazy_join(data, step)
            elif step.meta.get("op") == "join" and (step.right_filters or step.needed is not None):
                data = _run_join(data, step)
            else:
                data = _apply(data, step.verb)
            done += size
    except Exception as exc:
        where = f"step {done + 1}" if size == 1 else f"steps {done + 1}-{done + size}"
        shown = "; ".join(plan[index].describe() for index in range(done, done + size))
        _add_note(exc, f"pipeframe: raised in lazy plan {where} of {len(plan)}: {shown}")
        raise
    return data


# ---------------------------------------------------------------------------
# Scans: files read when the plan runs
# ---------------------------------------------------------------------------

_ARROW_OPERATORS = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}
_SWAPPED = {"==": "==", "!=": "!=", "<": ">", "<=": ">=", ">": "<", ">=": "<="}


_GLOB = re.compile(r"[*?\[]")
_SUFFIXES = {
    "csv": (".csv", ".tsv", ".csv.gz", ".csv.bz2", ".csv.xz", ".csv.zst", ".csv.zip"),
    "parquet": (".parquet", ".parq", ".pq"),
}
_MISSING_PARTITION = "__HIVE_DEFAULT_PARTITION__"
_INTEGER = re.compile(r"[+-]?\d+")


@dataclass
class _Read:
    """What a scan reads for one plan."""

    files: list[Any]  # the sources: paths, or the one path or buffer given
    kept: list[int]  # positions of the files read
    columns: list[Hashable] | None  # columns to read, from the files and derived (None: all)
    available: list[Hashable] | None  # every column (None: unknown)
    conditions: list[_Step]  # the conditions the plan starts with
    used: list[str] = field(default_factory=list)  # conditions handed to pyarrow
    expression: Any = None  # their pyarrow filter (one file)
    skipped_by: list[str] = field(default_factory=list)  # conditions that ruled files out
    derived: pd.DataFrame | None = None  # per file: partition (and file name) columns
    headers: list[list[Hashable]] | None = None  # the columns of each file
    multi: bool = False
    threads: int = 1  # files read at once


class _Scan:
    """Files to read when a lazy plan runs, taking only what the plan uses."""

    __slots__ = ("hive", "id", "kind", "options", "path", "threads")

    def __init__(
        self,
        kind: str,
        path: Any,
        options: dict[str, Any],
        id: str | None = None,
        hive: bool = True,
        threads: int | None = None,
    ) -> None:
        self.kind, self.path, self.options, self.id, self.hive = kind, path, options, id, hive
        if threads is not None and (
            not isinstance(threads, int | np.integer) or isinstance(threads, bool) or threads < 1
        ):
            raise PipeFrameTypeError(
                f"scan_{kind}(threads=...) takes a whole number of at least 1, got {threads!r}"
            )
        self.threads = threads
        if isinstance(path, list | tuple):
            if not path or not all(isinstance(item, str | os.PathLike) for item in path):
                raise PipeFrameTypeError(
                    f"scan_{kind}() takes a path, a pattern such as 'data/*.{kind}', a folder "
                    "or a non-empty list of paths"
                )
        elif id is not None and not isinstance(path, str | os.PathLike):
            raise PipeFrameTypeError(f"scan_{kind}(id=...) needs paths, not a buffer")

    def _threads(self, files: int) -> int:
        """How many files to read at once: ``threads=``, or for Parquet up to 8."""
        if self.threads is not None:
            wanted = int(self.threads)
        elif self.kind == "parquet":  # pyarrow reads without holding the GIL
            wanted = min(_THREADS, os.cpu_count() or 1)
        else:  # pandas parses CSV holding the GIL: threads help only slow storage
            wanted = 1
        return max(1, min(wanted, files))

    def describe(self) -> str:
        if isinstance(self.path, list | tuple):
            return f"scan_{self.kind}([{len(self.path)} files])"
        return f"scan_{self.kind}({str(self.path)!r})"

    @property
    def multi(self) -> bool:
        """True when the scan reads several files (or adds a file column)."""
        if isinstance(self.path, list | tuple):
            return True
        if not isinstance(self.path, str | os.PathLike):
            return False
        text = os.fspath(self.path)
        if "://" in text:  # a URL: read as one file
            return self.id is not None
        pattern = bool(_GLOB.search(text)) and not os.path.isfile(text)
        return self.id is not None or pattern or os.path.isdir(text)

    # -- which files -----------------------------------------------------------

    def files(self) -> list[Any]:
        """The files to read, in order."""
        if not self.multi:
            return [self.path]
        if isinstance(self.path, list | tuple):
            found = [os.fspath(item) for item in self.path]
        else:
            text = os.fspath(self.path)
            if os.path.isdir(text):
                found = sorted(
                    name
                    for name in glob.glob(os.path.join(text, "**", "*"), recursive=True)
                    if os.path.isfile(name)
                    and name.lower().endswith(_SUFFIXES[self.kind])
                    and not any(
                        part.startswith((".", "_"))
                        for part in os.path.relpath(name, text).split(os.sep)
                    )
                )
            elif _GLOB.search(text):
                found = sorted(
                    name for name in glob.glob(text, recursive=True) if os.path.isfile(name)
                )
            else:
                found = [text]
        if not found:
            raise PipeFrameIOError(f"{self.describe()} found no {self.kind} files")
        return found

    def _root(self) -> str | None:
        """The folder whose ``key=value`` subfolders are partitions."""
        if isinstance(self.path, list | tuple):
            parents = [os.path.dirname(os.path.abspath(os.fspath(item))) for item in self.path]
            return os.path.commonpath(parents)
        text = os.fspath(self.path)
        if os.path.isdir(text):
            return text
        parts = re.split(r"[\\/]", text)
        fixed = []
        for part in parts[:-1]:
            if _GLOB.search(part):
                break
            fixed.append(part)
        return os.sep.join(fixed) if fixed else "."

    def _derived(self, files: list[Any]) -> pd.DataFrame | None:
        """Per file, the values of the partition columns (and of the ``id`` column)."""
        columns: dict[str, pd.Series] = {}
        if self.multi and self.hive:
            root = os.path.abspath(self._root() or ".")
            keys: list[str] | None = None
            rows = []
            for name in files:
                folder = os.path.relpath(os.path.dirname(os.path.abspath(name)), root)
                found = {}
                if not folder.startswith(".."):
                    for part in folder.split(os.sep):
                        match = re.fullmatch(r"([^=]+)=(.*)", part)
                        if match:
                            found[match[1]] = unquote(match[2])
                if keys is None:
                    keys = list(found)
                if list(found) != keys:  # files at different depths: no partition columns
                    keys = []
                    break
                rows.append(found)
            for key in keys or []:
                columns[key] = _partition_values([row[key] for row in rows])
        if self.id is not None:
            columns[self.id] = pd.Series([os.fspath(name) for name in files])
        return pd.DataFrame(columns) if columns else None

    # -- what can be left out ----------------------------------------------

    def _prunable(self) -> bool:
        if not isinstance(self.path, str | os.PathLike | list | tuple):
            return False  # a buffer can only be read once
        if self.kind == "parquet":
            return "columns" not in self.options
        parse_dates = self.options.get("parse_dates", False)
        return (
            "usecols" not in self.options
            and self.options.get("index_col") is None
            and (parse_dates is False or _plain_names(parse_dates))
        )

    def _header(self, source: Any) -> list[Hashable]:
        if self.kind == "csv":
            from ..io.readers import read_csv

            options = {key: value for key, value in self.options.items() if key != "parse_dates"}
            return list(read_csv(source, **{**options, "nrows": 0}).columns)
        schema = _parquet_schema(source)
        index = {
            name
            for name in (schema.pandas_metadata or {}).get("index_columns", [])
            if isinstance(name, str)
        }
        return [name for name in schema.names if name not in index]

    def columns(self) -> list[Hashable] | None:
        """The columns of the first file (``None`` if they cannot be known up front)."""
        if not self._prunable():
            return None
        try:
            return self._header(self.files()[0])
        except Exception:
            return None

    def plain_columns(self) -> frozenset[Hashable]:
        """Columns known not to be read as categorical."""
        if self.kind == "csv" and ("dtype" in self.options or "converters" in self.options):
            return frozenset()
        if self.kind == "parquet" and (
            "columns" in self.options or "dtype_backend" in self.options
        ):
            return frozenset()
        try:
            files = self.files()
            derived = self._derived(files)
            extra = set(derived.columns) if derived is not None else set()
            if self.kind == "csv":
                return frozenset({col for name in files for col in self._header(name)} | extra)
            import pyarrow as pa

            found: set[Hashable] = set()
            for name in files:
                found |= {
                    item.name
                    for item in _parquet_schema(name)
                    if not pa.types.is_dictionary(item.type)
                }
            return frozenset(found | extra)
        except Exception:
            return frozenset()

    def _filterable(self) -> bool:
        if "filters" in self.options or self.options.get("engine", "auto") == "fastparquet":
            return False
        try:
            import pyarrow  # noqa: F401
        except ImportError:
            return False
        return self._prunable()

    def plan_read(self, plan: list[_Step]) -> _Read:
        """What to read for ``plan``: files, columns and filters."""
        conditions = []
        for step in plan:
            if step.condition is None:
                break
            conditions.append(step)
        files = self.files()
        info = _Read(files, list(range(len(files))), None, None, conditions, multi=self.multi)
        info.derived = self._derived(files) if self.multi else None
        derived = list(info.derived.columns) if info.derived is not None else []
        headers = None
        if self._prunable() or info.derived is not None:
            try:
                headers = [self._header(name) for name in files]
            except Exception:
                headers = None
        in_files = {col for header in headers or [] for col in header}
        if info.derived is not None and headers is not None:
            # Leave out the files whose partition values (or names) fail a condition.
            for step in conditions:
                names = _columns_of(step.condition)
                if not names or not names <= set(derived) or names & in_files:
                    continue
                try:
                    table = DataFrame(info.derived.iloc[info.kept].reset_index(drop=True))
                    passed = _unwrap(_filter_impl(table, step.scope, (step.condition,)))
                except Exception:  # noqa: S112 - such a condition just runs on the rows
                    continue
                rows = set(passed.index)
                info.kept = [file for at, file in enumerate(info.kept) if at in rows]
                info.skipped_by.append(step.condition)  # type: ignore[arg-type]
        if self._prunable() and headers is not None:
            info.headers = headers
            found = list(dict.fromkeys(col for header in headers for col in header))
            info.available = found + [col for col in derived if col not in in_files]
            needed = _needed_after(plan)
            if needed is not None:
                wanted = set(needed)
                if self.kind == "csv" and self.options.get("parse_dates"):
                    wanted |= set(self.options["parse_dates"])
                info.columns = [col for col in info.available if col in wanted]
                info.columns = info.columns or info.available[:1]
        if self.kind == "parquet" and info.kept and self._filterable():
            try:
                schema = _parquet_schema(files[info.kept[0]])
            except Exception:
                schema = None
            for step in conditions if schema is not None else ():
                found_filter = _arrow_filter(step.condition, step.scope, schema)  # type: ignore[arg-type]
                if found_filter is not None:
                    info.used.append(step.condition)  # type: ignore[arg-type]
                    info.expression = (
                        found_filter if info.expression is None else info.expression & found_filter
                    )
        info.threads = self._threads(len(info.kept))
        return info

    # -- reading ---------------------------------------------------------------

    def _file_options(self, info: _Read, position: int) -> dict[str, Any]:
        """The reader options for one file: its own columns, and filters for Parquet."""
        options = dict(self.options)
        if info.headers is not None:
            header = info.headers[position]
            own = header
            if info.columns is not None:
                own = [col for col in info.columns if col in header] or header[:1]
                options["usecols" if self.kind == "csv" else "columns"] = own
            if self.kind == "csv" and options.get("parse_dates"):  # the dates this file has
                options["parse_dates"] = [col for col in options["parse_dates"] if col in own]
        if self.kind == "parquet" and info.used:
            if info.multi:  # each file has its own schema
                schema = _parquet_schema(info.files[position])
                expression = None
                for step in info.conditions:
                    found = _arrow_filter(str(step.condition), step.scope, schema)
                    if found is not None:
                        expression = found if expression is None else expression & found
            else:
                expression = info.expression
            if expression is not None:
                options["filters"] = expression
        return options

    def _pieces(self, info: _Read, position: int, chunk_size: int | None) -> Iterator[Any]:
        """
        The data of one file, whole or in chunks of about ``chunk_size`` rows.
        When the scan reads several files, an error reading one names it.
        """
        source = info.files[position]
        try:
            yield from self._read_file(info, position, chunk_size)
        except PipeFrameIOError as exc:
            if not info.multi or str(source) in str(exc):
                raise
            raise PipeFrameIOError(f"{source}: {exc}") from exc

    def _read_file(self, info: _Read, position: int, chunk_size: int | None) -> Iterator[Any]:
        from ..io.readers import read_csv, read_parquet

        options = self._file_options(info, position)
        source = info.files[position]
        if chunk_size is None:
            yield _unwrap(
                read_csv(source, **options)
                if self.kind == "csv"
                else read_parquet(source, **options)
            )
            return
        if self.kind == "csv":
            if not _csv_chunkable(options):
                yield _unwrap(read_csv(source, **options))
                return
            for chunk in read_csv(source, **options, chunksize=chunk_size):
                yield _unwrap(chunk)
            return
        yield from _parquet_batches(source, options, chunk_size)

    def chunks(self, info: _Read, chunk_size: int | None = None) -> Iterator[pd.DataFrame]:
        """
        The data, file by file (or in chunks), with the planned columns, derived
        columns added and rows numbered as one table would number them. With
        ``info.threads`` above 1, the next files are read in other threads
        while a file's data is used.
        """

        def pieces(position: int) -> Iterator[pd.DataFrame]:
            for piece in self._pieces(info, position, chunk_size):
                yield self._ready(piece, info, position)

        offset = 0
        keep_index = self.kind == "csv" and self.options.get("index_col") is not None
        files = [functools.partial(pieces, position) for position in info.kept]
        for frame in _read_ahead(files, info.threads):
            index = frame.index
            counted = isinstance(index, pd.RangeIndex) and index.start == 0 and index.step == 1
            # Several files are numbered as one table; so are the chunks of one
            # file (a file read whole, with its own row labels, keeps them).
            if not keep_index and (info.multi or (chunk_size is not None and counted)):
                frame.index = pd.RangeIndex(offset, offset + len(frame))
            offset += len(frame)
            yield frame

    def _ready(self, frame: pd.DataFrame, info: _Read, position: int) -> pd.DataFrame:
        if info.derived is not None:
            frame = frame.copy()
            for name in info.derived.columns:
                if name in frame.columns or (info.columns is not None and name not in info.columns):
                    continue  # a column of the file wins over a partition of the same name
                values = info.derived[name]
                frame[name] = values.take(np.full(len(frame), position)).set_axis(frame.index)
        order = info.columns if info.columns is not None else info.available
        if order is not None and list(frame.columns) != order:
            frame = frame[[col for col in order if col in frame.columns]]
        return frame

    def _no_rows(self, info: _Read, order: list[Hashable] | None) -> pd.DataFrame:
        """
        No rows, when every file was left out: the columns of all files, typed as
        in the first file that has rows.
        """
        found = None
        for position in range(len(info.files)):
            one = _Read(info.files, [position], info.columns, info.available, [], multi=info.multi)
            one.derived, one.headers = info.derived, info.headers
            frame = next(iter(self.chunks(one)))
            if found is None or len(frame):
                found = frame.iloc[0:0]
            if len(frame):
                break
        assert found is not None  # noqa: S101 - a scan has at least one file
        return found if order is None else _fill(found, order, {})

    def sample(self) -> pd.DataFrame:
        """
        No rows, with the columns the scan gives: from the first file's header
        (CSV, typed as text unless ``dtype=`` says otherwise) or schema (Parquet).
        """
        from ..io.readers import read_csv

        info = self.plan_read([])
        position = info.kept[0] if info.kept else 0
        source = info.files[position]
        if self.kind == "csv":
            frame = _unwrap(read_csv(source, **{**self.options, "nrows": 0}))
        else:
            frame = _parquet_schema(source).empty_table().to_pandas()
            wanted = self.options.get("columns")
            if wanted is not None:
                frame = frame[[col for col in wanted if col in frame.columns]]
        frame = self._ready(frame, info, position)
        order = info.columns if info.columns is not None else info.available
        return frame if order is None else _fill(frame, order, {})

    def read(self, plan: list[_Step]) -> DataFrame:
        info = self.plan_read(plan)
        frames = list(self.chunks(info))
        order = info.columns if info.columns is not None else info.available
        if not frames:
            frames = [self._no_rows(info, order)]
        if len(frames) == 1 and (order is None or list(frames[0].columns) == order):
            return DataFrame(frames[0])
        return DataFrame(_stack(frames, order))


_THREADS = 8  # Parquet files read at once, at most, by default


def _read_ahead(
    files: Sequence[Callable[[], Iterator[Any]]], threads: int, waiting: int = 1
) -> Iterator[Any]:
    """
    The items of each file in turn. With ``threads`` above 1, that many files
    are read at once in other threads, each holding at most ``waiting`` items
    not yet taken, so the data in memory stays bounded. Errors are raised
    where the file that failed comes in the order, as without threads.
    """
    if threads <= 1 or len(files) <= 1:
        for read in files:
            yield from read()
        return
    stop = threading.Event()

    def put(out: queue.Queue[Any], entry: tuple[bool, Any]) -> bool:
        while not stop.is_set():
            with contextlib.suppress(queue.Full):
                out.put(entry, timeout=0.05)
                return True
        return False

    def produce(read: Callable[[], Iterator[Any]], out: queue.Queue[Any]) -> None:
        try:
            items = read()
            try:
                for item in items:
                    if not put(out, (True, item)):
                        return
            finally:
                close = getattr(items, "close", None)
                if close is not None:
                    close()
        except BaseException as exc:  # handed to the reading thread
            put(out, (False, exc))
            return
        put(out, (False, None))

    pending = iter(files)
    running: deque[queue.Queue[Any]] = deque()
    with ThreadPoolExecutor(threads, thread_name_prefix="pipeframe-scan") as pool:

        def start() -> None:
            read = next(pending, None)
            if read is not None:
                out: queue.Queue[Any] = queue.Queue(maxsize=waiting)
                pool.submit(produce, read, out)
                running.append(out)

        try:
            for _ in range(threads):
                start()
            while running:
                more, item = running[0].get()
                if more:
                    yield item
                    continue
                running.popleft()
                if item is not None:
                    raise item
                start()
        finally:
            stop.set()  # threads still reading stop at their next item


def _stack(
    frames: list[pd.DataFrame], order: list[Hashable] | None, ignore_index: bool = False
) -> pd.DataFrame:
    """
    The pieces of a scan, one below the other. A column missing from a piece,
    or holding only missing values there (which CSV reads as decimals), is
    missing in its rows, with the type the column has where it has values (an
    integer column with gaps becomes float, as usual).
    """
    if order is None:
        order = list(dict.fromkeys(col for frame in frames for col in frame.columns))
    templates: dict[Hashable, pd.Series] = {}
    typed: set[Hashable] = set()  # columns whose template comes from values
    for frame in frames:
        for col in frame.columns:
            values = bool(len(frame)) and not frame[col].isna().all()
            if col not in templates or (values and col not in typed):
                templates[col] = frame[col].iloc[0:0]
                if values:
                    typed.add(col)
    frames = [_fill(frame, order, templates, typed) for frame in frames]
    # Leave out empty pieces: pandas is changing how they count towards the types.
    frames = [frame for frame in frames if len(frame)] or frames[:1]
    if len(frames) == 1:
        return frames[0].reset_index(drop=True) if ignore_index else frames[0]
    return pd.concat(frames, sort=False, ignore_index=ignore_index)


def _fill(
    frame: pd.DataFrame,
    order: list[Hashable],
    templates: dict[Hashable, pd.Series],
    typed: set[Hashable] | None = None,
) -> pd.DataFrame:
    """
    ``frame`` with the columns ``order``; those it lacks are missing values.
    A column of ``typed`` holding only missing values takes its template's type.
    """
    missing = [col for col in order if col not in frame.columns]
    if typed and len(frame):
        missing += [
            col
            for col in order
            if col in typed
            and col in frame.columns
            and frame[col].dtype != templates[col].dtype
            and frame[col].isna().all()
        ]
    if missing:
        frame = frame.copy()
        for col in missing:
            template = templates.get(col)
            frame[col] = (
                pd.Series(np.nan, index=frame.index)
                if template is None
                else template.reindex(frame.index)
            )
    return frame if list(frame.columns) == order else frame[order]


def _read_lines(info: _Read) -> list[str]:
    """How :meth:`LazyFrame.explain` describes what a scan reads."""
    lines = []
    total = len(info.files)
    if info.multi:
        if info.skipped_by:
            shown = ", ".join(map(repr, info.skipped_by))
            lines.append(
                f"  reads {len(info.kept)} of {total} files (by their partition values: {shown})"
            )
        else:
            lines.append(f"  reads {total} file{'s' if total != 1 else ''}")
        if info.threads > 1:
            lines[-1] += f", {info.threads} at a time"
    if info.columns is None or info.available is None:
        lines.append("  reads every column")
    else:
        shown = ", ".join(map(str, info.columns))
        lines.append(f"  reads {len(info.columns)} of {len(info.available)} columns: {shown}")
    lines.extend(f"  filters while reading: {condition!r}" for condition in info.used)
    return lines


def _partition_values(values: list[str]) -> pd.Series:
    """Partition values as numbers when they all are, otherwise as text."""
    found: list[Any] = [None if value == _MISSING_PARTITION else value for value in values]
    present = [value for value in found if value is not None]
    if present and all(_INTEGER.fullmatch(value) for value in present):
        if len(present) == len(found):
            return pd.Series([int(value) for value in found], dtype="int64")
        return pd.Series([np.nan if value is None else int(value) for value in found], dtype=float)
    try:
        if present:
            return pd.Series(
                [np.nan if value is None else float(value) for value in found], dtype=float
            )
    except ValueError:
        pass
    return pd.Series(found)


def _csv_chunkable(options: dict[str, Any]) -> bool:
    """
    False for CSV options that do not work chunk by chunk: footers, the pyarrow
    engine, and categories (each chunk would find its own).
    """
    return not (
        options.get("skipfooter")
        or options.get("engine") == "pyarrow"
        or options.get("iterator")
        or "category" in str(options.get("dtype"))
    )


def _parquet_schema(source: Any) -> Any:
    import pyarrow.parquet as pq

    return pq.read_schema(source)


def _parquet_batches(source: Any, options: dict[str, Any], chunk_size: int) -> Iterator[Any]:
    """A Parquet file in batches of about ``chunk_size`` rows (whole if it cannot be split)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from ..io.readers import read_parquet

    try:
        file = pq.ParquetFile(source)
    except (OSError, pa.ArrowException) as exc:  # as read_parquet() reports it
        raise PipeFrameIOError(f"Failed to read Parquet file: {exc!s}") from exc
    with file:  # closed when the reading stops, even early
        schema = file.schema_arrow
        index = (schema.pandas_metadata or {}).get("index_columns", [])
        plain = set(options) <= {"columns", "filters", "engine"} and options.get(
            "engine", "auto"
        ) in ("auto", "pyarrow")
        counted = all(
            isinstance(item, dict) and item.get("start", 0) == 0 and item.get("step", 1) == 1
            for item in index
        )
        if not plain or not counted or any(pa.types.is_dictionary(item.type) for item in schema):
            # Options pyarrow cannot apply batch by batch, a stored index or categories
            # (whose categories could differ between batches): read the file whole.
            yield _unwrap(read_parquet(source, **options))
            return
        expression = options.get("filters")
        batches = file.iter_batches(batch_size=chunk_size, columns=options.get("columns"))
        while True:
            try:
                batch = next(batches, None)
            except (OSError, pa.ArrowException) as exc:  # a damaged row group
                raise PipeFrameIOError(f"Failed to read Parquet file: {exc!s}") from exc
            if batch is None:
                return
            table = pa.Table.from_batches([batch])
            if expression is not None:
                table = table.filter(expression)
            yield table.to_pandas()


def _arrow_filter(condition: str, scope: dict[str, Any], schema: Any) -> Any:
    """
    A pyarrow filter keeping at least the rows ``condition`` keeps, or ``None``.

    Only comparisons of a column with a value are translated. The condition
    still runs afterwards, so the filter may keep extra rows but never drops
    one the condition keeps (missing values included).
    """
    try:
        import pyarrow.compute as pc

        parsed = parse(condition)
    except (ImportError, PipeFrameExpressionError):
        return None
    quoted = parsed.backtick_columns

    def column(node: ast.AST) -> str | None:
        if not isinstance(node, ast.Name):
            return None
        name = node.id
        if name.startswith("_pf_col") and name[7:].isdigit() and int(name[7:]) < len(quoted):
            name = quoted[int(name[7:])]
        elif name.startswith("_pf_"):
            return None
        return name if name in schema.names else None

    def value(node: ast.AST) -> tuple[bool, Any]:
        if isinstance(node, ast.Constant):
            return True, node.value
        if (
            isinstance(node, ast.UnaryOp)
            and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and isinstance(node.operand.value, int | float)
            and not isinstance(node.operand.value, bool)
        ):
            return True, -node.operand.value
        if isinstance(node, ast.Name) and node.id.startswith(_VAR_PREFIX):
            name = node.id[len(_VAR_PREFIX) :]
            if name in scope:
                return True, scope[name]
        if isinstance(node, ast.List | ast.Tuple | ast.Set):
            items = [value(item) for item in node.elts]
            if all(ok for ok, _ in items):
                return True, [item for _, item in items]
        return False, None

    def fits(name: str, item: Any) -> bool:
        """The value has the type of the column (no pandas-only conversions)."""
        import pyarrow as pa

        kind = schema.field(name).type
        if isinstance(item, bool | np.bool_):
            return bool(pa.types.is_boolean(kind))
        if isinstance(item, int | float | np.integer | np.floating):
            return (pa.types.is_integer(kind) or pa.types.is_floating(kind)) and not (
                isinstance(item, float | np.floating) and np.isnan(item)
            )
        if isinstance(item, str):
            return bool(pa.types.is_string(kind) or pa.types.is_large_string(kind))
        return False

    def compare(node: ast.Compare) -> Any:
        if len(node.ops) != 1:
            return None
        op, left, right = node.ops[0], node.left, node.comparators[0]
        if isinstance(op, ast.In | ast.NotIn):
            name = column(left)
            ok, items = value(right)
            if name is None or not ok or not isinstance(items, list | tuple | set | frozenset):
                return None
            items = list(items)
            if not items or not all(fits(name, item) for item in items):
                return None
            found = pc.field(name).isin(items)
            return found if isinstance(op, ast.In) else ~found | pc.field(name).is_null()
        if type(op) not in _ARROW_OPERATORS:
            return None
        symbol = _ARROW_OPERATORS[type(op)]
        name = column(left)
        ok, item = value(right)
        if name is None:
            name, symbol = column(right), _SWAPPED[symbol]
            ok, item = value(left)
        if name is None or not ok or not fits(name, item):
            return None
        field_ = pc.field(name)
        built = {
            "==": field_ == item,
            "!=": field_ != item,
            "<": field_ < item,
            "<=": field_ <= item,
            ">": field_ > item,
            ">=": field_ >= item,
        }[symbol]
        return built | field_.is_null() if symbol == "!=" else built  # NaN != x is true

    def build(node: ast.AST) -> Any:
        if isinstance(node, ast.BoolOp):
            parts = [build(part) for part in node.values]
            if isinstance(node.op, ast.And):
                kept = [part for part in parts if part is not None]  # fewer conditions: more rows
                if not kept:
                    return None
                result = kept[0]
                for part in kept[1:]:
                    result = result & part
                return result
            if any(part is None for part in parts):
                return None
            result = parts[0]
            for part in parts[1:]:
                result = result | part
            return result
        if isinstance(node, ast.Compare):
            return compare(node)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "isin"
            and len(node.args) == 1
            and not node.keywords
        ):
            return compare(ast.Compare(left=node.func.value, ops=[ast.In()], comparators=node.args))
        return None

    try:
        return build(parsed.tree.body)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Streaming: a scan read chunk by chunk
# ---------------------------------------------------------------------------

_DEFAULT_CHUNK = 100_000
_SIMPLE_AGGREGATE = re.compile(r"\s*([A-Za-z_]\w*)\(\s*([A-Za-z_]\w*)?\s*\)\s*")
# How per-chunk results of an aggregate combine into the aggregate of all rows.
_COMBINE = {
    "n": "sum",
    "count": "sum",
    "sum": "sum",
    "min": "min",
    "max": "max",
    "any": "any",
    "all": "all",
    "first": "first",
    "last": "last",
    "prod": "prod",
}
_SPREAD = ("var", "std", "sem")  # from per-chunk counts, means and variances
_ORDERED = ("min", "max", "first", "last")  # their values depend on the column's type


@dataclass
class _Streaming:
    """How a plan runs on a scan read chunk by chunk."""

    cut: int  # the first steps, which run on each chunk
    partial: list[_Step] | None = None  # per chunk: partial results of an aggregation
    combine: list[_Step] | None = None  # on the stacked partial results
    resume: int = 0  # where the plan carries on after the aggregation or the kept rows
    keep: list[_Step] | None = None  # on the rows kept so far and a chunk: the rows to keep
    stop: int | None = None  # stop reading once this many rows are kept
    kept: str = ""  # which rows are kept, for explain()


def _streams(step: _Step) -> bool:
    """True for a step whose result on a table is its results on parts of it, stacked."""
    if step.condition is not None:
        return True
    meta = step.meta
    op = meta.get("op")
    if op == "select":
        return _plain_names(meta["args"])
    if op == "define":
        if meta.get("by") is not None or meta["items"]:
            return False
        scope = meta.get("scope", {})
        for spec in meta["kwargs"].values():
            if isinstance(spec, str):
                if not (_row_wise(spec) and _position_free(spec, scope)):
                    return False
            elif callable(spec) or not (spec is None or pd.api.types.is_scalar(spec)):
                return False
        return True
    if op == "join":
        if meta["how"] in ("semi", "anti"):
            return True
        validate = meta["kwargs"].get("validate")
        return meta["how"] in ("left", "inner") and validate in (
            None,
            "m:1",
            "many_to_one",
            "m:m",
            "many_to_many",
        )
    return False


def _streaming(plan: list[_Step], start: _State) -> _Streaming:
    """Which steps of ``plan`` run chunk by chunk, and an aggregation that follows them."""
    cut = 0
    while cut < len(plan) and _streams(plan[cut]):
        cut += 1
    found = _Streaming(cut, resume=cut)
    if cut == len(plan):
        return found
    state = _states(plan, start)[cut]
    if state.grouping != ():
        return found
    step, keys, resume = plan[cut], [], cut + 1
    if step.meta.get("op") == "group_by":
        keys = list(step.meta["columns"])
        if cut + 1 == len(plan) or plan[cut + 1].meta.get("by") is not None:
            return found
        step, resume = plan[cut + 1], cut + 2
    elif step.meta.get("by") is not None:
        keys = list(step.meta["by"])
    if not all(isinstance(key, str) for key in keys) or not set(keys) <= state.plain:
        return found  # categories: each chunk could have its own
    parts = _partial_steps(step.meta, keys, state)
    if parts is not None:
        found.partial, found.combine = parts
        found.resume = resume
        return found
    rows = _kept_rows(plan, cut, keys, state)
    if rows is not None:
        found.keep, found.resume, found.stop, found.kept = rows
    return found


def _kept_rows(
    plan: list[_Step], cut: int, keys: list[str], state: _State
) -> tuple[list[_Step], int, int | None, str] | None:
    """
    Steps that keep only some rows - the first or last ``n``, the ``n`` largest
    or smallest, the distinct ones - and give the same rows when run again on
    the rows they kept from earlier chunks stacked with the next chunk.
    """
    step = plan[cut]
    grouped = step.meta.get("op") == "group_by"
    steps, at = ([step, plan[cut + 1]], cut + 1) if grouped else ([step], cut)
    step = plan[at]
    meta, op = step.meta, step.meta.get("op")
    if step.condition is not None:
        return None
    n = meta.get("n")
    whole = isinstance(n, int | np.integer) and not isinstance(n, bool) and n >= 0
    if op == "slice":  # slice_max()/slice_min(): ties and missing values as for every row
        order_by, scope = meta["order_by"], meta.get("scope", {})
        if not whole or meta.get("prop") is not None or not isinstance(order_by, str):
            return None
        if order_by not in state.plain and not (
            _row_wise(order_by) and _position_free(order_by, scope)
        ):
            return None
        groups = keys or list(meta.get("by") or ())
        if not all(isinstance(key, str) for key in groups) or not set(groups) <= state.plain:
            return None  # categories: each chunk could have its own
        what = f"the {n} rows with the {'largest' if getattr(step.verb, 'name', '') == 'slice_max' else 'smallest'}"
        return steps, at + 1, None, f"{what} {order_by}" + (" of each group" if groups else "")
    if grouped:
        if op == "rows" and meta.get("end") == "head" and whole:  # the first n of each group
            return steps, at + 1, None, f"the first {n} rows of each group"
        return None
    if op == "top_n":
        return steps, at + 1, None, f"the first {n} rows of the sort"
    if op == "rows" and whole:
        if meta.get("end") == "head":
            return steps, at + 1, n, f"the first {n} rows"  # then stops reading
        if meta.get("end") == "tail":
            return steps, at + 1, None, f"the last {n} rows"
        return None
    if op == "arrange" and at + 1 < len(plan):  # sorts by several columns, then head()
        following = plan[at + 1]
        n = following.meta.get("n")
        if (
            following.condition is None
            and following.meta.get("end") == "head"
            and isinstance(n, int | np.integer)
            and not isinstance(n, bool)
            and n >= 0
            and all(
                isinstance(col, str) or (isinstance(col, tuple) and col[:1] == ("desc",))
                for col in meta["columns"]
            )
        ):
            return [step, following], at + 2, None, f"the first {n} rows of the sort"
        return None
    if op == "distinct" and meta["kwargs"].get("keep", "first") == "first":
        return steps, at + 1, None, "the distinct rows"
    return None


def _partial_steps(
    meta: dict[str, Any], keys: list[str], state: _State
) -> tuple[list[_Step], list[_Step]] | None:
    """Steps giving per-chunk partial results, and steps combining them (``None``: cannot)."""
    from .manipulate import summarize
    from .tidy import count

    op = meta.get("op")
    if op == "count":
        columns = list(meta["columns"])
        if not all(isinstance(col, str) for col in columns):
            return None
        every = keys + [col for col in columns if col not in keys]
        if not set(every) <= state.plain:
            return None
        name, sort = meta["name"], meta.get("sort", False)
        each = count(*every, wt=meta["wt"], name=name)
        combined = count(*every, wt=name, name=name, sort=sort)
        return [_Step(each)], [_Step(combined)]
    if op != "summarize" or meta["items"]:
        return None
    partial: dict[str, Any] = {}
    combine: dict[str, Any] = {}
    for number, (name, spec) in enumerate(meta["kwargs"].items()):
        match = _SIMPLE_AGGREGATE.fullmatch(spec) if isinstance(spec, str) else None
        if match is None or name in keys:
            return None
        function, column = match[1], match[2]
        if function not in _COMBINE and function != "mean" and function not in _SPREAD:
            return None
        if (function == "n" and column) or (column is None and function not in ("n", "count")):
            return None
        if function in _ORDERED and column not in state.plain:
            return None
        part = f"pf_part_{number}"
        if part in keys:
            return None
        if function == "mean":
            partial[part], partial[part + "_n"] = f"sum({column})", f"count({column})"
            combine[name] = functools.partial(_combined_mean, total=part, size=part + "_n")
        elif function in _SPREAD:
            partial[part], partial[part + "_n"] = f"mean({column})", f"count({column})"
            partial[part + "_v"] = f"var({column})"
            combine[name] = functools.partial(
                _combined_spread, mean=part, size=part + "_n", var=part + "_v", kind=function
            )
        else:
            partial[part] = spec
            combine[name] = f"{_COMBINE[function]}({part})"
    by = keys or None
    return [_Step(summarize(**partial, by=by))], [_Step(summarize(**combine, by=by))]


def _combined_mean(group: Any, total: str, size: str) -> Any:
    """The mean of a column from per-chunk sums and counts."""
    count = _unwrap(group[size]).sum()
    return _unwrap(group[total]).sum() / count if count else np.nan


def _combined_spread(group: Any, mean: str, size: str, var: str, kind: str) -> Any:
    """
    ``var``, ``std`` or ``sem`` of a column (with ``ddof=1``, as pandas) from
    per-chunk counts, means and variances: the squared deviations of each chunk
    plus those of its mean from the overall mean (Chan et al.), which keeps the
    precision of a two-pass computation.
    """
    counts = _unwrap(group[size]).to_numpy(dtype=float)
    present = counts > 0
    counts = counts[present]
    means = _unwrap(group[mean]).to_numpy(dtype=float)[present]
    variances = _unwrap(group[var]).to_numpy(dtype=float)[present]
    total = counts.sum()
    if total < 2:
        return np.nan
    overall = (counts * means).sum() / total
    squares = np.where(counts > 1, variances * (counts - 1), 0.0).sum()
    variance = (squares + (counts * (means - overall) ** 2).sum()) / (total - 1)
    if kind == "var":
        return variance
    return np.sqrt(variance) if kind == "std" else np.sqrt(variance / total)


def _run_chunks(
    scan: _Scan, info: _Read, plan: list[_Step], cut: int, chunk_size: int
) -> Generator[DataFrame, None, None]:
    """Each chunk of ``scan``, after the first ``cut`` steps of ``plan``."""
    order = info.columns if info.columns is not None else info.available
    templates: dict[Hashable, pd.Series] = {}
    offsets = dict.fromkeys(range(cut), 0)
    for chunk in scan.chunks(info, chunk_size):
        if order is not None:
            for col in chunk.columns:
                templates.setdefault(col, chunk[col].iloc[0:0])
            chunk = _fill(chunk, order, templates)
        data = DataFrame(chunk)
        for number in range(cut):
            step = plan[number]
            data = _execute(data, [step])
            if step.meta.get("op") == "join" and step.meta["how"] in ("left", "inner"):
                # number the joined rows as the join of the whole table would
                size = len(data)
                labels = pd.RangeIndex(offsets[number], offsets[number] + size)
                data = DataFrame(_unwrap(data).set_axis(labels))
                offsets[number] += size
        yield data


def _stream(scan: _Scan, plan: list[_Step], chunk_size: int, combine: bool = True) -> Any:
    """Run ``plan`` on ``scan`` read chunk by chunk."""
    how = _streaming(plan, _state_of(scan))
    partial = how.partial if combine else None
    info = scan.plan_read(plan)
    if how.keep is not None and combine:
        return _stream_kept(scan, info, plan, how, chunk_size)
    pieces: list[pd.DataFrame] = []
    empty = None
    for data in _run_chunks(scan, info, plan, how.cut, chunk_size):
        if partial is None:
            pieces.append(_unwrap(data))
            continue
        if len(data) == 0:
            empty = data if empty is None else empty
            continue
        try:
            pieces.append(_unwrap(_execute(data, partial)))
        except Exception:
            return _stream(scan, plan, chunk_size, combine=False)  # run it on the stacked rows
    if not pieces and empty is None:  # no rows were read
        return _execute(scan.read(plan), plan)
    if partial is None:
        return _execute(DataFrame(_stack(pieces, None)), plan[how.cut :])
    if not pieces:
        return _execute(empty, plan[how.cut :])
    stacked = DataFrame(_stack(pieces, None, ignore_index=True))
    try:
        result = _execute(stacked, how.combine or [])
    except Exception:
        return _stream(scan, plan, chunk_size, combine=False)
    return _execute(result, plan[how.resume :])


def _stream_kept(
    scan: _Scan, info: _Read, plan: list[_Step], how: _Streaming, chunk_size: int
) -> Any:
    """Run ``plan`` keeping only the rows ``how.keep`` keeps from each chunk."""
    keep = how.keep or []
    result: Any = None
    kept: pd.DataFrame | None = None
    chunks = _run_chunks(scan, info, plan, how.cut, chunk_size)
    try:
        for data in chunks:
            rows = _unwrap(data)
            if kept is not None:
                if len(rows) == 0:
                    continue
                rows = _stack([kept, rows], None)
            try:
                result = _execute(DataFrame(rows), keep)
            except Exception:
                chunks.close()
                return _stream(scan, plan, chunk_size, combine=False)
            kept = _unwrap(result.ungroup() if isinstance(result, GroupBy) else result)
            if how.stop is not None and len(kept) >= how.stop:
                break  # head(n): the rest of the files is not read
    finally:
        chunks.close()
    if result is None:  # no rows were read
        return _execute(scan.read(plan), plan)
    return _execute(result, plan[how.resume :])


def _streaming_lines(plan: list[_Step], start: _State, chunk_size: int) -> list[str]:
    """How :meth:`LazyFrame.explain` describes a streaming run."""
    how = _streaming(plan, start)
    lines = [f"  streams chunks of up to {chunk_size:,} rows"]
    if how.cut == 1:
        lines.append("  step 1 runs on each chunk")
    elif how.cut > 1:
        lines.append(f"  steps 1-{how.cut} run on each chunk")
    if how.partial is not None:
        span = (
            f"step {how.resume} adds"
            if how.resume - how.cut == 1
            else f"steps {how.cut + 1}-{how.resume} add"
        )
        lines.append(f"  {span} up the results of each chunk (only those are kept)")
    elif how.keep is not None:
        span = (
            f"step {how.resume} keeps"
            if how.resume - how.cut == 1
            else f"steps {how.cut + 1}-{how.resume} keep"
        )
        lines.append(f"  {span} only {how.kept} as the chunks are read")
        if how.stop is not None:
            lines.append(f"  reading stops once {how.stop:,} rows are kept")
    elif how.cut < len(plan):
        lines.append(f"  the chunks are stacked before step {how.cut + 1}")
    else:
        lines.append("  the chunks are stacked at the end (a sink writes each one as it comes)")
    return lines


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _count(plan: list[_Step]) -> str:
    return f"{len(plan)} step" if len(plan) == 1 else f"{len(plan)} steps"


class LazyFrame:
    """
    Data with verbs waiting to run. Made by :func:`lazy`.

    Pipe verbs into it with ``>>``; run them with :func:`collect` or
    :meth:`collect`; see the plan with :meth:`explain`.
    """

    __slots__ = ("_data", "_sample", "_steps")
    _data: Any
    _steps: tuple[Callable[[Any], Any], ...]
    _sample: pd.DataFrame | None  # as a join's right table: its columns, while planning

    # Make numpy defer to __rshift__ instead of broadcasting.
    __array_ufunc__ = None

    def __init__(self, data: Any, steps: tuple[Callable[[Any], Any], ...] = ()) -> None:
        if isinstance(data, LazyFrame):
            data, steps = data._data, data._steps + steps
        if not (is_data(data) or isinstance(data, _Scan)):
            raise PipeFrameTypeError(
                f"lazy() expects a DataFrame or grouped data, got {type(data).__name__}"
            )
        self._data = data
        self._steps = steps
        self._sample = None

    @property
    def steps(self) -> tuple[Callable[[Any], Any], ...]:
        """The verbs recorded so far, in the order they were piped."""
        return self._steps

    def __rshift__(self, other: Callable[[Any], Any]) -> Any:
        meta = _meta(other)
        if meta.get("op") == "collect":
            return self.collect(streaming=meta["streaming"], chunk_size=meta["chunk_size"])
        if meta.get("op") == "sink":
            return meta["run"](self)
        if not callable(other):
            raise PipeFrameTypeError(
                f"Pipe operator '>>' requires a verb or callable, got {type(other).__name__}"
            )
        added = other.steps if isinstance(other, Pipeline) else (other,)
        return LazyFrame(self._data, self._steps + tuple(added))

    def collect(self, *, streaming: bool = False, chunk_size: int = _DEFAULT_CHUNK) -> Any:
        """
        Plan the recorded verbs and run them; returns what the last verb returns.

        With ``streaming=True`` a plan that starts from :func:`scan_csv` or
        :func:`scan_parquet` reads its files in chunks of about ``chunk_size``
        rows, for files larger than memory: see :func:`collect`.
        """
        _check_chunk_size(chunk_size)
        plan = _optimise(self._steps, _state_of(self._data))
        data = self._data
        if isinstance(data, _Scan):
            try:
                if streaming:
                    return _stream(data, plan, chunk_size)
                data = data.read(plan)
            except Exception as exc:
                verb = "streaming" if streaming else "reading"
                _add_note(exc, f"pipeframe: raised while {verb} {data.describe()}")
                raise
        return _execute(data, plan)

    def sink_parquet(self, path: Any, **options: Any) -> None:
        """Write the result to a Parquet file, chunk by chunk: see :func:`sink_parquet`."""
        from .sinks import sink_parquet

        return self >> sink_parquet(path, **options)

    def sink_csv(self, path: Any, **options: Any) -> None:
        """Write the result to a CSV file, chunk by chunk: see :func:`sink_csv`."""
        from .sinks import sink_csv

        return self >> sink_csv(path, **options)

    def explain(self, *, streaming: bool = False, chunk_size: int = _DEFAULT_CHUNK) -> str:
        """
        The plan :meth:`collect` would run, with the changes the planner made.

        With ``streaming=True``, also which steps would run chunk by chunk.
        """
        _check_chunk_size(chunk_size)
        start = _state_of(self._data)
        plan = _optimise(self._steps, start)
        if isinstance(self._data, _Scan):
            scan = self._data
            lines = [f"lazy plan for {scan.describe()}: {_count(plan)}"]
            try:
                info = scan.plan_read(plan)
            except Exception as exc:
                lines.append(f"  cannot plan the read: {exc}")
            else:
                lines.extend(_read_lines(info))
            if streaming:
                lines.extend(_streaming_lines(plan, start, chunk_size))
        else:
            shape = getattr(self._data, "shape", None)
            source = f"{shape[0]} x {shape[1]}" if shape is not None else type(self._data).__name__
            lines = [f"lazy plan for data of {source}: {_count(plan)}"]
        for number, step in enumerate(plan, start=1):
            lines.append(f"  {number}. {step.describe()}")
            lines.extend(f"       - {note}" for note in step.notes)
        if len(plan) == 0:
            lines.append("  (no steps: collect() returns the data)")
        return "\n".join(lines)

    def __repr__(self) -> str:
        return self.explain() + "\n(call collect() to run it)"


def lazy(data: Any) -> LazyFrame:
    """
    Record verbs instead of running them, then run an optimised plan.

    ``lazy(data) >> verb >> ... >> collect()`` gives the same result as
    ``data >> verb >> ...``, but filters run as early as possible (before
    joins, sorts, grouping, row-wise ``define`` and ``select``),
    ``arrange(col) >> head(n)`` sorts only the rows that can be among the first
    ``n``, and joins only carry the columns that are used later.
    ``.explain()`` shows the plan. :func:`scan_csv` and :func:`scan_parquet`
    start a plan from a file.

    Examples
    --------
    >>> plan = lazy(orders) >> left_join(customers, by="customer_id") >> filter("amount > 100")
    >>> print(plan.explain())  # the filter runs before the join
    >>> plan >> collect()
    """
    return LazyFrame(data)


def scan_csv(
    path: Any,
    *,
    id: str | None = None,
    hive_partitioning: bool = True,
    threads: int | None = None,
    **options: Any,
) -> LazyFrame:
    """
    A lazy plan that starts by reading CSV files, reading only the columns it uses.

    ``scan_csv(path) >> verbs... >> collect()`` gives the same result as
    ``read_csv(path) >> verbs...``. When the pipeline ends with ``select``,
    ``summarize``, ``count`` or ``pull`` (and every step before is understood),
    only the columns those steps read are parsed (``usecols=``). ``options``
    go to :func:`~pipeframe.read_csv`; ``usecols=`` or ``index_col=`` turn the
    column selection off.

    ``path`` may also name several files: a pattern (``"sales/*.csv"``,
    ``"logs/**/*.csv"``), a folder (every CSV file in it and its subfolders,
    leaving out names that start with ``_`` or ``.``) or a list of paths. The
    files are read in order (sorted, for a pattern or folder) and stacked as
    :func:`~pipeframe.bind_rows` would: rows are numbered ``0..n-1``, and a
    column missing from a file is missing in its rows.

    Parameters
    ----------
    path : str, path object, list or buffer
        The file, files or folder to read.
    id : str, optional
        Add a column of this name holding the file each row came from.
    hive_partitioning : bool, default True
        Turn ``key=value`` folder names (``sales/year=2024/month=1/part.csv``)
        into columns ``year`` and ``month``, holding numbers when every value is
        one (``__HIVE_DEFAULT_PARTITION__`` is a missing value). Filters on these
        columns at the start of the plan leave out the files they rule out
        without opening them. A column of the same name in the files wins.
    threads : int, optional
        Read this many files at once, in threads (when streaming, each holds at
        most two chunks). By default CSV files are read one at a time: pandas
        parses them holding Python's GIL, so threads help only when reading is
        slow (network drives, cloud storage).
    **options
        Passed to :func:`~pipeframe.read_csv` for each file.

    Examples
    --------
    >>> (
    ...     scan_csv("sales.csv")
    ...     >> filter("revenue > 0")
    ...     >> summarize(total="sum(revenue)", by="store")
    ...     >> collect()
    ... )  # parses only the store and revenue columns
    >>> scan_csv("sales/*.csv", id="file") >> count("file") >> collect()
    >>> scan_csv("sales/") >> filter("year == 2024") >> collect()  # sales/year=2024/...
    """
    return LazyFrame(_Scan("csv", path, options, id=id, hive=hive_partitioning, threads=threads))


def scan_parquet(
    path: Any,
    *,
    id: str | None = None,
    hive_partitioning: bool = True,
    threads: int | None = None,
    **options: Any,
) -> LazyFrame:
    """
    A lazy plan that starts by reading Parquet files: only the columns it uses,
    with simple filters applied while reading.

    Columns are chosen as for :func:`scan_csv`. Filters at the start of the plan
    (after the planner has moved them as early as possible) that compare a
    column with a value - ``"revenue > 100"``, ``"store == 'a'"``,
    ``"region in ['N', 'S']"``, ``"x >= @low"`` - are also handed to pyarrow, so
    row groups whose statistics rule them out are skipped. They still run on the
    rows read, with the usual meaning of missing values. Rows read through such
    filters are numbered ``0..n-1``. ``options`` go to
    :func:`~pipeframe.read_parquet`.

    ``path`` may name several files, and ``id=`` and ``hive_partitioning=``
    work, as for :func:`scan_csv`: ``scan_parquet("events/")`` reads a folder
    partitioned as ``events/country=UK/part-0.parquet``, and a filter such as
    ``"country == 'UK'"`` opens only the files of that partition. Unlike
    ``read_parquet`` on such a folder, partition columns hold plain values
    (numbers or text), not categories. Several files are read at once, in up
    to ``threads`` threads (by default as many as there are CPUs, at most 8;
    ``threads=1`` reads one at a time); the result is the same.

    Examples
    --------
    >>> (
    ...     scan_parquet("events.parquet")
    ...     >> filter("country == 'UK'", "amount > 100")
    ...     >> count("device")
    ...     >> collect()
    ... )
    >>> scan_parquet("events/") >> filter("country == 'UK'") >> collect()
    """
    return LazyFrame(
        _Scan("parquet", path, options, id=id, hive=hive_partitioning, threads=threads)
    )


def collect(*, streaming: bool = False, chunk_size: int = _DEFAULT_CHUNK) -> Verb:
    """
    Run a :func:`lazy` plan (``lazy(df) >> ... >> collect()``).

    On data that is not lazy it does nothing, so a pipeline ending with
    ``collect()`` works both ways.

    Parameters
    ----------
    streaming : bool, default False
        For a plan that starts from :func:`scan_csv` or :func:`scan_parquet`:
        read the files in chunks of about ``chunk_size`` rows, so files larger
        than memory can be processed. The first steps of the plan that work
        row by row - filters, ``define`` with row-wise expressions, ``select``
        of names, and left, inner, semi and anti joins - run on each chunk,
        and only their results are kept. When the next step is a
        ``summarize`` of ``n()``, ``count()``, ``count(x)``, ``sum``,
        ``mean``, ``min``, ``max``, ``first``, ``last``, ``any`` or ``all``
        of a column (grouped with ``group_by`` or ``by=``, or not), or a
        ``count``, each chunk is summarised on its own and the partial
        results are combined, so only one row per group is kept. The rest of
        the plan runs on what was kept. The result is the same as without
        streaming, except that sums and means of decimals may differ in the
        last digits, and that CSV columns get their types chunk by chunk (pass
        ``dtype=`` to the scan to fix them). On data in memory it makes no
        difference. ``.explain(streaming=True)`` shows how a plan streams.
    chunk_size : int, default 100_000
        Rows per chunk (Parquet files are read in batches of about this many
        rows; files with category columns are read whole).

    Examples
    --------
    >>> (
    ...     scan_csv("logs/*.csv")
    ...     >> filter("status >= 500")
    ...     >> count("path", sort=True)
    ...     >> collect(streaming=True)
    ... )
    """
    _check_chunk_size(chunk_size)
    return Verb(
        lambda data: data,
        "collect",
        kwargs={
            **({"streaming": True} if streaming else {}),
            **({"chunk_size": chunk_size} if chunk_size != _DEFAULT_CHUNK else {}),
        },
        meta={"op": "collect", "streaming": streaming, "chunk_size": chunk_size},
    )


def _check_chunk_size(chunk_size: Any) -> None:
    if (
        isinstance(chunk_size, bool)
        or not isinstance(chunk_size, int | np.integer)
        or chunk_size < 1
    ):
        raise PipeFrameTypeError(f"chunk_size= must be a positive whole number; got {chunk_size!r}")


__all__ = ["LazyFrame", "collect", "lazy", "scan_csv", "scan_parquet"]
