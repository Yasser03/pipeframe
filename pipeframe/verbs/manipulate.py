"""
Core manipulation verbs for PipeFrame.

This module provides the core verbs:

- Column operations: ``define``/``mutate``, ``select``, ``rename``
- Row operations: ``filter``, ``arrange``, ``distinct``, ``slice_rows``, ``head``, ``tail``
- Grouping: ``group_by``, ``summarize``, ``ungroup``
- Inspection: ``shape``, ``info``, ``describe``
- Helpers: ``if_else``, ``case_when`` and column selection helpers

Every verb returns a :class:`~pipeframe.core.verb.Verb`, so verbs can be piped
into a DataFrame (``df >> filter('x > 1')``), composed into reusable pipelines
(``filter('x > 1') >> define(y='x * 2')``) and applied to plain pandas
DataFrames. String expressions are validated by
:mod:`pipeframe.core.expressions` and may reference Python variables with
``@name``, exactly like :meth:`pandas.DataFrame.query`.
"""

from __future__ import annotations

import ast
import copy
import re
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..core.dataframe import DataFrame
from ..core.expressions import (
    ParsedExpression,
    capture_scope,
    evaluate,
    evaluate_node,
    parse,
    row_mask,
)
from ..core.verb import Verb, verb
from ..exceptions import (
    PipeFrameColumnError,
    PipeFrameError,
    PipeFrameExpressionError,
    PipeFrameTypeError,
    PipeFrameValueError,
)
from ._common import _check_columns, _frame, _unwrap
from .groupby import GroupBy

Scope = Mapping[str, Any]

# =============================================================================
# Column Operations
# =============================================================================


def _define_impl(
    df: DataFrame | pd.DataFrame, scope: Scope | None = None, /, **kwargs: Any
) -> DataFrame:
    """Create or modify columns. Use :func:`define` in pipelines."""
    result = _frame(df, "define").copy()

    for col_name, expr in kwargs.items():
        if isinstance(expr, str):
            value = evaluate(result, expr, scope)
        elif callable(expr):
            try:
                value = expr(DataFrame(result))
            except PipeFrameError:
                raise
            except Exception as exc:
                raise PipeFrameExpressionError(
                    f"callable for '{col_name}'", f"Function failed: {exc}"
                ) from exc
        else:
            value = expr
        result[col_name] = _unwrap(value)

    return DataFrame(result)


def define(**kwargs: Any) -> Verb:
    """
    Create or modify columns.

    Parameters
    ----------
    **kwargs
        ``new_column=value`` pairs. A value can be a string expression, a
        callable receiving the DataFrame, or a constant / array-like.
        Columns are created in order, so later expressions can use earlier ones.

    Returns
    -------
    Verb
        Verb that adds the columns when applied to a DataFrame.

    Security
    --------
    Expressions are validated before evaluation (no dunder access, file I/O or
    code execution). Treat this as defense in depth, not a sandbox.

    Examples
    --------
    >>> df >> define(z="x + y")
    >>> df >> define(ratio="x / y", pct="ratio * 100")
    >>> rate = 0.2
    >>> df >> define(tax="price * @rate")  # reference Python variables with @
    >>> df >> define(log_x="np.log(x)")
    >>> df >> define(category=if_else("value > 0", "positive", "negative"))
    """
    scope = capture_scope(*kwargs.values())
    return Verb(lambda df: _define_impl(df, scope, **kwargs), "define", (), kwargs)


# Alias
mutate = define


def _select_impl(df: DataFrame | pd.DataFrame, *args: Any) -> DataFrame:
    """Select columns by name, range or predicate. Use :func:`select` in pipelines."""
    data = _frame(df, "select")
    all_cols = list(data.columns)

    def resolve(selector: Any) -> list[Hashable]:
        if isinstance(selector, str):
            if selector in data.columns:
                return [selector]
            if ":" in selector:
                start, end = selector.split(":", 1)
                _check_columns(data, [start, end])
                return all_cols[all_cols.index(start) : all_cols.index(end) + 1]
            raise PipeFrameColumnError(selector, all_cols)
        if isinstance(selector, list | tuple):
            _check_columns(data, list(selector))
            return list(selector)
        if callable(selector):
            return [col for col in all_cols if selector(col)]
        raise PipeFrameTypeError(
            f"Invalid selector type: {type(selector).__name__}. Use str, list, or callable"
        )

    include: list[Hashable] = []
    exclude: set[Hashable] = set()
    for arg in args:
        if isinstance(arg, str) and arg.startswith("-") and arg not in data.columns:
            exclude.update(resolve(arg[1:]))
        else:
            include.extend(resolve(arg))

    if not include and exclude:
        include = all_cols  # only exclusions: start from every column, like dplyr
    selected = [col for col in dict.fromkeys(include) if col not in exclude]

    if not selected:
        raise PipeFrameValueError("No columns selected")
    return DataFrame(data[selected])


