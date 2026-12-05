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
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..core import functions
from ..core.dataframe import DataFrame
from ..core.expressions import (
    ParsedExpression,
    as_mask,
    capture_scope,
    evaluate,
    evaluate_node,
    group_codes,
    parse,
    per_group,
    row_mask,
)
from ..core.verb import Verb, is_data, verb
from ..exceptions import (
    PipeFrameColumnError,
    PipeFrameError,
    PipeFrameExpressionError,
    PipeFrameTypeError,
    PipeFrameValueError,
)
from ._common import _check_columns, _frame, _grouped_by, _unwrap
from .columns import (  # the selection helpers used to live here; keep them importable
    Across,
    Excluded,
    Selector,
    contains,  # noqa: F401
    ends_with,  # noqa: F401
    matches,  # noqa: F401
    one_of,  # noqa: F401
    starts_with,  # noqa: F401
)
from .groupby import GroupBy

Scope = Mapping[str, Any]

# =============================================================================
# Column Operations
# =============================================================================


def _grouping(grouped: GroupBy) -> tuple[pd.DataFrame, np.ndarray]:
    """The rows behind ``grouped`` and the group number of every row."""
    return grouped._df._data, group_codes(grouped._grouped)


def _each_group(
    data: pd.DataFrame, codes: np.ndarray, func: Callable[[DataFrame], Any], what: str
) -> pd.Series:
    """Call ``func`` on every group (as a DataFrame) and combine the per-row results."""
    rows = data.reset_index(drop=True)
    result = per_group(rows, codes, lambda group: _unwrap(func(DataFrame(group))), what)
    return result.set_axis(data.index)


def _column_specs(
    items: tuple[Any, ...], kwargs: Mapping[str, Any], data: pd.DataFrame, exclude: Any, verb: str
) -> list[tuple[Hashable, Any]]:
    """``across()`` items expanded against ``data``, followed by the keyword arguments."""
    _check_items(items, verb)
    specs = [spec for item in items for spec in item.expand(data, exclude)]
    specs.extend(kwargs.items())
    return specs


def _check_items(items: tuple[Any, ...], verb: str) -> None:
    for item in items:
        if not isinstance(item, Across) or item.mode != "across":
            raise PipeFrameTypeError(
                f"{verb}() takes name=expression pairs; positional arguments must be "
                f"across(...), got {type(item).__name__}"
            )


def _templates(items: tuple[Any, ...]) -> tuple[str, ...]:
    return tuple(template for item in items for template in item.templates)


def _define_impl(df: Any, scope: Scope | None = None, /, *items: Any, **kwargs: Any) -> Any:
    """Create or modify columns. Use :func:`define` in pipelines."""
    if isinstance(df, GroupBy):
        return _define_grouped(df, scope, items, kwargs)
    result = _frame(df, "define").copy()

    for col_name, expr in _column_specs(items, kwargs, result, (), "define"):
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


def _define_grouped(
    grouped: GroupBy, scope: Scope | None, items: tuple[Any, ...], kwargs: dict[str, Any]
) -> GroupBy:
    """``define`` within groups: aggregates and window functions see one group at a time."""
    data, codes = _grouping(grouped)
    result = data.copy()
    specs = _column_specs(items, kwargs, result, grouped.group_columns, "define")
    for col_name, expr in specs:
        if isinstance(expr, str):
            value = evaluate(result, expr, scope, groups=codes)
        elif isinstance(expr, Verb) and expr._grouped is not None:
            value = expr._grouped(result, codes)
        elif callable(expr):
            value = _each_group(result, codes, expr, f"callable for '{col_name}'")
        else:
            value = expr
        result[col_name] = _unwrap(value)
    return grouped._with_data(DataFrame(result))


