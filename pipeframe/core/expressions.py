"""
Validated evaluation of expression strings.

Every string expression given to a verb (``filter``, ``define``, ``if_else``,
``case_when``, ``summarize``) goes through this module before pandas or Python
evaluates it:

1. The expression is parsed into a Python AST (backtick-quoted column names and
   ``@variable`` references are supported, exactly like :meth:`pandas.DataFrame.query`).
2. The AST is checked against an allow-list of node types: no lambdas,
   comprehensions, assignments or ``__dunder__`` access.
3. Every attribute name is checked: private names, file I/O (``read_*``,
   ``to_csv``, ``load``, ...), code execution (``eval``, ``query``) and
   frame-introspection attributes are rejected.
4. ``@variable`` references are resolved from the scope where the verb was
   *created*, and only plain data values (numbers, strings, dates, lists,
   arrays, Series...) are accepted: modules, functions and classes are not.
5. Expressions that use ``np.`` / ``pd.`` run with ``__builtins__`` removed, and
   ``np`` / ``pd`` replaced by proxies that refuse submodules and I/O helpers.

This is defense in depth that makes accidental or casual code injection fail
loudly. Python cannot be sandboxed completely, so do not evaluate expressions
from untrusted users without additional isolation.
"""

from __future__ import annotations

import ast
import builtins
import copy
import datetime as _dt
import decimal
import difflib
import fractions
import functools
import io
import operator
import re
import sys
import tokenize
import types
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..exceptions import PipeFrameError, PipeFrameExpressionError
from . import functions

# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

_ALLOWED_NODES: tuple[type[ast.AST], ...] = (
    ast.Expression,
    ast.BoolOp,
    ast.BinOp,
    ast.UnaryOp,
    ast.Compare,
    ast.IfExp,
    ast.Call,
    ast.keyword,
    ast.Attribute,
    ast.Subscript,
    ast.Slice,
    ast.Name,
    ast.Constant,
    ast.Tuple,
    ast.List,
    ast.Set,
    ast.Dict,
    ast.expr_context,
    ast.boolop,
    ast.operator,
    ast.unaryop,
    ast.cmpop,
)

# Bare names that must never be called, even if a column happened to share the name.
_BLOCKED_NAMES = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "input",
        "breakpoint",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "dir",
        "help",
        "memoryview",
    }
)

# ``to_*`` attributes are allowed only when they convert values in memory.
_SAFE_TO_ATTRS = frozenset(
    {
        "to_numpy",
        "to_list",
        "to_dict",
        "to_frame",
        "to_series",
        "to_flat_index",
        "to_datetime",
        "to_numeric",
        "to_timedelta",
        "to_period",
        "to_timestamp",
        "to_pydatetime",
        "to_pytimedelta",
        "to_offset",
    }
)

# Attributes that read or write files, run code, mutate global state or
# expose interpreter internals (frames, code objects).
_BLOCKED_ATTRS = frozenset(
    {
        # code execution / nested unvalidated expressions
        "eval",
        "query",
        "pipe",
        # file and pickle I/O
        "load",
        "loads",
        "loadtxt",
        "genfromtxt",
        "fromfile",
        "fromregex",
        "tofile",
        "save",
        "savez",
        "savez_compressed",
        "savetxt",
        "savefig",
        "dump",
        "dumps",
        "memmap",
        "open_memmap",
        "DataSource",
        "ExcelFile",
        "ExcelWriter",
        "HDFStore",
        "ctypes",
        "ctypeslib",
        "f2py",
        # plotting/styling objects whose methods write files
        "plot",
        "hist",
        "boxplot",
        "style",
        # global configuration
        "set_option",
        "reset_option",
        "option_context",
        "options",
        "set_eng_float_format",
        # interpreter internals
        "gi_frame",
        "gi_code",
        "cr_frame",
        "ag_frame",
        "f_back",
        "f_globals",
        "f_locals",
        "f_builtins",
        "f_code",
        "tb_frame",
        "tb_next",
        "mro",
    }
)

_ALLOWED_SUBMODULES: dict[str, frozenset[str]] = {
    "numpy": frozenset({"random", "linalg", "fft", "char", "strings", "emath", "ma"}),
    "pandas": frozenset({"offsets"}),
}