def select(*args: Any) -> Verb:
    """
    Select columns by name, range, predicate or exclusion.

    Parameters
    ----------
    *args : str, list, or callable
        Column names, ``'first:last'`` ranges, selection helpers such as
        :func:`starts_with`, or ``'-name'`` to drop a column.

    Examples
    --------
    >>> df >> select("name", "age")
    >>> df >> select("col1:col5")  # range
    >>> df >> select(starts_with("date"))
    >>> df >> select("-password")  # everything except password
    """
    return Verb(lambda df: _select_impl(df, *args), "select", args)


# =============================================================================
# Row Operations
# =============================================================================


def _filter_impl(df: Any, scope: Scope | None, conditions: tuple[Any, ...]) -> DataFrame:
    data = _frame(df, "filter")
    if not conditions:
        raise PipeFrameValueError("filter() needs at least one condition")

    mask: Any = np.ones(len(data), dtype=bool)
    for condition in conditions:
        if isinstance(condition, str):
            current = row_mask(data, condition, scope)
        elif callable(condition):
            current = _unwrap(condition(DataFrame(data)))
        else:
            raise PipeFrameTypeError(
                "Filter condition must be a string expression or a callable",
                expected_type=str,
                got_type=type(condition),
            )
        mask = mask & np.asarray(current, dtype=bool)
    return DataFrame(data.loc[mask])


def filter_rows(df: DataFrame | pd.DataFrame, *conditions: str | Callable[..., Any]) -> DataFrame:
    """
    Filter rows of ``df`` immediately (non-pipe form of :func:`filter`).

    Examples
    --------
    >>> filter_rows(df, "age > 30")
    """
    return _filter_impl(df, capture_scope(*conditions), conditions)


def filter(*conditions: str | Callable[..., Any]) -> Verb:
    """
    Keep rows where every condition is true.

    Parameters
    ----------
    *conditions : str or callable
        Boolean expressions (combined with AND) or callables returning a
        boolean Series. Use ``@name`` to reference Python variables.

    Examples
    --------
    >>> df >> filter("age > 30")
    >>> df >> filter("age > 30", "salary > 50000")  # AND
    >>> df >> filter("(age > 30) | (dept == 'IT')")
    >>> min_age = 30
    >>> df >> filter("age > @min_age")
    """
    scope = capture_scope(*conditions)
    return Verb(lambda df: _filter_impl(df, scope, conditions), "filter", conditions)


def _arrange_impl(df: DataFrame | pd.DataFrame, *columns: Any, **kwargs: Any) -> DataFrame:
    """Sort rows. Use :func:`arrange` in pipelines."""
    data = _frame(df, "arrange")
    if not columns:
        raise PipeFrameValueError("Must specify at least one column to sort by")

    sort_cols: list[Hashable] = []
    ascending: list[bool] = []
    for col in columns:
        if isinstance(col, tuple) and len(col) == 2 and col[0] == "desc":
            name, asc = col[1], False
        elif isinstance(col, str) and col.startswith("-") and col not in data.columns:
            name, asc = col[1:], False
        elif isinstance(col, str):
            name, asc = col, True
        else:
            raise PipeFrameTypeError(
                f"Invalid sort column type: {type(col).__name__}. Use str or desc(str)"
            )
        sort_cols.append(name)
        ascending.append(asc)

    _check_columns(data, sort_cols)
    result = data.sort_values(
        by=sort_cols,
        ascending=ascending,
        na_position=kwargs.get("na_position", "last"),
        kind="stable",
    )
    return DataFrame(result)