def define(*across_items: Across, by: Any = None, **kwargs: Any) -> Verb:
    """
    Create or modify columns.

    Parameters
    ----------
    *across_items : across(...)
        The same expression applied to several columns (see :func:`across`).
        They are evaluated before the keyword arguments.
    **kwargs
        ``new_column=value`` pairs. A value can be a string expression, a
        callable receiving the DataFrame, or a constant / array-like.
        Columns are created in order, so later expressions can use earlier ones.
    by : str or list of str, optional
        Group by these columns for this verb only and return ungrouped data:
        ``define(share="sales / sum(sales)", by="store")`` is
        ``group_by("store") >> define(...) >> ungroup()``. (``by`` cannot be a
        new column's name; use :func:`rename` afterwards.)

    Returns
    -------
    Verb
        Verb that adds the columns when applied to a DataFrame.

    Notes
    -----
    Expressions can use aggregates (``mean(x)``, ``n()``...), whose value is
    repeated on every row, and window functions (``lag(x)``, ``cumsum(x)``,
    ``row_number()``, ``min_rank(x)``, ``rolling_mean(x, 3)``...).

    On grouped data (after :func:`group_by`) both work within each group, and
    the result stays grouped. Callables then receive one group at a time.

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
    >>> df >> define(size='"big" if value > 100 else "small"')
    >>> df >> define(across(["price", "tax"], "round(_, 2)"))
    >>> (
    ...     df
    ...     >> group_by("store")
    ...     >> define(
    ...         share="sales / sum(sales)",
    ...         previous="lag(sales)",
    ...         rank="min_rank(desc(sales))",
    ...     )
    ... )
    """
    _check_items(across_items, "define")
    scope = capture_scope(*kwargs.values(), _templates(across_items))
    step = Verb(
        lambda df: _define_impl(df, scope, *across_items, **kwargs),
        "define",
        across_items,
        kwargs,
        meta={"op": "define", "items": across_items, "kwargs": kwargs, "scope": scope},
    )
    return _grouped_by(step, by)


# Alias
mutate = define


def _is_rule(item: Any, data: pd.DataFrame) -> bool:
    """Whether a list item is a selector or a range rather than a plain column name."""
    if isinstance(item, str):
        return ":" in item and item not in data.columns
    return isinstance(item, Selector | list | tuple) or callable(item)


def _select_impl(df: Any, *args: Any) -> Any:
    """Select columns by name, range or predicate. Use :func:`select` in pipelines."""
    if isinstance(df, GroupBy):  # grouping columns are always kept, like dplyr
        chosen = _select_impl(df._df, *args)
        keep = [col for col in df.group_columns if col not in chosen.columns]
        return df._with_data(DataFrame(df._df._data[keep + list(chosen.columns)]))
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
        if isinstance(selector, Selector):
            return selector.columns(data)
        if isinstance(selector, list | tuple):
            if any(_is_rule(item, data) for item in selector):
                return [col for item in selector for col in resolve(item)]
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
        elif isinstance(arg, Excluded):
            exclude.update(arg.selector.columns(data))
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
    *args : str, list, or selector
        Column names, ``'first:last'`` ranges, selection helpers such as
        :func:`starts_with` or :func:`of_type`, or ``'-name'`` /
        ``-starts_with('tmp')`` to leave columns out.

    Examples
    --------
    >>> df >> select("name", "age")
    >>> df >> select("col1:col5")  # range
    >>> df >> select(starts_with("date"))
    >>> df >> select("-password")  # everything except password
    >>> df >> select(of_type("number"), -starts_with("tmp_"))
    """
    return Verb(
        lambda df: _select_impl(df, *args), "select", args, meta={"op": "select", "args": args}
    )


# =============================================================================
# Row Operations
# =============================================================================


def _filter_impl(df: Any, scope: Scope | None, conditions: tuple[Any, ...]) -> Any:
    if not conditions:
        raise PipeFrameValueError("filter() needs at least one condition")
    if isinstance(df, GroupBy):
        data, codes = _grouping(df)
    else:
        data, codes = _frame(df, "filter"), None

    mask: Any = np.ones(len(data), dtype=bool)
    for condition in conditions:
        mask = mask & _condition_mask(data, condition, scope or {}, codes)
    if isinstance(df, GroupBy):
        return df._with_data(DataFrame(data.loc[mask]))
    return DataFrame(data.loc[mask])


def filter_rows(df: DataFrame | pd.DataFrame, *conditions: str | Callable[..., Any]) -> DataFrame:
    """
    Filter rows of ``df`` immediately (non-pipe form of :func:`filter`).

    Examples
    --------
    >>> filter_rows(df, "age > 30")
    """
    return _filter_impl(df, capture_scope(*_condition_sources(conditions)), conditions)


def filter(*conditions: str | Callable[..., Any], by: Any = None) -> Verb:
    """
    Keep rows where every condition is true.

    Parameters
    ----------
    *conditions : str or callable
        Boolean expressions (combined with AND) or callables returning a
        boolean Series. Use ``@name`` to reference Python variables.
    by : str or list of str, optional
        Evaluate the conditions per group of these columns and return ungrouped
        data: ``filter("salary == max(salary)", by="dept")``.

    Notes
    -----
    On grouped data, aggregates and window functions work within each group
    (``filter("salary == max(salary)")`` keeps the top earner of every
    group) and the result stays grouped.

    Examples
    --------
    >>> df >> filter("age > 30")
    >>> df >> filter("age > 30", "salary > 50000")  # AND
    >>> df >> filter("(age > 30) | (dept == 'IT')")
    >>> min_age = 30
    >>> df >> filter("age > @min_age")
    >>> df >> filter("salary == max(salary)", by="dept")  # top earner of each department
    """
    scope = capture_scope(*_condition_sources(conditions))
    meta = {"op": "filter", "conditions": conditions, "scope": scope}
    step = Verb(lambda df: _filter_impl(df, scope, conditions), "filter", conditions, meta=meta)
    return _grouped_by(step, by)


#: Alias of :func:`filter` (reads well for SQL users).
def where(*conditions: str | Callable[..., Any], by: Any = None) -> Verb:
    """Alias of :func:`filter`."""
    scope = capture_scope(*_condition_sources(conditions))
    meta = {"op": "filter", "conditions": conditions, "scope": scope}
    step = Verb(lambda df: _filter_impl(df, scope, conditions), "where", conditions, meta=meta)
    return _grouped_by(step, by)


def _arrange_impl(df: Any, *columns: Any, **kwargs: Any) -> Any:
    """Sort rows. Use :func:`arrange` in pipelines."""
    if isinstance(df, GroupBy):  # sorts all rows (optionally by group first), keeps groups
        by_group = kwargs.pop("by_group", False)
        keys = tuple(df.group_columns) if by_group else ()
        return df._with_data(_arrange_impl(df._df, *keys, *columns, **kwargs))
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
        ``na_position``: 'first' or 'last' (default). ``by_group=True`` sorts
        grouped data by the grouping columns first.

    Examples
    --------
    >>> df >> arrange("age")
    >>> df >> arrange("-salary", "name")
    >>> df >> arrange(desc("score"), "id")
    """
    return Verb(
        lambda df: _arrange_impl(df, *columns, **kwargs),
        "arrange",
        columns,
        kwargs,
        meta={"op": "arrange", "columns": columns, "kwargs": kwargs},
    )


