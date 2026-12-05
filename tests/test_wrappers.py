"""DataFrame / Series / Index wrappers and error messages."""

import copy
import pickle

import numpy as np
import pandas as pd
import pytest

import pipeframe
from pipeframe import DataFrame, Series
from pipeframe.exceptions import PipeFrameColumnError


def test_version_comes_from_package_metadata():
    assert pipeframe.__version__ != "0.2.1"
    assert pipeframe.__version__[0].isdigit()


def test_series_arithmetic_including_reflected_and_logical():
    s = DataFrame({"x": [1, 2, 3]})["x"]
    assert (2 * s).to_list() == [2, 4, 6]
    assert (10 - s).to_list() == [9, 8, 7]
    assert (s + s).to_list() == [2, 4, 6]
    assert (-s).to_list() == [-1, -2, -3]
    assert ((s > 1) & (s < 3)).to_list() == [False, True, False]
    assert (~(s > 1)).to_list() == [True, False, False]
    assert (s > 0).all()
    assert np.asarray(s).tolist() == [1, 2, 3]


def test_series_operations_align_on_index():
    a = Series([1, 2], index=["x", "y"])
    b = Series([10, 20], index=["y", "x"])
    assert (a + b).to_list() == [21, 12]


def test_unwrapped_pandas_methods_fall_through():
    df = DataFrame({"x": [1.26, 2.5]})
    assert df["x"].round(1).to_list() == [1.3, 2.5]
    assert isinstance(df.astype(int), DataFrame)
    assert isinstance(df.assign(y=lambda d: d.x * 2), DataFrame)
    assert "round" in dir(df["x"])
    with pytest.raises(AttributeError, match="nonexistent"):
        _ = df.nonexistent


def test_indexers_and_accessors_are_not_wrapped_as_methods():
    data = DataFrame({"a": [10, 20, 30]}, index=["x", "y", "z"])
    column = data["a"]
    assert column.iloc[0] == 10
    assert column.loc["y"] == 20
    assert column.iat[2] == 30
    assert data.at["z", "a"] == 30
    assert column.iloc[1:].tolist() == [20, 30]
    assert data.loc["x", "a"] == 10
    assert callable(column.plot.line)
    assert callable(data.plot.bar)


def test_copy_and_pickle_round_trip():
    df = DataFrame({"x": [1, 2]})
    assert copy.deepcopy(df).to_dict() == df.to_dict()
    assert pickle.loads(pickle.dumps(df)).to_dict() == df.to_dict()


def test_index_protocols():
    df = DataFrame({"a": [1], "b": [2]})
    assert "a" in df.columns
    assert "z" not in df.columns
    assert list(df.columns) == ["a", "b"]
    assert df.columns.tolist() == ["a", "b"]
    assert "a" in df


def test_html_repr_for_notebooks():
    assert "<table" in DataFrame({"a": [1]})._repr_html_()


def test_column_error_messages():
    err = PipeFrameColumnError("salry", ["name", "salary"])
    assert str(err).startswith("Column 'salry' not found. Did you mean 'salary'?")
    multi = PipeFrameColumnError(["a", "b"], ["c"])
    assert str(multi).startswith("Columns ['a', 'b'] not found")
    assert isinstance(err, KeyError)


def test_getitem_errors_suggest():
    df = DataFrame(pd.DataFrame({"salary": [1]}))
    with pytest.raises(PipeFrameColumnError, match="Did you mean 'salary'"):
        df["salry"]
