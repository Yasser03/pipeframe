"""Behaviour that must hold on every supported pandas version (2.0 - 3.x).

pytest is configured to turn FutureWarning into errors, so any pandas
deprecation hit by these code paths fails the suite.
"""

import io
import warnings

import numpy as np
import pytest

from pipeframe import (
    DataFrame,
    Series,
    pivot_longer,
    pivot_wider,
    read_csv,
    separate,
    stack,
    unite,
)


def test_fillna_value_and_method():
    df = DataFrame({"a": [1.0, np.nan, np.nan, 4.0]})
    assert df.fillna(0)["a"].to_list() == [1.0, 0.0, 0.0, 4.0]
    assert df.fillna(method="ffill")["a"].to_list() == [1.0, 1.0, 1.0, 4.0]
    assert df.fillna(method="bfill", limit=1)["a"].to_list()[1:3] == [
        pytest.approx(np.nan, nan_ok=True),
        4.0,
    ]
    s = Series([np.nan, 2.0])
    assert s.fillna(method="bfill").to_list() == [2.0, 2.0]


def test_fillna_inplace():
    df = DataFrame({"a": [1.0, np.nan]})
    assert df.fillna(5, inplace=True) is None
    assert df["a"].to_list() == [1.0, 5.0]


def test_map_and_applymap():
    df = DataFrame({"a": [1, 2]})
    assert df.map(lambda v: v * 10)["a"].to_list() == [10, 20]
    assert df.applymap(str)["a"].to_list() == ["1", "2"]


def test_series_apply_convert_dtype():
    s = Series([1, 2])
    assert s.apply(lambda v: v + 1).to_list() == [2, 3]
    assert s.apply(lambda v: v, convert_dtype=False).to_list() == [1, 2]


def test_stack_drops_missing_like_before():
    df = DataFrame({"A": [1.0, np.nan], "B": [2.0, 3.0]})
    assert len(df >> stack()) == 3
    assert len(df >> stack(dropna=False)) == 4


def test_read_csv_does_not_forward_deprecated_arguments():
    out = read_csv(io.StringIO("a,b\n1,2\n"))
    assert out.to_dict("records") == [{"a": 1, "b": 2}]


def test_read_parquet_round_trip(tmp_path):
    pytest.importorskip("pyarrow")
    from pipeframe import read_parquet

    path = tmp_path / "data.parquet"
    DataFrame({"a": [1, 2], "b": ["x", None]}).to_parquet(path)
    out = read_parquet(path)  # pandas 3 rejected the old use_nullable_dtypes argument
    assert out["a"].to_list() == [1, 2]
    assert read_parquet(path, columns=["b"]).columns.tolist() == ["b"]
    nullable = read_parquet(path, use_nullable_dtypes=True)
    assert str(nullable["a"].dtype) == "Int64"


def test_separate_convert_and_merge():
    df = DataFrame({"s": ["1-2", "3-4-5", "6"]})
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        out = df >> separate("s", into=["a", "b"], sep="-", convert=True)
    assert out["a"].to_list() == [1, 3, 6]
    merged = df >> separate("s", into=["a", "rest"], sep="-", extra="merge", fill="right")
    assert merged["rest"].to_list() == ["2", "4-5", None]


def test_separate_warns_on_extra_pieces():
    df = DataFrame({"s": ["a b c"]})
    with pytest.warns(UserWarning, match="more pieces"):
        df >> separate("s", into=["x", "y"])


def test_unite_with_missing_values():
    df = DataFrame({"a": ["x", None], "b": [1.0, np.nan]})
    assert (df >> unite("ab", ["a", "b"], sep="-"))["ab"].to_list() == ["x-1.0", "nan-nan"]
    assert (df >> unite("ab", ["a", "b"], na_rm=True))["ab"].to_list() == ["x_1.0", ""]


def test_pivot_longer_row_order_and_name_splitting():
    df = DataFrame({"id": [1, 2], "math_2023": [90, 80], "math_2024": [95, 85]})
    long = df >> pivot_longer(cols=["math_2023", "math_2024"], names_to="key")
    assert long["id"].to_list() == [1, 1, 2, 2]  # cols_vary='fastest' (documented default)
    slowest = df >> pivot_longer(cols=["math_2023", "math_2024"], cols_vary="slowest")
    assert slowest["id"].to_list() == [1, 2, 1, 2]

    split = df >> pivot_longer(
        cols=["math_2023", "math_2024"], names_to=["subject", "year"], names_sep="_"
    )
    assert list(split.columns) == ["id", "subject", "year", "value"]
    assert split["year"].to_list() == ["2023", "2024", "2023", "2024"]

    pattern = df >> pivot_longer(
        cols=["math_2023", "math_2024"], names_to=["year"], names_pattern=r"math_(\d+)"
    )
    assert pattern["year"].to_list() == ["2023", "2024", "2023", "2024"]


def test_pivot_wider_round_trip():
    long = DataFrame({"id": [1, 1, 2, 2], "m": ["h", "w", "h", "w"], "v": [170, 70, 180, 80]})
    wide = long >> pivot_wider(id_cols="id", names_from="m", values_from="v")
    assert wide.to_dict("records") == [{"id": 1, "h": 170, "w": 70}, {"id": 2, "h": 180, "w": 80}]