_SAFE_SCALAR_TYPES: tuple[type, ...] = (
    str,
    bytes,
    int,
    float,
    complex,
    bool,
    type(None),
    decimal.Decimal,
    fractions.Fraction,
    _dt.date,
    _dt.time,
    _dt.timedelta,
    np.generic,
    pd.Timestamp,
    pd.Timedelta,
    pd.Period,
    pd.Interval,
    type(pd.NaT),
    type(pd.NA),
)

_SAFE_ARRAY_TYPES: tuple[type, ...] = (
    np.ndarray,
    pd.Series,
    pd.Index,
    pd.api.extensions.ExtensionArray,
)

_SAFE_TYPES = _SAFE_SCALAR_TYPES + _SAFE_ARRAY_TYPES

_COLUMN_PREFIX = "_pf_col"
_VAR_PREFIX = "_pf_var_"
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")


class _BlockedError(Exception):
    """Internal signal raised by the module proxies."""


def _check_attribute(name: str) -> None:
    if name.startswith("_"):
        raise _BlockedError(f"access to private attribute '{name}' is not allowed")
    if name in _BLOCKED_ATTRS or name.startswith("read_"):
        raise _BlockedError(f"attribute '{name}' is not allowed in expressions")
    if name.startswith("to_") and name not in _SAFE_TO_ATTRS:
        raise _BlockedError(f"attribute '{name}' is not allowed in expressions")


class _SafeModule:
    """Read-only view of numpy/pandas that refuses submodules and I/O helpers."""

    __slots__ = ("_module", "_submodules")

    def __init__(self, module: types.ModuleType, submodules: frozenset[str] = frozenset()):
        self._module = module
        self._submodules = submodules

    def __getattr__(self, name: str) -> Any:
        _check_attribute(name)
        value = getattr(self._module, name)
        if isinstance(value, types.ModuleType):
            if name in self._submodules:
                return _SafeModule(value)
            raise _BlockedError(f"module '{self._module.__name__}.{name}' is not available")
        return value

    def __repr__(self) -> str:
        return f"<restricted module {self._module.__name__!r}>"


_SAFE_NP = _SafeModule(np, _ALLOWED_SUBMODULES["numpy"])
_SAFE_PD = _SafeModule(pd, _ALLOWED_SUBMODULES["pandas"])


# ---------------------------------------------------------------------------
# Scope capture: ``@variable`` references
# ---------------------------------------------------------------------------


def find_variables(expressions: Iterable[Any]) -> set[str]:
    """Return the names referenced as ``@name`` in any string of ``expressions``."""
    names: set[str] = set()
    for expr in expressions:
        if isinstance(expr, str):
            names.update(_preprocess(expr)[1])
        elif isinstance(expr, tuple | list):
            names.update(find_variables(expr))
    return names


def capture_scope(*expressions: Any, depth: int = 2) -> dict[str, Any]:
    """
    Snapshot the values of ``@name`` references from the caller's scope.

    ``depth=2`` means "the scope that called the function calling this one",
    i.e. user code that called ``filter(...)``. Only referenced names are kept,
    so no frame (and nothing else from the caller) is retained.
    """
    names = find_variables(expressions)
    if not names:
        return {}
    frame = sys._getframe(depth)
    try:
        scope: dict[str, Any] = {}
        for name in names:
            if name in frame.f_locals:
                scope[name] = frame.f_locals[name]
            elif name in frame.f_globals:
                scope[name] = frame.f_globals[name]
        return scope
    finally:
        del frame


