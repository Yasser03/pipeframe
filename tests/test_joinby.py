"""join_by(): inequality, range and rolling (as-of) joins."""

import itertools
import sys

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    JoinBy,
    anti_join,
    collect,
    filter,
    full_join,
    inner_join,
    join_by,
    lazy,
    left_join,
    right_join,
    select,
    semi_join,
)
from pipeframe.exceptions import (
    PipeFrameColumnError,
    PipeFrameTypeError,
    PipeFrameValueError,
)


@pytest.fixture
def events() -> DataFrame:
    return DataFrame({"id": [1, 2, 3, 4], "day": [1, 5, 9, 12]})


@pytest.fixture
def periods() -> DataFrame:
    return DataFrame(
        {"name": ["p1", "p2", "p3", "p4"], "start": [0, 4, 8, 20], "end": [5, 8, 10, 30]}
    )


@pytest.fixture
def trades() -> DataFrame:
    return DataFrame({"ticker": ["A", "A", "B", "B"], "time": [3, 10, 4, 1]})


@pytest.fixture
def quotes() -> DataFrame:
    return DataFrame(
        {"ticker": ["A", "A", "A", "B"], "quoted_at": [1, 3, 8, 2], "price": [10, 11, 12, 20]}
    )


def pairs(frame, left="id", right="name"):
    return [
        (None if pd.isna(a) else a, None if pd.isna(b) else b)
        for a, b in zip(frame[left], frame[right], strict=True)
    ]


# ---------------------------------------------------------------------------
# The kinds of join
# ---------------------------------------------------------------------------


def test_between_with_every_mutating_join(events, periods):
    by = join_by("between(day, start, end)")
    inner = events >> inner_join(periods, by=by)
    assert isinstance(inner, DataFrame)
    assert list(inner.columns) == ["id", "day", "name", "start", "end"]
    assert pairs(inner) == [(1, "p1"), (2, "p1"), (2, "p2"), (3, "p3")]
    assert pairs(events >> left_join(periods, by=by)) == [
        (1, "p1"),
        (2, "p1"),
        (2, "p2"),
        (3, "p3"),
        (4, None),
    ]
    assert pairs(events >> right_join(periods, by=by)) == [  # in the order of y
        (1, "p1"),
        (2, "p1"),
        (2, "p2"),
        (3, "p3"),
        (None, "p4"),
    ]
    assert pairs(events >> full_join(periods, by=by)) == [
        (1, "p1"),
        (2, "p1"),
        (2, "p2"),
        (3, "p3"),
        (4, None),
        (None, "p4"),
    ]
    assert pairs(inner_join(events, periods, by=by)) == pairs(inner)  # eager form


def test_filtering_joins(events, periods):
    by = join_by("between(day, start, end)")
    assert (events >> semi_join(periods, by=by))["id"].to_list() == [1, 2, 3]
    assert (events >> anti_join(periods, by=by))["id"].to_list() == [4]
    kept = events >> semi_join(periods, by=by)
    assert list(kept.index) == [0, 1, 2]  # rows keep their labels, no duplicates


def test_bounds(events, periods):
    half_open = events >> inner_join(periods, by=join_by("between(day, start, end, bounds='[)')"))
    assert pairs(half_open) == [(1, "p1"), (2, "p2"), (3, "p3")]
    open_both = events >> inner_join(periods, by=join_by("between(day, start, end, bounds='()')"))
    assert pairs(open_both) == [(1, "p1"), (2, "p2"), (3, "p3")]
    upper = events >> inner_join(periods, by=join_by("between(day, end, start, bounds='(]')"))
    assert pairs(upper) == []  # end > start everywhere: nothing lies between them


def test_inequalities_and_the_same_as_between(events, periods):
    between = events >> inner_join(periods, by=join_by("between(day, start, end)"))
    spelled = events >> inner_join(periods, by=join_by("day >= start", "day <= end"))
    swapped = events >> inner_join(periods, by=join_by("y.start <= x.day", "x.day <= y.end"))
    pd.testing.assert_frame_equal(between.to_pandas(), spelled.to_pandas())
    pd.testing.assert_frame_equal(between.to_pandas(), swapped.to_pandas())
    later = events >> inner_join(periods, by=join_by("day > end"))
    assert pairs(later) == [(3, "p1"), (3, "p2"), (4, "p1"), (4, "p2"), (4, "p3")]
    assert len(events >> inner_join(periods, by=join_by("day < start"))) == 7


