"""
Choosing columns, and applying one expression to many columns.

Selection helpers pick columns by name, pattern or type. They work in
:func:`select`, :func:`drop`, :func:`across` and anywhere else columns are
chosen, and a ``-`` in front excludes the columns instead:

>>> df >> select(starts_with("sales_"), "-sales_tmp")
>>> df >> select(-of_type("string"))

:func:`across` applies an expression (or several) to many columns inside
:func:`define` and :func:`summarize`; :func:`if_any` and :func:`if_all` combine
a condition over many columns inside :func:`filter`, :func:`if_else` and
:func:`case_when`. In the expression, ``_`` stands for the column:

>>> df >> define(across(["price", "tax"], "round(_, 2)"))
>>> df >> group_by("dept") >> summarize(across(of_type("number"), "mean(_)"))
>>> df >> filter(if_any(starts_with("score_"), "_ > 90"))
"""

from __future__ import annotations

import functools
import operator
import re
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Mapping
from typing import Any

import pandas as pd

from ..core.expressions import fill_placeholder
from ..exceptions import PipeFrameTypeError, PipeFrameValueError
from ._common import _unwrap

# ---------------------------------------------------------------------------
# Selectors
# ---------------------------------------------------------------------------


class Selector:
    """
    A rule that picks columns, e.g. ``starts_with("x")`` or ``of_type("number")``.

    Selectors print as the call that made them, so verbs that use them read
    well (``select(starts_with('x'))``). Calling a name-based selector with a
    column name returns whether it matches, as the old helper functions did.
    """

    __slots__ = ("_args", "_name", "_pick", "_test")
    _full_repr = True  # printed in full inside verb reprs

    def __init__(
        self,
        name: str,
        args: tuple[Any, ...],
        *,
        test: Callable[[Hashable], bool] | None = None,
        pick: Callable[[pd.DataFrame], list[Hashable]] | None = None,
    ) -> None:
        self._name = name
        self._args = args
        self._test = test
        self._pick = pick

    def columns(self, data: pd.DataFrame) -> list[Hashable]:
        """The columns of ``data`` this selector picks, in their order in ``data``."""
        if self._pick is not None:
            return self._pick(data)
        return [col for col in data.columns if self(col)]

    def __call__(self, column: Hashable) -> bool:
        if self._test is None:
            raise PipeFrameTypeError(
                f"{self!r} looks at the data, not only at column names; "
                "use it inside select(), drop() or across()"
            )
        return self._test(column)

    def __neg__(self) -> Excluded:
        return Excluded(self)

    def __repr__(self) -> str:
        return f"{self._name}({', '.join(map(repr, self._args))})"


class Excluded:
    """``-selector``: the columns a selector picks, to leave out."""

    __slots__ = ("selector",)
    _full_repr = True  # printed in full inside verb reprs

    def __init__(self, selector: Selector) -> None:
        self.selector = selector

    def __repr__(self) -> str:
        return f"-{self.selector!r}"


def starts_with(prefix: str) -> Selector:
    """Columns whose name starts with ``prefix``."""
    return Selector("starts_with", (prefix,), test=lambda col: str(col).startswith(prefix))


def ends_with(suffix: str) -> Selector:
    """Columns whose name ends with ``suffix``."""
    return Selector("ends_with", (suffix,), test=lambda col: str(col).endswith(suffix))


def contains(substring: str) -> Selector:
    """Columns whose name contains ``substring``."""
    return Selector("contains", (substring,), test=lambda col: substring in str(col))


def matches(pattern: str) -> Selector:
    """Columns whose name matches the regular expression ``pattern`` (from the start)."""
    compiled = re.compile(pattern)
    return Selector("matches", (pattern,), test=lambda col: compiled.match(str(col)) is not None)


def one_of(*cols: Hashable) -> Selector:
    """The columns among ``cols`` that exist (missing names are ignored)."""
    wanted = set(cols)
    return Selector("one_of", cols, test=lambda col: col in wanted)


def everything() -> Selector:
    """Every column."""
    return Selector("everything", (), test=lambda col: True)


def _is_text(series: pd.Series) -> bool:
    if pd.api.types.is_object_dtype(series.dtype):  # text before pandas 3, or mixed values
        return pd.api.types.infer_dtype(series, skipna=True) == "string"
    if isinstance(series.dtype, pd.CategoricalDtype):
        return False
    return pd.api.types.is_string_dtype(series.dtype)


