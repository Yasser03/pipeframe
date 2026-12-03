"""Aggregates and window functions in expressions; grouped define / filter."""

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    GroupBy,
    arrange,
    case_when,
    define,
    filter,
    group_by,
    if_else,
    select,
    summarize,
    ungroup,
)
from pipeframe.exceptions import PipeFrameExpressionError


@pytest.fixture
def sales() -> DataFrame:
    return DataFrame(
        {
            "store": ["a", "a", "a", "b", "b", None],
            "day": [1, 2, 3, 1, 2, 1],
            "units": [3.0, 5.0, 4.0, 10.0, np.nan, 7.0],
        },
        index=[10, 11, 12, 13, 14, 15],  # a non-default index must be preserved
    )


def col(frame, name):
    return frame[name].to_list()


# ---------------------------------------------------------------------------
# Ungrouped: aggregates broadcast, windows run down the whole frame
# ---------------------------------------------------------------------------


def test_aggregates_broadcast_in_define(sales):
    out = sales >> define(centred="units - mean(units)", rows="n()", share="units / sum(units)")
    mean = np.nanmean([3, 5, 4, 10, 7])
    assert col(out, "centred")[0] == pytest.approx(3 - mean)
    assert col(out, "rows") == [6] * 6
    assert col(out, "share")[3] == pytest.approx(10 / 29)
    assert list(out.index) == [10, 11, 12, 13, 14, 15]


def test_window_functions_ungrouped(sales):
    out = sales >> define(
        prev="lag(units)",
        nxt="lead(units, 2)",
        total="cumsum(units)",
        number="row_number()",
        change="diff(units)",
    )
    assert col(out, "prev")[:3] == [pytest.approx(np.nan, nan_ok=True), 3.0, 5.0]
    assert col(out, "nxt")[0] == 4.0
    assert col(out, "total")[:4] == [3.0, 8.0, 12.0, 22.0]
    assert col(out, "number") == [1, 2, 3, 4, 5, 6]
    assert col(out, "change")[1] == 2.0


def test_filter_with_aggregate(sales):
    out = sales >> filter("units > mean(units)")
    assert col(out, "units") == [10.0, 7.0]


# ---------------------------------------------------------------------------
# Grouped define
# ---------------------------------------------------------------------------


def test_grouped_define_matches_pandas(sales):
    out = (
        sales
        >> group_by("store")
        >> define(
            centred="units - mean(units)",
            prev="lag(units)",
            running="cumsum(units)",
            number="row_number()",
            size="n()",
            rolling="rolling_mean(units, 2, min_periods=1)",
        )
    )
    assert isinstance(out, GroupBy)  # stays grouped, like dplyr
    result = out.ungroup().to_pandas()
    pdf = sales.to_pandas()
    grouped = pdf.groupby("store")["units"]
    pd.testing.assert_series_equal(
        result["centred"], pdf["units"] - grouped.transform("mean"), check_names=False
    )
    pd.testing.assert_series_equal(result["prev"], grouped.shift(), check_names=False)
    pd.testing.assert_series_equal(result["running"], grouped.cumsum(), check_names=False)
    assert result["number"].to_list()[:5] == [1, 2, 3, 1, 2]
    assert result["size"].to_list()[:5] == [3, 3, 3, 2, 2]
    assert result["rolling"].to_list()[:4] == [3.0, 4.0, 4.5, 10.0]


def test_rows_without_a_group_get_missing_values(sales):
    out = sales >> group_by("store") >> define(m="mean(units)", r="row_number()") >> ungroup()
    assert pd.isna(out["m"].to_list()[-1])
    assert pd.isna(out["r"].to_list()[-1])


def test_vectorised_and_per_group_paths_agree(sales):
    # 'units.mean()' is not one of PipeFrame's functions, so it runs one group at a time.
    fast = sales >> group_by("store") >> define(z="units - mean(units)") >> ungroup()
    slow = sales >> group_by("store") >> define(z="units - units.mean()") >> ungroup()
    pd.testing.assert_series_equal(fast["z"].to_pandas(), slow["z"].to_pandas())
    shifted = sales >> group_by("store") >> define(z="units.shift(1)") >> ungroup()
    assert col(shifted, "z")[:5] == pytest.approx([np.nan, 3.0, 5.0, np.nan, 10.0], nan_ok=True)


