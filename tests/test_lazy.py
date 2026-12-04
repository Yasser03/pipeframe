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
    read_csv,
    read_parquet,
    reframe,
    scan_csv,
    scan_parquet,
    select,
    semi_join,
    slice_max,
    starts_with,
    summarize,
    ungroup,
)
from pipeframe.exceptions import (
    PipeFrameColumnError,
    PipeFrameExpressionError,
    PipeFrameIOError,
    PipeFrameTypeError,
)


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
        (define(big="qty > 3"), filter("big")),  # reads the new column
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


# ---------------------------------------------------------------------------
# Filters past define and select
# ---------------------------------------------------------------------------


def test_filter_moves_before_row_wise_defines_and_selects(orders):
    eager, result, plan = run_both(
        orders,
        define(total="amount * qty", flag=True),
        select("order_id", "qty", "total", "flag"),
        filter("qty > 2"),
    )
    assert_same(eager, result)
    text = plan.explain()
    assert text.splitlines()[1].strip() == "1. filter('qty > 2')"
    assert "moved before define(total='amount * qty', flag=True): it does not read the new" in text
    assert list(eager.index) == list(result.index)


def test_filters_stay_after_defines_and_selects_they_depend_on(orders):
    limits = np.linspace(0, 300, 40)
    cases = [
        (define(total="amount * qty"), filter("total > 300")),  # reads the new column
        (define(qty="qty * 2"), filter("qty > 4")),  # reads a replaced column
        (define(share="amount / sum(amount)"), filter("qty > 2")),  # looks across rows
        (define(rank="row_number()"), filter("qty > 2")),
        (define(noise=lambda d: d["amount"] * 0), filter("qty > 2")),  # a callable
        (define(order=np.arange(40)), filter("qty > 2")),  # an array lines up by position
        (define(total="amount * qty", by="customer_id"), filter("qty > 2")),
        (select(starts_with("q"), "amount"), filter("qty > 2")),  # not plain names
        (arrange("qty"), filter("amount > @limits")),  # @limits pairs with rows by position
    ]
    for first, second in cases:
        eager, result, plan = run_both(orders, first, second)
        assert_same(eager, result)
        assert "moved" not in plan.explain(), (first, second)
    with pytest.raises(PipeFrameExpressionError):  # the column is gone: the error stays
        lazy(orders) >> select("order_id") >> filter("qty > 2") >> collect()


def test_sets_of_values_can_move(orders):
    wanted = [1, 3, 5]
    codes = {2, 4}
    eager, result, plan = run_both(
        orders,
        arrange("amount"),
        filter("customer_id in @wanted", "product_id.isin(@codes)", "customer_id != @wanted"),
    )
    assert_same(eager, result)
    assert plan.explain().count("moved before arrange") == 3


def test_split_conditions_keep_their_order(orders):
    plan = lazy(orders) >> arrange("qty") >> filter("qty > 1", "amount > 50", "qty < 5")
    lines = [line.strip() for line in plan.explain().splitlines()[1:] if line.strip()[0].isdigit()]
    assert lines == [
        "1. filter('qty > 1')",
        "2. filter('amount > 50')",
        "3. filter('qty < 5')",
        "4. arrange('qty')",
    ]
    assert_same(
        orders >> arrange("qty") >> filter("qty > 1", "amount > 50", "qty < 5"), plan.collect()
    )


def test_errors_in_conditions_run_together_name_every_step(orders):
    with pytest.raises(PipeFrameExpressionError) as caught:
        lazy(orders) >> filter("qty > 1") >> filter("nope > 2") >> collect()
    if sys.version_info >= (3, 11):
        notes = caught.value.__notes__
        assert any(
            "raised in lazy plan steps 1-2 of 2: filter('qty > 1'); filter('nope > 2')" in note
            for note in notes
        )


def test_plan_header_counts_one_step(orders):
    assert lazy(orders).__rshift__(head(3)).explain().splitlines()[0].endswith(": 1 step")


# ---------------------------------------------------------------------------
# arrange() >> head() as a top-n
# ---------------------------------------------------------------------------


