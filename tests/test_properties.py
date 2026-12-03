"""Property-based tests: PipeFrame must agree with plain pandas."""

import pandas as pd
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra.pandas import column, data_frames, range_indexes

from pipeframe import DataFrame, arrange, define, filter, group_by, summarize

frames = data_frames(
    columns=[
        column("g", elements=st.sampled_from(["a", "b", "c"])),
        column("x", elements=st.integers(-1_000, 1_000)),
        column("y", elements=st.integers(-1_000, 1_000)),
    ],
    index=range_indexes(min_size=0, max_size=30),
)

common = settings(max_examples=60, deadline=None)


@common
@given(frames, st.integers(-1_000, 1_000))
def test_filter_matches_pandas_query(pdf, threshold):
    result = DataFrame(pdf) >> filter("x > @threshold")
    pd.testing.assert_frame_equal(result.to_pandas(), pdf[pdf.x > threshold])


@common
@given(frames)
def test_arrange_matches_stable_sort(pdf):
    result = DataFrame(pdf) >> arrange("g", "-x")
    expected = pdf.sort_values(["g", "x"], ascending=[True, False], kind="stable")
    pd.testing.assert_frame_equal(result.to_pandas(), expected)


@common
@given(frames)
def test_grouped_summaries_match_pandas(pdf):
    result = (DataFrame(pdf) >> group_by("g") >> summarize(s="sum(x)", n="n()")).to_pandas()
    expected = pdf.groupby("g").agg(s=("x", "sum"), n=("x", "size")).reset_index()
    pd.testing.assert_frame_equal(result, expected, check_dtype=False)


@common
@given(frames)
def test_pipeline_composition_is_associative(pdf):
    a, b, c = filter("x != 0"), define(z="x + y"), arrange("z")
    left = DataFrame(pdf) >> ((a >> b) >> c)
    right = DataFrame(pdf) >> (a >> (b >> c))
    step_by_step = DataFrame(pdf) >> a >> b >> c
    pd.testing.assert_frame_equal(left.to_pandas(), right.to_pandas())
    pd.testing.assert_frame_equal(left.to_pandas(), step_by_step.to_pandas())
