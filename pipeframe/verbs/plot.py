"""
``plot()``: end a pipeline with a chart.

A thin layer over matplotlib that speaks in columns and expressions:

>>> sales >> group_by("store") >> plot("date", "revenue")  # one line per store
>>> sales >> plot("date", "rolling_mean(revenue, 7)", kind="line")
>>> df >> plot(y="salary", kind="hist", color="dept")

Styling is left to matplotlib (``plt.style.use(...)``, ``rcParams``): extra
keyword arguments go to the matplotlib call, and the Axes is returned so the
chart can be refined further. matplotlib is an optional dependency
(``pip install "pipeframe[plot]"``).
"""

from __future__ import annotations

import contextlib
import importlib
import warnings
from collections.abc import Hashable, Sequence
from typing import Any

import numpy as np
import pandas as pd

from ..core.expressions import capture_scope, evaluate, group_codes
from ..core.verb import Verb
from ..exceptions import PipeFrameValueError
from ._common import _check_columns, _frame, _unwrap
from .groupby import GroupBy

KINDS = ("line", "scatter", "bar", "barh", "area", "hist", "box")
_ORDERED = ("line", "area")  # drawn in x order, so lines do not zigzag
_DISTRIBUTIONS = ("hist", "box")


def _pyplot() -> Any:
    try:
        return importlib.import_module("matplotlib.pyplot")
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ImportError(
            'plot() needs matplotlib: pip install "pipeframe[plot]" (or pip install matplotlib)'
        ) from exc


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, Sequence):
        return [value]
    return list(value)


def _values(
    data: pd.DataFrame, item: Hashable, scope: dict[str, Any], codes: np.ndarray | None
) -> pd.Series:
    """A column, or an expression evaluated (per group when ``codes`` is given)."""
    if item in data.columns:
        return data[item]
    if not isinstance(item, str):
        _check_columns(data, [item])
    result = _unwrap(evaluate(data, str(item), scope, groups=codes))
    if not isinstance(result, pd.Series):
        result = pd.Series(np.broadcast_to(result, len(data)), index=data.index)
    return result


def _series_keys(data: pd.DataFrame, by: list[Hashable]) -> list[tuple[str | None, np.ndarray]]:
    """``(label, row positions)`` for each series: one per value of ``by``."""
    if not by:
        return [(None, np.arange(len(data)))]
    _check_columns(data, by)
    codes = data.groupby(by, sort=True, dropna=False, observed=True).ngroup().to_numpy()
    order = np.argsort(codes, kind="stable")
    chunks = np.split(order, np.flatnonzero(np.diff(codes[order])) + 1) if len(data) else []
    keys = data[by]
    return [
        (", ".join(str(value) for value in keys.iloc[rows[0]]), np.sort(rows)) for rows in chunks
    ]