def _is_safe_value(value: Any, depth: int = 0) -> bool:
    if isinstance(value, _SAFE_TYPES):
        return True
    if depth >= 3:
        return False
    if isinstance(value, list | tuple | set | frozenset):
        return all(_is_safe_value(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return all(
            _is_safe_value(k, depth + 1) and _is_safe_value(v, depth + 1) for k, v in value.items()
        )
    return False


def _resolve_variables(expr: str, names: Iterable[str], scope: Mapping[str, Any]) -> dict[str, Any]:
    resolved: dict[str, Any] = {}
    for name in names:
        if name not in scope:
            raise PipeFrameExpressionError(
                expr, f"'@{name}' is not defined in the scope where the verb was created"
            )
        value = getattr(scope[name], "_data", scope[name])  # unwrap PipeFrame Series
        if not _is_safe_value(value):
            raise PipeFrameExpressionError(
                expr,
                f"'@{name}' must refer to a data value (number, string, date, list, array, "
                f"Series...), not {type(value).__name__}",
            )
        resolved[name] = value
    return resolved


# ---------------------------------------------------------------------------
# Parsing & validation
# ---------------------------------------------------------------------------


def _preprocess(expr: str) -> tuple[str, list[str], list[str]]:
    """
    Rewrite pandas-only syntax into plain Python, outside of string literals.

    Returns ``(source, variable_names, backtick_columns)`` where backtick
    columns become ``_pf_col<i>`` and ``@name`` becomes ``_pf_var_name``.
    """
    out: list[str] = []
    variables: list[str] = []
    columns: list[str] = []
    i, n = 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch in "'\"":
            quote = expr[i : i + 3] if expr[i : i + 3] in ('"""', "'''") else ch
            end = i + len(quote)
            while end < n and expr[end : end + len(quote)] != quote:
                end += 2 if expr[end] == "\\" else 1
            end = min(end + len(quote), n)
            out.append(expr[i:end])
            i = end
        elif ch == "`":
            end = expr.find("`", i + 1)
            if end == -1:
                raise PipeFrameExpressionError(expr, "unterminated backtick-quoted column name")
            name = expr[i + 1 : end]
            if name not in columns:
                columns.append(name)
            out.append(f"{_COLUMN_PREFIX}{columns.index(name)}")
            i = end + 1
        elif ch == "@":
            match = _IDENTIFIER.match(expr, i + 1)
            if not match:
                raise PipeFrameExpressionError(expr, "'@' must be followed by a variable name")
            if match.group() not in variables:
                variables.append(match.group())
            out.append(_VAR_PREFIX + match.group())
            i = match.end()
        else:
            out.append(ch)
            i += 1
    return "".join(out), variables, columns


# A standalone ``_``: not part of a longer name, an attribute (``x._``), a
# variable (``@_``) or a number (``1_000``).
_PLACEHOLDER = re.compile(r"(?<![\w.@])_(?![\w])")
_QUOTE = re.compile(r"['\"`]")


def fill_placeholder(template: str, column: Any) -> str:
    """
    Replace the placeholder ``_`` in ``template`` with a reference to ``column``.

    Used by :func:`~pipeframe.across`: ``'round(_, 2)'`` with column
    ``'unit price'`` becomes ``'round(`unit price`, 2)'``. String literals and
    backtick-quoted names are left alone.
    """
    if not isinstance(column, str):
        raise PipeFrameExpressionError(
            template, f"across() needs string column names, got {column!r}"
        )
    if "`" in column:
        raise PipeFrameExpressionError(
            template, f"column name {column!r} contains a backtick and cannot be referenced"
        )
    reference = f"`{column}`"
    out: list[str] = []
    i, n = 0, len(template)
    while i < n:
        ch = template[i]
        if ch in "'\"":
            quote = template[i : i + 3] if template[i : i + 3] in ('"""', "'''") else ch
            end = i + len(quote)
            while end < n and template[end : end + len(quote)] != quote:
                end += 2 if template[end] == "\\" else 1
            end = min(end + len(quote), n)
        elif ch == "`":
            close = template.find("`", i + 1)
            end = n if close == -1 else close + 1
        else:
            match = _QUOTE.search(template, i)
            end = match.start() if match else n
            out.append(_PLACEHOLDER.sub(lambda _: reference, template[i:end]))
            i = end
            continue
        out.append(template[i:end])
        i = end
    return "".join(out)


def _pandas_precedence(source: str) -> str:
    """
    Give ``&`` and ``|`` the precedence they have in pandas expressions.

    In Python ``a > 1 & b < 2`` means ``a > (1 & b) < 2``; pandas (and this
    module) read it as ``(a > 1) & (b < 2)``. Like :func:`pandas.eval`, the
    operators are rewritten to ``and`` / ``or`` (which bind more loosely than
    comparisons) and evaluated element-wise.
    """
    line_starts = [0]
    for line in source.splitlines(keepends=True):
        line_starts.append(line_starts[-1] + len(line))
    replacements = [
        (line_starts[token.start[0] - 1] + token.start[1], token.string)
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.OP and token.string in ("&", "|")
    ]
    for offset, symbol in reversed(replacements):
        keyword = " and " if symbol == "&" else " or "
        source = source[:offset] + keyword + source[offset + 1 :]
    return source


@dataclass(eq=False)
class ParsedExpression:
    """A validated expression, ready to be evaluated against a DataFrame."""

    text: str
    tree: ast.Expression
    variables: list[str]
    backtick_columns: list[str]
    names: set[str] = field(default_factory=set)
    _compiled: dict[int, tuple[types.CodeType, set[str], bool]] = field(
        default_factory=dict, repr=False
    )

    def compiled(self, node: ast.expr | ast.Expression) -> tuple[types.CodeType, set[str], bool]:
        """Return ``(code, names, vectorizable)`` for ``node`` (a part of :attr:`tree`)."""
        key = id(node)
        if key not in self._compiled:
            body = node.body if isinstance(node, ast.Expression) else node
            python = _PandasSemantics().visit(ast.Expression(body=copy.deepcopy(body)))
            code = compile(ast.fix_missing_locations(python), "<pipeframe expression>", "eval")
            names = {sub.id for sub in ast.walk(body) if isinstance(sub, ast.Name)}
            self._compiled[key] = (code, names, _vectorizable(body))
        return self._compiled[key]


def parse(expr: str) -> ParsedExpression:
    """Parse and validate ``expr``, raising :class:`PipeFrameExpressionError` if unsafe."""
    if not isinstance(expr, str):
        raise PipeFrameExpressionError(repr(expr), "expression must be a string")
    return _parse(expr)


@functools.lru_cache(maxsize=2048)
def _parse(expr: str) -> ParsedExpression:
    source, variables, columns = _preprocess(expr)
    try:
        # Parentheses allow expressions to span several lines.
        tree = ast.parse(f"(\n{_pandas_precedence(source.strip())}\n)", mode="eval")
    except (SyntaxError, tokenize.TokenError) as exc:
        message = exc.msg if isinstance(exc, SyntaxError) else exc.args[0]
        raise PipeFrameExpressionError(expr, f"invalid syntax ({message})") from None

    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise PipeFrameExpressionError(
                expr, f"{type(node).__name__} is not allowed in expressions"
            )
        if isinstance(node, ast.Name):
            if node.id.startswith("__"):
                raise PipeFrameExpressionError(expr, f"name '{node.id}' is not allowed")
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            try:
                _check_attribute(node.attr)
            except _BlockedError as exc:
                raise PipeFrameExpressionError(expr, str(exc)) from None
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _BLOCKED_NAMES
        ):
            raise PipeFrameExpressionError(expr, f"calling '{node.func.id}' is not allowed")
    return ParsedExpression(expr, tree, variables, columns, names)


# ---------------------------------------------------------------------------
# pandas expression semantics, in Python
# ---------------------------------------------------------------------------

_FUNCTION_PREFIX = "_pf_fn_"


def _pf_and(*values: Any) -> Any:
    return functools.reduce(operator.and_, values)


def _pf_or(*values: Any) -> Any:
    return functools.reduce(operator.or_, values)


def _pf_not(value: Any) -> Any:
    if isinstance(value, bool | np.bool_):
        return not value
    return ~value


def _pf_isin(left: Any, right: Any) -> Any:
    # Same rules as pandas.core.computation.ops._in
    try:
        return left.isin(right)
    except AttributeError:
        pass
    if pd.api.types.is_list_like(left):
        try:
            return right.isin(left)
        except AttributeError:
            pass
    return left in right


def _pf_not_in(left: Any, right: Any) -> Any:
    return _pf_not(_pf_isin(left, right))


_LIST_LITERALS = (list, tuple, set, frozenset)


def _pf_eq(left: Any, right: Any) -> Any:
    # pandas: comparing with a list means membership ('x == [1, 2]' is 'x in [1, 2]').
    if isinstance(right, _LIST_LITERALS) or isinstance(left, _LIST_LITERALS):
        return _pf_isin(left, right)
    return left == right


def _pf_ne(left: Any, right: Any) -> Any:
    if isinstance(right, _LIST_LITERALS) or isinstance(left, _LIST_LITERALS):
        return _pf_not_in(left, right)
    return left != right


def _pf_ifelse(condition: Any, true_value: Any, false_value: Any) -> Any:
    """``a if condition else b``, element-wise when ``condition`` is a column."""
    if isinstance(condition, bool | np.bool_):
        return true_value if condition else false_value
    if isinstance(condition, pd.Series):
        mask = condition.fillna(False).astype(bool).to_numpy()
        values = np.where(mask, _values(true_value), _values(false_value))
        return pd.Series(values, index=condition.index)
    return np.where(np.asarray(condition, dtype=bool), true_value, false_value)


def _values(value: Any) -> Any:
    return value.to_numpy() if isinstance(value, pd.Series | pd.Index) else value


_HELPERS: dict[str, Any] = {
    "_pf_and": _pf_and,
    "_pf_or": _pf_or,
    "_pf_not": _pf_not,
    "_pf_isin": _pf_isin,
    "_pf_not_in": _pf_not_in,
    "_pf_eq": _pf_eq,
    "_pf_ne": _pf_ne,
    "_pf_ifelse": _pf_ifelse,
}

_COMPARISON_HELPERS: dict[type[ast.cmpop], str] = {
    ast.In: "_pf_isin",
    ast.NotIn: "_pf_not_in",
    ast.Eq: "_pf_eq",
    ast.NotEq: "_pf_ne",
}


def _call(name: str, *args: ast.expr) -> ast.Call:
    return ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=list(args), keywords=[])