def test_arrange_then_head_runs_as_a_top_n():
    rng = np.random.default_rng(5)
    data = DataFrame(
        {
            "x": rng.integers(0, 6, 200).astype(float),  # many ties
            "when": pd.Timestamp("2024-01-01") + pd.to_timedelta(rng.integers(0, 9, 200), "D"),
            "row": np.arange(200),
        }
    )
    data.loc[[3, 50, 120], "x"] = np.nan
    for sort, n in [
        (arrange("x"), 7),
        (arrange("-x"), 7),
        (arrange(("desc", "x")), 12),
        (arrange("when"), 5),
        (arrange("x"), 199),  # reaches the missing values
        (arrange("x"), 0),
        (arrange("x"), 500),
    ]:
        eager, result, plan = run_both(data, sort, head(n))
        assert_same(eager, result)
        assert list(eager.index) == list(result.index)
        text = plan.explain()
        assert f"runs as a top-{n}: sorts only the rows that can be among the first {n}" in text
        assert ") >> head(" in text.splitlines()[1]


def test_top_n_falls_back_or_is_not_used(orders):
    named = orders >> define(name="order_id.astype('str')")
    cases = [
        (orders >> group_by("customer_id"), (arrange("amount"), head(2)), True),  # per group
        (named, (arrange("name"), head(3)), True),  # strings: a full sort
        (orders, (arrange("qty", "amount"), head(3)), False),  # two columns
        (orders, (arrange("amount", na_position="first"), head(3)), False),
        (orders, (arrange("amount"), head(3.5)), False),
    ]
    for data, steps, rewritten in cases:
        try:
            eager = data
            for verb in steps:
                eager = eager >> verb
        except Exception as exc:  # the lazy plan must raise the same way
            plan = lazy(data)
            for verb in steps:
                plan = plan >> verb
            with pytest.raises(type(exc)):
                plan >> collect()
            continue
        _, result, plan = run_both(data, *steps)
        assert_same(eager, result)
        assert ("runs as a top-" in plan.explain()) is rewritten


# ---------------------------------------------------------------------------
# scan_csv() / scan_parquet()
# ---------------------------------------------------------------------------


@pytest.fixture
def orders_csv(tmp_path, orders):
    path = tmp_path / "orders.csv"
    orders.to_pandas().to_csv(path, index=False)
    return path


def test_scan_csv_reads_only_the_columns_used(orders_csv):
    steps = (filter("qty > 2"), summarize(total="sum(amount)", by="customer_id"))
    plan = scan_csv(orders_csv)
    eager = read_csv(orders_csv)
    for verb in steps:
        plan, eager = plan >> verb, eager >> verb
    text = plan.explain()
    assert text.splitlines()[0] == f"lazy plan for scan_csv({str(orders_csv)!r}): 2 steps"
    assert "reads 3 of 5 columns: customer_id, amount, qty" in text
    assert_same(eager, plan >> collect())
    assert repr(plan).startswith("lazy plan for scan_csv(")


def test_scan_csv_choices(tmp_path, orders_csv):
    every = scan_csv(orders_csv) >> filter("qty > 2")  # no final projection
    assert "reads every column" in every.explain()
    assert_same(read_csv(orders_csv) >> filter("qty > 2"), every >> collect())

    counted = scan_csv(orders_csv) >> count()
    assert "reads 1 of 5 columns: order_id" in counted.explain()
    assert (counted >> collect())["n"].to_list() == [40]

    chosen = scan_csv(orders_csv, usecols=["order_id", "qty"]) >> select("qty")
    assert "reads every column" in chosen.explain()  # the user's usecols win
    assert (chosen >> collect()).columns.tolist() == ["qty"]

    dated = tmp_path / "dated.csv"
    dated.write_text("id,when,note\n1,2024-01-02,a\n2,2024-03-04,b\n")
    plan = scan_csv(dated, parse_dates=["when"]) >> select("id")
    assert "reads 2 of 3 columns: id, when" in plan.explain()  # read_csv needs the date column
    assert (plan >> collect())["id"].to_list() == [1, 2]


def test_scan_errors_say_where_they_happened(tmp_path):
    with pytest.raises(PipeFrameIOError) as caught:
        scan_csv(tmp_path / "missing.csv") >> filter("x > 1") >> collect()
    if sys.version_info >= (3, 11):
        assert any("raised while reading scan_csv(" in note for note in caught.value.__notes__)