def test_equality_keys_with_inequalities(trades, quotes):
    found = trades >> inner_join(quotes, by=join_by("ticker", "time >= quoted_at"))
    assert list(found.columns) == ["ticker", "time", "quoted_at", "price"]  # one ticker column
    assert found["price"].to_list() == [10, 11, 10, 11, 12, 20]


def test_closest_is_a_rolling_join(trades, quotes):
    rolled = trades >> left_join(quotes, by=join_by("ticker", "closest(time >= quoted_at)"))
    assert rolled["ticker"].to_list() == ["A", "A", "B", "B"]
    assert rolled["quoted_at"].to_list()[:3] == [3, 8, 2]
    assert rolled["price"].to_list()[:3] == [11, 12, 20]
    assert pd.isna(rolled["price"].to_list()[3])  # no quote at or before time 1
    strict = trades >> inner_join(quotes, by=join_by("ticker", "closest(time > quoted_at)"))
    assert strict["price"].to_list() == [10, 12, 20]
    following = trades >> inner_join(quotes, by=join_by("ticker", "closest(time <= quoted_at)"))
    assert list(zip(following["time"], following["price"], strict=True)) == [(3, 11), (1, 20)]


def test_closest_keeps_ties_and_uses_other_conditions(trades, quotes):
    doubled = DataFrame({"ticker": ["A", "A", "A"], "quoted_at": [1, 3, 3], "price": [10, 11, 99]})
    rolled = trades >> inner_join(doubled, by=join_by("ticker", "closest(time >= quoted_at)"))
    assert rolled["price"].to_list() == [11, 99, 11, 99]  # both quotes at time 3


def test_within_and_overlaps():
    jobs = DataFrame({"job": ["a", "b", "c"], "begin": [2, 4, 9], "finish": [3, 7, 11]})
    shifts = DataFrame({"shift": ["day", "late"], "on": [0, 6], "off": [6, 12]})
    inside = jobs >> inner_join(shifts, by=join_by("within(begin, finish, on, off)"))
    assert pairs(inside, "job", "shift") == [("a", "day"), ("c", "late")]
    touching = jobs >> inner_join(shifts, by=join_by("overlaps(begin, finish, on, off)"))
    assert pairs(touching, "job", "shift") == [
        ("a", "day"),
        ("b", "day"),
        ("b", "late"),
        ("c", "late"),
    ]
    rooms = DataFrame({"room": [1, 1, 1], "start": [1, 4, 8], "end": [4, 8, 9]})
    closed = rooms >> inner_join(rooms, by=join_by("room", "overlaps(start, end, start, end)"))
    assert list(closed.columns) == ["room", "start_x", "end_x", "start_y", "end_y"]
    assert len(closed) == 7  # each with itself, and the bookings that share an end point
    half = rooms >> inner_join(
        rooms, by=join_by("room", "overlaps(start, end, start, end, bounds='[)')")
    )
    assert len(half) == 3  # touching end points no longer overlap


def test_backticks_suffixes_and_keep():
    left = DataFrame({"day of year": [3, 8], "value": [1, 2]})
    right = DataFrame({"from": [0, 5], "value": [10, 20]})
    out = left >> inner_join(right, by=join_by("`day of year` >= `from`"), suffix=("", "_r"))
    assert list(out.columns) == ["day of year", "value", "from", "value_r"]
    assert out["value_r"].to_list() == [10, 10, 20]

    x = DataFrame({"key": [1, 2], "t": [5, 5]})
    y = DataFrame({"id": [1, 3], "t0": [0, 0]})
    by = join_by("key == id", "t >= t0")
    assert list((x >> inner_join(y, by=by)).columns) == ["key", "t", "t0"]
    assert list((x >> inner_join(y, by=by, keep=True)).columns) == ["key", "t", "id", "t0"]
    full = x >> full_join(y, by=by)
    assert full["key"].to_list() == [1, 2, 3]  # the y-only row takes its key from y
    kept = x >> full_join(y, by=by, keep=True)
    assert kept["id"].to_list()[2] == 3
    assert pd.isna(kept["key"].to_list()[2])  # like the equality joins with keep=True