def arrange(*columns: Any, **kwargs: Any) -> Verb:
    """
    Sort rows by columns (stable: ties keep their original order).

    Parameters
    ----------
    *columns : str or desc(str)
        Column names to sort by. Prefix with '-' or use desc() for descending.
    **kwargs
        ``na_position``: 'first' or 'last' (default).

    Examples
    --------
    >>> df >> arrange("age")
    >>> df >> arrange("-salary", "name")
    >>> df >> arrange(desc("score"), "id")
    """
    return Verb(lambda df: _arrange_impl(df, *columns, **kwargs), "arrange", columns, kwargs)


@verb
def slice_rows(
    df: DataFrame | pd.DataFrame, start: int = 0, stop: int | None = None, step: int = 1
) -> DataFrame:
    """
    Select rows by position.

    Examples
    --------
    >>> df >> slice_rows(0, 10)  # first 10 rows
    >>> df >> slice_rows(step=2)  # every other row
    >>> slice_rows(df, 0, 10)  # eager form
    """
    return DataFrame(_frame(df, "slice_rows").iloc[start:stop:step])


def head(n: int = 5) -> Verb:
    """First ``n`` rows (per group when applied to grouped data)."""
    return Verb(lambda df: df.head(n), "head", (n,))


def tail(n: int = 5) -> Verb:
    """Last ``n`` rows (per group when applied to grouped data)."""
    return Verb(lambda df: df.tail(n), "tail", (n,))


def shape() -> Verb:
    """Return ``(rows, columns)``; ends a pipeline."""
    return Verb(lambda df: df.shape, "shape")


def info(**kwargs: Any) -> Verb:
    """
    Print a summary of the DataFrame and pass it through unchanged.

    Examples
    --------
    >>> df >> info() >> filter("x > 1")
    """

    def _info(df: Any) -> Any:
        df.info(**kwargs)
        return df

    return Verb(_info, "info", (), kwargs)


def describe(**kwargs: Any) -> Verb:
    """Descriptive statistics (see :meth:`pandas.DataFrame.describe`)."""
    return Verb(lambda df: df.describe(**kwargs), "describe", (), kwargs)


def _distinct_impl(df: DataFrame | pd.DataFrame, *columns: str, **kwargs: Any) -> DataFrame:
    """Drop duplicate rows. Use :func:`distinct` in pipelines."""
    data = _frame(df, "distinct")
    subset = list(columns) or None
    if subset:
        _check_columns(data, subset)
    return DataFrame(data.drop_duplicates(subset=subset, keep=kwargs.get("keep", "first")))


def distinct(*columns: str, **kwargs: Any) -> Verb:
    """
    Keep unique rows.

    Parameters
    ----------
    *columns : str
        Columns that define uniqueness (all columns if none given).
    **kwargs
        ``keep``: 'first' (default), 'last' or False.

    Examples
    --------
    >>> df >> distinct()
    >>> df >> distinct("name", "city")
    """
    return Verb(lambda df: _distinct_impl(df, *columns, **kwargs), "distinct", columns, kwargs)


# =============================================================================
# Renaming
# =============================================================================


def _rename_impl(df: DataFrame | pd.DataFrame, **kwargs: Any) -> DataFrame:
    """Rename columns (``new=old``). Use :func:`rename` in pipelines."""
    data = _frame(df, "rename")
    _check_columns(data, list(kwargs.values()))
    return DataFrame(data.rename(columns={old: new for new, old in kwargs.items()}))


def rename(**kwargs: Any) -> Verb:
    """
    Rename columns.

    Parameters
    ----------
    **kwargs
        Mapping of ``new_name='old_name'``.

    Examples
    --------
    >>> df >> rename(customer_id="cid", customer_name="name")
    """
    return Verb(lambda df: _rename_impl(df, **kwargs), "rename", (), kwargs)


# =============================================================================
# Grouping
# =============================================================================


def _group_by_impl(df: Any, *columns: str) -> GroupBy:
    """Group by columns. Use :func:`group_by` in pipelines."""
    if not columns:
        raise PipeFrameValueError("Must specify at least one column to group by")
    if isinstance(df, GroupBy):  # regrouping replaces the grouping, like dplyr
        df = df.ungroup()
    data = df if isinstance(df, DataFrame) else DataFrame(_frame(df, "group_by"))
    return data.groupby(list(columns))


