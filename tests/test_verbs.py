"""Verbs, pipelines, pandas interoperability and @variables."""

import io

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    Pipeline,
    Verb,
    arrange,
    case_when,
    define,
    desc,
    distinct,
    filter,
    filter_rows,
    group_by,
    head,
    if_else,
    info,
    mutate,
    pivot,
    pivot_table,
    rename,
    select,
    slice_rows,
    stack,
    starts_with,
    summarize,
    transpose,
    ungroup,
    unstack,
    verb,
)
from pipeframe.exceptions import (
    PipeFrameColumnError,
    PipeFrameExpressionError,
    PipeFrameTypeError,
)

# ---------------------------------------------------------------------------
# Verb objects and pipelines
# ---------------------------------------------------------------------------


def test_verbs_describe_themselves():
    assert repr(filter("x > 1")) == "filter('x > 1')"
    assert repr(arrange("-x", "y")) == "arrange('-x', 'y')"
    assert repr(define(z="x + y")) == "define(z='x + y')"
    assert repr(define(s=if_else("x > 0", "pos", "neg"))) == (
        "define(s=if_else('x > 0', 'pos', 'neg'))"
    )


def test_compose_reusable_pipeline(employees):
    seniors = filter("age >= 30") >> define(k="salary / 1000") >> arrange("-k")
    assert isinstance(seniors, Pipeline)
    assert len(seniors) == 3
    assert repr(seniors) == "filter('age >= 30') >> define(k='salary / 1000') >> arrange('-k')"

    first = employees >> seniors
    second = employees >> seniors  # reusable
    assert first.to_dict() == second.to_dict()
    assert (first["age"] >= 30).all()
    assert first["k"].to_list() == sorted(first["k"].to_list(), reverse=True)


def test_pipelines_nest_and_slice(employees):
    clean = filter("age > 0") >> select("name", "dept", "salary")
    report = clean >> group_by("dept") >> summarize(total="sum(salary)")
    assert len(report) == 4  # nested pipeline flattened
    assert isinstance(report[:2], Pipeline)
    assert (employees >> report[:2]).shape == (6, 3)


def test_lambda_composes_with_verbs(employees):
    pipeline = (lambda d: d.head(2)) >> select("name")
    assert (employees >> pipeline)["name"].to_list() == ["Alice", "Bob"]


def test_plain_pandas_dataframes_can_be_piped(employees_pd):
    out = employees_pd >> filter("age > 40") >> select("name")
    assert isinstance(out, DataFrame)
    assert out["name"].to_list() == ["Eve", "Frank"]


def test_pipeline_error_names_the_failing_step(employees):
    pipeline = filter("age > 0") >> define(z="no_such_column * 2")
    with pytest.raises(PipeFrameExpressionError) as info_:
        employees >> pipeline
    notes = getattr(info_.value, "__notes__", [])
    if notes:  # Python 3.11+
        assert any("step 2 of 2" in note and "define" in note for note in notes)


def test_pipe_to_non_callable_raises(employees):
    with pytest.raises(PipeFrameTypeError):
        employees >> 42


def test_custom_verb_decorator(employees):
    @verb
    def add_bonus(df, rate=0.1):
        return df >> define(bonus=lambda d: d["salary"] * rate)

    assert repr(add_bonus(rate=0.2)) == "add_bonus(rate=0.2)"
    piped = employees >> add_bonus(rate=0.2)
    eager = add_bonus(employees, rate=0.2)
    assert piped["bonus"].to_list() == eager["bonus"].to_list()
    assert piped["bonus"].to_list()[0] == pytest.approx(10_000)


@pytest.mark.parametrize(
    ("piped", "eager"),
    [
        (
            lambda d: d >> pivot(index="k", columns="t", values="v"),
            lambda d: pivot(d, "k", "t", "v"),
        ),
        (
            lambda d: d >> pivot_table(values="v", index="k", aggfunc="sum"),
            lambda d: pivot_table(d, values="v", index="k", aggfunc="sum"),
        ),
        (lambda d: d >> slice_rows(0, 2), lambda d: slice_rows(d, 0, 2)),
        (lambda d: d >> transpose(), lambda d: transpose(d)),
        (lambda d: d >> select("v") >> stack(), lambda d: stack(select("v")(d))),
    ],
)
def test_documented_pipe_forms_work(piped, eager):
    # Before 0.3.0 the piped forms raised "missing 1 required positional argument".
    df = DataFrame({"k": ["a", "a", "b"], "t": ["x", "y", "x"], "v": [1, 2, 3]})
    pd.testing.assert_frame_equal(piped(df).to_pandas(), eager(df).to_pandas())


def test_unstack_and_ungroup_pipe_forms():
    df = DataFrame({"k": ["a", "b"], "v": [1, 2]})
    assert (df >> group_by("k") >> ungroup()).shape == (2, 2)
    assert (df >> ungroup).shape == (2, 2)
    series_frame = DataFrame(df.to_pandas().set_index("k"))
    assert (series_frame >> unstack()).shape[0] == 2


# ---------------------------------------------------------------------------
# @variables
# ---------------------------------------------------------------------------


