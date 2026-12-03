"""Selection helpers, across(), if_any() and if_all()."""

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    GroupBy,
    across,
    case_when,
    define,
    drop,
    ends_with,
    everything,
    filter,
    group_by,
    if_all,
    if_any,
    if_else,
    of_type,
    select,
    starts_with,
    summarize,
)
from pipeframe.core.expressions import fill_placeholder
from pipeframe.exceptions import (
    PipeFrameColumnError,
    PipeFrameExpressionError,
    PipeFrameTypeError,
    PipeFrameValueError,
)


@pytest.fixture
def df() -> DataFrame:
    return DataFrame(
        {
            "dept": ["a", "a", "b", "b", None],
            "price": [1.26, 2.34, 3.45, 4.56, 5.67],
            "unit cost": [1.0, 2.0, 3.0, 4.0, 5.0],
            "name": [" ann ", "bob", "cy ", "dee", "ed"],
            "score_1": [95, 10, 50, 99, 20],
            "score_2": [10, 92, 50, 20, np.nan],
            "flag": [True, False, True, False, True],
        }
    )


def col(frame, name):
    return frame[name].to_list()


# ---------------------------------------------------------------------------
# Selectors
# ---------------------------------------------------------------------------


def test_selectors_print_as_calls():
    assert repr(select(starts_with("x"), -of_type("number"))) == (
        "select(starts_with('x'), -of_type('number'))"
    )


def test_name_selectors_still_work_as_predicates():
    assert starts_with("sc")("score_1")
    assert not ends_with("_1")("score_2")
    with pytest.raises(PipeFrameTypeError, match="looks at the data"):
        of_type("number")("price")


def test_of_type(df):
    assert list((df >> select(of_type("number"))).columns) == [
        "price",
        "unit cost",
        "score_1",
        "score_2",
    ]
    assert list((df >> select(of_type("string", "bool"))).columns) == ["dept", "name", "flag"]
    with pytest.raises(PipeFrameValueError, match="one or more of"):
        of_type("numbr")


def test_negated_selectors_exclude(df):
    out = df >> select(of_type("number"), -starts_with("score"))
    assert list(out.columns) == ["price", "unit cost"]
    assert list((df >> select(-of_type("number"))).columns) == ["dept", "name", "flag"]
    assert list((df >> drop(starts_with("score"), "flag")).columns)[-1] == "name"


def test_lists_can_mix_names_and_selectors(df):
    assert list((df >> select(["dept", starts_with("score")])).columns) == [
        "dept",
        "score_1",
        "score_2",
    ]
    with pytest.raises(PipeFrameColumnError):
        df >> select(["dept", "nope"])


def test_everything(df):
    assert list((df >> select(everything())).columns) == list(df.columns)


# ---------------------------------------------------------------------------
# across() in define
# ---------------------------------------------------------------------------


def test_fill_placeholder_leaves_strings_and_names_alone():
    template = "_ + _x + x_ + a._ + 1_000 + len('_') + `_`"
    assert fill_placeholder(template, "p q") == "`p q` + _x + x_ + a._ + 1_000 + len('_') + `_`"
    with pytest.raises(PipeFrameExpressionError):
        fill_placeholder("_", 3)


def test_across_replaces_columns(df):
    out = df >> define(across(["price", "unit cost"], "round(_ * 2, 1)"))
    assert col(out, "price") == [2.5, 4.7, 6.9, 9.1, 11.3]
    assert col(out, "unit cost") == [2.0, 4.0, 6.0, 8.0, 10.0]


def test_across_with_names_and_several_functions(df):
    out = df >> define(
        across(starts_with("score"), {"max": "max(_)", "rank": "min_rank(desc(_))"}),
        across("price", "_ * 10", names="{col}_x10"),
    )
    assert col(out, "score_1_max") == [99] * 5
    assert col(out, "score_1_rank") == [2, 5, 3, 1, 4]
    assert col(out, "price_x10") == pytest.approx([12.6, 23.4, 34.5, 45.6, 56.7])


def test_across_string_methods_and_callables(df):
    out = df >> define(across("name", "_.str.strip().str.title()"))
    assert col(out, "name") == ["Ann", "Bob", "Cy", "Dee", "Ed"]
    out = df >> define(across(["price"], lambda s: s.round(0), names="{col}_r"))
    assert col(out, "price_r") == [1.0, 2.0, 3.0, 5.0, 6.0]


