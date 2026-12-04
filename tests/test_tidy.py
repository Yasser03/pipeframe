"""count, drop, pull, sample, missing values, fill and small conveniences."""

import io
from contextlib import redirect_stdout

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    GroupBy,
    Series,
    arrange,
    count,
    drop,
    drop_na,
    fill,
    fill_na,
    group_by,
    order_by,
    peek,
    pull,
    rename,
    replace_na,
    sample,
    slice_max,
    slice_min,
    starts_with,
    where,
)
from pipeframe.exceptions import PipeFrameColumnError, PipeFrameValueError


@pytest.fixture
def df() -> DataFrame:
    return DataFrame(
        {
            "g": ["a", "a", "b", None],
            "x": [1.0, np.nan, np.nan, 4.0],
            "s": ["p", None, "q", "r"],
            "tmp_1": [0, 0, 0, 0],
        }
    )


def test_count(df):
    out = df >> count("g")
    assert out["n"].to_list() == [2, 1, 1]  # missing values form their own group
    assert pd.isna(out["g"].to_list()[-1])
    assert (df >> count())["n"].to_list() == [4]
    ranked = df >> count("g", sort=True, name="rows")
    assert ranked["rows"].to_list() == [2, 1, 1]
    weighted = df >> count("g", wt="x")
    assert weighted["n"].to_list() == [1.0, 0.0, 4.0]
    per_group = df >> group_by("g") >> count()
    assert list(per_group.columns) == ["g", "n"]
    with pytest.raises(PipeFrameValueError, match="already a column"):
        df >> count("g", name="g")


def test_drop(df):
    assert list((df >> drop("s", starts_with("tmp_"))).columns) == ["g", "x"]
    grouped = df >> group_by("g") >> drop("g", "s")
    assert list(grouped.ungroup().columns) == ["g", "x", "tmp_1"]  # grouping column kept
    with pytest.raises(PipeFrameColumnError):
        df >> drop("nope")


def test_pull(df):
    assert isinstance(df >> pull("s"), Series)
    assert (df >> pull()).to_list() == [0, 0, 0, 0]  # last column
    assert (df >> pull(0)).to_list()[:2] == ["a", "a"]
    with pytest.raises(PipeFrameValueError, match="only 4 columns"):
        df >> pull(9)


def test_sample_is_reproducible(df):
    first = df >> sample(n=2, random_state=1)
    second = df >> sample(n=2, random_state=1)
    pd.testing.assert_frame_equal(first.to_pandas(), second.to_pandas())
    assert len(first) == 2
    per_group = df >> group_by("g") >> sample(n=1, random_state=0)
    assert len(per_group) == 2


def test_drop_na(df):
    assert len(df >> drop_na()) == 1
    assert (df >> drop_na("x"))["x"].to_list() == [1.0, 4.0]
    assert len(df >> drop_na("x", "s", how="all")) == 3


def test_fill_na_respects_column_types(df):
    zeros = df >> fill_na(0)  # numbers only fill numeric columns
    assert zeros["x"].to_list() == [1.0, 0.0, 0.0, 4.0]
    assert pd.isna(zeros["s"].to_list()[1])
    filled = df >> fill_na(x=-1, s="?")
    assert filled["s"].to_list() == ["p", "?", "q", "r"]
    assert replace_na is fill_na
    with pytest.raises(PipeFrameValueError):
        fill_na()


def test_fill_directions_and_groups(df):
    assert (df >> fill("x"))["x"].to_list() == [1.0, 1.0, 1.0, 4.0]
    assert (df >> fill("x", direction="up"))["x"].to_list() == [1.0, 4.0, 4.0, 4.0]
    grouped = df >> group_by("g") >> fill("x", direction="downup")
    assert isinstance(grouped, GroupBy)
    values = grouped.ungroup()["x"].to_list()
    assert values[:2] == [1.0, 1.0]
    assert pd.isna(values[2])  # group 'b' has no value to fill from
    assert values[3] == 4.0  # row without a group keeps its value
    with pytest.raises(PipeFrameValueError, match="direction"):
        fill("x", direction="sideways")