#: Alias of :func:`arrange`.
order_by = arrange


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
    return Verb(lambda df: df.head(n), "head", (n,), meta={"op": "rows", "end": "head", "n": n})


def tail(n: int = 5) -> Verb:
    """Last ``n`` rows (per group when applied to grouped data)."""
    return Verb(lambda df: df.tail(n), "tail", (n,), meta={"op": "rows", "end": "tail", "n": n})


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
    return Verb(
        lambda df: _distinct_impl(df, *columns, **kwargs),
        "distinct",
        columns,
        kwargs,
        meta={"op": "distinct", "columns": columns, "kwargs": kwargs},
    )


# =============================================================================
# Renaming
# =============================================================================


def _rename_impl(
    df: DataFrame | pd.DataFrame, mapping: Mapping[Hashable, Hashable] | None = None, **kwargs: Any
) -> DataFrame:
    """Rename columns. Use :func:`rename` in pipelines."""
    data = _frame(df, "rename")
    renames: dict[Hashable, Hashable] = dict(mapping or {})
    renames.update({old: new for new, old in kwargs.items()})
    _check_columns(data, list(renames))
    return DataFrame(data.rename(columns=renames))


def rename(mapping: Mapping[Hashable, Hashable] | None = None, /, **kwargs: Any) -> Verb:
    """
    Rename columns.

    Parameters
    ----------
    mapping : dict, optional
        ``{old_name: new_name}``, as in :meth:`pandas.DataFrame.rename`.
    **kwargs
        ``new_name='old_name'`` pairs, as in dplyr.

    Examples
    --------
    >>> df >> rename(customer_id="cid", customer_name="name")  # new='old'
    >>> df >> rename({"cid": "customer_id"})  # {old: new}
    """
    if mapping is not None and not isinstance(mapping, Mapping):
        raise PipeFrameTypeError(
            f"rename() takes a {{old: new}} dict and/or new='old' pairs, "
            f"got {type(mapping).__name__}"
        )
    args = () if mapping is None else (dict(mapping),)
    return Verb(lambda df: _rename_impl(df, mapping, **kwargs), "rename", args, kwargs)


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
    return Verb(
        lambda df: _group_by_impl(df, *columns),
        "group_by",
        columns,
        meta={"op": "group_by", "columns": columns},
    )