class _PandasSemantics(ast.NodeTransformer):
    """
    Rewrite a validated tree so Python evaluates it the way pandas would.

    ``and`` / ``or`` / ``not`` work element-wise, ``in`` and ``== [list]`` mean
    ``isin``, ``a < b < c`` means ``(a < b) & (b < c)``, ``x if cond else y``
    is element-wise, and function names refer to :mod:`.functions`.
    """

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
        self.generic_visit(node)
        helper = "_pf_and" if isinstance(node.op, ast.And) else "_pf_or"
        return ast.copy_location(_call(helper, *node.values), node)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.Not | ast.Invert):
            return ast.copy_location(_call("_pf_not", node.operand), node)
        return node

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        pairs: list[ast.expr] = []
        left = node.left
        for op, right in zip(node.ops, node.comparators, strict=True):
            helper = _COMPARISON_HELPERS.get(type(op))
            if helper:
                pairs.append(_call(helper, copy.deepcopy(left), copy.deepcopy(right)))
            else:
                pairs.append(
                    ast.Compare(
                        left=copy.deepcopy(left), ops=[op], comparators=[copy.deepcopy(right)]
                    )
                )
            left = right
        result = pairs[0] if len(pairs) == 1 else _call("_pf_and", *pairs)
        return ast.copy_location(result, node)

    def visit_IfExp(self, node: ast.IfExp) -> ast.AST:
        self.generic_visit(node)
        return ast.copy_location(_call("_pf_ifelse", node.test, node.body, node.orelse), node)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.func, ast.Name) and node.func.id in functions.FUNCTION_NAMES:
            node.func = ast.Name(id=_FUNCTION_PREFIX + node.func.id, ctx=ast.Load())
        return node