_KINDS: dict[str, Callable[[pd.Series], bool]] = {
    "number": lambda s: pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s),
    "string": _is_text,
    "datetime": pd.api.types.is_datetime64_any_dtype,
    "timedelta": pd.api.types.is_timedelta64_dtype,
    "bool": pd.api.types.is_bool_dtype,
    "category": lambda s: isinstance(s.dtype, pd.CategoricalDtype),
}


def of_type(*kinds: str) -> Selector:
    """
    Columns of the given kinds: ``"number"``, ``"string"``, ``"datetime"``,
    ``"timedelta"``, ``"bool"`` or ``"category"``.

    Examples
    --------
    >>> df >> select(of_type("number"))
    >>> df >> summarize(across(of_type("number"), "mean(_)"))
    """
    unknown = [kind for kind in kinds if kind not in _KINDS]
    if not kinds or unknown:
        raise PipeFrameValueError(
            f"of_type() takes one or more of {sorted(_KINDS)}, got {list(kinds)!r}"
        )
    tests = [_KINDS[kind] for kind in kinds]

    def pick(data: pd.DataFrame) -> list[Hashable]:
        return [col for col, series in data.items() if any(test(series) for test in tests)]

    return Selector("of_type", kinds, pick=pick)


# ---------------------------------------------------------------------------
# across / if_any / if_all
# ---------------------------------------------------------------------------

Function = str | Callable[..., Any]


def _column_function(func: Callable[..., Any], column: Hashable) -> Callable[..., Any]:
    """Turn ``func(series)`` into a callable that receives the whole frame (or group)."""

    def apply(frame: Any) -> Any:
        return func(frame[column])

    apply.__name__ = f"{getattr(func, '__name__', 'function')}({column})"
    return apply


class Across:
    """
    One or more functions applied to several columns (see :func:`across`).

    ``mode`` is ``"across"`` for :func:`define` / :func:`summarize`, and
    ``"any"`` or ``"all"`` for :func:`if_any` / :func:`if_all`.
    """

    __slots__ = ("_columns", "_functions", "_names", "_shown", "_single", "mode")
    _full_repr = True  # printed in full inside verb reprs

    def __init__(
        self,
        mode: str,
        columns: Any,
        functions: Function | Mapping[str, Function],
        names: str | None = None,
    ) -> None:
        self.mode = mode
        self._shown = columns
        self._columns: tuple[Any, ...] = (
            tuple(columns) if isinstance(columns, list | tuple) else (columns,)
        )
        self._single = not isinstance(functions, Mapping)
        items: dict[str, Function]
        if isinstance(functions, Mapping):
            items = dict(functions)
        else:
            items = {_function_name(functions): functions}
        if not items:
            raise PipeFrameValueError(f"{self._call_name}() needs at least one function")
        for label, func in items.items():
            if not (isinstance(func, str) or callable(func)):
                raise PipeFrameTypeError(
                    f"{self._call_name}(): {label!r} must be an expression string such as "
                    f"'mean(_)' or a callable, got {type(func).__name__}"
                )
        if mode != "across" and not self._single:
            raise PipeFrameTypeError(f"{self._call_name}() takes a single condition")
        self._functions = items
        self._names = names if names is not None else ("{col}" if self._single else "{col}_{fn}")

    @property
    def _call_name(self) -> str:
        return "across" if self.mode == "across" else f"if_{self.mode}"

    @property
    def templates(self) -> tuple[str, ...]:
        """The expression strings, so ``@variables`` in them can be captured."""
        return tuple(func for func in self._functions.values() if isinstance(func, str))

    def resolve(self, data: pd.DataFrame, exclude: Iterable[Hashable] = ()) -> list[Hashable]:
        """The selected columns of ``data``, without ``exclude`` (the grouping columns)."""
        from .manipulate import _select_impl

        skip = set(exclude)
        try:
            chosen = list(_select_impl(data, *self._columns).columns)
        except PipeFrameValueError:  # "No columns selected"
            chosen = []
        chosen = [col for col in chosen if col not in skip]
        if not chosen:
            raise PipeFrameValueError(f"{self!r} selected no columns")
        return chosen

    def expand(
        self, data: pd.DataFrame, exclude: Iterable[Hashable] = ()
    ) -> list[tuple[Hashable, Function]]:
        """``(output name, expression or callable)`` for every column and function."""
        pairs: list[tuple[Hashable, Function]] = []
        for column in self.resolve(data, exclude):
            for label, func in self._functions.items():
                try:
                    name = self._names.format(col=column, fn=label)
                except (KeyError, IndexError, ValueError) as exc:
                    raise PipeFrameValueError(
                        f"across(names={self._names!r}): use {{col}} and {{fn}} only ({exc})"
                    ) from exc
                spec = (
                    fill_placeholder(func, column)
                    if isinstance(func, str)
                    else _column_function(func, column)
                )
                pairs.append((name, spec))
        counts = Counter(name for name, _ in pairs)
        duplicates = [name for name, count in counts.items() if count > 1]
        if duplicates:
            raise PipeFrameValueError(
                f"{self!r} would create the column(s) {duplicates} more than once; "
                "pass names= with both {col} and {fn}"
            )
        return pairs

    def condition(self, data: pd.DataFrame) -> Function:
        """The combined condition of :func:`if_any` / :func:`if_all`."""
        specs = [spec for _, spec in self.expand(data)]
        if all(isinstance(spec, str) for spec in specs):
            joiner = " | " if self.mode == "any" else " & "
            return joiner.join(f"({spec})" for spec in specs)
        combine = operator.or_ if self.mode == "any" else operator.and_

        tests = [spec for spec in specs if callable(spec)]

        def condition(frame: Any) -> Any:
            masks = [_unwrap(test(frame)) for test in tests]
            return functools.reduce(combine, masks)

        condition.__name__ = self._call_name
        return condition

    def __repr__(self) -> str:
        functions = next(iter(self._functions.values())) if self._single else self._functions
        parts = [repr(self._shown), _show(functions)]
        if self.mode == "across" and self._names != ("{col}" if self._single else "{col}_{fn}"):
            parts.append(f"names={self._names!r}")
        return f"{self._call_name}({', '.join(parts)})"


