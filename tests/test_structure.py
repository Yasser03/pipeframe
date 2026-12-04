"""complete(), expand(), crossing(), full_seq(), reframe(), nest() and unnest()."""

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    GroupBy,
    anti_join,
    complete,
    crossing,
    define,
    expand,
    full_seq,
    group_by,
    nest,
    reframe,
    starts_with,
    summarize,
    unnest,
)
from pipeframe.exceptions import (
    PipeFrameColumnError,
    PipeFrameTypeError,
    PipeFrameValueError,
)


@pytest.fixture
def sales() -> DataFrame:
    return DataFrame(
        {
            "store": ["a", "a", "b", "c"],
            "week": pd.to_datetime(["2024-01-01", "2024-01-15", "2024-01-08", "2024-01-01"]),
            "revenue": [10, 20, 30, 40],
            "note": ["x", None, "y", "z"],
        }
    )


def col(frame, name):
    return frame[name].to_list()


# ---------------------------------------------------------------------------
# complete
# ---------------------------------------------------------------------------


def test_complete_adds_missing_combinations(sales):
    out = sales >> complete("store", "week")
    assert len(out) == 9  # 3 stores x 3 weeks seen
    assert col(out, "store") == ["a"] * 3 + ["b"] * 3 + ["c"] * 3
    revenue = col(out, "revenue")
    assert revenue[0] == 10
    assert pd.isna(revenue[1])
    assert revenue[2] == 20
    assert list(out.index) == list(range(9))
    assert list(out.columns) == list(sales.columns)


def test_complete_fill_keeps_integer_columns(sales):
    out = sales >> complete("store", week=full_seq("week"), fill={"revenue": 0})
    assert out["revenue"].dtype == np.int64
    assert col(out, "revenue") == [10, 0, 20, 0, 30, 0, 40, 0, 0]


def test_complete_explicit_false_fills_only_new_rows(sales):
    every = sales >> complete("store", "week", fill={"note": "-"})
    assert col(every, "note")[:3] == ["x", "-", "-"]  # a's own missing note too
    added = sales >> complete("store", "week", fill={"note": "-"}, explicit=False)
    assert col(added, "note")[1] == "-"
    assert pd.isna(col(added, "note")[2])  # was already in the data: left alone


def test_complete_with_given_values_keeps_other_rows(sales):
    weeks = pd.to_datetime(["2024-01-01", "2024-01-08"])
    out = sales >> complete("store", week=weeks)
    assert len(out) == 7  # 3 x 2 grid + the row for a week not listed, at the end
    assert col(out, "revenue")[-1] == 20


def test_complete_nesting_uses_existing_combinations():
    stock = DataFrame(
        {
            "product": ["p1", "p2", "p1"],
            "category": ["x", "y", "x"],
            "size": ["S", "M", "M"],
            "qty": [1, 2, 3],
        }
    )
    out = stock >> complete(("product", "category"), "size", fill={"qty": 0})
    assert list(zip(col(out, "product"), col(out, "category"), strict=True)) == [
        ("p1", "x"),
        ("p1", "x"),
        ("p2", "y"),
        ("p2", "y"),
    ]
    assert col(out, "qty") == [3, 1, 2, 0]


def test_complete_uses_all_categories():
    sizes = DataFrame({"size": pd.Categorical(["S", "L"], categories=["S", "M", "L"]), "n": [1, 2]})
    out = sizes >> complete("size", fill={"n": 0})
    assert col(out, "size") == ["S", "M", "L"]
    assert col(out, "n") == [1, 0, 2]
    assert isinstance(out["size"].dtype, pd.CategoricalDtype)
    with pytest.raises(PipeFrameValueError, match="not categories"):
        sizes >> complete(size=["S", "XL"])


def test_complete_keeps_missing_keys_last():
    data = DataFrame({"k": ["a", None, "b"], "j": [1, 1, 2], "v": [1.0, 2.0, 3.0]})
    out = data >> complete("k", "j")
    assert len(out) == 6
    assert pd.isna(col(out, "k")[-1])
    assert col(out, "v")[4] == 2.0  # the row with a missing key kept its value


def test_complete_per_group(sales):
    out = sales >> group_by("store") >> complete(week=full_seq("week"), fill={"revenue": 0})
    assert isinstance(out, GroupBy)
    frame = out.ungroup()
    assert col(frame, "store") == ["a", "a", "a", "b", "c"]  # each store's own range
    assert col(frame, "revenue") == [10, 0, 20, 30, 40]