# ---------------------------------------------------------------------------
# Grouped evaluation: vectorised or one group at a time
# ---------------------------------------------------------------------------

# Calls and attributes that work row by row, so evaluating them on all groups
# at once gives the same result as evaluating each group separately.
_ACCESSORS = frozenset({"str", "dt", "cat"})
_ELEMENTWISE_METHODS = frozenset(
    {
        "abs",
        "astype",
        "between",
        "clip",
        "combine_first",
        "fillna",
        "isin",
        "isna",
        "isnull",
        "map",
        "mask",
        "notna",
        "notnull",
        "replace",
        "round",
        "where",
        "add",
        "sub",
        "mul",
        "div",
        "truediv",
        "floordiv",
        "mod",
        "pow",
        "eq",
        "ne",
        "lt",
        "le",
        "gt",
        "ge",
        "values",
        "array",
        "dtype",
    }
)
_ELEMENTWISE_NUMPY = frozenset(
    {"where", "select", "clip", "round", "around", "nan_to_num", "isnan", "isfinite", "isinf"}
)
_ELEMENTWISE_PANDAS = frozenset(
    {
        "to_datetime",
        "to_numeric",
        "to_timedelta",
        "isna",
        "isnull",
        "notna",
        "notnull",
        "Timestamp",
        "Timedelta",
        "Period",
        "NA",
        "NaT",
    }
)