@pytest.fixture
def orders_parquet(tmp_path, orders):
    pytest.importorskip("pyarrow")
    path = tmp_path / "orders.parquet"
    orders.to_pandas().to_parquet(path)
    return path


def test_scan_parquet_prunes_columns_and_filters_while_reading(orders_parquet):
    plan = (
        scan_parquet(orders_parquet)
        >> filter("qty > 2", "amount < 200")
        >> select("order_id", "qty", "amount")
    )
    text = plan.explain()
    assert "reads 3 of 5 columns: order_id, amount, qty" in text
    assert "filters while reading: 'qty > 2'" in text
    assert "filters while reading: 'amount < 200'" in text
    result = plan >> collect()
    eager = (
        read_parquet(orders_parquet)
        >> filter("qty > 2", "amount < 200")
        >> select("order_id", "qty", "amount")
    )
    assert_same(eager, result)
    assert list(result.index) == list(range(len(result)))  # renumbered by the read


def test_scan_parquet_filters_keep_missing_values_as_pandas_does(tmp_path):
    pytest.importorskip("pyarrow")
    path = tmp_path / "missing.parquet"
    pd.DataFrame(
        {"s": ["a", None, "b", "c"], "x": [1.0, np.nan, 3.0, 4.0], "k": [1, 2, 3, 4]}
    ).to_parquet(path)
    low = 2
    for conditions in [
        ("s != 'a'",),
        ("s not in ['a', 'b']",),
        ("x > @low",),
        ("x != 3",),
        ("k > 1 and s == 'c'",),
        ("k == 1 or x > 3",),
        ("s.str.len() > 0",),  # not translated: runs on every row read
    ]:
        plan = scan_parquet(path) >> filter(*conditions)
        assert_same(read_parquet(path) >> filter(*conditions), plan >> collect())


def test_scan_parquet_respects_the_users_options(orders_parquet):
    chosen = scan_parquet(orders_parquet, columns=["order_id", "qty"]) >> filter("qty > 2")
    text = chosen.explain()
    assert "reads every column" in text
    assert "filters while reading" not in text
    assert (chosen >> collect()).columns.tolist() == ["order_id", "qty"]


# ---------------------------------------------------------------------------
# Filters on grouping columns move before grouped steps
# ---------------------------------------------------------------------------

GROUPED_STEPS = [
    (group_by("customer_id"), summarize(total="sum(amount)", n="n()")),
    (summarize(total="sum(amount)", by="customer_id"),),
    (count("customer_id", "product_id"),),
    (group_by("customer_id") >> count("product_id"),),
    (reframe(top="amount.nlargest(2)", by="customer_id"),),
    (group_by("customer_id"), define(share="amount / sum(amount)")),
    (group_by("customer_id"), filter("qty == max(qty)")),
    (group_by("customer_id"), head(2)),
    (slice_max("amount", by="customer_id"),),
]


@pytest.mark.parametrize("steps", GROUPED_STEPS)
def test_filters_on_grouping_columns_move_before_grouped_steps(orders, steps):
    eager, result, plan = run_both(orders, *steps, filter("customer_id < 5"))
    assert_same(eager, result)
    text = plan.explain()
    assert "it only reads the grouping columns" in text
    assert text.splitlines()[1] == "  1. filter('customer_id < 5')"


def test_filters_that_stay_after_grouped_steps(orders):
    # a column the summary makes, a callable, positions and ungroup() keep the filter in place
    for steps in [
        (summarize(total="sum(amount)", by="customer_id"), filter("total > 100")),
        (
            group_by("customer_id"),
            summarize(total="sum(amount)"),
            filter("customer_id + total > 0"),
        ),
        (group_by("customer_id"), define(n="row_number()"), ungroup(), filter("customer_id < 5")),
        (summarize(top=lambda g: g["amount"].max(), by="customer_id"), filter("top > 100")),
    ]:
        eager, result, plan = run_both(orders, *steps)
        assert_same(eager, result)
        assert "grouping columns" not in plan.explain()
    limits = np.arange(8)
    eager, result, plan = run_both(
        orders, summarize(n="n()", by="customer_id"), filter("customer_id < @limits")
    )
    assert_same(eager, result)
    assert "moved" not in plan.explain()