def test_complete_errors_and_repr(sales):
    verb = complete("store", week=full_seq("week"), fill={"revenue": 0})
    assert repr(verb) == "complete('store', week=full_seq('week'), fill={'revenue': 0})"
    with pytest.raises(PipeFrameValueError, match="at least one column"):
        complete()
    with pytest.raises(PipeFrameColumnError):
        sales >> complete("nope")
    with pytest.raises(PipeFrameColumnError):
        sales >> complete("store", fill={"nope": 0})
    with pytest.raises(PipeFrameValueError, match="more than once"):
        sales >> complete("store", store=["a"])


# ---------------------------------------------------------------------------
# expand / crossing
# ---------------------------------------------------------------------------


def test_expand_gives_only_the_grid(sales):
    out = sales >> expand("store", "week")
    assert list(out.columns) == ["store", "week"]
    assert len(out) == 9
    assert col(out, "store") == ["a"] * 3 + ["b"] * 3 + ["c"] * 3
    missing = out >> anti_join(sales, by=["store", "week"])
    assert len(missing) == 5  # store-weeks without a sale


def test_expand_nesting_and_values(sales):
    pairs = sales >> expand(("store", "note"))
    assert len(pairs) == 4  # only the pairs that exist
    assert pd.isna(col(pairs, "note")[1])  # missing values sort last within store a
    sized = sales >> expand("store", size=["S", "M"])
    assert list(zip(col(sized, "store"), col(sized, "size"), strict=True))[:2] == [
        ("a", "S"),
        ("a", "M"),
    ]  # a new column, with the values in the order given
    with pytest.raises(PipeFrameColumnError):
        sales >> expand(day=full_seq(1))  # full_seq() needs an existing column


def test_expand_per_group(sales):
    out = sales >> group_by("store") >> expand(week=full_seq("week"))
    assert isinstance(out, GroupBy)
    frame = out.ungroup()
    assert list(frame.columns) == ["store", "week"]
    assert col(frame, "store") == ["a", "a", "a", "b", "c"]  # each store's own weeks


def test_crossing():
    out = crossing(store=["b", "a", "a"], size=["S", "M"])
    assert col(out, "store") == ["a", "a", "b", "b"]  # deduplicated and sorted
    assert col(out, "size") == ["M", "S", "M", "S"]
    table = DataFrame({"x": [2, 1, 2], "y": ["q", "p", "q"]})
    rows = crossing(table, z=range(2))
    assert list(rows.columns) == ["x", "y", "z"]
    assert col(rows, "x") == [1, 1, 2, 2]  # the table's distinct rows, each with every z
    assert col(crossing(table.to_pandas()), "y") == ["p", "q"]  # pandas tables work too
    weeks = crossing(week=pd.date_range("2024-01-01", periods=3, freq="7D"))
    assert pd.api.types.is_datetime64_any_dtype(weeks["week"])


def test_expand_and_crossing_errors(sales):
    with pytest.raises(PipeFrameValueError, match="at least one column"):
        expand()
    with pytest.raises(PipeFrameColumnError):
        sales >> expand("nope")
    with pytest.raises(PipeFrameValueError, match="at least one"):
        crossing()
    with pytest.raises(PipeFrameTypeError, match="positionally"):
        crossing([1, 2])
    with pytest.raises(PipeFrameValueError, match="more than once"):
        crossing(DataFrame({"x": [1]}), x=[2])
    assert repr(expand("store", size=["S"])) == "expand('store', size=['S'])"


# ---------------------------------------------------------------------------
# reframe
# ---------------------------------------------------------------------------


def test_reframe_several_rows_per_group(sales):
    out = (
        sales >> group_by("store") >> reframe(q=[0.5, 1.0], revenue="quantile(revenue, [0.5, 1.0])")
    )
    assert isinstance(out, DataFrame)  # ungrouped
    assert list(out.columns) == ["store", "q", "revenue"]
    assert col(out, "store") == ["a", "a", "b", "b", "c", "c"]
    assert col(out, "q") == [0.5, 1.0] * 3
    assert col(out, "revenue") == [15.0, 20.0, 30.0, 30.0, 40.0, 40.0]
    assert list(out.index) == list(range(6))


