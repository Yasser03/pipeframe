"""summarize(): grouped and ungrouped aggregation."""

import numpy as np
import pytest

from pipeframe import DataFrame, group_by, summarize
from pipeframe.exceptions import PipeFrameExpressionError


def records(df):
    return df.to_dict("records")


def test_grouped_basic(employees, employees_pd):
    out = employees >> group_by("dept") >> summarize(avg="mean(salary)", n="n()")
    expected = employees_pd.groupby("dept").salary.agg(["mean", "size"])
    assert out["dept"].to_list() == expected.index.to_list()
    assert out["avg"].to_list() == expected["mean"].to_list()
    assert out["n"].to_list() == expected["size"].to_list()


def test_output_columns_follow_argument_order(employees):
    out = employees >> group_by("dept") >> summarize(m="mean(age)", n="n()", c="count()")
    assert list(out.columns) == ["dept", "m", "n", "c"]
    assert out["n"].to_list() == out["c"].to_list()


def test_arithmetic_on_aggregates_is_not_silently_ignored(employees):
    # Before 0.3.0 'mean(age) * 100' silently returned mean(age).
    out = employees >> group_by("dept") >> summarize(v="mean(age) * 100", r="max(age) - min(age)")
    by_dept = {row["dept"]: row for row in records(out)}
    assert by_dept["Eng"]["v"] == pytest.approx((25 + 37 + 41) / 3 * 100)
    assert by_dept["Eng"]["r"] == 41 - 25


def test_expression_inside_aggregate():
    df = DataFrame({"g": ["a", "a", "b"], "price": [2.0, 3.0, 4.0], "qty": [1, 2, 3]})
    out = df >> group_by("g") >> summarize(revenue="sum(price * qty)")
    assert records(out) == [{"g": "a", "revenue": 8.0}, {"g": "b", "revenue": 12.0}]


def test_ungrouped_uses_the_named_column():
    # Before 0.3.0 'sum(name)' on a text column returned the sum of another column.
    df = DataFrame({"x": [1, 2, 3], "y": [10, 20, 30]})
    out = df >> summarize(sx="sum(x)", sy="sum(y)", n="n()", u="nunique(y)")
    assert records(out) == [{"sx": 6, "sy": 60, "n": 3, "u": 3}]


def test_count_column_counts_non_null():
    df = DataFrame({"g": ["a", "a", "b"], "x": [1.0, np.nan, 3.0]})
    out = df >> group_by("g") >> summarize(rows="n()", present="count(x)")
    assert out["rows"].to_list() == [2, 1]
    assert out["present"].to_list() == [1, 1]


def test_quantile_n_distinct_first_last():
    df = DataFrame({"g": ["a"] * 4, "x": [np.nan, 2.0, 3.0, 4.0], "k": ["p", "p", "q", "r"]})
    out = (
        df
        >> group_by("g")
        >> summarize(q="quantile(x, 0.5)", nd="n_distinct(k)", f="first(x)", la="last(x)")
    )
    assert records(out) == [{"g": "a", "q": 3.0, "nd": 3, "f": 2.0, "la": 4.0}]


def test_callable_per_group(employees):
    out = employees >> group_by("dept") >> summarize(oldest=lambda d: d["age"].max())
    assert dict(zip(out["dept"], out["oldest"], strict=True)) == {"Eng": 41, "HR": 50, "Sales": 32}


def test_at_variable(employees):
    bonus = 1.1
    out = employees >> group_by("dept") >> summarize(budget="sum(salary) * @bonus")
    assert out["budget"].to_list()[0] == pytest.approx((50_000 + 72_000 + 85_000) * 1.1)


def test_multiple_group_keys():
    df = DataFrame({"a": [1, 1, 2], "b": ["x", "y", "x"], "v": [1, 2, 3]})
    out = df >> group_by("a", "b") >> summarize(total="sum(v)", per_row=lambda d: len(d))
    assert records(out) == [
        {"a": 1, "b": "x", "total": 1, "per_row": 1},
        {"a": 1, "b": "y", "total": 2, "per_row": 1},
        {"a": 2, "b": "x", "total": 3, "per_row": 1},
    ]


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        ("salary * 2", "must aggregate"),
        ("mean()", "needs a column"),
        ("mean(sum(salary))", "nested"),
        ("quantile(salary, @q)", "constants"),
    ],
)
def test_invalid_specs_raise(employees, spec, message):
    q = 0.5  # referenced via @q
    with pytest.raises(PipeFrameExpressionError, match=message):
        employees >> group_by("dept") >> summarize(v=spec)


def test_empty_frame():
    df = DataFrame({"g": [], "x": []})
    out = df >> group_by("g") >> summarize(total="sum(x)")
    assert len(out) == 0
    assert list(out.columns) == ["g", "total"]
