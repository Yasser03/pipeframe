"""
Functions available inside string expressions.

Four families, all usable in ``define``, ``filter``, ``if_else``,
``case_when`` and inside the arguments of ``summarize`` aggregations:

* **Math** - the functions :func:`pandas.eval` understands (``abs``, ``sqrt``,
  ``log``, ``exp``, ``floor``, ...), applied element-wise.
* **Element-wise helpers** - ``round(x, digits)`` and ``floor_date(x, unit)``
  (the start of the month, week, ... a date falls in).
* **Aggregates** - ``mean(x)``, ``sum(x)``, ``n()``, ``n_distinct(x)``,
  ``quantile(x, 0.9)``, ... return one value per group (or for the whole
  frame) that is broadcast to every row, so ``'x - mean(x)'`` centres ``x``
  within each group.
* **Window functions** - ``lag``, ``lead``, ``cumsum``, ``row_number``,
  ``min_rank``, ``rolling_mean``, ... return one value per row, computed within
  each group in the current row order (``arrange()`` first to choose it).

Every function receives an :class:`EvaluationContext` describing the rows
being evaluated and, for grouped data, which group each row belongs to.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

import numpy as np
import pandas as pd

from ..exceptions import PipeFrameValueError

# The bare math functions pandas.eval supports.
MATH_FUNCTIONS: dict[str, Callable[..., Any]] = {
    name: getattr(np, name)
    for name in (
        "sin", "cos", "tan", "exp", "log", "expm1", "log1p", "sqrt", "sinh", "cosh", "tanh",
        "arcsin", "arccos", "arctan", "arccosh", "arcsinh", "arctanh", "abs", "log10",
        "floor", "ceil", "arctan2",
    )
}  # fmt: skip


def _round(x: Any, digits: int = 0) -> Any:
    """``round(x, digits)``: round numbers (element-wise)."""
    return np.round(x, digits)


# Calendar units, and the pandas frequencies they stand for.
_DATE_UNITS = {
    "year": "Y",
    "quarter": "Q",
    "month": "M",
    "week": "W",
    "day": "D",
    "hour": "h",
    "minute": "min",
    "second": "s",
}
_CALENDAR = ("Y", "A", "Q", "M", "W")  # periods of varying length: use to_period


def floor_date(x: Any, unit: str = "day") -> Any:
    """
    ``floor_date(x, unit)``: the start of the period each date falls in.

    ``unit`` is ``"year"``, ``"quarter"``, ``"month"``, ``"week"`` (weeks start
    on Monday), ``"day"``, ``"hour"``, ``"minute"`` or ``"second"``, or a pandas
    frequency such as ``"15min"`` or ``"W-SUN"``.
    """
    if not isinstance(unit, str):
        raise PipeFrameValueError(f"floor_date() needs a unit such as 'month', got {unit!r}")
    freq = _DATE_UNITS.get(unit, unit)
    if not isinstance(x, pd.Series | pd.Index | np.ndarray | list):
        timestamp = pd.Timestamp(x)
        if freq.upper().startswith(_CALENDAR):
            start = pd.Period(timestamp.tz_localize(None), freq=freq).start_time
            return start.tz_localize(timestamp.tz, nonexistent="shift_forward")
        return timestamp.floor(freq, ambiguous="NaT", nonexistent="shift_forward")
    values = pd.to_datetime(pd.Series(x) if not isinstance(x, pd.Series) else x)
    if not freq.upper().startswith(_CALENDAR):
        return values.dt.floor(freq, ambiguous="NaT", nonexistent="shift_forward")
    tz = values.dt.tz
    naive = values.dt.tz_localize(None) if tz is not None else values
    start = naive.dt.to_period(freq).dt.start_time
    if tz is None:
        return start
    return start.dt.tz_localize(tz, nonexistent="shift_forward", ambiguous="NaT")


# Element-wise helpers that are neither numpy math nor aggregates.
ELEMENTWISE: dict[str, Callable[..., Any]] = {"round": _round, "floor_date": floor_date}

# Aggregations, with the pandas method that implements them.
AGGREGATES: dict[str, str] = {
    "n": "size",
    "count": "count",
    "n_distinct": "nunique",
    "nunique": "nunique",
    "sum": "sum",
    "mean": "mean",
    "median": "median",
    "min": "min",
    "max": "max",
    "std": "std",
    "var": "var",
    "sem": "sem",
    "prod": "prod",
    "first": "first",
    "last": "last",
    "quantile": "quantile",
    "any": "any",
    "all": "all",
    "skew": "skew",
}

WINDOW_FUNCTIONS = frozenset(
    {
        "lag",
        "lead",
        "diff",
        "pct_change",
        "cumsum",
        "cumprod",
        "cummin",
        "cummax",
        "cummean",
        "row_number",
        "min_rank",
        "dense_rank",
        "percent_rank",
        "cume_dist",
        "ntile",
        "rolling_mean",
        "rolling_sum",
        "rolling_min",
        "rolling_max",
        "rolling_median",
        "rolling_std",
        "rolling_var",
        "coalesce",
        "desc",
    }
)

FUNCTION_NAMES = (
    frozenset(MATH_FUNCTIONS) | frozenset(ELEMENTWISE) | frozenset(AGGREGATES) | WINDOW_FUNCTIONS
)

_MISSING: Any = object()


class Descending:
    """Marker produced by ``desc(x)`` so ranking functions rank in reverse."""

    __slots__ = ("values",)

    def __init__(self, values: Any) -> None:
        self.values = values

    def __repr__(self) -> str:
        return "desc(...)"


class EvaluationContext:
    """
    The rows an expression is evaluated against.

    Parameters
    ----------
    frame : pandas.DataFrame
        The rows. For grouped evaluation it must have a unique index.
    codes : array-like of float, optional
        Group number of every row (``NaN`` for rows that belong to no group,
        e.g. rows whose group key is missing). ``None`` means ungrouped.
    """

    def __init__(self, frame: pd.DataFrame, codes: Any = None) -> None:
        self.frame = frame
        self.index = frame.index
        self.length = len(frame)
        self.keys: pd.Series | None = None
        self.outside: np.ndarray | None = None
        if codes is not None:
            codes = np.asarray(codes, dtype=float)
            outside = np.isnan(codes)
            if outside.any():
                self.outside = outside
                self.keys = pd.Series(codes, index=self.index)
            else:
                self.keys = pd.Series(codes.astype(np.int64), index=self.index)

    @property
    def grouped(self) -> bool:
        return self.keys is not None

    def as_series(self, value: Any) -> pd.Series:
        """Align ``value`` with the rows: Series pass through, scalars are broadcast."""
        if isinstance(value, Descending):
            value = value.values
        if isinstance(value, pd.Series):
            return value
        if isinstance(value, pd.Index | np.ndarray | pd.api.extensions.ExtensionArray | list):
            if len(value) != self.length:
                raise PipeFrameValueError(
                    f"expected {self.length} values (one per row), got {len(value)}"
                )
            return pd.Series(value, index=self.index)
        return pd.Series(value, index=self.index)

    def group(self, series: pd.Series) -> Any:
        """``series.groupby(<row groups>)``."""
        return series.groupby(self.keys, sort=False)

    def finish(self, result: Any) -> Any:
        """Blank out rows that belong to no group (missing group keys)."""
        if self.outside is not None and isinstance(result, pd.Series):
            return result.where(~self.outside)
        return result


def _is_scalar(value: Any) -> bool:
    return not isinstance(
        value,
        pd.Series | pd.Index | np.ndarray | pd.api.extensions.ExtensionArray | list | Descending,
    )


# ---------------------------------------------------------------------------
# Aggregates
# ---------------------------------------------------------------------------


def _reduce(series: pd.Series, how: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    if how in ("first", "last"):  # groupby semantics: first/last non-null value
        values = series.dropna()
        if values.empty:
            return np.nan
        return values.iloc[0] if how == "first" else values.iloc[-1]
    return getattr(series, how)(*args, **kwargs)


def _aggregate(ctx: EvaluationContext, name: str) -> Callable[..., Any]:
    how = AGGREGATES[name]

    def size() -> Any:
        if ctx.keys is None:
            return ctx.length
        return ctx.finish(ctx.group(ctx.keys).transform("size"))

    def aggregate(value: Any = _MISSING, *args: Any, **kwargs: Any) -> Any:
        if how == "size" or (how == "count" and value is _MISSING):
            if value is not _MISSING or args or kwargs:
                raise PipeFrameValueError("n() takes no arguments; use count(x) to count values")
            return size()
        if value is _MISSING:
            raise PipeFrameValueError(f"{name}() needs a column, e.g. {name}(x)")
        if args and how in ("min", "max", "sum"):
            alternative = {"min": "np.minimum(a, b)", "max": "np.maximum(a, b)", "sum": "a + b"}
            raise PipeFrameValueError(
                f"{name}() aggregates one column; for an element-wise {name} use {alternative[how]}"
            )
        series = ctx.as_series(value)
        if ctx.keys is None:
            return _reduce(series, how, args, kwargs)
        return ctx.finish(ctx.group(series).transform(how, *args, **kwargs))

    aggregate.__name__ = name
    return aggregate


# ---------------------------------------------------------------------------
# Window functions
# ---------------------------------------------------------------------------


class _Window:
    """Window functions bound to one evaluation context."""

    def __init__(self, ctx: EvaluationContext) -> None:
        self.ctx = ctx

    # -- helpers -------------------------------------------------------------

    def _apply(self, value: Any, operation: str, *args: Any, **kwargs: Any) -> pd.Series:
        series = self.ctx.as_series(value)
        target = series if self.ctx.keys is None else self.ctx.group(series)
        return self.ctx.finish(getattr(target, operation)(*args, **kwargs))

    def _rank(self, value: Any, method: str) -> pd.Series:
        ascending = not isinstance(value, Descending)
        return self._apply(value, "rank", method=method, ascending=ascending)

    def _non_null_count(self, value: Any) -> Any:
        series = self.ctx.as_series(value)
        if self.ctx.keys is None:
            return series.count()
        return self.ctx.group(series).transform("count")

    # -- offsets ---------------------------------------------------------------

    def lag(self, x: Any, n: int = 1, default: Any = None) -> pd.Series:
        kwargs = {} if default is None else {"fill_value": default}
        return self._apply(x, "shift", n, **kwargs)

    def lead(self, x: Any, n: int = 1, default: Any = None) -> pd.Series:
        kwargs = {} if default is None else {"fill_value": default}
        return self._apply(x, "shift", -n, **kwargs)

    def diff(self, x: Any, n: int = 1) -> pd.Series:
        return self._apply(x, "diff", n)

    def pct_change(self, x: Any, n: int = 1) -> pd.Series:
        series = self.ctx.as_series(x)
        return series / self.lag(series, n) - 1

    # -- cumulative ------------------------------------------------------------

    def cumsum(self, x: Any) -> pd.Series:
        return self._apply(x, "cumsum")

    def cumprod(self, x: Any) -> pd.Series:
        return self._apply(x, "cumprod")

    def cummin(self, x: Any) -> pd.Series:
        return self._apply(x, "cummin")

    def cummax(self, x: Any) -> pd.Series:
        return self._apply(x, "cummax")

    def cummean(self, x: Any) -> pd.Series:
        series = self.ctx.as_series(x)
        present = series.notna().astype(np.int64)
        return self.cumsum(series) / self.cumsum(present)

    # -- ranking ---------------------------------------------------------------

    def row_number(self, x: Any = _MISSING) -> pd.Series:
        if x is not _MISSING:
            return self._rank(x, "first").astype("Int64")
        if self.ctx.keys is None:
            return pd.Series(np.arange(1, self.ctx.length + 1), index=self.ctx.index)
        numbers = self.ctx.finish(self.ctx.group(self.ctx.keys).cumcount() + 1)
        return numbers.astype("Int64") if self.ctx.outside is not None else numbers

    def min_rank(self, x: Any) -> pd.Series:
        return self._rank(x, "min").astype("Int64")

    def dense_rank(self, x: Any) -> pd.Series:
        return self._rank(x, "dense").astype("Int64")

    def percent_rank(self, x: Any) -> pd.Series:
        return (self._rank(x, "min") - 1) / (self._non_null_count(x) - 1)

    def cume_dist(self, x: Any) -> pd.Series:
        return self._rank(x, "max") / self._non_null_count(x)

    def ntile(self, x: Any, n: int) -> pd.Series:
        if not isinstance(n, int | np.integer) or n < 1:
            raise PipeFrameValueError(f"ntile() needs a positive number of buckets, got {n!r}")
        position = self._rank(x, "first") - 1
        buckets = np.floor(n * position / self._non_null_count(x)) + 1
        return buckets.astype("Int64")

    def desc(self, x: Any) -> Descending:
        return Descending(x)

    # -- rolling windows -------------------------------------------------------

    def _rolling(
        self,
        how: str,
        x: Any,
        window: Any,
        min_periods: int | None = None,
        center: bool = False,
        on: Any = None,
    ) -> pd.Series:
        series = self.ctx.as_series(x)
        if on is not None:
            return self._rolling_on(how, series, window, min_periods, center, on)
        if not isinstance(window, int | np.integer) or isinstance(window, bool):
            raise PipeFrameValueError(
                f"rolling_{how}(): the window {window!r} is not a number of rows; a time "
                f"window needs the dates, e.g. rolling_{how}(x, '7D', on=date)"
            )
        options = {"window": window, "min_periods": min_periods, "center": center}
        if self.ctx.keys is None:
            return getattr(series.rolling(**options), how)()
        result = getattr(self.ctx.group(series).rolling(**options), how)()
        return self.ctx.finish(result.droplevel(0).reindex(series.index))

    def _rolling_on(
        self,
        how: str,
        series: pd.Series,
        window: Any,
        min_periods: int | None,
        center: bool,
        on: Any,
    ) -> pd.Series:
        """Rolling window over time: rows are taken in date order, within each group."""
        if isinstance(on, str) and on in self.ctx.frame.columns:
            on = self.ctx.frame[on]
        times = pd.to_datetime(self.ctx.as_series(on))
        if times.isna().any():
            raise PipeFrameValueError(f"rolling_{how}(on=...): some dates are missing")
        try:
            values = series.to_numpy(dtype=float, na_value=np.nan)
        except (TypeError, ValueError) as exc:
            raise PipeFrameValueError(f"rolling_{how}() needs numbers: {exc}") from exc
        keys = np.zeros(len(series)) if self.ctx.keys is None else self.ctx.keys.to_numpy(float)
        # Rows sorted by group, then date (stably); rows without a group go last.
        order = np.lexsort((times.to_numpy(), keys))
        inside = ~np.isnan(keys[order])
        frame = pd.DataFrame(
            {"value": values[order], "time": times.to_numpy()[order], "key": keys[order]}
        )[inside]
        rolling = frame.groupby("key", sort=True).rolling(
            window, on="time", min_periods=min_periods, center=center
        )
        # groupby().rolling() returns the groups in key order, each in row order,
        # which is exactly the order of ``frame``.
        ordered = np.full(len(series), np.nan)
        ordered[inside] = getattr(rolling["value"], how)().to_numpy()
        result = np.empty(len(series))
        result[order] = ordered
        return self.ctx.finish(pd.Series(result, index=series.index))

    def rolling_mean(self, x: Any, window: Any, **options: Any) -> pd.Series:
        return self._rolling("mean", x, window, **options)

    def rolling_sum(self, x: Any, window: Any, **options: Any) -> pd.Series:
        return self._rolling("sum", x, window, **options)

    def rolling_min(self, x: Any, window: Any, **options: Any) -> pd.Series:
        return self._rolling("min", x, window, **options)

    def rolling_max(self, x: Any, window: Any, **options: Any) -> pd.Series:
        return self._rolling("max", x, window, **options)

    def rolling_median(self, x: Any, window: Any, **options: Any) -> pd.Series:
        return self._rolling("median", x, window, **options)

    def rolling_std(self, x: Any, window: Any, **options: Any) -> pd.Series:
        return self._rolling("std", x, window, **options)

    def rolling_var(self, x: Any, window: Any, **options: Any) -> pd.Series:
        return self._rolling("var", x, window, **options)

    # -- missing values ----------------------------------------------------------

    def coalesce(self, *values: Any) -> Any:
        if not values:
            raise PipeFrameValueError("coalesce() needs at least one value")
        if all(_is_scalar(value) for value in values):
            return next((value for value in values if not pd.isna(value)), values[-1])
        result = self.ctx.as_series(values[0])
        for value in values[1:]:
            result = result.fillna(value if _is_scalar(value) else self.ctx.as_series(value))
        return result


def build(ctx: EvaluationContext, names: Iterable[str]) -> dict[str, Callable[..., Any]]:
    """Return the functions among ``names``, bound to ``ctx``."""
    window = _Window(ctx)
    functions: dict[str, Callable[..., Any]] = {}
    for name in names:
        if name in MATH_FUNCTIONS:
            functions[name] = MATH_FUNCTIONS[name]
        elif name in ELEMENTWISE:
            functions[name] = ELEMENTWISE[name]
        elif name in AGGREGATES:
            functions[name] = _aggregate(ctx, name)
        elif name in WINDOW_FUNCTIONS:
            functions[name] = getattr(window, name)
    return functions