def test_categorical_groups_keep_their_empty_groups(orders):
    data = DataFrame(
        orders.to_pandas().assign(customer_id=lambda d: d["customer_id"].astype("category"))
    )
    eager, result, plan = run_both(
        data, summarize(n="n()", by="customer_id"), filter("customer_id != 3")
    )
    assert_same(eager, result)  # every category keeps a row, so the filter stays after
    assert "moved" not in plan.explain()
    eager, result, plan = run_both(data, count("customer_id"), filter("customer_id != 3"))
    assert_same(eager, result)  # count() only counts categories that occur: it can move
    assert "it only reads the grouping columns" in plan.explain()


def test_ungroup_works_in_and_out_of_pipelines(orders):
    grouped = orders >> group_by("customer_id")
    assert isinstance(grouped >> ungroup(), DataFrame)
    assert isinstance(ungroup(grouped), DataFrame)
    assert ungroup(orders) is orders
    with pytest.raises(PipeFrameTypeError, match="takes no arguments"):
        ungroup("customer_id")


# ---------------------------------------------------------------------------
# Several files and partitioned folders
# ---------------------------------------------------------------------------


@pytest.fixture
def sales_folder(tmp_path):
    """sales/year=*/region=*/part.csv and .parquet, and the same rows in one table."""
    rng = np.random.default_rng(5)
    pieces = []
    for year in (2023, 2024):
        for region in ("east west", "north", "south"):  # the order of the folder names
            frame = pd.DataFrame(
                {"store": rng.choice(list("abc"), 5), "revenue": rng.uniform(0, 100, 5).round(1)}
            )
            folder = tmp_path / "sales" / f"year={year}" / f"region={region.replace(' ', '%20')}"
            folder.mkdir(parents=True)
            frame.to_csv(folder / "part.csv", index=False)
            pieces.append(frame.assign(year=year, region=region))
    (tmp_path / "sales" / "_SUCCESS").write_text("")  # not data: left out
    return tmp_path / "sales", pd.concat(pieces, ignore_index=True)


def test_scan_csv_reads_a_partitioned_folder(sales_folder):
    folder, rows = sales_folder
    every = scan_csv(folder) >> collect()
    pd.testing.assert_frame_equal(every.to_pandas(), rows)
    plan = (
        scan_csv(folder)
        >> filter("year == 2024", "region != 'south'", "revenue > 20")
        >> summarize(total="sum(revenue)", by="region")
    )
    text = plan.explain()
    assert (
        "reads 2 of 6 files (by their partition values: 'year == 2024', \"region != 'south'\")"
        in text
    )
    assert "reads 3 of 4 columns: revenue, year, region" in text
    expected = rows[(rows.year == 2024) & (rows.region != "south") & (rows.revenue > 20)]
    result = (plan >> collect()).to_pandas()
    assert result["region"].to_list() == ["east west", "north"]  # values are unquoted
    np.testing.assert_allclose(
        result["total"], expected.groupby("region")["revenue"].sum().to_numpy()
    )
    nothing = scan_csv(folder) >> filter("year == 1999") >> collect()
    assert nothing.shape == (0, 4)
    assert str(nothing.dtypes["year"]) == "int64"
    assert str(nothing.dtypes["revenue"]) == "float64"


def test_scan_patterns_lists_and_file_names(sales_folder):
    folder, rows = sales_folder
    pattern = scan_csv(str(folder / "*" / "*" / "*.csv"), id="file")
    assert "reads 6 files" in pattern.explain()
    found = pattern >> count("file") >> collect()
    assert found["n"].to_list() == [5] * 6
    assert all(name.endswith("part.csv") for name in found["file"].to_list())
    files = [
        folder / "year=2024" / "region=north" / "part.csv",
        folder / "year=2023" / "region=south" / "part.csv",
    ]
    listed = scan_csv(files, hive_partitioning=False)
    assert listed.explain().startswith("lazy plan for scan_csv([2 files])")
    result = listed >> collect()
    assert result.columns.tolist() == ["store", "revenue"]
    assert list(result.index) == list(range(10))
    expected = pd.concat([rows.iloc[20:25], rows.iloc[10:15]])  # in the order given
    assert result["revenue"].to_list() == expected["revenue"].to_list()
    with pytest.raises(PipeFrameIOError, match="found no csv files"):
        scan_csv(str(folder / "*.nothing")) >> collect()
    assert "cannot plan the read" in scan_csv(str(folder / "*.nothing")).explain()
    with pytest.raises(PipeFrameTypeError, match="non-empty list"):
        scan_csv([])