def test_missing_values_never_match():
    x = DataFrame({"t": [1.0, np.nan, 5.0]})
    y = DataFrame({"t0": [0.0, np.nan]})
    found = x >> left_join(y, by=join_by("t >= t0"))
    assert found["t"].to_list()[::2] == [1.0, 5.0]
    assert pd.isna(found["t"].to_list()[1])  # kept by the left join, with no match
    assert found["t0"].to_list()[::2] == [0.0, 0.0]
    assert pd.isna(found["t0"].to_list()[1])
    matched = x >> semi_join(y, by=join_by("t >= t0"))
    assert matched["t"].to_list() == [1.0, 5.0]


def test_dates_time_zones_strings_and_nullable_numbers():
    x = DataFrame({"at": pd.to_datetime(["2024-01-05", "2024-03-01"]).tz_localize("UTC")})
    y = DataFrame(
        {"since": pd.to_datetime(["2024-01-01", "2024-02-01"]).tz_localize("Europe/Paris")}
    )
    rolled = x >> inner_join(y, by=join_by("closest(at >= since)"))
    assert rolled["since"].dt.month.to_list() == [1, 2]
    letters = DataFrame({"c": ["b", "d"]}) >> inner_join(
        DataFrame({"lo": ["a", "c"]}), by=join_by("c > lo")
    )
    assert len(letters) == 3
    nullable = DataFrame({"n": pd.array([1, None, 3], dtype="Int64")}) >> inner_join(
        DataFrame({"m": [2]}), by=join_by("n >= m")
    )
    assert nullable["n"].to_list() == [3]
    naive = DataFrame({"since": pd.to_datetime(["2024-01-01"])})
    with pytest.raises(PipeFrameTypeError, match=r"cannot compare x\.at"):
        x >> inner_join(naive, by=join_by("at >= since"))


# ---------------------------------------------------------------------------
# Equality-only specs, repr and errors
# ---------------------------------------------------------------------------


def test_equality_only_join_by_is_an_ordinary_join(trades, quotes):
    plain = trades >> left_join(quotes, by="ticker")
    spec = trades >> left_join(quotes, by=join_by("ticker"))
    pd.testing.assert_frame_equal(plain.to_pandas(), spec.to_pandas())
    renamed = DataFrame(quotes.to_pandas().rename(columns={"ticker": "sym"}))
    assert len(trades >> inner_join(renamed, by=join_by("ticker == sym"))) == 8
    with pytest.raises(PipeFrameValueError):  # validate still applies
        trades >> left_join(quotes, by=join_by("ticker"), validate="m:1")
    assert (trades >> semi_join(renamed, by=join_by("ticker == sym")))["time"].to_list() == [
        3,
        10,
        4,
        1,
    ]


def test_repr(quotes):
    spec = join_by("ticker", "closest(time >= quoted_at)")
    assert isinstance(spec, JoinBy)
    assert repr(spec) == "join_by('ticker', 'closest(time >= quoted_at)')"
    assert "by=join_by('ticker', 'closest(time >= quoted_at)')" in repr(left_join(quotes, by=spec))


@pytest.mark.parametrize(
    ("conditions", "message"),
    [
        ((), "at least one condition"),
        (("day >= 3",), "is a value"),
        (("x.a >= x.b",), "both columns are from x"),
        (("closest(a == b)",), "needs an inequality"),
        (("closest(a >= b)", "closest(c <= d)"), "at most one closest"),
        (("a >=",), "cannot read"),
        (("a + b",), "is not a condition"),
        (("a < b < c",), "use one comparison"),
        (("between(a, b)",), "between\\(\\) takes"),
        (("overlaps(a, b, c)",), "overlaps\\(\\) takes"),
        (("between(a, b, c, bounds='[[')",), "bounds= must be one of"),
        (("between(a, b, c, side='left')",), "only bounds="),
    ],
)
def test_bad_conditions(conditions, message):
    with pytest.raises(PipeFrameValueError, match=message):
        join_by(*conditions)


