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
        (", ".join(_text(value) for value in keys.iloc[rows[0]]), np.sort(rows)) for rows in chunks
    ]


def _text(value: Any) -> str:
    """A value as shown in a legend or title (a date at midnight without its time)."""
    if isinstance(value, pd.Timestamp) and value == value.normalize():
        return value.strftime("%Y-%m-%d")
    return str(value)


def _panel_title(data: pd.DataFrame, facets: list[Hashable], label: str, rows: np.ndarray) -> str:
    """A panel's title: the facet values, named when they are not text ("month = 3")."""
    textual = all(
        pd.api.types.is_string_dtype(data[col]) or isinstance(data[col].dtype, pd.CategoricalDtype)
        for col in facets
    )
    if textual:
        return label
    values = data[facets].iloc[rows[0]]
    return ", ".join(f"{col} = {_text(value)}" for col, value in zip(facets, values, strict=True))


_COLOUR_KEYWORDS = ("c", "color", "colors", "facecolor", "fc")


class _Series:
    """One thing drawn: the rows of one ``color`` value (or group) for one ``y``."""

    __slots__ = ("colour", "item", "name", "number", "rows")

    def __init__(self, number: int, name: str, item: Hashable, rows: np.ndarray, colour: Any):
        self.number, self.name, self.item, self.rows, self.colour = (
            number,
            name,
            item,
            rows,
            colour,
        )

    def within(self, panel: np.ndarray) -> _Series:
        return _Series(self.number, self.name, self.item, self.rows[panel[self.rows]], self.colour)


