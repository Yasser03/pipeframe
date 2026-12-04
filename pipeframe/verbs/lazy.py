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
shows the plan. Two rewrites are made, both keeping the result the same:

* **Filters move earlier.** A condition that only looks at each row on its
  own (no ``mean()``, ``lag()``, ``rank``...) runs before the ``arrange``,
  ``group_by``, other filters and joins in front of it, as long as it only
  uses columns of the left table (or, for an inner join, of the right table,
  which is then filtered before the join). Fewer rows reach the join.
* **Unused columns are dropped before joins.** When the pipeline ends with a
  ``select``, ``summarize``, ``count`` or ``pull``, the columns that no
  later step reads are left out of both tables before they are joined.

Steps it does not understand (custom verbs, callables, ``define``...) are
run as they are and nothing moves across them. One visible difference: when
a filter moves before a join, the rows are numbered ``0..n-1`` as the join
numbers them, where running the steps in order leaves gaps.
"""

from __future__ import annotations

import ast
import functools
import os
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..core.dataframe import DataFrame
from ..core.expressions import _VAR_PREFIX, _vectorizable, parse
from ..core.functions import AGGREGATES, FUNCTION_NAMES, WINDOW_FUNCTIONS
from ..core.verb import Pipeline, Verb, _add_note, _apply, _short_repr, is_data
from ..exceptions import PipeFrameExpressionError, PipeFrameTypeError
from ._common import _unwrap
from .groupby import GroupBy
from .join import _keys, _mutating_join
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


def _right_columns(meta: dict[str, Any]) -> set[Hashable]:
    table = meta["y"]
    frame = _unwrap(table._df if isinstance(table, GroupBy) else table)
    return set(getattr(frame, "columns", []))


def _suffixed(names: set[str], meta: dict[str, Any], right: set[Hashable]) -> bool:
    """True if a name looks like ``column_x`` / ``column_y`` made by the join."""
    for suffix in meta["kwargs"].get("suffix", ("_x", "_y")):
        for name in names:
            if suffix and name.endswith(suffix) and name[: -len(suffix)] in right:
                return True
    return False


def _passes(step: _Step, other: _Step) -> str | None:
    """
    How the row-wise condition of ``step`` gets past ``other``, which runs before it.

    ``"left"`` - it can run before ``other``; ``"right"`` - it can filter the
    right table of an inner join; ``None`` - it has to stay after ``other``.
    """
    meta = other.meta
    op = meta.get("op")
    if other.condition is not None or op in _PASS_THROUGH:
        return "left"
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
    if _suffixed(names, meta, right):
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


def _plain_names(args: Iterable[Any]) -> bool:
    return all(isinstance(arg, str) and ":" not in arg and not arg.startswith("-") for arg in args)


def _passes_select(step: _Step, meta: dict[str, Any]) -> bool:
    """Selecting named columns keeps the rows; a filter on kept columns can come first."""
    names = _columns_of(step.condition)
    args = meta["args"]
    return names is not None and _plain_names(args) and names <= set(args)


def _push_filters(plan: list[_Step]) -> list[_Step]:
    position = 0
    while position < len(plan):
        step = plan[position]
        if step.condition is None:
            position += 1
            continue
        target, passed, into = position, [], None
        while target > 0:
            way = _passes(step, plan[target - 1])
            if way is None:
                break
            if way == "right":
                into = plan[target - 1]
                break
            passed.append(plan[target - 1].describe())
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
        passed = [plan[index].describe() for index in reversed(range(target, position))]
        if target < position:
            plan.pop(position)
            joins = [name for name in passed if "_join(" in name]
            defines = [name for name in passed if name.startswith("define(")]
            reason = f"moved before {passed[-1]}"
            if joins:
                reason += ": it only reads columns of the left table"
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
        if (
            meta.get("op") == "join"
            and meta["how"] in _MUTATING
            and not isinstance(_join_by(meta), JoinBy)
        ):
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


def _optimise(steps: Iterable[Callable[[Any], Any]]) -> list[_Step]:
    return _prune(_top_n(_push_filters(_split(steps))))


# ---------------------------------------------------------------------------
# Running a plan
# ---------------------------------------------------------------------------


def _run_join(data: Any, step: _Step) -> Any:
    """A mutating join with filters on the right table and unused columns left out."""
    meta = step.meta
    table = meta["y"]
    if isinstance(data, GroupBy) or isinstance(table, GroupBy) or not is_data(data):
        return _apply(data, step.verb)  # the join itself raises the right error
    x, y = _unwrap(data), _unwrap(table)
    rest, options = meta["args"], dict(meta["kwargs"])
    by = rest[0] if rest else options.pop("by", None)
    on, left_on, right_on = (options.pop(key, None) for key in ("on", "left_on", "right_on"))
    left, right = _keys(x, y, by, on, left_on, right_on)
    same = {lk for lk, rk in zip(left, right, strict=True) if lk == rk}

    later = []
    for condition, scope in step.right_filters:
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


class _Scan:
    """A file to read when a lazy plan runs, taking only what the plan uses."""

    __slots__ = ("kind", "options", "path")

    def __init__(self, kind: str, path: Any, options: dict[str, Any]) -> None:
        self.kind, self.path, self.options = kind, path, options

    def describe(self) -> str:
        return f"scan_{self.kind}({str(self.path)!r})"

    # -- what can be left out ----------------------------------------------

    def _prunable(self) -> bool:
        if not isinstance(self.path, str | os.PathLike):
            return False  # a buffer can only be read once
        if self.kind == "parquet":
            return "columns" not in self.options
        parse_dates = self.options.get("parse_dates", False)
        return (
            "usecols" not in self.options
            and self.options.get("index_col") is None
            and (parse_dates is False or _plain_names(parse_dates))
        )

    def columns(self) -> list[Hashable] | None:
        """The data columns of the file (``None`` if they cannot be known up front)."""
        if not self._prunable():
            return None
        try:
            if self.kind == "csv":
                from ..io.readers import read_csv

                return list(read_csv(self.path, **{**self.options, "nrows": 0}).columns)
            schema = self._schema()
        except Exception:
            return None
        if schema is None:
            return None
        index = {
            name
            for name in (schema.pandas_metadata or {}).get("index_columns", [])
            if isinstance(name, str)
        }
        return [name for name in schema.names if name not in index]

    def _schema(self) -> Any:
        try:
            import pyarrow.parquet as pq
        except ImportError:
            return None
        return pq.read_schema(self.path)

    def plan_read(self, plan: list[_Step]) -> tuple[list[Hashable] | None, list[str], Any]:
        """``(columns to read, conditions applied while reading, arrow filter)``."""
        needed = _needed_after(plan)
        columns: list[Hashable] | None = None
        if needed is not None:
            available = self.columns()
            if available is not None:
                wanted = set(needed)
                if self.kind == "csv" and self.options.get("parse_dates"):
                    wanted |= set(self.options["parse_dates"])
                columns = [col for col in available if col in wanted] or available[:1]
        used: list[str] = []
        expression = None
        if self.kind == "parquet" and self._filterable():
            schema = self._schema()
            for step in plan:
                if step.condition is None:
                    break
                found = _arrow_filter(step.condition, step.scope, schema)
                if found is not None:
                    used.append(step.condition)
                    expression = found if expression is None else expression & found
        return columns, used, expression

    def _filterable(self) -> bool:
        if "filters" in self.options or self.options.get("engine", "auto") == "fastparquet":
            return False
        try:
            return self._prunable() and self._schema() is not None
        except Exception:
            return False

    def read(self, plan: list[_Step]) -> DataFrame:
        from ..io.readers import read_csv, read_parquet

        columns, _, expression = self.plan_read(plan)
        options = dict(self.options)
        if self.kind == "csv":
            if columns is not None:
                options["usecols"] = columns
            return read_csv(self.path, **options)
        if columns is not None:
            options["columns"] = columns
        if expression is not None:
            options["filters"] = expression
        return read_parquet(self.path, **options)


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

    __slots__ = ("_data", "_steps")
    _data: Any
    _steps: tuple[Callable[[Any], Any], ...]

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

    @property
    def steps(self) -> tuple[Callable[[Any], Any], ...]:
        """The verbs recorded so far, in the order they were piped."""
        return self._steps

    def __rshift__(self, other: Callable[[Any], Any]) -> Any:
        if _meta(other).get("op") == "collect":
            return self.collect()
        if not callable(other):
            raise PipeFrameTypeError(
                f"Pipe operator '>>' requires a verb or callable, got {type(other).__name__}"
            )
        added = other.steps if isinstance(other, Pipeline) else (other,)
        return LazyFrame(self._data, self._steps + tuple(added))

    def collect(self) -> Any:
        """Plan the recorded verbs and run them; returns what the last verb returns."""
        plan = _optimise(self._steps)
        data = self._data
        if isinstance(data, _Scan):
            try:
                data = data.read(plan)
            except Exception as exc:
                _add_note(exc, f"pipeframe: raised while reading {data.describe()}")
                raise
        return _execute(data, plan)

    def explain(self) -> str:
        """The plan :meth:`collect` would run, with the changes the planner made."""
        plan = _optimise(self._steps)
        if isinstance(self._data, _Scan):
            scan = self._data
            lines = [f"lazy plan for {scan.describe()}: {_count(plan)}"]
            columns, used, _ = scan.plan_read(plan)
            available = scan.columns()
            if columns is None or available is None:
                lines.append("  reads every column")
            else:
                shown = ", ".join(map(str, columns))
                lines.append(f"  reads {len(columns)} of {len(available)} columns: {shown}")
            lines.extend(f"  filters while reading: {condition!r}" for condition in used)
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


def scan_csv(path: Any, **options: Any) -> LazyFrame:
    """
    A lazy plan that starts by reading a CSV file, reading only the columns it uses.

    ``scan_csv(path) >> verbs... >> collect()`` gives the same result as
    ``read_csv(path) >> verbs...``. When the pipeline ends with ``select``,
    ``summarize``, ``count`` or ``pull`` (and every step before is understood),
    only the columns those steps read are parsed (``usecols=``). ``options``
    go to :func:`~pipeframe.read_csv`; ``usecols=`` or ``index_col=`` turn the
    column selection off.

    Examples
    --------
    >>> (
    ...     scan_csv("sales.csv")
    ...     >> filter("revenue > 0")
    ...     >> summarize(total="sum(revenue)", by="store")
    ...     >> collect()
    ... )  # parses only the store and revenue columns
    """
    return LazyFrame(_Scan("csv", path, options))


def scan_parquet(path: Any, **options: Any) -> LazyFrame:
    """
    A lazy plan that starts by reading a Parquet file: only the columns it uses,
    with simple filters applied while reading.

    Columns are chosen as for :func:`scan_csv`. Filters at the start of the plan
    (after the planner has moved them as early as possible) that compare a
    column with a value - ``"revenue > 100"``, ``"store == 'a'"``,
    ``"region in ['N', 'S']"``, ``"x >= @low"`` - are also handed to pyarrow, so
    row groups whose statistics rule them out are skipped. They still run on the
    rows read, with the usual meaning of missing values. Rows read through such
    filters are numbered ``0..n-1``. ``options`` go to
    :func:`~pipeframe.read_parquet`.

    Examples
    --------
    >>> (
    ...     scan_parquet("events.parquet")
    ...     >> filter("country == 'UK'", "amount > 100")
    ...     >> count("device")
    ...     >> collect()
    ... )
    """
    return LazyFrame(_Scan("parquet", path, options))


def collect() -> Verb:
    """
    Run a :func:`lazy` plan (``lazy(df) >> ... >> collect()``).

    On data that is not lazy it does nothing, so a pipeline ending with
    ``collect()`` works both ways.
    """
    return Verb(lambda data: data, "collect", meta={"op": "collect"})


__all__ = ["LazyFrame", "collect", "lazy", "scan_csv", "scan_parquet"]