def _vectorizable(node: ast.AST) -> bool:
    """
    True when ``node`` can be evaluated on all groups at once.

    PipeFrame's own aggregate and window functions are group-aware; anything
    else that looks across rows (``x.shift()``, ``x.mean()``, ``x.rank()``,
    indexing...) forces evaluation one group at a time.
    """
    for sub in ast.walk(node):
        if isinstance(sub, ast.Subscript) and not (
            isinstance(sub.value, ast.Attribute) and sub.value.attr in _ACCESSORS
        ):
            return False
        if not isinstance(sub, ast.Attribute):
            continue
        owner = sub.value
        if isinstance(owner, ast.Name) and owner.id in ("np", "pd"):
            if owner.id == "np":
                if not (
                    sub.attr in _ELEMENTWISE_NUMPY
                    or isinstance(getattr(np, sub.attr, None), np.ufunc)
                ):
                    return False
            elif sub.attr not in _ELEMENTWISE_PANDAS:
                return False
        elif isinstance(owner, ast.Attribute) and owner.attr in _ACCESSORS:
            if owner.attr == "str" and sub.attr == "cat":  # str.cat() joins all rows
                return False
        elif sub.attr not in _ACCESSORS and sub.attr not in _ELEMENTWISE_METHODS:
            return False
    return True


def group_codes(grouped: Any) -> np.ndarray:
    """Group number of every row of a pandas ``DataFrameGroupBy`` (NaN: no group)."""
    return grouped.ngroup().to_numpy(dtype=float)


def per_group(
    frame: pd.DataFrame, codes: np.ndarray, compute: Callable[[pd.DataFrame], Any], what: str
) -> pd.Series:
    """
    Call ``compute(rows_of_one_group)`` for every group and combine the results.

    ``frame`` must have a unique index. Each result must be a scalar or have
    one value per row of the group. Rows that belong to no group get NaN.
    """
    positions = pd.Series(codes).groupby(codes, sort=False).indices
    parts = []
    for rows in positions.values():
        group = frame.iloc[rows]
        parts.append(_one_per_row(compute(group), group.index, what))
    if not parts:
        return pd.Series(np.nan, index=frame.index, dtype=float)
    combined = pd.concat(parts) if len(parts) > 1 else parts[0]
    return combined.reindex(frame.index)


def _one_per_row(value: Any, index: pd.Index, what: str) -> pd.Series:
    value = (
        getattr(value, "_data", value) if type(value).__module__.startswith("pipeframe") else value
    )
    if isinstance(value, pd.Series):
        if len(value) != len(index):
            raise PipeFrameExpressionError(
                what, f"returned {len(value)} values for a group of {len(index)} rows"
            )
        return value.set_axis(index)
    if isinstance(value, np.ndarray | pd.api.extensions.ExtensionArray | pd.Index | list):
        if len(value) != len(index):
            raise PipeFrameExpressionError(
                what, f"returned {len(value)} values for a group of {len(index)} rows"
            )
        return pd.Series(value, index=index)
    return pd.Series([value] * len(index), index=index)


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _explain(expr: str, exc: Exception, frame: pd.DataFrame) -> PipeFrameExpressionError:
    reason = str(exc) or type(exc).__name__
    if isinstance(exc, NameError):
        match = re.search(r"'([^']+)'", reason)
        if match:
            missing = match.group(1).removeprefix(_VAR_PREFIX).removeprefix(_FUNCTION_PREFIX)
            reason = f"name '{missing}' is not defined"
            hints = difflib.get_close_matches(missing, [str(c) for c in frame.columns], n=1)
            if hints:
                reason += f". Did you mean '{hints[0]}'?"
            elif hasattr(builtins, missing):
                reason += " (Python built-ins are not available in expressions)"
    elif "truth value" in reason and "ambiguous" in reason:
        reason += ". A column was used where a single True/False value is needed"
    return PipeFrameExpressionError(expr, reason)


