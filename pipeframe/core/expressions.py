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
import datetime as _dt
import decimal
import difflib
import fractions
import re
import sys
import types
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..exceptions import PipeFrameExpressionError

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


@dataclass
class ParsedExpression:
    """A validated expression, ready to be evaluated against a DataFrame."""

    text: str
    tree: ast.Expression
    variables: list[str]
    backtick_columns: list[str]
    names: set[str] = field(default_factory=set)


def parse(expr: str) -> ParsedExpression:
    """Parse and validate ``expr``, raising :class:`PipeFrameExpressionError` if unsafe."""
    if not isinstance(expr, str):
        raise PipeFrameExpressionError(repr(expr), "expression must be a string")
    source, variables, columns = _preprocess(expr)
    try:
        tree = ast.parse(source.strip(), mode="eval")
    except SyntaxError as exc:
        raise PipeFrameExpressionError(expr, f"invalid syntax ({exc.msg})") from None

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
# Evaluation
# ---------------------------------------------------------------------------


def _restore(source: str, parsed: ParsedExpression) -> str:
    """Turn placeholder names back into pandas ``@var`` / backtick syntax."""
    source = re.sub(
        rf"\b{_COLUMN_PREFIX}(\d+)\b",
        lambda m: f"`{parsed.backtick_columns[int(m.group(1))]}`",
        source,
    )
    return re.sub(rf"\b{_VAR_PREFIX}(\w+)", r"@\1", source)


def _uses_modules(node: ast.AST, frame: pd.DataFrame) -> bool:
    columns = {str(c) for c in frame.columns}
    return any(
        isinstance(sub, ast.Name) and sub.id in {"np", "pd"} and sub.id not in columns
        for sub in ast.walk(node)
    )


def _explain(expr: str, exc: Exception, frame: pd.DataFrame) -> PipeFrameExpressionError:
    reason = str(exc) or type(exc).__name__
    if isinstance(exc, NameError):
        match = re.search(r"'([^']+)'", reason)
        if match:
            missing = match.group(1).removeprefix(_VAR_PREFIX)
            hints = difflib.get_close_matches(missing, [str(c) for c in frame.columns], n=1)
            if hints:
                reason += f". Did you mean '{hints[0]}'?"
    elif "truth value" in reason and "ambiguous" in reason:
        reason += ". Use '&', '|' and '~' with parentheses instead of 'and', 'or' and 'not'"
    return PipeFrameExpressionError(expr, reason)


# The bare math functions pandas.eval understands, so that e.g. 'abs(x)' also
# works in expressions that are evaluated in Python ('np.log(abs(x))').
_MATH_FUNCTIONS: dict[str, Any] = {
    name: getattr(np, name)
    for name in (
        "sin", "cos", "tan", "exp", "log", "expm1", "log1p", "sqrt", "sinh", "cosh", "tanh",
        "arcsin", "arccos", "arctan", "arccosh", "arcsinh", "arctanh", "abs", "log10",
        "floor", "ceil", "arctan2",
    )
}  # fmt: skip


def _eval_python(
    frame: pd.DataFrame,
    node: ast.expr | ast.Expression,
    parsed: ParsedExpression,
    variables: Mapping[str, Any],
) -> Any:
    """Evaluate a validated tree with Python semantics and a restricted namespace."""
    namespace: dict[str, Any] = {"__builtins__": {}, "np": _SAFE_NP, "pd": _SAFE_PD}
    namespace.update(_MATH_FUNCTIONS)
    namespace.update(
        (str(col), frame[col])
        for col in frame.columns
        if isinstance(col, str) and col.isidentifier()
    )
    namespace.update(
        (f"{_COLUMN_PREFIX}{i}", frame[col]) for i, col in enumerate(parsed.backtick_columns)
    )
    namespace.update((_VAR_PREFIX + k, v) for k, v in variables.items())
    body = node.body if isinstance(node, ast.Expression) else node
    code = compile(ast.Expression(body=body), "<pipeframe expression>", "eval")
    return eval(code, namespace)  # noqa: S307 - validated AST, restricted namespace


# Operators that pandas.eval reads differently from Python: '&' / '|' bind more
# loosely than comparisons, 'and' / 'or' / 'not' are element-wise, and 'in' or
# '== [..]' mean isin().
_PANDAS_ONLY_OPERATORS = (ast.BitAnd, ast.BitOr, ast.BitXor, ast.Invert, ast.BoolOp, ast.Not)
_SEQUENCE_LITERALS = (ast.List, ast.Tuple, ast.Set)


def _python_semantics_match(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, _PANDAS_ONLY_OPERATORS):
            return False
        if isinstance(sub, ast.Compare) and (
            len(sub.ops) > 1
            or any(isinstance(op, ast.In | ast.NotIn) for op in sub.ops)
            or any(isinstance(side, _SEQUENCE_LITERALS) for side in [sub.left, *sub.comparators])
        ):
            return False
    return True


def evaluate_node(
    frame: pd.DataFrame,
    node: ast.expr | ast.Expression,
    parsed: ParsedExpression,
    scope: Mapping[str, Any],
) -> Any:
    """Evaluate one (sub-)expression of a parsed expression against ``frame``."""
    variables = _resolve_variables(parsed.text, parsed.variables, scope)
    try:
        if _uses_modules(node, frame):
            return _eval_python(frame, node, parsed, variables)
        text = parsed.text if node is parsed.tree else _restore(ast.unparse(node), parsed)
        try:
            return frame.eval(text, local_dict=variables, global_dict={})
        except TypeError:
            # pandas.eval cannot do some things Python can, e.g. string
            # concatenation ("name + '@example.com'"). Retry in Python when the
            # expression means the same thing under both sets of rules.
            if not _python_semantics_match(node):
                raise
            return _eval_python(frame, node, parsed, variables)
    except PipeFrameExpressionError:
        raise
    except _BlockedError as exc:
        raise PipeFrameExpressionError(parsed.text, str(exc)) from None
    except Exception as exc:
        raise _explain(parsed.text, exc, frame) from exc


def evaluate(frame: pd.DataFrame, expr: str, scope: Mapping[str, Any] | None = None) -> Any:
    """Validate ``expr`` and evaluate it against ``frame``."""
    parsed = parse(expr)
    return evaluate_node(frame, parsed.tree, parsed, scope or {})


def row_mask(frame: pd.DataFrame, expr: str, scope: Mapping[str, Any] | None = None) -> Any:
    """Evaluate a filter condition into a boolean mask aligned with ``frame``."""
    result = evaluate(frame, expr, scope)
    if isinstance(result, bool | np.bool_):
        return np.full(len(frame), bool(result))
    mask = result if isinstance(result, pd.Series) else pd.Series(result, index=frame.index)
    if not pd.api.types.is_bool_dtype(mask.dtype):
        raise PipeFrameExpressionError(
            expr, f"condition must evaluate to booleans, got dtype '{mask.dtype}'"
        )
    return mask.fillna(False).astype(bool)
