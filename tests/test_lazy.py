"""lazy() / collect(): recorded pipelines, filter pushdown and column pruning."""

import sys

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    GroupBy,
    LazyFrame,
    anti_join,
    arrange,
    collect,
    count,
    define,
    filter,
    group_by,
    head,
    inner_join,
    lazy,
    left_join,
    pull,
    select,
    semi_join,
    summarize,
)
from pipeframe.exceptions import PipeFrameColumnError, PipeFrameTypeError


@pytest.fixture
def orders() -> DataFrame:
    rng = np.random.default_rng(3)
    n = 40
    return DataFrame(
        {
            "order_id": np.arange(n),
            "customer_id": rng.integers(0, 8, n),
            "product_id": rng.integers(0, 4, n),
            "amount": rng.uniform(10, 300, n).round(1),
            "qty": rng.integers(1, 6, n),
        }
    )


@pytest.fixture
def customers() -> DataFrame:
    return DataFrame(
        {
            "customer_id": np.arange(8),
            "country": ["UK", "FR", "UK", "DE", "FR", "UK", "DE", "UK"],
            "segment": ["Small", "Big"] * 4,
        }
    )


@pytest.fixture
def products() -> DataFrame:
    return DataFrame({"product_id": [0, 1, 2, 3, 3], "category": list("ppqqr")})


def run_both(data, *verbs):
    """The eager result and the lazy one, for the same verbs."""
    eager = data
    plan = lazy(data)
    for verb in verbs:
        eager = eager >> verb
        plan = plan >> verb
    return eager, plan >> collect(), plan


def assert_same(eager, lazy_result):
    if isinstance(eager, GroupBy):
        assert isinstance(lazy_result, GroupBy)
        assert eager.group_columns == lazy_result.group_columns
        eager, lazy_result = eager.ungroup(), lazy_result.ungroup()
    left, right = eager.to_pandas(), lazy_result.to_pandas()
    if isinstance(left, pd.DataFrame):
        pd.testing.assert_frame_equal(left.reset_index(drop=True), right.reset_index(drop=True))
    else:
        pd.testing.assert_series_equal(left.reset_index(drop=True), right.reset_index(drop=True))


# ---------------------------------------------------------------------------
# Recording and running
# ---------------------------------------------------------------------------


def test_lazy_records_until_collect(orders):
    plan = lazy(orders) >> filter("qty > 2") >> arrange("-amount")
    assert isinstance(plan, LazyFrame)
    assert len(plan.steps) == 2
    result = plan >> collect()
    assert isinstance(result, DataFrame)
    assert_same(orders >> filter("qty > 2") >> arrange("-amount"), result)
    assert_same(result, plan.collect())


def test_pipelines_are_flattened_and_lazy_frames_extend(orders):
    steps = filter("qty > 2") >> select("order_id", "qty")
    plan = lazy(orders) >> steps
    assert len(plan.steps) == 2
    longer = lazy(plan) >> head(3)
    assert len(longer.steps) == 3
    assert list((longer >> collect()).columns) == ["order_id", "qty"]


def test_collect_on_eager_data_does_nothing(orders):
    assert (orders >> collect()) is orders
    assert repr(collect()) == "collect()"


def test_empty_plan_and_grouped_data(orders):
    assert (lazy(orders) >> collect()) is orders
    assert "no steps" in lazy(orders).explain()
    grouped = orders >> group_by("customer_id")
    eager, lazy_result, _ = run_both(grouped, filter("qty > 1"), summarize(n="n()"))
    assert_same(eager, lazy_result)


def test_errors(orders):
    with pytest.raises(PipeFrameTypeError, match="lazy\\(\\) expects"):
        lazy([1, 2, 3])
    with pytest.raises(PipeFrameTypeError, match="requires a verb or callable"):
        lazy(orders) >> 5
    with pytest.raises(PipeFrameColumnError) as caught:
        lazy(orders) >> arrange("qty") >> select("nope") >> collect()
    notes = getattr(caught.value, "__notes__", [])
    if sys.version_info >= (3, 11):  # PEP 678 notes
        assert any("lazy plan step 2 of 2: select('nope')" in note for note in notes)


# ---------------------------------------------------------------------------
# Filter pushdown
# ---------------------------------------------------------------------------


def test_filter_moves_before_a_join(orders, customers):
    eager, result, plan = run_both(
        orders,
        left_join(customers, by="customer_id"),
        filter("amount > 100", "country == 'UK'"),
    )
    assert_same(eager, result)
    text = plan.explain()
    steps = text.splitlines()
    assert steps[1].strip() == "1. filter('amount > 100')"
    assert "it only reads columns of the left table" in text
    assert steps[-1].strip() == "3. filter(\"country == 'UK'\")"  # needs the joined column
    moved = lazy(orders) >> left_join(customers, by="customer_id") >> filter("amount > 100")
    rows = moved >> collect()
    assert list(rows.index) == list(range(len(rows)))  # numbered by the join, no gaps