def test_other_errors(events, periods):
    with pytest.raises(PipeFrameTypeError, match="conditions as text"):
        join_by(5)
    with pytest.raises(PipeFrameColumnError) as caught:
        events >> inner_join(periods, by=join_by("between(day, begin, end)"))
    if sys.version_info >= (3, 11):
        assert "pipeframe: join_by() looked for them in y" in caught.value.__notes__
    with pytest.raises(PipeFrameValueError, match="validate= only applies"):
        events >> left_join(periods, by=join_by("day >= start"), validate="m:1")
    with pytest.raises(PipeFrameTypeError, match="Unexpected argument"):
        events >> semi_join(periods, by=join_by("day >= start"), suffix=("a", "b"))


# ---------------------------------------------------------------------------
# Against a brute-force reference
# ---------------------------------------------------------------------------


def brute_force(x, y, test):
    return [(i, j) for i, j in itertools.product(range(len(x)), range(len(y))) if test(i, j)]


def test_matches_a_brute_force_reference():
    rng = np.random.default_rng(11)
    x = DataFrame({"g": rng.integers(0, 3, 30), "a": rng.integers(0, 20, 30).astype(float)})
    x.loc[[4, 17], "a"] = np.nan
    y = DataFrame(
        {"g": rng.integers(0, 3, 12), "lo": rng.integers(0, 10, 12), "hi": rng.integers(8, 20, 12)}
    )
    xs, ys = x.to_pandas(), y.to_pandas()
    xs["_i"], ys["_j"] = range(len(xs)), range(len(ys))

    def run(*conditions):
        out = DataFrame(xs) >> inner_join(DataFrame(ys), by=join_by(*conditions))
        return list(zip(out["_i"], out["_j"], strict=True))

    a, g_x, g_y = xs["a"].to_numpy(), xs["g"].to_numpy(), ys["g"].to_numpy()
    lo, hi = ys["lo"].to_numpy(), ys["hi"].to_numpy()
    assert run("g", "a >= lo") == brute_force(
        xs, ys, lambda i, j: g_x[i] == g_y[j] and a[i] >= lo[j]
    )
    assert run("between(a, lo, hi)") == brute_force(xs, ys, lambda i, j: lo[j] <= a[i] <= hi[j])
    assert run("a < hi", "a > lo") == brute_force(xs, ys, lambda i, j: lo[j] < a[i] < hi[j])
    nearest = []
    for i in range(len(xs)):
        options = [j for j in range(len(ys)) if g_x[i] == g_y[j] and a[i] >= lo[j]]
        if options:
            best = max(lo[j] for j in options)
            nearest += [(i, j) for j in options if lo[j] == best]
    assert run("g", "closest(a >= lo)") == nearest


# ---------------------------------------------------------------------------
# In lazy plans
# ---------------------------------------------------------------------------


def test_lazy_plans_move_filters_on_x_only(events, periods):
    by = join_by("between(day, start, end)")
    plan = lazy(events) >> inner_join(periods, by=by) >> filter("id > 1", "name != 'p2'")
    text = plan.explain()
    assert text.splitlines()[1].strip() == "1. filter('id > 1')"
    assert "it only reads columns of the left table" in text
    assert text.splitlines()[-1].strip() == "3. filter(\"name != 'p2'\")"
    eager = events >> inner_join(periods, by=by) >> filter("id > 1", "name != 'p2'")
    pd.testing.assert_frame_equal(
        (plan >> collect()).to_pandas().reset_index(drop=True),
        eager.to_pandas().reset_index(drop=True),
    )
    pruned = lazy(events) >> left_join(periods, by=by) >> select("id", "name")
    assert "joins only the columns used later (and the keys): id, name" in pruned.explain()
    result = pruned >> collect()
    assert pairs(result) == [(1, "p1"), (2, "p1"), (2, "p2"), (3, "p3"), (4, None)]