def plot(
    x: Hashable | None = None,
    y: Hashable | Sequence[Hashable] | None = None,
    *,
    kind: str = "line",
    color: Hashable | Sequence[Hashable] | None = None,
    facet: Hashable | Sequence[Hashable] | None = None,
    ncols: int | None = None,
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
    facet : str or list of str, optional
        Column(s) splitting the rows into small multiples: one panel per value,
        sharing their axes, with one legend. A series keeps its colour in
        every panel.
    ncols : int, optional
        Panels per row with ``facet`` (default: up to 3).
    title : str, optional
        Chart title (the figure title with ``facet``).
    ax : matplotlib Axes, optional
        Draw on this Axes instead of a new figure (not with ``facet``).
    **kwargs
        Passed to the matplotlib call (``ax.plot``, ``ax.scatter``, ``ax.bar``,
        ``ax.hist``, ``ax.boxplot`` or ``ax.fill_between``), e.g.
        ``alpha=0.5``, ``marker="o"``, ``bins=20``.

    Returns
    -------
    Verb
        Applying it returns the matplotlib Axes, or with ``facet`` an array
        with the Axes of each panel.

    Examples
    --------
    >>> sales >> group_by("store") >> plot("date", "revenue")
    >>> sales >> plot("date", "revenue", color="store", facet="region")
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
    facets = _as_list(facet)
    if facets and ax is not None:
        raise PipeFrameValueError("plot(): facet= draws its own figure, so ax= cannot be used")
    if ncols is not None:
        if not facets:
            raise PipeFrameValueError("plot(ncols=...) only applies with facet=")
        if isinstance(ncols, bool) or not isinstance(ncols, int) or ncols < 1:
            raise PipeFrameValueError(f"plot(ncols=...) must be a whole number >= 1, got {ncols!r}")
    scope = capture_scope(*[item for item in ys if isinstance(item, str)])

    def apply(df: Any) -> Any:
        grouped = isinstance(df, GroupBy)
        data = df._df._data if grouped else _frame(df, "plot")
        by = colours or (df.group_columns if grouped else [])
        codes = group_codes(df._grouped) if grouped else None
        if x is not None:
            _check_columns(data, [x])
        _check_columns(data, facets)
        targets = ys
        if not targets and kind in _DISTRIBUTIONS and x is not None:
            targets = [x]
        if not targets:
            used = {x, *by, *facets}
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

        plt = _pyplot()
        cycle = plt.rcParams["axes.prop_cycle"].by_key().get("color", [])
        pairs = [(label, item, rows) for label, rows in _series_keys(data, by) for item in targets]
        if cycle and len(pairs) > len(cycle):
            warnings.warn(
                f"plot() is drawing {len(pairs)} series with {len(cycle)} colours, so colours "
                "repeat; filter the data or split it into several charts",
                UserWarning,
                stacklevel=2,
            )
        fixed = bool(cycle) and not any(key in kwargs for key in _COLOUR_KEYWORDS)
        series = [
            _Series(
                number,
                str(item) if label is None else label if len(targets) == 1 else f"{label}: {item}",
                item,
                rows,
                cycle[number % len(cycle)] if fixed else None,  # same colour in every panel
            )
            for number, (label, item, rows) in enumerate(pairs)
        ]
        shared = _Shared(kind, xs, series, values, kwargs)

        if facets:
            panels = _series_keys(data, facets)
            axes_list, figure = _panel_grid(plt, len(panels), ncols, kind)
        else:
            panels = [(None, np.arange(len(data)))]
            axes_list = [ax if ax is not None else plt.subplots()[1]]
            figure = None
        for (label, rows), axes in zip(panels, axes_list, strict=True):
            inside = np.zeros(len(data), dtype=bool)
            inside[rows] = True
            _draw(axes, kind, x, xs, [one.within(inside) for one in series], values, shared, kwargs)
            if label is not None:
                axes.set_title(_panel_title(data, facets, label, rows))

        x_name, y_name = _axis_names(kind, x, targets)
        legend_title = ", ".join(map(str, by)) if by and len(targets) == 1 else None
        if figure is None:
            axes = axes_list[0]
            if x_name is not None:
                axes.set_xlabel(str(x_name))
            if y_name is not None:
                axes.set_ylabel(str(y_name))
            if title is not None:
                axes.set_title(title)
            if len(series) > 1 and kind != "box":
                axes.legend(title=legend_title)
            return axes
        if x_name is not None:
            figure.supxlabel(str(x_name))
        if y_name is not None:
            figure.supylabel(str(y_name))
        if title is not None:
            figure.suptitle(title)
        if len(series) > 1 and kind != "box":
            handles: dict[str, Any] = {}
            for axes in axes_list:
                for handle, name in zip(*axes.get_legend_handles_labels(), strict=True):
                    handles.setdefault(name, handle)
            names = [one.name for one in series if one.name in handles]
            figure.legend(
                [handles[name] for name in names],
                names,
                title=legend_title,
                loc="outside right upper",
            )
        return np.array(axes_list, dtype=object)

    args: tuple[Any, ...] = ()
    shown: dict[str, Any] = {}
    if x is not None:
        args = (x,) if y is None else (x, y)
    elif y is not None:
        shown["y"] = y
    if kind != "line":
        shown["kind"] = kind
    options = (("color", color), ("facet", facet), ("ncols", ncols), ("title", title))
    shown.update({key: value for key, value in options if value is not None})
    return Verb(apply, "plot", args, {**shown, **kwargs})


def _axis_names(kind: str, x: Hashable | None, targets: list[Hashable]) -> tuple[Any, Any]:
    x_name = x if x is not None and kind not in _DISTRIBUTIONS else None
    y_name = targets[0] if len(targets) == 1 else None
    if kind == "hist":
        x_name, y_name = y_name, "count"
    if kind == "box":
        x_name = None
    if kind == "barh":
        x_name, y_name = y_name, x_name
    return x_name, y_name


def _panel_grid(plt: Any, count: int, ncols: int | None, kind: str) -> tuple[list[Any], Any]:
    """A figure of ``count`` panels sharing their axes, and its Axes in reading order."""
    cols = ncols or min(3, max(count, 1))
    rows = -(-max(count, 1) // cols)
    width, height = plt.rcParams["figure.figsize"]
    figure = plt.figure(
        layout="constrained", figsize=(width * 0.6 * cols + 1.5, height * 0.6 * rows + 0.5)
    )
    grid = figure.subplots(rows, cols, sharex=True, sharey=True, squeeze=False).ravel()
    for unused in grid[count:]:
        figure.delaxes(unused)
    used = list(grid[:count])
    for number, axes in enumerate(used):  # no panel below: show this one's x labels
        if number + cols >= count:
            axes.xaxis.set_tick_params(labelbottom=True)
    return used, figure


class _Shared:
    """What every panel shares: bar categories, histogram bins, box positions."""

    def __init__(
        self,
        kind: str,
        xs: pd.Series,
        series: list[_Series],
        values: dict[Hashable, pd.Series],
        kwargs: dict[str, Any],
    ) -> None:
        self.categories: Any = None
        self.bins: Any = kwargs.get("bins", 10)
        if kind in ("bar", "barh"):
            categories = pd.unique(xs.to_numpy())
            with contextlib.suppress(TypeError):  # values that cannot be compared keep their order
                categories = np.sort(categories)
            self.categories = categories
        elif kind == "hist" and not isinstance(self.bins, Sequence | np.ndarray):
            samples = [values[one.item].iloc[one.rows].dropna() for one in series]
            pooled = pd.concat(samples) if samples else pd.Series(dtype=float)
            if pd.api.types.is_numeric_dtype(pooled) and len(pooled):  # the same bins for all
                self.bins = np.histogram_bin_edges(pooled.to_numpy(dtype=float), bins=self.bins)
        self.count = len(series)


def _colour(one: _Series) -> dict[str, Any]:
    return {} if one.colour is None else {"color": one.colour}


def _draw(
    axes: Any,
    kind: str,
    x: Hashable | None,
    xs: pd.Series,
    series: list[_Series],
    values: dict[Hashable, pd.Series],
    shared: _Shared,
    kwargs: dict[str, Any],
) -> None:
    if kind == "box":
        present = [one for one in series if len(one.rows)]
        samples = [values[one.item].iloc[one.rows].dropna().to_numpy() for one in present]
        if samples:
            axes.boxplot(samples, positions=[one.number + 1 for one in present], **kwargs)
        positions = np.arange(1, shared.count + 1)
        axes.set_xticks(positions, [one.name for one in series])
        axes.set_xlim(0.5, shared.count + 0.5)
        return
    if kind == "hist":
        options = {"alpha": 0.5 if shared.count > 1 else 1.0, **kwargs, "bins": shared.bins}
        for one in series:
            if len(one.rows):
                sample = values[one.item].iloc[one.rows].dropna().to_numpy()
                axes.hist(sample, label=one.name, **_colour(one), **options)
        return
    if kind in ("bar", "barh"):
        _bars(axes, kind, xs, series, values, shared, kwargs)
        return
    for one in series:
        if not len(one.rows):
            continue
        xv, yv = xs.iloc[one.rows], values[one.item].iloc[one.rows]
        if kind in _ORDERED and x is not None:
            order = np.argsort(xv.to_numpy(), kind="stable")
            xv, yv = xv.iloc[order], yv.iloc[order]
        if kind == "line":
            axes.plot(xv.to_numpy(), yv.to_numpy(), label=one.name, **_colour(one), **kwargs)
        elif kind == "scatter":
            axes.scatter(xv.to_numpy(), yv.to_numpy(), label=one.name, **_colour(one), **kwargs)
        else:
            options = {"alpha": 0.4 if shared.count > 1 else 0.8, **kwargs}
            axes.fill_between(
                xv.to_numpy(), yv.to_numpy(), label=one.name, **_colour(one), **options
            )
    if x is not None and pd.api.types.is_datetime64_any_dtype(xs):  # short, non-overlapping dates
        dates = importlib.import_module("matplotlib.dates")
        locator = dates.AutoDateLocator()
        axes.xaxis.set_major_locator(locator)
        axes.xaxis.set_major_formatter(dates.ConciseDateFormatter(locator))


def _bars(
    axes: Any,
    kind: str,
    xs: pd.Series,
    series: list[_Series],
    values: dict[Hashable, pd.Series],
    shared: _Shared,
    kwargs: dict[str, Any],
) -> None:
    """Side-by-side bars: one slot per category, one bar per series in it."""
    categories = shared.categories
    positions = np.arange(len(categories))
    width = 0.8 / shared.count
    draw = axes.barh if kind == "barh" else axes.bar
    for one in series:
        if not len(one.rows):
            continue
        heights = (
            pd.Series(
                values[one.item].iloc[one.rows].to_numpy(), index=xs.iloc[one.rows].to_numpy()
            )
            .groupby(level=0, sort=False)
            .sum()
            .reindex(categories)
        )
        offset = (one.number - (shared.count - 1) / 2) * width
        draw(
            positions + offset,
            heights.to_numpy(dtype=float),
            width,
            label=one.name,
            **_colour(one),
            **kwargs,
        )
    labels = list(pd.Index(categories).astype(str))  # dates as 2024-01-01, not timestamps
    if kind == "barh":
        axes.set_yticks(positions, labels)
        if not axes.yaxis_inverted():  # first category at the top, like a table
            axes.invert_yaxis()
    else:
        axes.set_xticks(positions, labels)


__all__ = ["KINDS", "plot"]