def test_reframe_recycles_length_one_and_takes_callables(sales):
    out = sales >> reframe(store="store.unique()", n="n()")
    assert col(out, "store") == ["a", "b", "c"]
    assert col(out, "n") == [4, 4, 4]
    top = sales >> reframe(top=lambda d: d["revenue"].nlargest(2))
    assert col(top, "top") == [40, 30]
    limit = 15
    big = sales >> group_by("store") >> reframe(big="revenue[revenue > @limit]")
    assert col(big, "store") == ["a", "b", "c"]  # a group with no rows left adds none


def test_reframe_empty_and_errors(sales):
    empty = DataFrame(sales.to_pandas().iloc[0:0]) >> group_by("store") >> reframe(m="max(revenue)")
    assert list(empty.columns) == ["store", "m"]
    assert len(empty) == 0
    with pytest.raises(PipeFrameValueError, match=r"same length or length 1 \(group store='a'\)"):
        sales >> group_by("store") >> reframe(a="revenue.nlargest(2)", b=[1, 2, 3])
    with pytest.raises(PipeFrameValueError, match="grouping columns"):
        sales >> group_by("store") >> reframe(store="n()")
    with pytest.raises(PipeFrameTypeError, match="returned a table"):
        sales >> reframe(t=lambda d: d)
    with pytest.raises(PipeFrameValueError, match="at least one"):
        reframe()
    assert repr(reframe(n="n()")) == "reframe(n='n()')"


# ---------------------------------------------------------------------------
# full_seq
# ---------------------------------------------------------------------------


def test_full_seq_numbers():
    years = DataFrame({"year": [2000, 2003, 2001], "v": [1.5, 2.5, 3.5]})
    out = years >> complete(year=full_seq(1))
    assert col(out, "year") == [2000, 2001, 2002, 2003]
    assert out["year"].dtype == np.int64
    tenths = DataFrame({"x": [0.1, 0.3, 0.5]}) >> complete(x=full_seq(0.1))
    assert col(tenths, "x") == [0.1, 0.2, 0.3, 0.4, 0.5]  # exact, no 0.30000000000000004


def test_full_seq_dates_and_units():
    months = DataFrame({"month": pd.to_datetime(["2024-01-01", "2024-04-01"]), "n": [1, 2]})
    out = months >> complete(month=full_seq("month"))
    assert [d.month for d in col(out, "month")] == [1, 2, 3, 4]
    hours = DataFrame({"t": pd.to_datetime(["2024-01-01 00:00", "2024-01-01 03:00"])})
    assert len(hours >> complete(t=full_seq("hour"))) == 4
    gaps = DataFrame({"lag": pd.to_timedelta(["0D", "2D"])})
    assert len(gaps >> complete(lag=full_seq("day"))) == 3


def test_full_seq_errors(sales):
    years = DataFrame({"year": [2000, 2003]})
    with pytest.raises(PipeFrameValueError, match="not 2 apart"):
        years >> complete(year=full_seq(2))
    with pytest.raises(PipeFrameValueError, match="floor_date"):
        sales >> complete(week=full_seq("month"))  # dates are not month starts
    with pytest.raises(PipeFrameTypeError, match="is for dates"):
        years >> complete(year=full_seq("month"))
    with pytest.raises(PipeFrameTypeError, match="numbers or dates"):
        sales >> complete(store=full_seq(1))
    with pytest.raises(PipeFrameValueError, match="positive"):
        full_seq(0)
    with pytest.raises(PipeFrameTypeError):
        full_seq(True)
    assert repr(full_seq("7D")) == "full_seq('7D')"


# ---------------------------------------------------------------------------
# nest / unnest
# ---------------------------------------------------------------------------


def test_nest_grouped_data(sales):
    nested = sales >> group_by("store") >> nest()
    assert isinstance(nested, DataFrame)
    assert list(nested.columns) == ["store", "data"]
    first = nested["data"].to_list()[0]
    assert isinstance(first, DataFrame)
    assert list(first.columns) == ["week", "revenue", "note"]
    assert col(first, "revenue") == [10, 20]
    assert list(first.index) == [0, 1]
    assert col(first >> summarize(total="sum(revenue)"), "total") == [30]


def test_nest_named_columns(sales):
    out = sales >> nest(starts_with("week"), "revenue", name="history")
    assert list(out.columns) == ["store", "note", "history"]
    assert len(out) == 4  # store and note together form the groups


def test_nest_with_equal_shaped_groups():
    data = DataFrame({"g": [1, 1, 2, 2], "v": [1, 2, 3, 4]})
    nested = data >> group_by("g") >> nest()
    assert len(nested) == 2  # numpy would otherwise stack the frames into a 3-D array
    assert col(nested["data"].to_list()[1], "v") == [3, 4]


