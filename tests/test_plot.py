"""plot(): the pipeline-ending chart verb (drawn off-screen with the Agg backend)."""

import numpy as np
import pandas as pd
import pytest

matplotlib = pytest.importorskip("matplotlib")
matplotlib.use("Agg")
plt = pytest.importorskip("matplotlib.pyplot")

from pipeframe import DataFrame, define, group_by, plot, summarize  # noqa: E402
from pipeframe.exceptions import PipeFrameColumnError, PipeFrameValueError  # noqa: E402


@pytest.fixture(autouse=True)
def _close_figures():
    yield
    plt.close("all")


@pytest.fixture
def sales() -> DataFrame:
    rng = np.random.default_rng(0)
    frame = pd.DataFrame(
        {
            "store": np.repeat(["a", "b", "c"], 10),
            "date": np.tile(pd.date_range("2024-01-01", periods=10), 3),
            "revenue": rng.uniform(100, 200, 30).round(1),
        }
    )
    return DataFrame(frame.sample(frac=1, random_state=1))  # rows out of order


def test_line_per_group_in_x_order(sales):
    ax = sales >> group_by("store") >> plot("date", "revenue")
    lines = ax.get_lines()
    assert [line.get_label() for line in lines] == ["a", "b", "c"]
    xs = lines[0].get_xdata()
    assert all(np.diff(matplotlib.dates.date2num(xs)) > 0)  # drawn left to right
    assert ax.get_xlabel() == "date"
    assert ax.get_ylabel() == "revenue"
    assert ax.get_legend().get_title().get_text() == "store"


def test_expressions_and_color(sales):
    ax = sales >> plot("date", "revenue / 100", color="store", title="Revenue")
    assert len(ax.get_lines()) == 3
    assert ax.get_ylabel() == "revenue / 100"
    assert ax.get_title() == "Revenue"
    assert max(ax.get_lines()[0].get_ydata()) <= 2
    centred = sales >> group_by("store") >> plot("date", "revenue - mean(revenue)")
    for line in centred.get_lines():
        assert abs(np.mean(line.get_ydata())) < 1e-9  # mean taken per store


def test_single_series_has_no_legend(sales):
    ax = sales >> plot("date", "revenue", kind="scatter")
    assert ax.get_legend() is None
    assert len(ax.collections) == 1


def test_bars(sales):
    totals = sales >> group_by("store") >> summarize(total="sum(revenue)", avg="mean(revenue)")
    ax = totals >> plot("store", "total", kind="bar")
    assert len(ax.patches) == 3
    assert [tick.get_text() for tick in ax.get_xticklabels()] == ["a", "b", "c"]
    heights = [patch.get_height() for patch in ax.patches]
    assert heights == pytest.approx(totals["total"].to_list())
    side = totals >> plot("store", ["total", "avg"], kind="barh")
    assert len(side.patches) == 6
    assert [text.get_text() for text in side.get_legend().get_texts()] == ["total", "avg"]
    assert side.yaxis_inverted()  # first category on top


def test_bars_sum_repeated_categories_and_format_dates(sales):
    ax = sales >> plot("date", "revenue", kind="bar", color="store")
    assert len(ax.patches) == 30  # 10 dates x 3 stores
    assert ax.get_xticklabels()[0].get_text() == "2024-01-01"
    whole = sales >> plot("store", "revenue", kind="bar")
    assert whole.patches[0].get_height() == pytest.approx(
        sales.to_pandas().query("store == 'a'")["revenue"].sum()
    )


def test_distributions(sales):
    hist = sales >> plot(y="revenue", kind="hist", color="store", bins=5)
    assert len(hist.patches) == 15
    assert hist.get_xlabel() == "revenue"
    assert hist.get_ylabel() == "count"
    from_x = sales >> plot("revenue", kind="hist")
    assert from_x.get_xlabel() == "revenue"
    box = sales >> plot(y="revenue", kind="box", color="store")
    assert [tick.get_text() for tick in box.get_xticklabels()] == ["a", "b", "c"]


def test_area_and_default_columns(sales):
    ax = sales >> plot("date", "revenue", kind="area", color="store")
    assert len(ax.collections) == 3
    numbers = DataFrame({"x": [1, 2, 3], "y": [2.0, 3.0, 1.0], "z": [1, 1, 1], "s": list("abc")})
    default = numbers >> plot("x")  # every other numeric column
    assert [line.get_label() for line in default.get_lines()] == ["y", "z"]