def test_fill_time_series():
    readings = DataFrame(
        {
            "sensor": ["s1", "s2", "s1", "s2", "s1"],
            "time": pd.date_range("2024-01-01", periods=5, freq="h"),
            "temp": [20.0, 15.0, np.nan, np.nan, 22.0],
        }
    )
    out = readings >> arrange("time") >> group_by("sensor") >> fill("temp")
    assert out.ungroup()["temp"].to_list() == [20.0, 15.0, 20.0, 15.0, 22.0]


def test_rename_with_dict_and_keywords(df):
    out = df >> rename({"g": "group"}, value="x")
    assert list(out.columns)[:2] == ["group", "value"]


def test_aliases(df):
    assert (df >> where("x > 1"))["x"].to_list() == [4.0]
    assert (df >> order_by("-x"))["x"].to_list()[0] == 4.0


def test_peek_respects_n(df):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        out = df >> peek(n=2)
    assert "n=2" in buffer.getvalue()
    assert out.shape == df.shape
    assert repr(peek(n=2)) == "peek(n=2)"


@pytest.fixture
def pay() -> DataFrame:
    return DataFrame(
        {
            "dept": ["a", "a", "a", "b", "b", None, "b"],
            "salary": [10, 30, 30, 50, 20, 99, np.nan],
            "cost": [1, 2, 3, 4, 5, 6, 7],
        },
        index=list("pqrstuv"),
    )


def test_slice_max_and_min(pay):
    top = pay >> slice_max("salary", n=2)
    assert list(top.index) == ["u", "s"]  # largest first, index kept
    assert list((pay >> slice_min("salary")).index) == ["p"]
    assert list((pay >> slice_max("salary", n=3)).index) == ["u", "s", "q", "r"]  # ties kept
    no_ties = pay >> slice_max("salary", n=3, with_ties=False)
    assert list(no_ties.index) == ["u", "s", "q"]
    assert len(pay >> slice_max("salary", n=0)) == 0


def test_slice_per_group(pay):
    best = pay >> group_by("dept") >> slice_max("salary")
    assert isinstance(best, GroupBy)  # stays grouped, like filter()
    assert list(best.ungroup().index) == ["q", "r", "s"]
    cheapest = pay >> group_by("dept") >> slice_min("salary", with_ties=False)
    assert list(cheapest.ungroup().index) == ["p", "t"]
    half = pay >> group_by("dept") >> slice_max("salary", prop=0.5)  # 1 row of 3, plus ties
    assert list(half.ungroup().index) == ["q", "r", "s"]


def test_slice_by_expression(pay):
    assert list((pay >> slice_max("salary / cost", n=2)).index) == ["u", "q"]
    above = pay >> group_by("dept") >> slice_max("salary - mean(salary)")
    assert list(above.ungroup().index) == ["q", "r", "s"]
    factor = -1
    assert list((pay >> slice_max("salary * @factor")).index) == ["p"]


def test_slice_nullable_and_errors(pay):
    counts = DataFrame({"n": pd.array([1, None, 3, 3, 5], dtype="Int64")})
    assert list((counts >> slice_max("n", n=2)).index) == [4, 2, 3]
    assert repr(slice_max("salary", n=3)) == "slice_max('salary', n=3)"
    with pytest.raises(PipeFrameValueError, match="not both"):
        slice_max("salary", n=1, prop=0.5)
    with pytest.raises(PipeFrameValueError, match="whole number"):
        slice_max("salary", n=-1)
    with pytest.raises(PipeFrameValueError, match="between 0 and 1"):
        slice_min("salary", prop=2)


def test_count_keeps_the_type_of_an_all_missing_key():
    data = DataFrame(pd.DataFrame({"k": pd.Series([None, None], dtype=object), "x": [1, 2]}))
    result = data >> count("k")
    assert result["k"].dtype == object  # pandas 2 alone would give float64
    assert result["n"].to_list() == [2]