def test_nested_cells_print_as_summaries(sales):
    nested = sales >> group_by("store") >> nest()
    assert "<DataFrame [2 x 3]>" in repr(nested)
    assert "<DataFrame [2 x 3]>" in str(nested)
    assert "&lt;DataFrame [2 x 3]&gt;" in nested._repr_html_()
    assert isinstance(nested.to_pandas()["data"].iloc[0], DataFrame)  # data untouched


def test_define_on_nested_frames(sales):
    nested = sales >> group_by("store") >> nest()
    out = nested >> define(rows=lambda d: d["data"].map(len))
    assert col(out, "rows") == [2, 1, 1]


def test_unnest_round_trip(sales):
    nested = sales >> group_by("store") >> nest()
    back = nested >> unnest("data")
    pd.testing.assert_frame_equal(
        back.to_pandas(), sales.to_pandas().sort_values("store", kind="stable")
    )


def test_unnest_keeps_column_position_and_empty_rows():
    tables = DataFrame(
        {
            "id": [1, 2, 3],
            "parts": [
                DataFrame({"x": [1, 2]}),
                DataFrame({"x": pd.Series([], dtype="int64")}),
                np.nan,
            ],
            "tag": ["p", "q", "r"],
        }
    )
    out = tables >> unnest("parts")
    assert list(out.columns) == ["id", "x", "tag"]
    assert col(out, "id") == [1, 1]
    kept = tables >> unnest("parts", keep_empty=True)
    assert col(kept, "id") == [1, 1, 2, 3]
    assert pd.isna(col(kept, "x")[2])


def test_unnest_pandas_tables():
    cells = DataFrame(
        {"id": [1, 2], "parts": [pd.DataFrame({"x": [1, 2]}), pd.DataFrame({"x": [3]})]}
    )
    out = cells >> unnest("parts")
    assert col(out, "id") == [1, 1, 2]
    assert col(out, "x") == [1, 2, 3]


def test_unnest_lists():
    orders = DataFrame(
        {
            "id": [1, 2, 3, 4],
            "items": [["a", "b"], [], None, ["c", None]],
            "qty": [[1, 2], [], None, [3, 4]],
        }
    )
    out = orders >> unnest("items")
    assert col(out, "id") == [1, 1, 4, 4]  # empty and missing lists dropped
    assert pd.isna(col(out, "items")[3])  # a missing element is kept
    assert col(orders >> unnest("items", keep_empty=True), "id") == [1, 1, 2, 3, 4, 4]
    both = orders >> unnest("items", "qty")
    assert col(both, "qty") == [1, 2, 3, 4]
    assert both["qty"].dtype == np.int64
    with pytest.raises(PipeFrameValueError, match="same length"):
        DataFrame({"a": [[1, 2]], "b": [[1]]}) >> unnest("a", "b")


def test_unnest_grouped_and_errors(sales):
    lists = DataFrame({"g": ["a", "b"], "v": [[1, 2], [3]]})
    out = lists >> group_by("g") >> unnest("v")
    assert isinstance(out, GroupBy)
    assert col(out.ungroup(), "v") == [1, 2, 3]
    with pytest.raises(PipeFrameValueError, match="needs the column"):
        unnest()
    with pytest.raises(PipeFrameValueError, match="nests every non-grouping"):
        sales >> group_by("store") >> nest("revenue")
    with pytest.raises(PipeFrameValueError, match="needs the columns to nest"):
        sales >> nest()
    with pytest.raises(PipeFrameValueError, match="no columns are left"):
        sales >> nest("store", "week", "revenue", "note")
    with pytest.raises(PipeFrameValueError, match="already a column"):
        sales >> nest("week", name="store")
    nested = sales >> group_by("store") >> nest() >> define(store_copy="store")
    clash = nested >> define(revenue="1")
    with pytest.raises(PipeFrameValueError, match="already exist"):
        clash >> unnest("data")
    assert repr(nest("a", name="h")) == "nest('a', name='h')"
    assert repr(unnest("data", keep_empty=True)) == "unnest('data', keep_empty=True)"


def test_reframe_on_no_rows_keeps_the_output_types():
    empty = DataFrame(pd.DataFrame({"x": pd.Series([], dtype=float)}))
    result = empty >> reframe(q="x.quantile([0.5])", double="x * 2")
    assert result.shape == (0, 2)
    assert str(result.dtypes["q"]) == "float64"
    assert str(result.dtypes["double"]) == "float64"