# ---------------------------------------------------------------------------
# Rolling joins with a maximum gap
# ---------------------------------------------------------------------------


def test_max_gap_drops_matches_too_far_away(trades, quotes):
    by = join_by("ticker", "closest(time >= quoted_at, max_gap=1)")
    assert repr(by) == "join_by('ticker', 'closest(time >= quoted_at, max_gap=1)')"
    rolled = trades >> left_join(quotes, by=by)
    assert rolled["time"].to_list() == [3, 10, 4, 1]
    assert rolled["quoted_at"].to_list()[0] == 3  # 3 - 3 = 0
    assert rolled["price"].isna().to_list() == [False, True, True, True]  # 2, 2 and none
    kept = trades >> inner_join(
        quotes, by=join_by("ticker", "closest(time >= quoted_at, max_gap=2)")
    )
    assert list(zip(kept["time"], kept["price"], strict=True)) == [(3, 11), (10, 12), (4, 20)]
    # the nearest match is chosen first: a further one within the gap does not replace it
    near = DataFrame({"ticker": ["A"], "time": [10]})
    assert (
        near >> inner_join(quotes, by=join_by("ticker", "closest(time > quoted_at, max_gap=1.5)"))
    ).shape[0] == 0


def test_max_gap_with_dates_and_times():
    trades = DataFrame({"time": pd.to_datetime(["2024-01-01 10:00", "2024-01-01 10:07"])})
    quotes = DataFrame(
        {"at": pd.to_datetime(["2024-01-01 09:58", "2024-01-01 10:00"]), "p": [1, 2]}
    )
    by = join_by("closest(time >= at, max_gap='5min')")
    rolled = trades >> left_join(quotes, by=by)
    assert rolled["p"].isna().to_list() == [False, True]
    assert rolled["p"].to_list()[0] == 2
    wide = trades >> left_join(quotes, by=join_by("closest(time >= at, max_gap='1h')"))
    assert wide["p"].to_list() == [2, 2]
    zero = trades >> semi_join(quotes, by=join_by("closest(time >= at, max_gap='0s')"))
    assert zero.shape[0] == 1


@pytest.mark.parametrize(
    ("condition", "message"),
    [
        ("closest(a >= b, gap=1)", "takes only max_gap= as a keyword"),
        ("closest(a >= b, max_gap=[1])", "must be a number or a time span"),
        ("closest(a >= b, max_gap=True)", "must be a number or a time span"),
        ("closest(a >= b, max_gap='soon')", "is not a time span"),
        ("closest(a >= b, max_gap=-1)", "cannot be negative"),
        ("closest(a >= b, max_gap='-5min')", "cannot be negative"),
    ],
)
def test_max_gap_errors(condition, message):
    with pytest.raises(PipeFrameValueError, match=message):
        join_by(condition)


def test_max_gap_must_suit_the_columns(trades, quotes):
    timed = DataFrame({"ticker": ["A"], "time": pd.to_datetime(["2024-01-01"])})
    stamps = DataFrame({"ticker": ["A"], "quoted_at": pd.to_datetime(["2023-12-31"])})
    with pytest.raises(PipeFrameTypeError, match="must be a time span such as '5min'"):
        timed >> left_join(stamps, by=join_by("ticker", "closest(time >= quoted_at, max_gap=5)"))
    with pytest.raises(PipeFrameTypeError, match="must be a number"):
        trades >> left_join(
            quotes, by=join_by("ticker", "closest(time >= quoted_at, max_gap='5min')")
        )
    words = DataFrame({"ticker": ["A"], "time": ["b"]})
    names = DataFrame({"ticker": ["A"], "quoted_at": ["a"]})
    with pytest.raises(PipeFrameTypeError, match="needs numbers, dates or times"):
        words >> left_join(names, by=join_by("ticker", "closest(time >= quoted_at, max_gap=1)"))