def group_by(*columns: str) -> Verb:
    """
    Group rows by columns for :func:`summarize`.

    Examples
    --------
    >>> df >> group_by("dept") >> summarize(avg="mean(salary)")
    """
    return Verb(lambda df: _group_by_impl(df, *columns), "group_by", columns)


# Aggregation functions understood inside summarize() expressions.
_AGG_ALIASES = {"n": "size", "n_distinct": "nunique"}
_AGG_FUNCTIONS = frozenset(
    {
        "size",
        "count",
        "sum",
        "mean",
        "median",
        "min",
        "max",
        "std",
        "var",
        "sem",
        "prod",
        "first",
        "last",
        "nunique",
        "any",
        "all",
        "skew",
        "quantile",
        *_AGG_ALIASES,
    }
)
_AGG_PREFIX = "_pf_agg"
_TMP_PREFIX = "_pf_tmp"


@dataclass
class _Aggregation:
    func: str
    column: Hashable | None
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)

    def on_series(self, series: pd.Series) -> Any:
        if self.func in ("first", "last"):  # groupby semantics: first/last non-null value
            values = series.dropna()
            if values.empty:
                return np.nan
            return values.iloc[0] if self.func == "first" else values.iloc[-1]
        return getattr(series, self.func)(*self.args, **self.kwargs)

    def as_aggfunc(self) -> Any:
        if not self.args and not self.kwargs:
            return self.func
        return lambda series: getattr(series, self.func)(*self.args, **self.kwargs)


@dataclass
class _SummaryPlan:
    """How to compute each summarize() output from a set of aggregations."""

    frame: pd.DataFrame
    aggregations: dict[str, _Aggregation] = field(default_factory=dict)
    outputs: list[tuple[str, str, Any]] = field(default_factory=list)
    temp_columns: int = 0

    def add_temp_column(self, values: Any) -> str:
        if self.temp_columns == 0:
            self.frame = self.frame.copy()
        name = f"{_TMP_PREFIX}{self.temp_columns}"
        self.temp_columns += 1
        self.frame[name] = _unwrap(values)
        return name


def _is_aggregation(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in _AGG_FUNCTIONS
    )


def _plan_aggregation(
    node: ast.Call, plan: _SummaryPlan, parsed: ParsedExpression, scope: Scope
) -> str:
    """Register the aggregation called by ``node`` and return its result column."""
    called = node.func.id if isinstance(node.func, ast.Name) else ""
    func = _AGG_ALIASES.get(called, called)
    if func == "count" and not node.args:
        func = "size"  # count() == n(): rows per group

    column: Hashable | None = None
    if func != "size":
        if not node.args:
            raise PipeFrameExpressionError(
                parsed.text, f"{called}() needs a column, e.g. {called}(x)"
            )
        target = node.args[0]
        if any(_is_aggregation(sub) for sub in ast.walk(target)):
            raise PipeFrameExpressionError(parsed.text, "nested aggregations are not supported")
        if isinstance(target, ast.Name) and target.id in plan.frame.columns:
            column = target.id
        elif isinstance(target, ast.Name) and target.id.startswith("_pf_col"):
            column = parsed.backtick_columns[int(target.id.removeprefix("_pf_col"))]
            if column not in plan.frame.columns:
                raise PipeFrameColumnError(column, list(plan.frame.columns))
        else:
            column = plan.add_temp_column(evaluate_node(plan.frame, target, parsed, scope))

    try:
        args = tuple(ast.literal_eval(arg) for arg in node.args[1:])
        kwargs = {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords if kw.arg}
    except ValueError:
        raise PipeFrameExpressionError(
            parsed.text, f"extra arguments of {called}() must be constants"
        ) from None

    name = f"{_AGG_PREFIX}{len(plan.aggregations)}"
    plan.aggregations[name] = _Aggregation(func, column, args, kwargs)
    return name