def test_at_variables_from_local_scope(employees):
    min_age = 35
    depts = ["Eng", "HR"]
    out = employees >> filter("age > @min_age", "dept in @depts")
    assert out["name"].to_list() == ["Charlie", "Eve", "Frank"]


def test_at_variables_in_define_and_conditionals(employees):
    rate = 0.5
    cutoff = 60_000
    out = employees >> define(
        bonus="salary * @rate",
        band=if_else("salary > @cutoff", "high", "low"),
        log_salary="np.log(salary) * @rate",
    )
    assert out["bonus"].to_list()[0] == 25_000
    assert out["band"].to_list()[:2] == ["low", "high"]
    assert out["log_salary"].to_list()[0] == pytest.approx(np.log(50_000) * 0.5)


def test_at_variable_snapshot_at_creation(employees):
    threshold = 40
    step = filter("age > @threshold")
    threshold = 0  # later changes do not affect the created verb
    assert len(employees >> step) == 2


def test_missing_at_variable_raises(employees):
    with pytest.raises(PipeFrameExpressionError, match="not defined"):
        employees >> filter("age > @undefined_name")


# ---------------------------------------------------------------------------
# Individual verbs
# ---------------------------------------------------------------------------


def test_empty_frames_flow_through_pipelines(employees):
    # Before 0.3.0 every verb after an empty filter raised PipeFrameEmptyDataError.
    out = (
        employees
        >> filter("age > 1000")
        >> define(k="salary * 2")
        >> select("name", "k")
        >> arrange("k")
        >> distinct()
        >> rename(who="name")
    )
    assert out.shape == (0, 2)
    assert list(out.columns) == ["who", "k"]


def test_filter_multiple_conditions_and_callables(employees):
    out = employees >> filter("dept == 'Eng'", lambda d: d["salary"] > 60_000)
    assert out["name"].to_list() == ["Charlie", "Eve"]
    assert filter_rows(employees, "age < 30")["name"].to_list() == ["Alice", "Diana"]


def test_string_concatenation_in_expressions(employees):
    # pandas.eval cannot concatenate strings; PipeFrame retries in Python.
    out = employees >> define(email='name.str.lower() + "@example.com"') >> head(1)
    assert out["email"].to_list() == ["alice@example.com"]
    assert len(employees >> filter('dept + "!" == "Eng!"')) == 3


def test_pandas_operator_precedence_is_kept(employees):
    # '&' binds more loosely than comparisons in pandas expressions (unlike Python).
    out = employees >> filter("age > 30 & salary > 70000")
    assert out["name"].to_list() == ["Charlie", "Eve"]


def test_filter_requires_boolean(employees):
    with pytest.raises(PipeFrameExpressionError, match="booleans"):
        employees >> filter("age + 1")


def test_typo_suggests_column(employees):
    with pytest.raises(PipeFrameExpressionError, match="Did you mean 'salary'"):
        employees >> filter("salry > 1")
    with pytest.raises(PipeFrameColumnError, match="Did you mean 'salary'"):
        employees >> select("salry")


def test_select_exclusion_and_helpers(employees):
    assert list((employees >> select("-salary")).columns) == ["name", "dept", "age"]
    assert list((employees >> select("name:age", "-dept")).columns) == ["name", "age"]
    assert list((employees >> select(starts_with("sa"))).columns) == ["salary"]


def test_arrange_is_stable(employees):
    out = employees >> arrange("dept")
    assert out["name"].to_list() == ["Alice", "Charlie", "Eve", "Frank", "Bob", "Diana"]
    out = employees >> arrange(desc("dept"), "-age")
    assert out["name"].to_list()[:2] == ["Bob", "Diana"]


def test_define_callable_returning_pipeframe_series_aligns_on_index(employees):
    out = employees >> filter("age > 30") >> define(double=lambda d: d["age"] * 2)
    assert out["double"].to_list() == [64, 74, 82, 100]
    assert mutate is define


def test_case_when_default_and_order(employees):
    out = employees >> define(
        band=case_when(("age >= 40", "senior"), ("age >= 30", "mid"), default="junior")
    )
    assert out["band"].to_list() == ["junior", "mid", "mid", "junior", "senior", "senior"]


def test_case_when_rejects_bad_pairs():
    with pytest.raises(PipeFrameTypeError):
        case_when("age > 1")


def test_info_passes_data_through(employees):
    buffer = io.StringIO()
    out = employees >> info(buf=buffer) >> head(2)
    assert len(out) == 2
    assert "salary" in buffer.getvalue()


def test_grouped_data_gives_clear_error(employees):
    with pytest.raises(PipeFrameTypeError, match="ungroup"):
        employees >> group_by("dept") >> define(x="age * 2")


def test_regrouping_replaces_groups(employees):
    out = employees >> group_by("dept") >> group_by("age") >> summarize(n="n()")
    assert len(out) == 6


def test_verb_is_exported():
    assert isinstance(filter("x > 1"), Verb)


def test_verbs_accept_pandas_frames_directly(employees_pd):
    out = select("name")(employees_pd)
    assert isinstance(out, DataFrame)
    assert isinstance(employees_pd >> head(1), DataFrame)
    assert isinstance(pd.DataFrame({"a": [1]}) >> transpose(), DataFrame)