def test_existing_axes_and_kwargs(sales):
    _, (left, right) = plt.subplots(1, 2)
    ax = sales >> plot("date", "revenue", ax=right, color="store", linewidth=3)
    assert ax is right
    assert not left.get_lines()
    assert ax.get_lines()[0].get_linewidth() == 3


def test_too_many_series_warns():
    data = DataFrame({"g": [str(i) for i in range(12)], "t": range(12), "v": range(12)})
    with pytest.warns(UserWarning, match="colours repeat"):
        data >> plot("t", "v", color="g")


@pytest.fixture
def regional(sales) -> DataFrame:
    return sales >> define(
        region=lambda d: d["store"].map({"a": "north", "b": "north", "c": "south"})
    )


def test_facets_share_axes_colours_and_legend(regional):
    axes = regional >> plot("date", "revenue", color="store", facet="region")
    assert isinstance(axes, np.ndarray)
    assert [panel.get_title() for panel in axes] == ["north", "south"]
    cycle = plt.rcParams["axes.prop_cycle"].by_key()["color"]
    north, south = (panel.get_lines() for panel in axes)
    assert [line.get_label() for line in north] == ["a", "b"]
    same = matplotlib.colors.same_color
    assert same(north[0].get_color(), cycle[0])
    assert same(south[0].get_color(), cycle[2])  # store c keeps its colour, not panel order
    figure = axes[0].figure
    legend = figure.legends[0]
    assert [text.get_text() for text in legend.get_texts()] == ["a", "b", "c"]
    assert legend.get_title().get_text() == "store"
    assert axes[0].get_legend() is None
    assert axes[0].get_shared_y_axes().joined(axes[0], axes[1])


def test_facets_share_bins_and_categories(regional):
    hist = regional >> plot(y="revenue", kind="hist", facet="region", bins=4)
    lefts = [[patch.get_x() for patch in panel.patches] for panel in hist]
    assert lefts[0] == pytest.approx(lefts[1])  # same bin edges in every panel
    bars = regional >> plot("store", "revenue", kind="bar", facet="region")
    labels = [[tick.get_text() for tick in panel.get_xticklabels()] for panel in bars]
    assert labels == [["a", "b", "c"], ["a", "b", "c"]]  # categories in the same place


def test_facet_grid_layout(regional):
    four = (
        regional >> define(part="date.dt.day % 4") >> plot("date", "revenue", facet="part", ncols=3)
    )
    assert len(four) == 4
    assert len(four[0].figure.axes) == 4  # the unused fifth and sixth panels are removed
    assert four[0].get_title() == "part = 0"  # numbers are named; text values stand alone
    stacked = regional >> plot("date", "revenue", facet="region", ncols=1, title="Revenue")
    assert stacked[0].get_position().y0 > stacked[1].get_position().y0
    assert "Revenue" in [text.get_text() for text in stacked[0].figure.texts]


def test_own_colour_keyword_is_respected(sales):
    ax = sales >> plot("date", "revenue", kind="scatter", color="store", c="black")
    assert all(
        matplotlib.colors.same_color(group.get_facecolor()[0], "black") for group in ax.collections
    )


def test_errors_and_repr(sales):
    _, ax = plt.subplots()
    with pytest.raises(PipeFrameValueError, match="ax= cannot be used"):
        plot("date", "revenue", facet="store", ax=ax)
    with pytest.raises(PipeFrameValueError, match="only applies with facet"):
        plot("date", "revenue", ncols=2)
    for bad in (0, True, 1.5):
        with pytest.raises(PipeFrameValueError, match="whole number"):
            plot("date", "revenue", facet="store", ncols=bad)
    with pytest.raises(PipeFrameColumnError):
        sales >> plot("date", "revenue", facet="nope")
    assert repr(plot("date", "revenue", facet="region", ncols=2)) == (
        "plot('date', 'revenue', facet='region', ncols=2)"
    )
    with pytest.raises(PipeFrameValueError, match="must be one of"):
        plot("date", "revenue", kind="pie")
    with pytest.raises(PipeFrameColumnError):
        sales >> plot("nope", "revenue")
    with pytest.raises(PipeFrameValueError, match="no numeric column"):
        DataFrame({"s": ["a"]}) >> plot()
    assert repr(plot("date", "revenue", kind="bar", color="store")) == (
        "plot('date', 'revenue', kind='bar', color='store')"
    )
    assert repr(plot(y="revenue", kind="hist", bins=5)) == "plot(y='revenue', kind='hist', bins=5)"