def test_ranking_functions():
    df = DataFrame({"g": ["x"] * 5, "v": [10, 20, 20, 30, np.nan]})
    out = (
        df
        >> group_by("g")
        >> define(
            mr="min_rank(v)",
            dr="dense_rank(v)",
            top="min_rank(desc(v))",
            rn="row_number(v)",
            pr="percent_rank(v)",
            cd="cume_dist(v)",
            nt="ntile(v, 2)",
        )
        >> ungroup()
    )
    assert col(out, "mr")[:4] == [1, 2, 2, 4]
    assert col(out, "dr")[:4] == [1, 2, 2, 3]
    assert col(out, "top")[:4] == [4, 2, 2, 1]
    assert col(out, "rn")[:4] == [1, 2, 3, 4]
    assert col(out, "pr")[:4] == pytest.approx([0, 1 / 3, 1 / 3, 1])
    assert col(out, "cd")[:4] == pytest.approx([0.25, 0.75, 0.75, 1.0])
    assert col(out, "nt")[:4] == [1, 1, 2, 2]
    assert pd.isna(col(out, "mr")[4])


def test_pct_change_cummean_coalesce():
    df = DataFrame({"g": ["a", "a", "a"], "v": [2.0, np.nan, 3.0]})
    out = (
        df
        >> group_by("g")
        >> define(p="pct_change(v)", m="cummean(v)", c="coalesce(v, 0)")
        >> ungroup()
    )
    assert col(out, "m") == pytest.approx([2.0, np.nan, 2.5], nan_ok=True)
    assert col(out, "c") == [2.0, 0.0, 3.0]
    assert pd.isna(col(out, "p")[1])


def test_conditionals_and_callables_are_group_aware(sales):
    out = (
        sales
        >> group_by("store")
        >> define(
            flag=if_else("units > mean(units)", "above", "below"),
            band=case_when(("units == max(units)", "top"), default="rest"),
            biggest=lambda group: group["units"].max(),
        )
        >> ungroup()
    )
    assert col(out, "flag")[:5] == ["below", "above", "below", "below", "below"]
    assert col(out, "band")[:4] == ["rest", "top", "rest", "top"]
    assert col(out, "biggest")[:5] == [5.0, 5.0, 5.0, 10.0, 10.0]


def test_grouped_define_then_summarize(sales):
    out = (
        sales
        >> group_by("store")
        >> define(share="units / sum(units)")
        >> summarize(total_share="sum(share)")
    )
    assert col(out, "total_share") == pytest.approx([1.0, 1.0])


# ---------------------------------------------------------------------------
# Grouped filter / arrange / select
# ---------------------------------------------------------------------------


def test_grouped_filter_keeps_best_row_per_group(sales):
    out = sales >> group_by("store") >> filter("units == max(units)")
    assert isinstance(out, GroupBy)
    assert col(out.ungroup(), "units") == [5.0, 10.0]


def test_grouped_filter_with_callable(sales):
    out = sales >> group_by("store") >> filter(lambda g: g["day"] == g["day"].max())
    assert col(out.ungroup(), "day") == [3, 2]


def test_grouped_arrange_and_select(sales):
    out = sales >> group_by("store") >> arrange("-units", by_group=True)
    assert col(out.ungroup(), "units")[:3] == [5.0, 4.0, 3.0]
    picked = sales >> group_by("store") >> select("units")
    assert list(picked.ungroup().columns) == ["store", "units"]  # grouping column kept


def test_window_functions_inside_summarize_respect_groups():
    df = DataFrame({"g": ["a", "a", "b", "b"], "v": [1.0, 2.0, 10.0, 20.0]})
    out = df >> group_by("g") >> summarize(jump="max(diff(v))")
    assert col(out, "jump") == [1.0, 10.0]


def test_summarize_accepts_method_style_aggregates(sales):
    out = sales >> group_by("store") >> summarize(days="day.nunique()", s="(units * day).sum()")
    assert col(out, "days") == [3, 2]
    assert col(out, "s") == [3 + 10 + 12, 10.0]


# ---------------------------------------------------------------------------
# pandas expression semantics
# ---------------------------------------------------------------------------


def test_pandas_precedence_with_numpy_calls():
    df = DataFrame({"x": [1.0, 3.0, 5.0], "y": [5, 1, 5]})
    # '&' binds more loosely than comparisons, also next to np.* calls.
    out = df >> filter("np.log(x) > 0 & y > 1")
    assert col(out, "x") == [5.0]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("x > 1 and y < 5", [3.0]),
        ("not x > 1", [1.0]),
        ("x > 4 or y == 1", [3.0, 5.0]),
        ("1 < x < 5", [3.0]),
        ("y in [1, 2]", [3.0]),
        ("y not in [1, 2]", [1.0, 5.0]),
        ("y == [5]", [1.0, 5.0]),
        ("y != [5]", [3.0]),
    ],
)
def test_boolean_operators_are_element_wise(condition, expected):
    df = DataFrame({"x": [1.0, 3.0, 5.0], "y": [5, 1, 5]})
    assert col(df >> filter(condition), "x") == expected