def _plan_output(name: str, spec: Any, plan: _SummaryPlan, scope: Scope) -> None:
    if callable(spec):
        plan.outputs.append((name, "callable", spec))
        return
    if not isinstance(spec, str):
        raise PipeFrameTypeError(
            f"summarize({name}=...) expects an expression string such as 'mean(x)' "
            f"or a callable, got {type(spec).__name__}"
        )

    parsed = parse(spec)
    tree = copy.deepcopy(parsed.tree)

    class _ReplaceAggregations(ast.NodeTransformer):
        def visit_Call(self, node: ast.Call) -> ast.AST:
            if _is_aggregation(node):
                column = _plan_aggregation(node, plan, parsed, scope)
                return ast.copy_location(ast.Name(id=column, ctx=ast.Load()), node)
            return self.generic_visit(node)

    body = _ReplaceAggregations().visit(tree).body
    if isinstance(body, ast.Name) and body.id.startswith(_AGG_PREFIX):
        plan.outputs.append((name, "aggregation", body.id))
    elif not any(isinstance(n, ast.Name) and n.id.startswith(_AGG_PREFIX) for n in ast.walk(body)):
        raise PipeFrameExpressionError(
            spec,
            "summarize() expressions must aggregate, e.g. 'mean(x)', 'n()', "
            "'sum(price * qty)' or 'max(x) - min(x)'",
        )
    else:
        plan.outputs.append((name, "expression", (ast.fix_missing_locations(tree), parsed)))


def _group_key(key: Any, n_keys: int) -> Any:
    return key[0] if n_keys == 1 and isinstance(key, tuple) else key


def _summarize_impl(grouped_df: Any, scope: Scope | None = None, /, **kwargs: Any) -> DataFrame:
    """
    Reduce each group (or the whole frame) to one row.

    Each value is an expression built from aggregation functions
    (``mean(x)``, ``sum(price * qty)``, ``max(x) - min(x)``, ``n()``...) or a
    callable that receives each group as a DataFrame and returns a scalar.
    """
    scope = scope or {}
    by: list[Hashable] | None
    if isinstance(grouped_df, GroupBy):
        if grouped_df._by is None:
            raise PipeFrameValueError("summarize() needs data grouped by columns, not index levels")
        by = list(grouped_df._by)
        options = {**grouped_df._options, "as_index": True}
        source = grouped_df._df._data
    else:
        by, options, source = None, {}, _frame(grouped_df, "summarize")

    plan = _SummaryPlan(source)
    for name, spec in kwargs.items():
        _plan_output(name, spec, plan, scope)

    # 1. Compute every aggregation once.
    if by is None:
        values = {
            name: len(plan.frame) if agg.func == "size" else agg.on_series(plan.frame[agg.column])
            for name, agg in plan.aggregations.items()
        }
        aggregated = pd.DataFrame([values], index=pd.RangeIndex(1))
    else:
        grouped = plan.frame.groupby(by, **options)
        sizes = grouped.size()
        named = {
            name: pd.NamedAgg(column=agg.column, aggfunc=agg.as_aggfunc())
            for name, agg in plan.aggregations.items()
            if agg.func != "size"
        }
        aggregated = grouped.agg(**named) if named else pd.DataFrame(index=sizes.index)
        for name, agg in plan.aggregations.items():
            if agg.func == "size":
                aggregated[name] = sizes

    # 2. Build the requested outputs, in the order they were given.
    result = pd.DataFrame(index=aggregated.index)
    for name, kind, payload in plan.outputs:
        if kind == "aggregation":
            result[name] = aggregated[payload]
        elif kind == "expression":
            tree, parsed = payload
            result[name] = _unwrap(evaluate_node(aggregated, tree, parsed, scope))
        elif by is None:
            result[name] = [_unwrap(payload(DataFrame(source)))]
        else:
            per_group = {
                _group_key(key, len(by)): _unwrap(payload(DataFrame(group)))
                for key, group in source.groupby(by, **options)
            }
            result[name] = [per_group.get(key, np.nan) for key in result.index]

    if by is None:
        return DataFrame(result.reset_index(drop=True))
    return DataFrame(result.reset_index())


def summarize(**kwargs: Any) -> Verb:
    """
    Reduce groups (or the whole DataFrame) to summary rows.

    Parameters
    ----------
    **kwargs
        ``name='expression'`` pairs. Expressions combine aggregation functions
        - ``n()``/``count()`` (rows), ``count(x)`` (non-null values), ``sum``,
        ``mean``, ``median``, ``min``, ``max``, ``std``, ``var``, ``sem``,
        ``prod``, ``first``, ``last``, ``nunique``/``n_distinct``, ``any``,
        ``all``, ``skew``, ``quantile(x, q)`` - with arithmetic. A callable
        receives each group as a DataFrame and returns a scalar.

    Examples
    --------
    >>> df >> group_by("dept") >> summarize(avg="mean(salary)", n="n()")
    >>> (
    ...     df
    ...     >> group_by("dept")
    ...     >> summarize(
    ...         revenue="sum(price * qty)",
    ...         spread="max(salary) - min(salary)",
    ...         p90="quantile(salary, 0.9)",
    ...     )
    ... )
    >>> df >> summarize(total="sum(x)")  # whole DataFrame
    """
    scope = capture_scope(*kwargs.values())
    return Verb(lambda data: _summarize_impl(data, scope, **kwargs), "summarize", (), kwargs)