def test_filter_on_the_right_table_of_an_inner_join(orders, customers):
    eager, result, plan = run_both(
        orders, inner_join(customers, by="customer_id"), filter("segment == 'Big'")
    )
    assert_same(eager, result)
    assert "filters the right table first: \"segment == 'Big'\"" in plan.explain()
    assert len(plan.explain().splitlines()) == 3  # the filter step is gone


def test_filter_passes_sorts_groups_and_filtering_joins(orders):
    vip = DataFrame({"customer_id": [1, 3, 5]})
    eager, result, plan = run_both(
        orders,
        arrange("-amount"),
        semi_join(vip, by="customer_id"),
        anti_join(DataFrame({"customer_id": [3]}), by="customer_id"),
        group_by("customer_id"),
        filter("qty >= 3"),
    )
    assert_same(eager, result)
    assert plan.explain().splitlines()[1].strip() == "1. filter('qty >= 3')"
    assert list(eager.ungroup().index) == list(result.ungroup().index)  # rows keep their labels


def test_filters_that_stay_in_place(orders, customers):
    cases = [
        (head(10), filter("qty > 2")),  # head picks rows by position
        (arrange("qty"), filter("amount > mean(amount)")),  # looks across rows
        (define(big="qty > 3"), filter("big")),  # define is not understood
        (left_join(customers, by="customer_id", validate="m:1"), filter("qty > 2")),
        (arrange("qty"), filter(lambda d: d["qty"] > 2)),  # a callable
    ]
    for first, second in cases:
        eager, result, plan = run_both(orders, first, second)
        assert_same(eager, result)
        assert "moved" not in plan.explain()


def test_a_filter_with_a_row_wise_and_an_aggregate_condition_stays_whole(orders):
    eager, result, plan = run_both(
        orders, arrange("qty"), filter("qty > 1", "amount > mean(amount)")
    )
    assert_same(eager, result)
    assert "moved" not in plan.explain()


def test_suffixed_columns_stay_after_the_join(orders):
    other = DataFrame({"customer_id": np.arange(8), "amount": np.linspace(0, 1, 8)})
    eager, result, plan = run_both(
        orders, left_join(other, by="customer_id"), filter("amount_x > 100")
    )
    assert_same(eager, result)
    assert "moved" not in plan.explain()


# ---------------------------------------------------------------------------
# Column pruning
# ---------------------------------------------------------------------------


def test_unused_columns_are_dropped_before_the_join(orders, customers):
    eager, result, plan = run_both(
        orders,
        left_join(customers, by="customer_id"),
        group_by("country"),
        summarize(total="sum(amount)"),
    )
    assert_same(eager, result)
    assert "joins only the columns used later (and the keys): amount, country" in plan.explain()


def test_pruning_keeps_columns_needed_later(orders, customers, products):
    pipelines = [
        (left_join(customers, by="customer_id"), count("segment")),
        (inner_join(products), left_join(customers, by="customer_id"), pull("category")),
        (left_join(customers, by="customer_id"), select("order_id", "country", "qty")),
        (inner_join(products), filter("qty > 1"), select("order_id", "category")),
    ]
    for steps in pipelines:
        eager, result, plan = run_both(orders, *steps)
        assert_same(eager, result)
        assert "joins only the columns" in plan.explain()


def test_suffix_stems_are_kept(orders):
    other = DataFrame({"customer_id": np.arange(8), "amount": np.linspace(0, 1, 8)})
    eager, result, _ = run_both(
        orders,
        left_join(DataFrame({"customer_id": np.arange(8)}), by="customer_id"),
        left_join(other, by="customer_id"),
        select("order_id", "amount_x", "amount_y"),
    )
    assert_same(eager, result)


def test_no_pruning_without_a_final_projection(orders, customers):
    plan = lazy(orders) >> left_join(customers, by="customer_id") >> arrange("qty")
    assert "joins only" not in plan.explain()
    assert list((plan >> collect()).columns) == [*orders.columns, "country", "segment"]


def test_repr_shows_the_plan(orders, customers):
    plan = lazy(orders) >> left_join(customers, by="customer_id") >> filter("qty > 4")
    text = repr(plan)
    assert text.startswith("lazy plan for data of 40 x 5: 2 steps")
    assert text.endswith("(call collect() to run it)")


def test_differently_named_keys(orders, customers):
    people = customers >> define(id="customer_id") >> select("id", "country", "segment")
    for join in (
        inner_join(people, by={"customer_id": "id"}),
        inner_join(people, left_on="customer_id", right_on="id"),
    ):
        eager, result, plan = run_both(
            orders, join, filter("segment == 'Big'", "qty > 2"), count("country")
        )
        assert_same(eager, result)
        text = plan.explain()
        assert "filters the right table first" in text
        assert "joins only the columns used later (and the keys): country" in text


def test_joins_on_grouped_data_raise_as_usual(orders, customers):
    plan = lazy(orders >> group_by("qty")) >> left_join(customers, by="customer_id") >> count()
    with pytest.raises(PipeFrameTypeError, match="must not be grouped"):
        plan >> collect()
