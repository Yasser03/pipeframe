"""Joins and binding."""

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    anti_join,
    bind_cols,
    bind_rows,
    cross_join,
    filter,
    full_join,
    group_by,
    inner_join,
    left_join,
    right_join,
    semi_join,
)
from pipeframe.exceptions import (
    PipeFrameColumnError,
    PipeFrameTypeError,
    PipeFrameValueError,
)


@pytest.fixture
def orders() -> DataFrame:
    return DataFrame(
        {"order_id": [1, 2, 3, 4], "customer_id": [10, 20, 10, 99], "amount": [5.0, 7.5, 2.0, 1.0]}
    )


@pytest.fixture
def customers() -> DataFrame:
    return DataFrame({"customer_id": [10, 20, 30], "name": ["Ann", "Bob", "Cy"]})


def records(frame):
    return frame.to_dict("records")


def test_left_join_keeps_every_row_of_x(orders, customers):
    out = orders >> left_join(customers, by="customer_id")
    assert list(out.columns) == ["order_id", "customer_id", "amount", "name"]
    assert out["name"].to_list()[:3] == ["Ann", "Bob", "Ann"]
    assert pd.isna(out["name"].to_list()[3])


def test_join_kinds(orders, customers):
    assert len(orders >> inner_join(customers, by="customer_id")) == 3
    assert len(orders >> right_join(customers, by="customer_id")) == 4  # Ann twice, Bob, Cy
    assert len(orders >> full_join(customers, by="customer_id")) == 5


def test_natural_join_uses_common_columns(orders, customers):
    pd.testing.assert_frame_equal(
        (orders >> left_join(customers)).to_pandas(),
        (orders >> left_join(customers, by="customer_id")).to_pandas(),
    )


def test_on_is_an_alias_of_by(orders, customers):
    pd.testing.assert_frame_equal(
        (orders >> left_join(customers, on="customer_id")).to_pandas(),
        (orders >> left_join(customers, by="customer_id")).to_pandas(),
    )


def test_differently_named_keys(orders, customers):
    people = customers.to_pandas().rename(columns={"customer_id": "id"})
    by_dict = orders >> left_join(people, by={"customer_id": "id"})
    assert list(by_dict.columns) == ["order_id", "customer_id", "amount", "name"]  # one key
    pair = orders >> left_join(people, left_on="customer_id", right_on="id", keep=True)
    assert "id" in pair.columns
    full = orders >> full_join(people, by={"customer_id": "id"})
    assert sorted(full["customer_id"].to_list()) == [10, 10, 20, 30, 99]  # y-only key filled


def test_suffixes_and_validate(orders, customers):
    extra = customers.to_pandas().assign(amount=0)
    out = orders >> left_join(extra, by="customer_id", suffix=("", "_customer"))
    assert {"amount", "amount_customer"} <= set(out.columns)
    with pytest.raises(PipeFrameValueError, match="one-to-one"):
        orders >> left_join(customers, by="customer_id", validate="1:1")


def test_eager_and_positional_forms(orders, customers):
    eager = left_join(orders, customers, by="customer_id")
    positional = orders >> left_join(customers, "customer_id")
    pd.testing.assert_frame_equal(eager.to_pandas(), positional.to_pandas())


def test_plain_pandas_tables(orders, customers):
    out = orders.to_pandas() >> inner_join(customers.to_pandas(), by="customer_id")
    assert isinstance(out, DataFrame)
    assert len(out) == 3


def test_join_errors(orders, customers):
    with pytest.raises(PipeFrameColumnError, match="Did you mean 'customer_id'"):
        orders >> left_join(customers, by="customer_idd")
    with pytest.raises(PipeFrameValueError, match="No common columns"):
        orders >> left_join(DataFrame({"x": [1]}))
    with pytest.raises(PipeFrameTypeError, match="ungroup"):
        orders >> group_by("customer_id") >> left_join(customers)
    with pytest.raises(PipeFrameTypeError, match="DataFrame to join with"):
        left_join("customers")


def test_filtering_joins_keep_x_rows_without_duplicates(orders, customers):
    many = DataFrame({"customer_id": [10, 10, 10]})  # duplicates must not multiply rows
    kept = customers >> semi_join(many, by="customer_id")
    assert records(kept) == [{"customer_id": 10, "name": "Ann"}]
    never_ordered = customers >> anti_join(orders, by="customer_id")
    assert never_ordered["name"].to_list() == ["Cy"]
    assert list(never_ordered.index) == [2]  # original index kept, like filter()


def test_inner_join_keeps_left_then_right_order():
    rng = np.random.default_rng(7)
    x = pd.DataFrame(
        {"id": np.arange(60), "key": rng.integers(0, 5, 60), "v": rng.uniform(0, 1, 60)}
    )
    y = DataFrame({"key": [0, 1, 2, 3, 3], "label": list("ppqqr")})
    out = DataFrame(x[x["v"] > 0.3]) >> inner_join(y, by="key")  # filtered: gaps in the index
    expected = [
        (row.id, label)
        for row in x[x["v"] > 0.3].itertuples()
        for key, label in zip([0, 1, 2, 3, 3], "ppqqr", strict=True)
        if key == row.key
    ]
    assert list(zip(out["id"].to_list(), out["label"].to_list(), strict=True)) == expected
    assert list(out.index) == list(range(len(out)))


def test_join_on_empty_table_keeps_column_order():
    x = DataFrame({"a": pd.Series([], dtype="int64"), "k": pd.Series([], dtype="int64"), "b": []})
    y = DataFrame({"k": [1], "c": [2]})
    for join in (inner_join, left_join):
        assert list((x >> join(y, by="k")).columns) == ["a", "k", "b", "c"]


def test_cross_join():
    sizes = DataFrame({"size": ["S", "M"]})
    colours = DataFrame({"colour": ["red", "blue", "green"]})
    out = sizes >> cross_join(colours)
    assert len(out) == 6
    assert records(out)[:2] == [{"size": "S", "colour": "red"}, {"size": "S", "colour": "blue"}]


def test_joins_compose_into_pipelines(orders, customers):
    report = left_join(customers, by="customer_id") >> filter("name.notna()")
    assert repr(report).startswith("left_join(<table 3x2>, by='customer_id') >> filter(")
    assert len(orders >> report) == 3


def test_bind_rows(orders):
    more = DataFrame({"order_id": [5], "note": ["rush"]})
    out = orders >> bind_rows(more, id="source")
    assert list(out.columns) == ["source", "order_id", "customer_id", "amount", "note"]
    assert out["source"].to_list() == [1, 1, 1, 1, 2]
    assert list(out.index) == list(range(5))
    assert pd.isna(out["amount"].to_list()[-1])


def test_bind_rows_with_empty_table(orders):
    out = orders >> bind_rows(orders.to_pandas().iloc[0:0])
    assert len(out) == 4


def test_bind_cols(orders):
    flags = pd.DataFrame({"flag": [True, False, True, False]}, index=[7, 8, 9, 10])
    out = orders >> bind_cols(flags)  # rows matched by position, not index
    assert out["flag"].to_list() == [True, False, True, False]
    with pytest.raises(PipeFrameValueError, match="same number of rows"):
        orders >> bind_cols(DataFrame({"x": [1]}))
    with pytest.raises(PipeFrameValueError, match="duplicate"):
        orders >> bind_cols(DataFrame({"amount": np.zeros(4)}))
