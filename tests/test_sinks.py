"""sink_parquet() / sink_csv(): write the result of a pipeline, chunk by chunk."""

import io
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipeframe import (
    DataFrame,
    collect,
    count,
    define,
    filter,
    group_by,
    lazy,
    left_join,
    scan_csv,
    scan_parquet,
    select,
    sink_csv,
    sink_parquet,
    summarize,
)
from pipeframe.exceptions import (
    PipeFrameColumnError,
    PipeFrameIOError,
    PipeFrameTypeError,
    PipeFrameValueError,
)
from pipeframe.verbs import sinks

pq = pytest.importorskip("pyarrow.parquet")


def roundtrip(frame) -> pd.DataFrame:
    """``frame`` as a Parquet file gives it back (missing text comes back as None)."""
    data = frame.to_pandas() if hasattr(frame, "to_pandas") else frame
    buffer = io.BytesIO()
    data.reset_index(drop=True).to_parquet(buffer, index=False)
    return pd.read_parquet(buffer)


def files_in(folder) -> list[str]:
    """Every file under ``folder``, hidden ones included, relative to it, with ``/``."""
    found = []
    for root, _, names in os.walk(folder):
        found += [Path(root, name).relative_to(folder).as_posix() for name in names]
    return sorted(found)


@pytest.fixture
def orders_csv(tmp_path):
    """
    12 orders; read 4 rows at a time, the first chunk's customers all have a
    city and none of its notes is filled in, so later chunks change both types.
    """
    frame = pd.DataFrame(
        {
            "order_id": np.arange(12),
            "customer_id": [0, 1, 2, 3, 9, 1, 2, 9, 0, 3, 1, 9],
            "amount": [5.0, 20, 35, 50, 65, 80, 95, 110, 125, 140, 155, 170],
            "note": [None, None, None, None, "late", None, "gift", None, None, "late", None, None],
        }
    )
    path = tmp_path / "orders.csv"
    frame.to_csv(path, index=False)
    return path


@pytest.fixture
def customers() -> DataFrame:
    return DataFrame({"customer_id": [0, 1, 2, 3], "city": [10, 20, 30, 40]})


def test_sink_parquet_writes_each_chunk_with_the_types_of_collect(tmp_path, orders_csv, customers):
    plan = (
        scan_csv(orders_csv)
        >> filter("amount > 10")
        >> left_join(customers, by="customer_id")
        >> define(total="amount * 2")
        >> select("order_id", "city", "note", "total")
    )
    expected = plan >> collect()
    out = tmp_path / "out.parquet"
    assert plan >> sink_parquet(out, chunk_size=4) is None

    back = pd.read_parquet(out)
    pd.testing.assert_frame_equal(back, roundtrip(expected))
    assert back["city"].dtype == "float64"  # missing in later chunks
    assert pq.ParquetFile(out).metadata.num_row_groups == 3  # one per chunk
    assert files_in(tmp_path) == ["orders.csv", "out.parquet"]  # no temporary files left


def test_sink_csv_writes_the_same_rows(tmp_path, orders_csv, customers):
    plan = scan_csv(orders_csv) >> left_join(customers, by="customer_id") >> filter("amount < 150")
    expected = plan >> collect()
    out = tmp_path / "out.csv"
    plan >> sink_csv(out, chunk_size=5)

    reference = pd.read_csv(io.StringIO(expected.to_pandas().to_csv(index=False)))
    pd.testing.assert_frame_equal(pd.read_csv(out), reference)
    with open(out) as handle:
        assert handle.read().count("order_id") == 1  # one header


def test_sink_csv_options_and_compression(tmp_path, orders_csv):
    out = tmp_path / "out.csv.gz"
    scan_csv(orders_csv) >> select("order_id", "note") >> sink_csv(out, chunk_size=3, na_rep="-")
    back = pd.read_csv(out, keep_default_na=False)
    assert len(back) == 12
    assert back["note"].tolist()[:5] == ["-", "-", "-", "-", "late"]


def test_parquet_scans_stream_into_sinks(tmp_path, orders_csv):
    source = tmp_path / "orders.parquet"
    pd.read_csv(orders_csv).to_parquet(source, index=False, row_group_size=3)
    plan = scan_parquet(source) >> filter("customer_id != 9") >> select("order_id", "amount")
    out = tmp_path / "copy.parquet"
    plan >> sink_parquet(out, chunk_size=3)
    pd.testing.assert_frame_equal(pd.read_parquet(out), roundtrip(plan >> collect()))
    assert pq.ParquetFile(out).metadata.num_row_groups == 4


def test_plans_that_do_not_stream_write_their_result(tmp_path, orders_csv):
    plan = scan_csv(orders_csv) >> summarize(total="sum(amount)", n="n()", by="customer_id")
    out = tmp_path / "totals.parquet"
    plan >> sink_parquet(out, chunk_size=4)
    pd.testing.assert_frame_equal(pd.read_parquet(out), roundtrip(plan >> collect()))

    grouped = scan_csv(orders_csv) >> group_by("customer_id") >> count()
    grouped >> sink_csv(tmp_path / "counts.csv")
    assert pd.read_csv(tmp_path / "counts.csv").columns.tolist() == ["customer_id", "n"]