# Aggregation functions understood inside summarize() expressions:
# ``mean(x)`` and, pandas-style, ``x.mean()``.
_AGG_FUNCTIONS = frozenset(functions.AGGREGATES)
_AGG_METHODS = frozenset(
    {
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
        "nunique",
        "any",
        "all",
        "skew",
        "quantile",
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
    groups: np.ndarray | None = None
    aggregations: dict[str, _Aggregation] = field(default_factory=dict)
    outputs: list[tuple[Hashable, str, Any]] = field(default_factory=list)
    temp_columns: int = 0

    def add_temp_column(self, values: Any) -> str:
        if self.temp_columns == 0:
            self.frame = self.frame.copy()
        name = f"{_TMP_PREFIX}{self.temp_columns}"
        self.temp_columns += 1
        self.frame[name] = _unwrap(values)
        return name


def _is_aggregation(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    if isinstance(node.func, ast.Name):
        return node.func.id in _AGG_FUNCTIONS
    # x.mean(), (price * qty).sum() - but not np.mean(...) or x.str.count("a")
    return (
        isinstance(node.func, ast.Attribute)
        and node.func.attr in _AGG_METHODS
        and not (isinstance(node.func.value, ast.Name) and node.func.value.id in ("np", "pd"))
        and not (
            isinstance(node.func.value, ast.Attribute) and node.func.value.attr in ("str", "dt")
        )
    )


def _plan_aggregation(
    node: ast.Call, plan: _SummaryPlan, parsed: ParsedExpression, scope: Scope
) -> str:
    """Register the aggregation called by ``node`` and return its result column."""
    target: ast.expr | None
    if isinstance(node.func, ast.Attribute):  # method form: x.mean(...)
        called, target, extra = node.func.attr, node.func.value, node.args
    else:
        called = node.func.id if isinstance(node.func, ast.Name) else ""
        target, extra = (node.args[0], node.args[1:]) if node.args else (None, [])
    func = functions.AGGREGATES[called]
    if func == "count" and target is None:
        func = "size"  # count() == n(): rows per group

    column: Hashable | None = None
    if func != "size":
        if target is None:
            raise PipeFrameExpressionError(
                parsed.text, f"{called}() needs a column, e.g. {called}(x)"
            )
        if any(_is_aggregation(sub) for sub in ast.walk(target)):
            raise PipeFrameExpressionError(parsed.text, "nested aggregations are not supported")
        if isinstance(target, ast.Name) and target.id in plan.frame.columns:
            column = target.id
        elif isinstance(target, ast.Name) and target.id.startswith("_pf_col"):
            column = parsed.backtick_columns[int(target.id.removeprefix("_pf_col"))]
            if column not in plan.frame.columns:
                raise PipeFrameColumnError(column, list(plan.frame.columns))
        else:
            values = evaluate_node(plan.frame, target, parsed, scope, plan.groups)
            column = plan.add_temp_column(values)

    try:
        args = tuple(ast.literal_eval(arg) for arg in extra)
        kwargs = {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords if kw.arg}
    except ValueError:
        raise PipeFrameExpressionError(
            parsed.text, f"extra arguments of {called}() must be constants"
        ) from None

    name = f"{_AGG_PREFIX}{len(plan.aggregations)}"
    plan.aggregations[name] = _Aggregation(func, column, args, kwargs)
    return name


def _plan_output(name: Hashable, spec: Any, plan: _SummaryPlan, scope: Scope) -> None:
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


def _summarize_impl(
    grouped_df: Any, scope: Scope | None = None, /, *items: Any, **kwargs: Any
) -> DataFrame:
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

    groups = None if by is None else group_codes(source.groupby(by, **options))
    plan = _SummaryPlan(source, groups)
    for name, spec in _column_specs(items, kwargs, source, by or (), "summarize"):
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


def summarize(*across_items: Across, by: Any = None, **kwargs: Any) -> Verb:
    """
    Reduce groups (or the whole DataFrame) to summary rows.

    Parameters
    ----------
    *across_items : across(...)
        The same aggregation applied to several columns, e.g.
        ``across(of_type("number"), "mean(_)")`` (see :func:`across`).
    **kwargs
        ``name='expression'`` pairs. Expressions combine aggregation functions
        - ``n()``/``count()`` (rows), ``count(x)`` (non-null values), ``sum``,
        ``mean``, ``median``, ``min``, ``max``, ``std``, ``var``, ``sem``,
        ``prod``, ``first``, ``last``, ``nunique``/``n_distinct``, ``any``,
        ``all``, ``skew``, ``quantile(x, q)`` - with arithmetic. A callable
        receives each group as a DataFrame and returns a scalar.
    by : str or list of str, optional
        Summarize per group of these columns, without a separate
        :func:`group_by`: ``summarize(avg="mean(salary)", by="dept")``.

    Examples
    --------
    >>> df >> group_by("dept") >> summarize(avg="mean(salary)", n="n()")
    >>> df >> summarize(avg="mean(salary)", n="n()", by="dept")  # the same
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
    >>> df >> group_by("dept") >> summarize(across(["salary", "age"], "mean(_)"))
    """
    _check_items(across_items, "summarize")
    scope = capture_scope(*kwargs.values(), _templates(across_items))
    step = Verb(
        lambda data: _summarize_impl(data, scope, *across_items, **kwargs),
        "summarize",
        across_items,
        kwargs,
        meta={"op": "summarize", "items": across_items, "kwargs": kwargs, "scope": scope},
    )
    return _grouped_by(step, by)


# Alias (dplyr spelling)
summarise = summarize


def _ungroup_impl(df: Any) -> DataFrame:
    if isinstance(df, GroupBy):
        return df.ungroup()
    if isinstance(df, DataFrame):
        return df
    return DataFrame(df)


def ungroup(*args: Any, **kwargs: Any) -> Any:
    """
    Remove grouping.

    Examples
    --------
    >>> df >> group_by("g") >> ungroup()
    >>> ungroup(grouped)  # eager form
    """
    if args and is_data(args[0]):
        return _ungroup_impl(*args, **kwargs)
    if args or kwargs:
        raise PipeFrameTypeError("ungroup() takes no arguments in a pipeline: use ungroup()")
    return Verb(_ungroup_impl, "ungroup", meta={"op": "ungroup"})


# =============================================================================
# Conditional Functions
# =============================================================================


def _condition_sources(conditions: tuple[Any, ...]) -> tuple[Any, ...]:
    """The strings in ``conditions`` (including those inside if_any / if_all)."""
    return tuple(
        condition.templates if isinstance(condition, Across) else condition
        for condition in conditions
    )


def _condition_mask(
    data: pd.DataFrame, condition: Any, scope: Scope, groups: np.ndarray | None = None
) -> np.ndarray:
    """Boolean array for a string or callable condition (per group when ``groups``)."""
    if isinstance(condition, Across):
        if condition.mode == "across":
            raise PipeFrameTypeError(
                "across() makes columns; use if_any() or if_all() for conditions"
            )
        condition = condition.condition(data)
    if isinstance(condition, str):
        return row_mask(data, condition, scope, groups)
    if callable(condition):
        what = getattr(condition, "__name__", "condition")
        if groups is None:
            result = _unwrap(condition(DataFrame(data)))
        else:
            result = _each_group(data, groups, condition, what)
        return as_mask(result, data, what)
    raise PipeFrameTypeError(
        "Condition must be a string expression or a callable",
        expected_type=str,
        got_type=type(condition),
    )


def if_else(condition: str | Callable[..., Any], true_value: Any, false_value: Any) -> Verb:
    """
    Vectorised if/else for use inside :func:`define`.

    Examples
    --------
    >>> df >> define(status=if_else("value > 0", "positive", "negative"))
    """
    scope = capture_scope(*_condition_sources((condition,)))

    def compute(data: pd.DataFrame, groups: np.ndarray | None = None) -> pd.Series:
        mask = _condition_mask(data, condition, scope, groups)
        return pd.Series(
            np.where(mask, _unwrap(true_value), _unwrap(false_value)), index=data.index
        )

    return Verb(
        lambda df: compute(_frame(df, "if_else")),
        "if_else",
        (condition, true_value, false_value),
        grouped=compute,
    )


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
    scope = capture_scope(*_condition_sources(tuple(condition for condition, _ in conditions)))

    def compute(data: pd.DataFrame, groups: np.ndarray | None = None) -> pd.Series:
        masks = [_condition_mask(data, condition, scope, groups) for condition, _ in conditions]
        choices = [_unwrap(value) for _, value in conditions]
        return pd.Series(np.select(masks, choices, default=default), index=data.index)

    kwargs = {"default": default} if default is not None else {}
    return Verb(
        lambda df: compute(_frame(df, "case_when")),
        "case_when",
        conditions,
        kwargs,
        grouped=compute,
    )


# =============================================================================
# Selection Helpers
# =============================================================================


def desc(col: str) -> tuple[str, str]:
    """Helper for descending order in arrange."""
    return ("desc", col)