def plot(
    x: Hashable | None = None,
    y: Hashable | Sequence[Hashable] | None = None,
    *,
    kind: str = "line",
    color: Hashable | Sequence[Hashable] | None = None,
    title: str | None = None,
    ax: Any = None,
    **kwargs: Any,
) -> Verb:
    """
    Draw the data with matplotlib and return the Axes (ends a pipeline).

    Parameters
    ----------
    x : str, optional
        Column for the horizontal axis (the index if omitted). Categories for
        ``kind="bar"``; for ``"hist"`` and ``"box"`` it is the column whose
        distribution is shown when ``y`` is not given.
    y : str or list of str, optional
        Column(s) or expressions to draw, e.g. ``"revenue"`` or
        ``"revenue / 1000"``. Defaults to every numeric column not used
        elsewhere.
    kind : {"line", "scatter", "bar", "barh", "area", "hist", "box"}
        The type of chart. Lines and areas are drawn in ``x`` order.
    color : str or list of str, optional
        Column(s) splitting the rows into series, one colour (and legend entry)
        each. On grouped data the groups are the series.
    title : str, optional
        Chart title.
    ax : matplotlib Axes, optional
        Draw on this Axes instead of a new figure.
    **kwargs
        Passed to the matplotlib call (``ax.plot``, ``ax.scatter``, ``ax.bar``,
        ``ax.hist``, ``ax.boxplot`` or ``ax.fill_between``), e.g.
        ``alpha=0.5``, ``marker="o"``, ``bins=20``.

    Returns
    -------
    Verb
        Applying it returns the matplotlib Axes.

    Examples
    --------
    >>> sales >> group_by("store") >> plot("date", "revenue")
    >>> (
    ...     sales
    ...     >> group_by("month")
    ...     >> summarize(total="sum(revenue)")
    ...     >> plot("month", "total", kind="bar")
    ... )
    >>> employees >> plot(y="salary", kind="box", color="dept")
    """
    if kind not in KINDS:
        raise PipeFrameValueError(f"plot(kind=...) must be one of {KINDS}, got {kind!r}")
    ys = _as_list(y)
    colours = _as_list(color)
    scope = capture_scope(*[item for item in ys if isinstance(item, str)])

    def apply(df: Any) -> Any:
        grouped = isinstance(df, GroupBy)
        data = df._df._data if grouped else _frame(df, "plot")
        by = colours or (df.group_columns if grouped else [])
        codes = group_codes(df._grouped) if grouped else None
        if x is not None:
            _check_columns(data, [x])
        used = {x, *by}
        targets = ys
        if not targets and kind in _DISTRIBUTIONS and x is not None:
            targets = [x]
        if not targets:
            targets = [
                col
                for col in data.columns
                if col not in used
                and pd.api.types.is_numeric_dtype(data[col])
                and not pd.api.types.is_bool_dtype(data[col])
            ]
            if not targets:
                raise PipeFrameValueError("plot() found no numeric column to draw; pass y=")
        values = {item: _values(data, item, scope, codes) for item in targets}
        xs = data[x] if x is not None and kind not in _DISTRIBUTIONS else data.index.to_series()
        series = [(label, item, rows) for label, rows in _series_keys(data, by) for item in targets]
        names = [
            str(item) if label is None else label if len(targets) == 1 else f"{label}: {item}"
            for label, item, _ in series
        ]

        plt = _pyplot()
        axes = ax if ax is not None else plt.subplots()[1]
        cycle = plt.rcParams["axes.prop_cycle"].by_key().get("color", [])
        if cycle and len(series) > len(cycle):
            warnings.warn(
                f"plot() is drawing {len(series)} series with {len(cycle)} colours, so colours "
                "repeat; filter the data or split it into several charts",
                UserWarning,
                stacklevel=2,
            )
        if kind in _DISTRIBUTIONS:
            _distributions(axes, kind, series, values, names, kwargs)
        elif kind in ("bar", "barh"):
            _bars(axes, kind, xs, series, values, names, kwargs)
        else:
            for (_, item, rows), name in zip(series, names, strict=True):
                xv, yv = xs.iloc[rows], values[item].iloc[rows]
                if kind in _ORDERED and x is not None:
                    order = np.argsort(xv.to_numpy(), kind="stable")
                    xv, yv = xv.iloc[order], yv.iloc[order]
                if kind == "line":
                    axes.plot(xv.to_numpy(), yv.to_numpy(), label=name, **kwargs)
                elif kind == "scatter":
                    axes.scatter(xv.to_numpy(), yv.to_numpy(), label=name, **kwargs)
                else:
                    options = {"alpha": 0.4 if len(series) > 1 else 0.8, **kwargs}
                    axes.fill_between(xv.to_numpy(), yv.to_numpy(), label=name, **options)

        dated = x is not None and pd.api.types.is_datetime64_any_dtype(xs)
        if dated and kind in ("line", "scatter", "area"):  # short, non-overlapping dates
            dates = importlib.import_module("matplotlib.dates")
            locator = dates.AutoDateLocator()
            axes.xaxis.set_major_locator(locator)
            axes.xaxis.set_major_formatter(dates.ConciseDateFormatter(locator))
        horizontal = kind == "barh"
        x_name = x if x is not None and kind not in _DISTRIBUTIONS else None
        y_name = targets[0] if len(targets) == 1 else None
        if kind == "hist":
            x_name, y_name = y_name, "count"
        if kind == "box":
            x_name = None
        if horizontal:
            x_name, y_name = y_name, x_name
        if x_name is not None:
            axes.set_xlabel(str(x_name))
        if y_name is not None:
            axes.set_ylabel(str(y_name))
        if title is not None:
            axes.set_title(title)
        if len(series) > 1 and kind != "box":
            axes.legend(title=", ".join(map(str, by)) if by and len(targets) == 1 else None)
        return axes

    args: tuple[Any, ...] = ()
    shown: dict[str, Any] = {}
    if x is not None:
        args = (x,) if y is None else (x, y)
    elif y is not None:
        shown["y"] = y
    if kind != "line":
        shown["kind"] = kind
    if color is not None:
        shown["color"] = color
    if title is not None:
        shown["title"] = title
    return Verb(apply, "plot", args, {**shown, **kwargs})


def _bars(
    axes: Any,
    kind: str,
    xs: pd.Series,
    series: list[tuple[str | None, Hashable, np.ndarray]],
    values: dict[Hashable, pd.Series],
    names: list[str],
    kwargs: dict[str, Any],
) -> None:
    """Side-by-side bars: one slot per category, one bar per series in it."""
    categories = pd.unique(xs.to_numpy())
    with contextlib.suppress(TypeError):  # values that cannot be compared keep their order
        categories = np.sort(categories)
    positions = np.arange(len(categories))
    width = 0.8 / len(series)
    draw = axes.barh if kind == "barh" else axes.bar
    for number, ((_, item, rows), name) in enumerate(zip(series, names, strict=True)):
        heights = (
            pd.Series(values[item].iloc[rows].to_numpy(), index=xs.iloc[rows].to_numpy())
            .groupby(level=0, sort=False)
            .sum()
            .reindex(categories)
        )
        offset = (number - (len(series) - 1) / 2) * width
        draw(positions + offset, heights.to_numpy(dtype=float), width, label=name, **kwargs)
    labels = list(pd.Index(categories).astype(str))  # dates as 2024-01-01, not timestamps
    if kind == "barh":
        axes.set_yticks(positions, labels)
        axes.invert_yaxis()  # first category at the top, like a table
    else:
        axes.set_xticks(positions, labels)


def _distributions(
    axes: Any,
    kind: str,
    series: list[tuple[str | None, Hashable, np.ndarray]],
    values: dict[Hashable, pd.Series],
    names: list[str],
    kwargs: dict[str, Any],
) -> None:
    samples = [values[item].iloc[rows].dropna().to_numpy() for _, item, rows in series]
    if kind == "box":
        axes.boxplot(samples, **kwargs)
        axes.set_xticks(np.arange(1, len(samples) + 1), names)
        return
    options = {"alpha": 0.5 if len(samples) > 1 else 1.0, **kwargs}
    for sample, name in zip(samples, names, strict=True):
        axes.hist(sample, label=name, **options)


__all__ = ["KINDS", "plot"]