def _function_name(func: Any) -> str:
    if isinstance(func, str):
        return "fn"
    return getattr(func, "__name__", "fn")


def _show(value: Any) -> str:
    if callable(value) and not isinstance(value, str):
        return getattr(value, "__name__", type(value).__name__)
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k!r}: {_show(v)}" for k, v in value.items()) + "}"
    return repr(value)


def across(
    columns: Any, functions: Function | Mapping[str, Function], *, names: str | None = None
) -> Across:
    """
    Apply the same expression to several columns, in :func:`define` or :func:`summarize`.

    Parameters
    ----------
    columns : str, list or selector
        The columns: names, ``'a:c'`` ranges, ``'-name'`` exclusions and
        selection helpers such as :func:`starts_with` or :func:`of_type`, alone
        or in a list. Grouping columns are never included.
    functions : str, callable or dict
        An expression in which ``_`` stands for the column (``'_ * 100'``,
        ``'mean(_)'``, ``'_.str.strip()'``), a callable that receives the column
        as a Series, or a ``{label: function}`` dict to apply several.
    names : str, optional
        Names of the new columns, built from ``{col}`` and ``{fn}`` (the dict
        label). Defaults to ``"{col}"`` (replace the columns) for one function
        and ``"{col}_{fn}"`` for a dict.

    Examples
    --------
    >>> df >> define(across(["price", "tax"], "round(_, 2)"))
    >>> df >> define(across(starts_with("name_"), "_.str.strip().str.title()"))
    >>> df >> define(across(of_type("number"), "_ / sum(_)", names="{col}_share"))
    >>> (
    ...     df
    ...     >> group_by("dept")
    ...     >> summarize(
    ...         across(["salary", "age"], {"mean": "mean(_)", "max": "max(_)"}),
    ...         n="n()",
    ...     )
    ... )
    """
    return Across("across", columns, functions, names)


def if_any(columns: Any, condition: Function) -> Across:
    """
    True where the condition holds for **any** of the columns (in :func:`filter`,
    :func:`if_else` or :func:`case_when`). ``_`` stands for the column.

    Examples
    --------
    >>> df >> filter(if_any(starts_with("score_"), "_ > 90"))
    >>> df >> filter(if_any(everything(), "_.isna()"))  # rows with a missing value
    """
    return Across("any", columns, condition)


def if_all(columns: Any, condition: Function) -> Across:
    """
    True where the condition holds for **all** of the columns (in :func:`filter`,
    :func:`if_else` or :func:`case_when`). ``_`` stands for the column.

    Examples
    --------
    >>> df >> filter(if_all(["q1", "q2", "q3", "q4"], "_ > 0"))  # growth every quarter
    """
    return Across("all", columns, condition)


__all__ = [
    "Across",
    "Selector",
    "across",
    "contains",
    "ends_with",
    "everything",
    "if_all",
    "if_any",
    "matches",
    "of_type",
    "one_of",
    "starts_with",
]