def test_eager_and_in_memory_lazy_data(tmp_path, customers):
    customers >> sink_parquet(tmp_path / "eager.parquet")
    pd.testing.assert_frame_equal(pd.read_parquet(tmp_path / "eager.parquet"), roundtrip(customers))

    customers >> group_by("city") >> sink_csv(tmp_path / "grouped.csv")  # written ungrouped
    assert pd.read_csv(tmp_path / "grouped.csv").shape == (4, 2)

    plan = lazy(customers) >> filter("city > 15")
    plan >> sink_parquet(tmp_path / "lazy.parquet")
    assert pd.read_parquet(tmp_path / "lazy.parquet")["city"].tolist() == [20, 30, 40]


def test_lazy_frame_methods(tmp_path, orders_csv, customers):
    assert scan_csv(orders_csv).sink_parquet(tmp_path / "a.parquet", chunk_size=5) is None
    assert len(pd.read_parquet(tmp_path / "a.parquet")) == 12
    lazy(customers).sink_csv(tmp_path / "b.csv", sep=";")
    assert pd.read_csv(tmp_path / "b.csv", sep=";").shape == (4, 2)


def test_no_rows_writes_the_columns(tmp_path, orders_csv):
    plan = scan_csv(orders_csv) >> filter("amount > 1000") >> select("order_id", "amount")
    plan >> sink_parquet(tmp_path / "none.parquet", chunk_size=4)
    back = pd.read_parquet(tmp_path / "none.parquet")
    assert back.columns.tolist() == ["order_id", "amount"]
    assert len(back) == 0
    assert back.dtypes.tolist() == [np.dtype("int64"), np.dtype("float64")]

    plan >> sink_csv(tmp_path / "none.csv", chunk_size=4)
    with open(tmp_path / "none.csv") as handle:
        assert handle.read().strip() == "order_id,amount"


def test_a_file_is_replaced(tmp_path, customers):
    out = tmp_path / "out.csv"
    out.write_text("old\n")
    customers >> sink_csv(out)
    assert pd.read_csv(out).columns.tolist() == ["customer_id", "city"]


def test_a_sink_can_replace_what_its_plan_reads(tmp_path):
    source = tmp_path / "t.csv"
    pd.DataFrame({"a": range(10), "b": list("xyxyxyxyxy")}).to_csv(source, index=False)
    scan_csv(source) >> filter("a % 2 == 0") >> sink_csv(source, chunk_size=3)
    assert pd.read_csv(source)["a"].tolist() == [0, 2, 4, 6, 8]

    root = tmp_path / "parts"
    scan_csv(source) >> sink_parquet(root, partition_by="b")
    scan_parquet(root) >> filter("a > 2") >> sink_parquet(root, partition_by="b", overwrite=True)
    assert sorted((scan_parquet(root) >> collect()).to_pandas()["a"]) == [4, 6, 8]
    assert files_in(tmp_path) == ["parts/b=x/part-0.parquet", "t.csv"]


def test_a_failed_write_leaves_nothing_behind(tmp_path):
    source = tmp_path / "mixed.csv"
    source.write_text("x\n1\n2\n3\na\nb\n")  # numbers, then text in a later chunk
    folder = tmp_path / "out"
    folder.mkdir()
    with pytest.raises(PipeFrameTypeError, match="cannot store the rows") as caught:
        scan_csv(source) >> sink_parquet(folder / "x.parquet", chunk_size=3)
    notes = getattr(caught.value, "__notes__", [])  # Python 3.11+
    assert not notes or "raised while writing sink_parquet(" in "\n".join(notes)
    assert files_in(folder) == []


def test_partitioned_parquet(tmp_path, orders_csv, customers):
    plan = scan_csv(orders_csv) >> left_join(customers, by="customer_id")
    root = tmp_path / "by_customer"
    plan >> sink_parquet(root, partition_by="customer_id", chunk_size=4)

    assert files_in(root) == [f"customer_id={key}/part-0.parquet" for key in (0, 1, 2, 3, 9)]
    schemas = {str(pq.read_schema(root / name)) for name in files_in(root)}
    assert len(schemas) == 1  # one set of column types, as collect() gives
    assert pq.read_schema(root / "customer_id=0" / "part-0.parquet").field("city").type == "double"

    back = scan_parquet(root) >> collect()
    expected = plan >> collect()
    order = ["order_id"]
    pd.testing.assert_frame_equal(
        roundtrip(back).sort_values(order).reset_index(drop=True)[list(expected.columns)],
        roundtrip(expected).sort_values(order).reset_index(drop=True),
    )