def test_python_conditional_expressions():
    df = DataFrame({"amount": [50, 700, 2000]})
    out = df >> define(
        tier="""
            "High" if amount > 1000 else
            "Medium" if amount > 500 else
            "Low"
        """
    )
    assert col(out, "tier") == ["Low", "Medium", "High"]


def test_helpful_errors():
    df = DataFrame({"a": [1, 2], "b": [3, 4]})
    with pytest.raises(PipeFrameExpressionError, match=r"np\.maximum"):
        df >> define(m="max(a, b)")
    with pytest.raises(PipeFrameExpressionError, match="built-ins"):
        df >> define(m="len(a)")
    with pytest.raises(PipeFrameExpressionError, match="needs a column"):
        df >> define(m="mean()")


def test_columns_named_like_functions_still_work():
    df = DataFrame({"lag": [1, 2], "mean": [3, 4]})
    out = df >> define(total="lag + mean", prev="lag(lag)")
    assert col(out, "total") == [4, 6]
    assert pd.isna(col(out, "prev")[0])


# ---------------------------------------------------------------------------
# Time series: windows over time, floor_date, round
# ---------------------------------------------------------------------------


@pytest.fixture
def visits() -> DataFrame:
    dates = pd.to_datetime(
        ["2024-01-01", "2024-01-02", "2024-01-05", "2024-01-09", "2024-01-03", "2024-01-04"]
    )
    frame = DataFrame(
        {"store": ["a", "a", "a", "a", "b", "b"], "date": dates, "n": [1, 2, 4, 8, 10, 20]}
    )
    return DataFrame(frame.to_pandas().sample(frac=1, random_state=3))  # any row order


def test_time_based_rolling_window_matches_pandas(visits):
    out = visits >> group_by("store") >> define(w="rolling_sum(n, '3D', on=date)") >> ungroup()
    pdf = visits.to_pandas().sort_values("date")
    expected = pdf.groupby("store").rolling("3D", on="date")["n"].sum()  # by (store, date)
    got = out.to_pandas().sort_values(["store", "date"])["w"]
    assert got.to_list() == expected.astype(float).to_list()


def test_time_window_ungrouped_and_by_name(visits):
    by_column = visits >> define(w="rolling_sum(n, '3D', on=date)") >> arrange("date")
    by_name = visits >> define(w="rolling_sum(n, '3D', on='date')") >> arrange("date")
    assert col(by_column, "w") == [1.0, 3.0, 13.0, 32.0, 34.0, 8.0]
    assert col(by_name, "w") == col(by_column, "w")
    last_two = visits >> define(w="rolling_sum(n, 2, on=date)") >> arrange("date")
    assert col(last_two, "w")[1:] == [3.0, 12.0, 30.0, 24.0, 12.0]  # two rows, in date order


def test_time_window_needs_dates(visits):
    with pytest.raises(PipeFrameExpressionError, match="on=date"):
        visits >> define(w="rolling_mean(n, '7D')")


def test_floor_date_and_monthly_totals():
    days = DataFrame(
        {"date": pd.date_range("2024-01-01", periods=90, freq="D"), "sales": np.arange(90)}
    )
    monthly = (
        days
        >> define(month='floor_date(date, "month")')
        >> group_by("month")
        >> summarize(total="sum(sales)", days="n()")
    )
    assert col(monthly, "days") == [31, 29, 30]
    assert col(monthly, "month")[1] == pd.Timestamp("2024-02-01")
    weeks = days >> define(week='floor_date(date, "week")')
    assert col(weeks, "week")[6] == pd.Timestamp("2024-01-01")  # Sunday 7th: weeks start Monday


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("year", "2024-01-01"),
        ("quarter", "2024-04-01"),
        ("month", "2024-05-01"),
        ("week", "2024-05-13"),
        ("day", "2024-05-17"),
        ("hour", "2024-05-17 13:00"),
        ("15min", "2024-05-17 13:45"),
    ],
)
def test_floor_date_units(unit, expected):
    df = DataFrame({"t": pd.to_datetime(["2024-05-17 13:47"])})
    out = df >> define(f=f"floor_date(t, '{unit}')")
    assert col(out, "f") == [pd.Timestamp(expected)]


def test_round():
    df = DataFrame({"x": [1.234, 5.678]})
    assert col(df >> define(r="round(x, 1)", z="round(x)"), "r") == [1.2, 5.7]
