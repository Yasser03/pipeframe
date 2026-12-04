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
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass, field
from typing import Any

from ..core.dataframe import DataFrame
from ..core.expressions import _vectorizable, parse
from ..core.functions import AGGREGATES, FUNCTION_NAMES, WINDOW_FUNCTIONS
from ..core.verb import Pipeline, Verb, _add_note, _apply, _short_repr, is_data
from ..exceptions import PipeFrameExpressionError, PipeFrameTypeError
from ._common import _unwrap
from .groupby import GroupBy
from .join import _keys, _mutating_join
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

    @property
    def meta(self) -> dict[str, Any]:
        return _meta(self.verb)

    def describe(self) -> str:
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
        if meta.get("op") == "filter" and conditions and all(map(_row_wise, conditions)):
            plan.extend(_condition_step(condition, meta["scope"]) for condition in conditions)
        else:
            plan.append(_Step(verb))
    return plan


def _same_named_keys(meta: dict[str, Any]) -> set[Hashable] | None:
    """Join columns named alike in both tables, if the join names them (``None``: unknown)."""
    rest, options = meta["args"], meta["kwargs"]
    by = rest[0] if rest else options.get("by", options.get("on"))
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
    keys = _same_named_keys(meta) or set()
    from_right = names & right - keys
    if not from_right:
        return "left"
    if how == "inner" and from_right == names:
        return "right"
    return None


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
        if target < position:
            plan.pop(position)
            joins = [name for name in passed if "_join(" in name]
            reason = f"moved before {passed[-1]}" + (
                "" if not joins else ": it only reads columns of the left table"
            )
            step.notes.append(reason)
            plan.insert(target, step)
        position += 1
    return plan


def _reads(step: _Step) -> tuple[set[str], bool] | None:
    """``(columns read, ends with a projection)`` for a step, or ``None`` if unknown."""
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
    if op in ("arrange", "group_by"):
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
        if not all(
            isinstance(arg, str) and ":" not in arg and not arg.startswith("-") for arg in args
        ):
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
    rest, options = meta["args"], meta["kwargs"]
    if options.get("left_on") is not None:
        left = options["left_on"]
        return {left} if isinstance(left, str) else set(left)
    by = rest[0] if rest else options.get("by", options.get("on"))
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
        if step.meta.get("op") == "join" and step.meta["how"] in _MUTATING:
            step.needed = _needed_after(plan[position + 1 :])
            if step.needed is not None:
                shown = ", ".join(sorted(step.needed)) or "none"
                step.notes.append(f"joins only the columns used later (and the keys): {shown}")
    return plan


def _optimise(steps: Iterable[Callable[[Any], Any]]) -> list[_Step]:
    return _prune(_push_filters(_split(steps)))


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


def _execute(data: Any, plan: list[_Step]) -> Any:
    done = 0
    try:
        for step in plan:
            if step.meta.get("op") == "join" and (step.right_filters or step.needed is not None):
                data = _run_join(data, step)
            else:
                data = _apply(data, step.verb)
            done += 1
    except Exception as exc:
        _add_note(
            exc,
            f"pipeframe: raised in lazy plan step {done + 1} of {len(plan)}: "
            f"{plan[done].describe()}",
        )
        raise
    return data


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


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
        if not is_data(data):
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
        return _execute(self._data, _optimise(self._steps))

    def explain(self) -> str:
        """The plan :meth:`collect` would run, with the changes the planner made."""
        plan = _optimise(self._steps)
        shape = getattr(self._data, "shape", None)
        source = f"{shape[0]} x {shape[1]}" if shape is not None else type(self._data).__name__
        lines = [f"lazy plan for data of {source}: {len(plan)} steps"]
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
    joins, sorts and grouping) and joins only carry the columns that are used
    later. ``.explain()`` shows the plan.

    Examples
    --------
    >>> plan = lazy(orders) >> left_join(customers, by="customer_id") >> filter("amount > 100")
    >>> print(plan.explain())  # the filter runs before the join
    >>> plan >> collect()
    """
    return LazyFrame(data)


def collect() -> Verb:
    """
    Run a :func:`lazy` plan (``lazy(df) >> ... >> collect()``).

    On data that is not lazy it does nothing, so a pipeline ending with
    ``collect()`` works both ways.
    """
    return Verb(lambda data: data, "collect", meta={"op": "collect"})


__all__ = ["LazyFrame", "collect", "lazy"]