def test_across_captures_variables(df):
    rate = 10
    pipeline = define(across(["price"], "_ * @rate"))
    rate = 0  # the value at creation time is used
    assert col(df >> pipeline, "price")[0] == pytest.approx(12.6)


def test_grouped_across_excludes_grouping_columns(df):
    out = df >> group_by("dept") >> define(across(of_type("string"), "_.str.upper()"))
    assert isinstance(out, GroupBy)
    frame = out.ungroup()
    assert col(frame, "dept")[:4] == ["a", "a", "b", "b"]  # not upper-cased
    centred = df >> group_by("dept") >> define(across(["price"], "_ - mean(_)")) >> select("price")
    assert col(centred.ungroup(), "price")[:2] == pytest.approx([-0.54, 0.54])


def test_across_then_keyword_columns(df):
    verb = define(across(["price"], "_ * 2"), total="price + 1")
    assert repr(verb) == "define(across(['price'], '_ * 2'), total='price + 1')"
    assert col(df >> verb, "total")[0] == pytest.approx(3.52)


# ---------------------------------------------------------------------------
# across() in summarize
# ---------------------------------------------------------------------------


def test_summarize_across(df):
    out = (
        df
        >> group_by("dept")
        >> summarize(across(["price", "score_1"], {"mean": "mean(_)", "max": "max(_)"}), n="n()")
    )
    assert list(out.columns) == [
        "dept",
        "price_mean",
        "price_max",
        "score_1_mean",
        "score_1_max",
        "n",
    ]
    assert col(out, "score_1_max") == [95, 99]


def test_summarize_across_types_and_callables(df):
    means = df >> summarize(across(of_type("number"), "mean(_)"))
    assert list(means.columns) == ["price", "unit cost", "score_1", "score_2"]
    assert col(means, "score_2") == [43.0]
    spread = df >> group_by("dept") >> summarize(across("price", lambda s: s.max() - s.min()))
    assert col(spread, "price") == pytest.approx([1.08, 1.11])


# ---------------------------------------------------------------------------
# if_any / if_all
# ---------------------------------------------------------------------------


def test_if_any_and_if_all(df):
    assert col(df >> filter(if_any(starts_with("score"), "_ > 90")), "score_1") == [95, 10, 99]
    assert col(df >> filter(if_all(starts_with("score"), "_ >= 20")), "score_1") == [50, 99]
    missing = df >> filter(if_any(everything(), "_.isna()"))
    assert col(missing, "name") == ["ed"]
    with_callable = df >> filter(if_any(starts_with("score"), lambda s: s > 90))
    assert col(with_callable, "score_1") == [95, 10, 99]


def test_if_any_in_conditionals_and_groups(df):
    out = df >> define(
        top=if_else(if_any(starts_with("score"), "_ > 90"), "top", "-"),
        band=case_when((if_all(starts_with("score"), "_ >= 50"), "both"), default="no"),
    )
    assert col(out, "top") == ["top", "top", "-", "top", "-"]
    assert col(out, "band") == ["no", "no", "both", "no", "no"]
    best = df >> group_by("dept") >> filter(if_any(starts_with("score"), "_ == max(_)"))
    assert col(best.ungroup(), "name") == [" ann ", "bob", "cy ", "dee"]


def test_across_errors(df):
    with pytest.raises(PipeFrameValueError, match="selected no columns"):
        df >> define(across(starts_with("zzz"), "_"))
    with pytest.raises(PipeFrameValueError, match="more than once"):
        df >> define(across("price", {"a": "_", "b": "_"}, names="{col}"))
    with pytest.raises(PipeFrameValueError, match=r"\{col\} and \{fn\}"):
        df >> define(across("price", "_", names="{column}"))
    with pytest.raises(PipeFrameTypeError, match="if_any"):
        df >> filter(across("price", "_ > 1"))
    with pytest.raises(PipeFrameTypeError, match="positional arguments must be across"):
        define(lambda d: d)
    with pytest.raises(PipeFrameTypeError, match="single condition"):
        if_any(["price"], {"a": "_"})
    with pytest.raises(PipeFrameTypeError, match="expression string"):
        across("price", 3)


def test_pandas_input(df):
    out = df.to_pandas() >> define(across(["price"], "round(_)"))
    assert isinstance(out, DataFrame)
    pd.testing.assert_series_equal(
        out["price"].to_pandas(), df.to_pandas()["price"].round(), check_names=False
    )