def test_files_with_different_columns_stack_like_bind_rows(tmp_path):
    folder = tmp_path / "mixed"
    folder.mkdir()
    pd.DataFrame({"a": [1, 2], "when": ["2024-01-01", "2024-01-02"]}).to_csv(
        folder / "1.csv", index=False
    )
    pd.DataFrame({"a": [3], "b": ["q"]}).to_csv(folder / "2.csv", index=False)
    pd.DataFrame({"a": [4], "b": [None]}).to_csv(folder / "3.csv", index=False)
    result = (scan_csv(folder, parse_dates=["when"]) >> collect()).to_pandas()
    assert result.columns.tolist() == ["a", "when", "b"]
    assert result["when"].dtype.kind == "M"
    assert result["when"].isna().to_list() == [
        False,
        False,
        True,
        True,
    ]
    assert result["b"].to_list()[2] == "q"
    assert result["b"].isna().sum() == 3
    assert result["b"].dtype != "float64"  # an empty column in one file keeps the text type
    picked = scan_csv(folder) >> select("b") >> collect()
    assert picked.shape == (4, 1)


def test_scan_parquet_reads_a_partitioned_dataset(tmp_path):
    pytest.importorskip("pyarrow")
    rows = pd.DataFrame(
        {
            "year": [2023, 2023, 2024, 2024, None],
            "region": ["N", "S", "N", None, "S"],
            "x": [1.0, 2.0, 3.0, 4.0, 5.0],
        }
    )
    rows.to_parquet(tmp_path / "ds", partition_cols=["year", "region"])
    every = scan_parquet(tmp_path / "ds") >> collect()
    assert every.columns.tolist() == ["x", "year", "region"]
    assert str(every.dtypes["year"]) == "float64"  # numbers, with a missing partition
    assert not isinstance(every.dtypes["region"], pd.CategoricalDtype)  # plain values
    assert sorted(every["x"].to_list()) == [1.0, 2.0, 3.0, 4.0, 5.0]
    plan = scan_parquet(tmp_path / "ds") >> filter("region == 'N'", "x > 1") >> select("x", "year")
    text = plan.explain()
    assert "reads 2 of 5 files (by their partition values: \"region == 'N'\")" in text
    assert "filters while reading: 'x > 1'" in text
    assert (plan >> collect())["x"].to_list() == [3.0]
    missing = scan_parquet(tmp_path / "ds") >> filter("year.isna()") >> collect()
    assert missing["x"].to_list() == [5.0]


# ---------------------------------------------------------------------------
# Streaming
# ---------------------------------------------------------------------------


@pytest.fixture
def big_csv(tmp_path):
    rng = np.random.default_rng(9)
    n = 300
    frame = pd.DataFrame(
        {
            "id": np.arange(n),
            "store": rng.choice(["a", "b", "c"], n),
            "revenue": rng.integers(0, 1000, n).astype(float),
            "qty": rng.integers(1, 9, n),
            "note": rng.choice(["x", "y", None], n),
        }
    )
    path = tmp_path / "big.csv"
    frame.to_csv(path, index=False)
    return path


STREAMED = [
    (filter("revenue > 500"), select("id", "store", "qty")),
    (
        filter("qty > 3"),
        define(value="revenue * qty"),
        summarize(total="sum(value)", n="n()", by="store"),
    ),
    (
        filter("store != 'b'"),
        group_by("store", "qty"),
        summarize(avg="mean(revenue)", top="max(revenue)", first="first(note)", seen="count(note)"),
    ),
    (filter("revenue > 100"), summarize(n="n()", low="min(qty)", last="last(id)")),
    (count("store", "note", sort=True),),
    (filter("qty > 2"), count("store", wt="qty", name="units")),
    (
        filter("qty > 2"),
        summarize(total="sum(revenue)", by="store"),
        filter("total > 1000"),
        arrange("-total"),
    ),
    (summarize(middle="median(revenue)", by="store"),),  # not combinable: the chunks are stacked
    (arrange("-revenue"), head(5)),
]


