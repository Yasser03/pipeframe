"""
Verbs and pipelines: the objects that sit on the right-hand side of ``>>``.

A :class:`Verb` is a deferred, named data operation. Because it is an object
rather than an anonymous lambda it can:

* describe itself (``repr(filter('x > 1'))`` -> ``filter('x > 1')``), which makes
  error messages, ``profile_pipeline`` and ``describe_pipeline`` readable;
* compose with other verbs into a reusable :class:`Pipeline`
  (``clean = filter('x > 0') >> define(y='x * 2')``);
* be applied to a plain :class:`pandas.DataFrame` (``pd_df >> clean``).
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable, Iterator
from typing import Any, TypeVar, overload

import pandas as pd

from ..exceptions import PipeFrameTypeError

F = TypeVar("F", bound=Callable[..., Any])

_REPR_LIMIT = 60


def _short_repr(value: Any) -> str:
    """repr() that stays readable for large arguments (lists, frames, lambdas)."""
    if isinstance(value, Verb) or getattr(value, "_full_repr", False):
        return repr(value)
    if inspect.isfunction(value) or inspect.isbuiltin(value):
        return getattr(value, "__name__", "<function>")
    text = repr(value)
    if len(text) > _REPR_LIMIT:
        text = text[: _REPR_LIMIT - 3] + "..."
    return text


def is_data(obj: Any) -> bool:
    """Return True for objects verbs operate on (frames and grouped frames)."""
    from ..verbs.groupby import GroupBy
    from .dataframe import DataFrame

    return isinstance(obj, DataFrame | GroupBy | pd.DataFrame)


def pipe(data: Any, func: Callable[[Any], Any]) -> Any:
    """
    Apply ``func`` to ``data``: the semantics of ``data >> func``.

    pandas DataFrames are promoted to PipeFrame DataFrames on the way in and on
    the way out, so every verb sees, and every pipeline returns, PipeFrame
    objects.
    """
    if not callable(func):
        raise PipeFrameTypeError(
            f"Pipe operator '>>' requires a verb or callable, got {type(func).__name__}"
        )
    try:
        return _apply(data, func)
    except Exception as exc:
        if isinstance(func, Verb) and not isinstance(func, Pipeline):
            _add_note(exc, f"pipeframe: raised while applying {func!r}")
        raise


def _apply(data: Any, func: Callable[[Any], Any]) -> Any:
    from .dataframe import DataFrame

    if isinstance(data, pd.DataFrame):
        data = DataFrame(data)
    result = func(data)
    if isinstance(result, pd.DataFrame):
        return DataFrame(result)
    return result


def _add_note(exc: BaseException, note: str) -> None:
    # PEP 678 notes are shown under the traceback on Python 3.11+.
    if hasattr(exc, "add_note"):
        exc.add_note(note)


class Verb:
    """
    A deferred, self-describing data operation.

    Parameters
    ----------
    func : callable
        Function receiving the data (DataFrame or GroupBy) and returning the result.
    name : str
        Name shown in ``repr`` (normally the verb that created it).
    args, kwargs :
        Arguments the verb was created with, used only for ``repr``.
    grouped : callable, optional
        ``grouped(frame, codes)`` computing the same result for grouped data in
        one pass (``codes`` is the group number of every row). Used by
        ``define`` for helpers such as ``if_else`` and ``case_when``.
    meta : dict, optional
        What a built-in verb does, for :func:`~pipeframe.lazy` plans
        (``{"op": "filter", ...}``). Verbs without it are run as they are.

    Examples
    --------
    >>> step = filter("x > 1")
    >>> step
    filter('x > 1')
    >>> df >> step  # apply
    >>> pd_df >> step  # works on plain pandas DataFrames too
    """

    __slots__ = ("_args", "_func", "_grouped", "_kwargs", "_meta", "_name")

    # Make numpy defer to __rrshift__ instead of broadcasting ``ndarray >> verb``.
    __array_ufunc__ = None

    def __init__(
        self,
        func: Callable[[Any], Any],
        name: str,
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
        grouped: Callable[[Any, Any], Any] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        if not callable(func):
            raise PipeFrameTypeError(f"Verb requires a callable, got {type(func).__name__}")
        self._func = func
        self._name = name
        self._args = args
        self._kwargs = kwargs or {}
        self._grouped = grouped
        self._meta = meta

    @property
    def name(self) -> str:
        """Name of the verb."""
        return self._name

    @property
    def meta(self) -> dict[str, Any] | None:
        """What a built-in verb does, as used by lazy plans (``None`` for other verbs)."""
        return self._meta

    def __call__(self, data: Any) -> Any:
        return self._func(data)

    def __rshift__(self, other: Callable[[Any], Any]) -> Pipeline:
        """``verb >> verb`` composes a reusable :class:`Pipeline`."""
        if not callable(other):
            return NotImplemented
        return Pipeline(self, other)

    def __rrshift__(self, other: Any) -> Any:
        """``data >> verb`` applies the verb; ``callable >> verb`` composes."""
        if callable(other) and not is_data(other):
            return Pipeline(other, self)
        return pipe(other, self)

    def __repr__(self) -> str:
        parts = [_short_repr(arg) for arg in self._args]
        parts += [f"{key}={_short_repr(value)}" for key, value in self._kwargs.items()]
        return f"{self._name}({', '.join(parts)})"


class Pipeline(Verb):
    """
    An ordered, reusable sequence of verbs.

    Pipelines are created by composing verbs with ``>>`` and are themselves
    verbs, so they can be applied, nested, inspected and reused.

    Examples
    --------
    >>> clean = filter("revenue > 0") >> define(margin="profit / revenue")
    >>> clean
    filter('revenue > 0') >> define(margin='profit / revenue')
    >>> len(clean)
    2
    >>> q1 >> clean  # apply to any DataFrame
    >>> q2 >> clean  # ...as many times as needed
    """

    __slots__ = ("_steps",)

    def __init__(self, *steps: Callable[[Any], Any]) -> None:
        flat: list[Callable[[Any], Any]] = []
        for step in steps:
            if not callable(step):
                raise PipeFrameTypeError(
                    f"Pipeline steps must be verbs or callables, got {type(step).__name__}"
                )
            flat.extend(step.steps if isinstance(step, Pipeline) else (step,))
        self._steps = tuple(flat)
        super().__init__(self._run, "pipeline")

    @property
    def steps(self) -> tuple[Callable[[Any], Any], ...]:
        """The individual steps, in execution order."""
        return self._steps

    def _run(self, data: Any) -> Any:
        completed = 0
        try:
            for step in self._steps:
                data = _apply(data, step)
                completed += 1
        except Exception as exc:
            step_repr = _short_repr(self._steps[completed])
            _add_note(
                exc,
                f"pipeframe: raised in pipeline step {completed + 1} of {len(self._steps)}: "
                f"{step_repr}",
            )
            raise
        return data

    def __len__(self) -> int:
        return len(self._steps)

    def __iter__(self) -> Iterator[Callable[[Any], Any]]:
        return iter(self._steps)

    @overload
    def __getitem__(self, index: int) -> Callable[[Any], Any]: ...
    @overload
    def __getitem__(self, index: slice) -> Pipeline: ...
    def __getitem__(self, index: int | slice) -> Callable[[Any], Any] | Pipeline:
        if isinstance(index, slice):
            return Pipeline(*self._steps[index])
        return self._steps[index]

    def __repr__(self) -> str:
        if not self._steps:
            return "Pipeline()"
        return " >> ".join(_short_repr(step) for step in self._steps)


def verb(func: F) -> F:
    """
    Turn a function ``f(df, ...)`` into a pipeable verb.

    The decorated function still works eagerly when called with data as its
    first argument, and returns a :class:`Verb` otherwise.

    Examples
    --------
    >>> @verb
    ... def add_tax(df, rate=0.2):
    ...     return df >> define(tax=f"price * {rate}")
    >>> df >> add_tax(rate=0.1)  # pipe style
    >>> add_tax(df, rate=0.1)  # eager style
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if args and is_data(args[0]):
            return func(*args, **kwargs)
        return Verb(lambda data: func(data, *args, **kwargs), func.__name__, args, kwargs)

    return wrapper  # type: ignore[return-value]
