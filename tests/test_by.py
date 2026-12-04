"""by=: grouping for a single verb (dplyr's .by)."""

import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    GroupBy,
    define,
    filter,
    group_by,
    lazy,
    reframe,
    slice_max,
    slice_min,
    summarize,
    where,
)
from pipeframe.exceptions import PipeFrameColumnError, PipeFrameValueError


@pytest.fixture
def sales() -> DataFrame:
    return DataFrame(
        {
            "store": ["b", "a", "b", "a", "c"],
            "month": [1, 1, 2, 1, 1],
            "revenue": [5, 1, 3, 4, 2],
        }
    )


def col(frame, name):
    return frame[name].to_list()


def test_summarize_by_matches_group_by(sales):
    out = sales >> summarize(total="sum(revenue)", n="n()", by="store")
    assert isinstance(out, DataFrame)
    expected = sales >> group_by("store") >> summarize(total="sum(revenue)", n="n()")
    pd.testing.assert_frame_equal(out.to_pandas(), expected.to_pandas())
    two = sales >> summarize(total="sum(revenue)", by=["store", "month"])
    assert list(zip(col(two, "store"), col(two, "month"), strict=True)) == [
        ("a", 1),
        ("b", 1),
        ("b", 2),
        ("c", 1),
    ]


def test_define_and_filter_by_keep_rows_and_ungroup(sales):
    shares = sales >> define(share="revenue / sum(revenue)", rank="row_number()", by="store")
    assert isinstance(shares, DataFrame)
    assert col(shares, "store") == ["b", "a", "b", "a", "c"]  # row order kept
    assert col(shares, "share") == pytest.approx([0.625, 0.2, 0.375, 0.8, 1.0])
    assert col(shares, "rank") == [1, 1, 2, 2, 1]
    best = sales >> filter("revenue == max(revenue)", by="store")
    assert isinstance(best, DataFrame)
    assert list(best.index) == [0, 3, 4]
    assert list((sales >> where("revenue == min(revenue)", by="store")).index) == [1, 2, 4]
    floor = 2
    assert len(sales >> filter("revenue > @floor", by="store")) == 3


def test_slice_and_reframe_by(sales):
    top = sales >> slice_max("revenue", by="store")
    assert isinstance(top, DataFrame)
    assert col(top, "revenue") == [4, 5, 2]
    assert col(sales >> slice_min("revenue", by="store"), "revenue") == [1, 3, 2]
    two = sales >> reframe(top="revenue.nlargest(2)", by="store")
    assert col(two, "store") == ["a", "a", "b", "b", "c"]
    assert col(two, "top") == [4, 1, 5, 3, 2]


def test_by_on_plain_pandas_and_repr(sales):
    out = sales.to_pandas() >> summarize(total="sum(revenue)", by="store")
    assert col(out, "total") == [5, 8, 2]
    assert repr(summarize(total="sum(revenue)", by="store")) == (
        "summarize(total='sum(revenue)', by='store')"
    )
    assert repr(filter("revenue > 1", by=["store"])) == "filter('revenue > 1', by=['store'])"


def test_by_errors(sales):
    with pytest.raises(PipeFrameValueError, match="cannot be used on grouped data"):
        sales >> group_by("month") >> summarize(total="sum(revenue)", by="store")
    with pytest.raises(PipeFrameColumnError):
        sales >> summarize(total="sum(revenue)", by="nope")
    with pytest.raises(PipeFrameValueError, match="at least one column"):
        define(x="1", by=[])
    assert not isinstance(sales >> define(x="revenue * 2"), GroupBy)


def test_lazy_plans_respect_by(sales):
    plan = lazy(sales) >> filter("revenue == max(revenue)", by="store") >> filter("month == 1")
    assert "moved" not in plan.explain()  # an aggregate per store: the rows must stay
    eager = sales >> filter("revenue == max(revenue)", by="store") >> filter("month == 1")
    pd.testing.assert_frame_equal((plan >> lazy_collect()).to_pandas(), eager.to_pandas())


def lazy_collect():
    from pipeframe import collect

    return collect()