@pytest.mark.parametrize("steps", STREAMED)
def test_streaming_gives_the_same_result(big_csv, steps):
    plan = scan_csv(big_csv)
    for verb in steps:
        plan = plan >> verb
    whole = plan >> collect()
    for size in (3, 64, 10_000):
        streamed = plan >> collect(streaming=True, chunk_size=size)
        pd.testing.assert_frame_equal(whole.to_pandas(), streamed.to_pandas())
    assert plan.collect(streaming=True, chunk_size=50).equals(whole)


def test_streaming_explain(big_csv):
    plan = scan_csv(big_csv) >> filter("qty > 3") >> summarize(n="n()", by="store")
    text = plan.explain(streaming=True, chunk_size=5000)
    assert "streams chunks of up to 5,000 rows" in text
    assert "step 1 runs on each chunk" in text
    assert "step 2 adds up the results of each chunk (only those are kept)" in text
    stacked = (scan_csv(big_csv) >> arrange("qty") >> head(3)).explain(streaming=True)
    assert "the chunks are stacked before step 1" in stacked
    tail = (scan_csv(big_csv) >> filter("qty > 3") >> select("id")).explain(streaming=True)
    assert "steps 1-2 run on each chunk" in tail
    assert "stacked at the end" in tail
    assert "streams" not in plan.explain()


def test_streaming_joins_and_row_labels(big_csv):
    stores = DataFrame({"store": ["a", "b", "c"], "city": ["X", "Y", "Z"]})
    vip = DataFrame({"store": ["a", "c"]})
    plan = (
        scan_csv(big_csv)
        >> semi_join(vip, by="store")
        >> left_join(stores, by="store")
        >> filter("qty > 4")
        >> select("id", "city", "revenue")
    )
    whole = plan >> collect()
    streamed = plan >> collect(streaming=True, chunk_size=13)
    pd.testing.assert_frame_equal(whole.to_pandas(), streamed.to_pandas())  # labels included
    assert "steps 1-4 run on each chunk" in plan.explain(streaming=True)


def test_streaming_parquet_in_batches(tmp_path):
    pytest.importorskip("pyarrow")
    frame = pd.DataFrame({"a": np.arange(50), "b": ["x", "y"] * 25})
    frame.to_parquet(tmp_path / "rows.parquet", row_group_size=7)
    frame.set_axis(np.arange(50) * 10).to_parquet(tmp_path / "labels.parquet", row_group_size=7)
    for name in ("rows.parquet", "labels.parquet"):
        plan = scan_parquet(tmp_path / name) >> filter("a > 20", "b == 'x'")
        whole = plan >> collect()
        streamed = plan >> collect(streaming=True, chunk_size=4)
        pd.testing.assert_frame_equal(whole.to_pandas(), streamed.to_pandas())
    assert list(streamed.index)[:2] == [220, 240]  # a stored index is kept


def test_streaming_choices_and_errors(orders, big_csv):
    assert repr(collect(streaming=True, chunk_size=10)) == "collect(streaming=True, chunk_size=10)"
    assert repr(collect()) == "collect()"
    eager = orders >> collect(streaming=True)  # on data in memory: no difference
    assert eager is orders
    in_memory = lazy(orders) >> filter("qty > 2")
    assert_same(orders >> filter("qty > 2"), in_memory >> collect(streaming=True))
    for bad in (0, -3, 2.5, True):
        with pytest.raises(PipeFrameTypeError, match="chunk_size= must be a positive whole number"):
            collect(streaming=True, chunk_size=bad)
    with pytest.raises(PipeFrameExpressionError) as caught:
        scan_csv(big_csv) >> filter("nope > 1") >> collect(streaming=True)
    if sys.version_info >= (3, 11):
        assert any("raised while streaming scan_csv(" in note for note in caught.value.__notes__)
    empty = scan_csv(big_csv) >> filter("qty > 100") >> summarize(n="n()", total="sum(revenue)")
    pd.testing.assert_frame_equal(
        (empty >> collect()).to_pandas(),
        (empty >> collect(streaming=True, chunk_size=50)).to_pandas(),
    )