def test_partitioned_csv_with_two_keys(tmp_path, orders_csv):
    plan = scan_csv(orders_csv) >> define(big="amount > 100")
    root = tmp_path / "parts"
    plan >> sink_csv(root, partition_by=["big", "customer_id"], chunk_size=5)
    assert "big=False/customer_id=0/part-0.csv" in files_in(root)
    assert "big=True/customer_id=9/part-0.csv" in files_in(root)
    part = pd.read_csv(root / "big=True" / "customer_id=9" / "part-0.csv")
    assert part.columns.tolist() == ["order_id", "amount", "note"]
    assert part["order_id"].tolist() == [7, 11]  # from two chunks


def test_partition_values_are_encoded_and_read_back(tmp_path):
    data = DataFrame({"place": ["a/b", "x y", None, "a/b"], "v": [1, 2, 3, 4]})
    root = tmp_path / "places"
    data >> sink_parquet(root, partition_by="place")
    assert sorted(os.listdir(root)) == [
        "place=__HIVE_DEFAULT_PARTITION__",
        "place=a%2Fb",
        "place=x%20y",
    ]
    back = scan_parquet(root) >> collect()
    pairs = sorted(zip(back.to_pandas()["v"], back.to_pandas()["place"], strict=True))
    assert pairs[0] == (1, "a/b")
    assert pairs[1] == (2, "x y")
    assert pairs[2][1] is None or pd.isna(pairs[2][1])


def test_partition_files_closed_early_get_the_final_types(tmp_path, monkeypatch):
    monkeypatch.setattr(sinks, "_PARTITION_FILES_OPEN", 2)
    source = tmp_path / "s.csv"
    pd.DataFrame(
        {
            "key": ["a", "b", "c", "a", "b", "c"],
            "v": [1, 2, 3, None, 5, 6],  # an integer column until the fourth row
        }
    ).to_csv(source, index=False)
    root = tmp_path / "parts"
    scan_csv(source) >> sink_parquet(root, partition_by="key", chunk_size=1)

    names = files_in(root)
    assert "key=a/part-0.parquet" in names
    assert "key=a/part-1.parquet" in names  # "a" was closed to make room, then came back
    assert {str(pq.read_schema(root / name).field("v").type) for name in names} == {"double"}
    back = scan_parquet(root) >> collect()
    assert sorted(back.to_pandas()["v"].fillna(0).tolist()) == [0.0, 1.0, 2.0, 3.0, 5.0, 6.0]


def test_partitioned_folders_are_not_mixed(tmp_path, customers):
    root = tmp_path / "parts"
    customers >> sink_parquet(root, partition_by="city")
    with pytest.raises(PipeFrameIOError, match="overwrite=True"):
        customers >> sink_parquet(root, partition_by="city")
    smaller = DataFrame({"customer_id": [7], "city": [70]})
    smaller >> sink_parquet(root, partition_by="city", overwrite=True)
    assert files_in(root) == ["city=70/part-0.parquet"]
    assert files_in(tmp_path) == ["parts/city=70/part-0.parquet"]

    (tmp_path / "file.parquet").write_text("x")
    with pytest.raises(PipeFrameIOError, match="is a file"):
        customers >> sink_parquet(tmp_path / "file.parquet", partition_by="city")
    with pytest.raises(PipeFrameIOError, match="is a folder"):
        customers >> sink_parquet(root)
    with pytest.raises(PipeFrameIOError, match="does not exist"):
        customers >> sink_csv(tmp_path / "missing" / "out.csv")


def test_partition_column_errors(tmp_path, customers):
    with pytest.raises(PipeFrameColumnError):
        customers >> sink_csv(tmp_path / "a", partition_by="nope")
    with pytest.raises(PipeFrameValueError, match="every column"):
        customers >> sink_csv(tmp_path / "b", partition_by=["customer_id", "city"])
    assert files_in(tmp_path) == []


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: sink_parquet("x.parquet", index=True), "leave out index="),
        (lambda: sink_parquet("x", partition_cols=["a"]), "use partition_by="),
        (lambda: sink_csv("x.csv", header=False), "leave out header="),
        (lambda: sink_csv("x.csv", mode="a"), "leave out mode="),
        (lambda: sink_csv("x.zip"), "zip"),
        (lambda: sink_csv("x.csv", compression="zip"), "zip"),
        (lambda: sink_csv(42), "writes to a path"),
        (lambda: sink_csv("x", partition_by=[1]), "partition_by"),
        (lambda: sink_parquet("x.parquet", chunk_size=0), "chunk_size"),
    ],
)
def test_option_errors(make, message):
    with pytest.raises((PipeFrameTypeError, PipeFrameValueError), match=message):
        make()


def test_results_that_are_not_tables(tmp_path):
    with pytest.raises(PipeFrameTypeError, match="writes a table"):
        5 >> sink_csv(tmp_path / "x.csv")


def test_repr_shows_the_options():
    verb = sink_parquet("x.parquet", partition_by=["a", "b"], compression="zstd")
    assert repr(verb) == "sink_parquet('x.parquet', partition_by=('a', 'b'), compression='zstd')"
    assert repr(sink_csv("y.csv", chunk_size=10)) == "sink_csv('y.csv', chunk_size=10)"