# Alias (dplyr spelling)
summarise = summarize


@verb
def ungroup(df: Any) -> DataFrame:
    """
    Remove grouping.

    Examples
    --------
    >>> df >> group_by("g") >> ungroup()
    """
    if isinstance(df, GroupBy):
        return df.ungroup()
    if isinstance(df, DataFrame):
        return df
    return DataFrame(df)


# =============================================================================
# Conditional Functions
# =============================================================================


def _condition_mask(data: pd.DataFrame, condition: Any, scope: Scope) -> Any:
    if isinstance(condition, str):
        return row_mask(data, condition, scope)
    if callable(condition):
        return np.asarray(_unwrap(condition(DataFrame(data))), dtype=bool)
    raise PipeFrameTypeError(
        f"Condition must be a string expression or callable, got {type(condition).__name__}"
    )


def if_else(condition: str | Callable[..., Any], true_value: Any, false_value: Any) -> Verb:
    """
    Vectorised if/else for use inside :func:`define`.

    Examples
    --------
    >>> df >> define(status=if_else("value > 0", "positive", "negative"))
    """
    scope = capture_scope(condition)

    def apply_if_else(df: Any) -> pd.Series:
        data = _frame(df, "if_else")
        mask = _condition_mask(data, condition, scope)
        return pd.Series(
            np.where(mask, _unwrap(true_value), _unwrap(false_value)), index=data.index
        )

    return Verb(apply_if_else, "if_else", (condition, true_value, false_value))


def case_when(*conditions: tuple[str | Callable[..., Any], Any], default: Any = None) -> Verb:
    """
    Multi-branch conditional for use inside :func:`define`.

    The first matching condition wins; ``default`` is used when none match.

    Examples
    --------
    >>> df >> define(
    ...     grade=case_when(
    ...         ("score >= 90", "A"),
    ...         ("score >= 80", "B"),
    ...         ("score >= 70", "C"),
    ...         default="F",
    ...     )
    ... )
    """
    for pair in conditions:
        if not (isinstance(pair, tuple) and len(pair) == 2):
            raise PipeFrameTypeError(
                f"case_when() takes (condition, value) pairs, got {type(pair).__name__}"
            )
    scope = capture_scope(*(condition for condition, _ in conditions))

    def apply_case_when(df: Any) -> pd.Series:
        data = _frame(df, "case_when")
        masks = [_condition_mask(data, condition, scope) for condition, _ in conditions]
        choices = [_unwrap(value) for _, value in conditions]
        return pd.Series(np.select(masks, choices, default=default), index=data.index)

    kwargs = {"default": default} if default is not None else {}
    return Verb(apply_case_when, "case_when", conditions, kwargs)


# =============================================================================
# Selection Helpers
# =============================================================================


def starts_with(prefix: str) -> Callable[[Any], bool]:
    """Select columns that start with a prefix."""
    return lambda col: str(col).startswith(prefix)


def ends_with(suffix: str) -> Callable[[Any], bool]:
    """Select columns that end with a suffix."""
    return lambda col: str(col).endswith(suffix)


def contains(substring: str) -> Callable[[Any], bool]:
    """Select columns that contain a substring."""
    return lambda col: substring in str(col)


def matches(pattern: str) -> Callable[[Any], bool]:
    """Select columns that match a regex pattern."""
    compiled = re.compile(pattern)
    return lambda col: compiled.match(str(col)) is not None


def one_of(*cols: str) -> Callable[[Any], bool]:
    """Select columns that are in the list."""
    cols_set = set(cols)
    return lambda col: col in cols_set


def desc(col: str) -> tuple[str, str]:
    """Helper for descending order in arrange."""
    return ("desc", col)