def _run(
    code: types.CodeType,
    names: set[str],
    frame: pd.DataFrame,
    ctx: functions.EvaluationContext,
    parsed: ParsedExpression,
    variables: Mapping[str, Any],
) -> Any:
    namespace: dict[str, Any] = {"__builtins__": {}, "np": _SAFE_NP, "pd": _SAFE_PD, **_HELPERS}
    for name, function in functions.build(ctx, names).items():
        namespace[_FUNCTION_PREFIX + name] = function
    for name in names:
        if name in frame.columns:
            namespace[name] = frame[name]
    for i, column in enumerate(parsed.backtick_columns):
        if f"{_COLUMN_PREFIX}{i}" in names:
            namespace[f"{_COLUMN_PREFIX}{i}"] = frame[column]
    namespace.update((_VAR_PREFIX + k, v) for k, v in variables.items())
    return eval(code, namespace)  # noqa: S307 - validated AST, restricted namespace


def evaluate_node(
    frame: pd.DataFrame,
    node: ast.expr | ast.Expression,
    parsed: ParsedExpression,
    scope: Mapping[str, Any],
    groups: np.ndarray | None = None,
) -> Any:
    """
    Evaluate one (sub-)expression of a parsed expression against ``frame``.

    ``groups`` gives the group number of every row (see :func:`group_codes`).
    Aggregate and window functions then work within groups.
    """
    variables = _resolve_variables(parsed.text, parsed.variables, scope)
    code, names, vectorizable = parsed.compiled(node)
    try:
        if groups is None:
            ctx = functions.EvaluationContext(frame)
            return _run(code, names, frame, ctx, parsed, variables)

        rows = frame.reset_index(drop=True)
        if vectorizable:
            ctx = functions.EvaluationContext(rows, groups)
            result = _run(code, names, rows, ctx, parsed, variables)
        else:

            def one_group(group: pd.DataFrame) -> Any:
                ctx = functions.EvaluationContext(group)
                return _run(code, names, group, ctx, parsed, variables)

            result = per_group(rows, groups, one_group, parsed.text)
        if isinstance(result, pd.Series) and len(result) == len(frame):
            return result.set_axis(frame.index)
        return result
    except PipeFrameExpressionError:
        raise
    except PipeFrameError as exc:
        raise PipeFrameExpressionError(parsed.text, str(exc)) from exc
    except _BlockedError as exc:
        raise PipeFrameExpressionError(parsed.text, str(exc)) from None
    except Exception as exc:
        raise _explain(parsed.text, exc, frame) from exc


def evaluate(
    frame: pd.DataFrame,
    expr: str,
    scope: Mapping[str, Any] | None = None,
    groups: np.ndarray | None = None,
) -> Any:
    """Validate ``expr`` and evaluate it against ``frame`` (within ``groups`` if given)."""
    parsed = parse(expr)
    return evaluate_node(frame, parsed.tree, parsed, scope or {}, groups)


def as_mask(result: Any, frame: pd.DataFrame, what: str) -> np.ndarray:
    """Turn a condition result into a boolean array with one value per row (NA -> False)."""
    if isinstance(result, bool | np.bool_):
        return np.full(len(frame), bool(result))
    mask = result if isinstance(result, pd.Series) else pd.Series(result, index=frame.index)
    if len(mask) != len(frame):
        raise PipeFrameExpressionError(what, f"condition returned {len(mask)} values")
    if not pd.api.types.is_bool_dtype(mask.dtype):
        if mask.dtype == object and mask.dropna().map(type).isin([bool, np.bool_]).all():
            mask = mask.astype("boolean")
        else:
            raise PipeFrameExpressionError(
                what, f"condition must evaluate to booleans, got dtype '{mask.dtype}'"
            )
    return mask.fillna(False).to_numpy(dtype=bool)


def row_mask(
    frame: pd.DataFrame,
    expr: str,
    scope: Mapping[str, Any] | None = None,
    groups: np.ndarray | None = None,
) -> np.ndarray:
    """Evaluate a filter condition into a boolean array aligned with ``frame``."""
    return as_mask(evaluate(frame, expr, scope, groups), frame, expr)
