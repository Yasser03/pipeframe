"""
Sinks: write the result of a pipeline to files.

>>> (
...     scan_csv("logs/*.csv")
...     >> filter("status >= 500")
...     >> select("time", "path", "status")
...     >> sink_parquet("errors.parquet")
... )

:func:`sink_parquet` and :func:`sink_csv` end a pipeline by writing its
result. After :func:`~pipeframe.scan_csv` or :func:`~pipeframe.scan_parquet`
the files are read in chunks, and when every step of the plan runs chunk by
chunk each chunk is written as soon as it is ready, so neither the input nor
the result has to fit in memory. ``partition_by=`` writes a folder of
``key=value`` subfolders, which the scans read back.
"""

from __future__ import annotations

import os
import shutil
import uuid
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterable
from typing import Any, Protocol
from urllib.parse import quote

import numpy as np
import pandas as pd

from ..core.verb import Verb, _add_note
from ..exceptions import (
    PipeFrameColumnError,
    PipeFrameIOError,
    PipeFrameTypeError,
    PipeFrameValueError,
)
from ._common import _unwrap
from .groupby import GroupBy
from .lazy import (
    _DEFAULT_CHUNK,
    _MISSING_PARTITION,
    LazyFrame,
    _check_chunk_size,
    _execute,
    _optimise,
    _run_chunks,
    _Scan,
    _stack,
    _state_of,
    _stream,
    _streaming,
)

_PARTITION_FILES_OPEN = 256  # Parquet files kept open at once when partitioning


class _Sink(Protocol):
    def write(self, frame: pd.DataFrame) -> None: ...

    def close(self) -> None: ...

    def abort(self) -> None: ...


class _File(_Sink, Protocol):
    def conform(self) -> None: ...


# ---------------------------------------------------------------------------
# The types of what is written: as collect() would stack the chunks
# ---------------------------------------------------------------------------


def _witness(frame: pd.DataFrame) -> pd.DataFrame:
    """One row: each column's first value that is not missing (missing if it has none)."""
    if len(frame) == 0:
        return frame.iloc[0:0].reset_index(drop=True)
    columns = {}
    for position in range(frame.shape[1]):
        values = frame.iloc[:, position]
        found = np.flatnonzero(values.notna().to_numpy())
        at = int(found[0]) if len(found) else 0
        columns[position] = values.iloc[at : at + 1].reset_index(drop=True)
    result = pd.DataFrame(columns)
    result.columns = frame.columns
    return result


class _Types:
    """
    The column types of the rows written so far: those :func:`collect` would
    give by stacking the same chunks (an integer column that later gets
    missing values becomes float, a column empty so far takes the type of its
    first values, ...).
    """

    def __init__(self) -> None:
        self.seen: pd.DataFrame | None = None  # one row of values with those types

    def add(self, frame: pd.DataFrame) -> bool:
        """Take in the types of ``frame``; True when those of the earlier rows change."""
        witness = _witness(frame)
        if self.seen is None:
            self.seen = witness
            return False
        if list(witness.columns) != list(self.seen.columns):
            raise PipeFrameValueError(
                "the chunks of the plan have different columns "
                f"({list(self.seen.columns)} and {list(witness.columns)}); collect() it "
                "and write the result instead"
            )
        before = self.seen.dtypes
        stacked = _stack([self.seen, witness], list(self.seen.columns), ignore_index=True)
        self.seen = _witness(stacked)
        return not before.equals(self.seen.dtypes)

    def align(self, frame: pd.DataFrame) -> pd.DataFrame:
        """``frame`` with the types of everything written so far."""
        assert self.seen is not None  # noqa: S101 - add() comes first
        result = frame
        for position, wanted in enumerate(self.seen.dtypes):
            values = frame.iloc[:, position]
            if values.dtype == wanted:
                continue
            if result is frame:
                result = frame.copy()
            if len(values) == 0 or values.isna().all():
                values = self.seen.iloc[0:0, position].reindex(frame.index)
            else:
                values = values.astype(wanted)
            result.isetitem(position, values)
        return result


# ---------------------------------------------------------------------------
# One file
# ---------------------------------------------------------------------------


def _beside(path: str) -> str:
    """A temporary name next to ``path`` (hidden, so scans of the folder skip it)."""
    folder, name = os.path.split(path)
    return os.path.join(folder, f".pipeframe-{uuid.uuid4().hex[:12]}-{name}")


def _remove(path: str | None) -> None:
    if path is not None and os.path.exists(path):
        os.remove(path)


class _ParquetFile:
    """
    A Parquet file written chunk by chunk, row group by row group. ``types``,
    when given, is shared with the other files of a partitioned folder, which
    then all get the same column types.
    """

    def __init__(self, path: str, options: dict[str, Any], types: _Types | None = None) -> None:
        try:
            import pyarrow  # noqa: F401
        except ImportError as exc:  # pragma: no cover - pyarrow is in the test group
            raise PipeFrameIOError("sink_parquet() needs pyarrow: pip install pyarrow") from exc
        self.path, self.options = path, options
        self.shared = types is not None
        self.types = types if types is not None else _Types()
        self.temp: str | None = None
        self.writer: Any = None
        self.schema: Any = None  # of the rows in the file
        self.dtypes: pd.Series | None = None

    def _schema(self) -> Any:
        import pyarrow as pa

        return pa.Schema.from_pandas(self.types.seen, preserve_index=False)

    def _table(self, frame: pd.DataFrame) -> Any:
        import pyarrow as pa

        try:
            return pa.Table.from_pandas(frame, schema=self.schema, preserve_index=False)
        except (pa.ArrowException, TypeError, ValueError) as exc:
            raise PipeFrameTypeError(f"sink_parquet(): cannot store the rows: {exc}") from exc

    def _open(self) -> None:
        import pyarrow.parquet as pq

        assert self.types.seen is not None  # noqa: S101 - types come first
        self.schema, self.dtypes = self._schema(), self.types.seen.dtypes
        self.temp = _beside(self.path)
        try:
            self.writer = pq.ParquetWriter(self.temp, self.schema, **self.options)
        except TypeError as exc:
            raise PipeFrameTypeError(f"sink_parquet(): {exc}") from exc

    def _stale(self) -> bool:
        """Whether the types have changed since the file was started."""
        assert self.types.seen is not None  # noqa: S101 - types come first
        return not (
            self.types.seen.dtypes.equals(self.dtypes)
            and self._schema().equals(self.schema, check_metadata=True)
        )

    def write(self, frame: pd.DataFrame) -> None:
        if not self.shared:  # a partitioned folder takes in the types of the whole chunk
            self.types.add(frame)
        if len(frame) == 0:
            return
        frame = self.types.align(frame)
        if self.writer is None:
            self._open()
        elif self._stale():
            self.writer.close()
            old = self.temp
            self._open()
            self._copy(old)  # type: ignore[arg-type]
        self.writer.write_table(self._table(frame))

    def _copy(self, old: str) -> None:
        """Write the rows of the file ``old`` again, with the current types, and remove it."""
        import pyarrow.parquet as pq

        with pq.ParquetFile(old) as written:
            for group in range(written.num_row_groups):
                frame = self.types.align(written.read_row_group(group).to_pandas())
                self.writer.write_table(self._table(frame))
        _remove(old)

    def conform(self) -> None:
        """Once closed: write the file again if the shared types changed since."""
        if self.schema is None or not self._stale():
            return
        self._open()
        self._copy(self.path)
        self.close()

    def close(self) -> None:
        import pyarrow as pa
        import pyarrow.parquet as pq

        if self.writer is None:  # no rows: the columns and their types only
            assert self.types.seen is not None  # noqa: S101 - the driver writes at least once
            self.temp = _beside(self.path)
            empty = pa.Table.from_pandas(self.types.seen.iloc[0:0], preserve_index=False)
            pq.write_table(empty, self.temp, **self.options)
        else:
            self.writer.close()
            self.writer = None
        os.replace(self.temp, self.path)  # type: ignore[arg-type]
        self.temp = None

    def abort(self) -> None:
        if self.writer is not None:
            try:
                self.writer.close()
            finally:
                self.writer = None
        _remove(self.temp)


class _CsvFile:
    """A CSV file written chunk by chunk: the header, then the rows of each chunk."""

    def __init__(self, path: str, options: dict[str, Any], types: _Types | None = None) -> None:
        self.path, self.options = path, options
        self.shared = types is not None
        self.types = types if types is not None else _Types()
        self.temp: str | None = None

    def write(self, frame: pd.DataFrame) -> None:
        if not self.shared:
            self.types.add(frame)
        frame = self.types.align(frame)
        if self.temp is None:
            self.temp = _beside(self.path)  # keeps the name's ending, so compression is inferred
            frame.to_csv(self.temp, index=False, **self.options)
        elif len(frame):
            frame.to_csv(self.temp, mode="a", header=False, index=False, **self.options)

    def close(self) -> None:
        os.replace(self.temp, self.path)  # type: ignore[arg-type]
        self.temp = None

    def conform(self) -> None:
        """Text needs no rewriting when the types change."""

    def abort(self) -> None:
        _remove(self.temp)


# ---------------------------------------------------------------------------
# A folder of key=value partitions
# ---------------------------------------------------------------------------


def _partition_text(value: Any) -> str:
    """How a partition value is written in a folder name."""
    if value is None or (pd.api.types.is_scalar(value) and pd.isna(value)):
        return _MISSING_PARTITION
    if isinstance(value, bool | np.bool_):
        return str(bool(value))
    return quote(str(value), safe="")


class _Partitioned:
    """
    ``root/key=value/.../part-0.ext``: one file per combination of the
    partition columns, which are left out of the files. The files share
    their column types, those of the whole result.
    """

    def __init__(
        self,
        root: str,
        keys: list[str],
        make: Callable[[str, _Types], _File],
        suffix: str,
        overwrite: bool,
    ) -> None:
        self.root, self.keys, self.make, self.suffix = root, keys, make, suffix
        if os.path.isfile(root):
            raise PipeFrameIOError(f"{root!r} is a file; partition_by= writes a folder")
        if os.path.isdir(root) and os.listdir(root) and not overwrite:
            raise PipeFrameIOError(
                f"{root!r} already holds files; pass overwrite=True to replace the folder"
            )
        parent, name = os.path.split(os.path.abspath(root))
        os.makedirs(parent, exist_ok=True)
        self.build = os.path.join(parent, f".pipeframe-{uuid.uuid4().hex[:12]}-{name}")
        os.makedirs(self.build)
        self.types = _Types()
        self.open: OrderedDict[tuple[str, ...], _File] = OrderedDict()
        self.done: list[_File] = []  # closed early, to keep few files open
        self.files: dict[tuple[str, ...], int] = {}

    def write(self, frame: pd.DataFrame) -> None:
        missing = [key for key in self.keys if key not in frame.columns]
        if missing:
            raise PipeFrameColumnError(missing, list(frame.columns))
        if len(frame) == 0:
            return
        if frame.shape[1] == len(self.keys):
            raise PipeFrameValueError(
                "partition_by= names every column; leave at least one for the files"
            )
        self.types.add(frame.drop(columns=self.keys))
        grouped = frame.groupby(self.keys, dropna=False, sort=False, observed=True)
        for values, part in grouped:
            found = values if isinstance(values, tuple) else (values,)
            key = tuple(_partition_text(value) for value in found)
            self._sink(key).write(part.drop(columns=self.keys).reset_index(drop=True))

    def _sink(self, key: tuple[str, ...]) -> _File:
        if key in self.open:
            self.open.move_to_end(key)
            return self.open[key]
        if len(self.open) >= _PARTITION_FILES_OPEN:  # finish the file used longest ago
            _, oldest = self.open.popitem(last=False)
            oldest.close()
            self.done.append(oldest)
        number = self.files.get(key, 0)
        self.files[key] = number + 1
        folder = os.path.join(
            self.build,
            *(f"{quote(name, safe='')}={text}" for name, text in zip(self.keys, key, strict=True)),
        )
        os.makedirs(folder, exist_ok=True)
        sink = self.make(os.path.join(folder, f"part-{number}{self.suffix}"), self.types)
        self.open[key] = sink
        return sink

    def close(self) -> None:
        while self.open:
            _, sink = self.open.popitem(last=False)
            sink.close()
            self.done.append(sink)
        for sink in self.done:  # files started before a later chunk changed a type
            sink.conform()
        if os.path.isdir(self.root):  # empty, or overwrite=True
            shutil.rmtree(self.root)
        os.replace(self.build, self.root)

    def abort(self) -> None:
        for sink in [*self.open.values(), *self.done]:
            sink.abort()
        self.open.clear()
        shutil.rmtree(self.build, ignore_errors=True)


# ---------------------------------------------------------------------------
# Running a sink
# ---------------------------------------------------------------------------


def _frame_of(result: Any, label: str) -> pd.DataFrame:
    """The table a sink writes for the result of a pipeline."""
    if isinstance(result, GroupBy):
        result = result.ungroup()
    value = _unwrap(result)
    if isinstance(value, pd.Series):
        return value.to_frame()
    if isinstance(value, pd.DataFrame):
        return value
    raise PipeFrameTypeError(f"{label} writes a table; the pipeline gives {type(value).__name__}")


def _write(plan_or_data: Any, sink: _Sink, chunk_size: int, label: str) -> None:
    if not isinstance(plan_or_data, LazyFrame):
        sink.write(_frame_of(plan_or_data, label))
        return
    data = plan_or_data._data
    start = _state_of(data)
    plan = _optimise(plan_or_data._steps, start)
    if not isinstance(data, _Scan):
        sink.write(_frame_of(_execute(data, plan), label))
        return
    how = _streaming(plan, start)
    if how.cut < len(plan):  # some steps need more than a chunk: write their result
        sink.write(_frame_of(_stream(data, plan, chunk_size), label))
        return
    wrote = False
    for piece in _run_chunks(data, data.plan_read(plan), plan, how.cut, chunk_size):
        sink.write(_unwrap(piece))
        wrote = True
    if not wrote:  # every file was left out: no rows, with the columns' types
        sink.write(_frame_of(_execute(data.read(plan), plan), label))


def _keys(partition_by: Any, name: str) -> list[str] | None:
    if partition_by is None:
        return None
    keys = [partition_by] if isinstance(partition_by, str) else partition_by
    if not isinstance(keys, Iterable) or not keys or not all(isinstance(k, str) for k in keys):
        raise PipeFrameTypeError(f"{name}(partition_by=...) takes a column name or a list of them")
    return list(keys)


def _sink_verb(
    kind: str,
    path: Any,
    partition_by: Any,
    chunk_size: int,
    overwrite: bool,
    options: dict[str, Any],
) -> Verb:
    name = f"sink_{kind}"
    if not isinstance(path, str | os.PathLike):
        raise PipeFrameTypeError(f"{name}() writes to a path, got {type(path).__name__}")
    _check_chunk_size(chunk_size)
    keys = _keys(partition_by, name)
    taken = {"index", "partition_cols"} if kind == "parquet" else {"index", "header", "mode"}
    clash = sorted(taken & set(options))
    if clash:
        raise PipeFrameTypeError(
            f"{name}() writes no row labels and chooses how to write the file; "
            f"leave out {', '.join(f'{option}=' for option in clash)}"
            + (" (use partition_by=)" if "partition_cols" in clash else "")
        )
    target = os.path.normpath(os.fspath(path))
    if kind == "csv" and (
        target.lower().endswith(".zip")
        or options.get("compression") == "zip"
        or (
            isinstance(options.get("compression"), dict)
            and options["compression"].get("method") == "zip"
        )
    ):
        raise PipeFrameValueError(
            "sink_csv() cannot add chunks to a zip file; use gzip ('.csv.gz')"
        )
    label = f"{name}({os.fspath(path)!r})"

    def single(where: str, types: _Types | None) -> _File:
        if kind == "parquet":
            return _ParquetFile(where, options, types)
        return _CsvFile(where, options, types)

    def run(data: Any) -> None:
        if keys is None:
            if os.path.isdir(target):
                raise PipeFrameIOError(
                    f"{target!r} is a folder; name a file, or pass partition_by= to write a folder"
                )
            folder = os.path.dirname(target)
            if folder and not os.path.isdir(folder):
                raise PipeFrameIOError(f"{label}: the folder {folder!r} does not exist")
            sink: _Sink = single(target, None)
        else:
            sink = _Partitioned(target, keys, single, f".{kind}", overwrite)
        try:
            _write(data, sink, chunk_size, label)
            sink.close()
        except Exception as exc:
            sink.abort()
            _add_note(exc, f"pipeframe: raised while writing {label}")
            raise

    shown: dict[str, Hashable] = {}
    if keys is not None:
        shown["partition_by"] = keys[0] if len(keys) == 1 else tuple(keys)
    if chunk_size != _DEFAULT_CHUNK:
        shown["chunk_size"] = chunk_size
    if overwrite:
        shown["overwrite"] = True
    return Verb(
        run, name, (os.fspath(path),), {**shown, **options}, meta={"op": "sink", "run": run}
    )


def sink_parquet(
    path: Any,
    *,
    partition_by: str | list[str] | None = None,
    chunk_size: int = _DEFAULT_CHUNK,
    overwrite: bool = False,
    **options: Any,
) -> Verb:
    """
    End a pipeline by writing its result to a Parquet file.

    After :func:`~pipeframe.scan_csv` or :func:`~pipeframe.scan_parquet` the
    files are read in chunks of about ``chunk_size`` rows (as with
    ``collect(streaming=True)``). When every step of the plan runs chunk by
    chunk - filters, row-wise ``define``, ``select`` and left, inner, semi and
    anti joins - each chunk is written as soon as it is ready, so neither the
    input nor the result has to fit in memory. Otherwise the plan streams as
    far as it can and its result is written. On other data, the data (or the
    result of the lazy plan) is written. Row labels are not written.

    The file has the column types ``collect()`` would give: when a later chunk
    changes a column's type (an integer column gets missing values, a column
    empty so far gets text), what was written is written again with the new
    type. The file appears only once it is complete; if the pipeline fails,
    nothing is left behind.

    Parameters
    ----------
    path : str or path object
        The file, or with ``partition_by=`` the folder, to write.
    partition_by : str or list of str, optional
        Write a folder with one subfolder per value of these columns,
        ``path/country=UK/part-0.parquet``, leaving the columns out of the
        files; :func:`~pipeframe.scan_parquet` reads it back. Values are
        URL-encoded and missing ones written as ``__HIVE_DEFAULT_PARTITION__``.
    chunk_size : int, default 100_000
        Rows per chunk when reading a scan.
    overwrite : bool, default False
        With ``partition_by=``, replace a folder that already holds files
        (otherwise that raises). A single file is always replaced.
    **options
        Passed to ``pyarrow.parquet.ParquetWriter``, e.g.
        ``compression='zstd'``.

    Examples
    --------
    >>> (
    ...     scan_csv("logs/*.csv")
    ...     >> filter("status >= 500")
    ...     >> sink_parquet("errors.parquet", compression="zstd")
    ... )
    >>> scan_parquet("events.parquet") >> sink_parquet("events/", partition_by="country")
    >>> df >> sink_parquet("snapshot.parquet")
    """
    return _sink_verb("parquet", path, partition_by, chunk_size, overwrite, options)


def sink_csv(
    path: Any,
    *,
    partition_by: str | list[str] | None = None,
    chunk_size: int = _DEFAULT_CHUNK,
    overwrite: bool = False,
    **options: Any,
) -> Verb:
    """
    End a pipeline by writing its result to a CSV file, chunk by chunk.

    Works as :func:`sink_parquet`: the header is written once, then the rows
    of each chunk. Numbers written before a column turns decimal keep their
    integer form (``5`` rather than ``5.0``); read back, the values are the
    same. ``options`` go to ``pandas.DataFrame.to_csv`` (``sep=``,
    ``na_rep=``, ``float_format=``, ``date_format=``, ``compression=``...);
    the compression is inferred from the name (``'out.csv.gz'``), except zip,
    which cannot take chunks.

    Examples
    --------
    >>> scan_parquet("events/") >> filter("amount > 100") >> sink_csv("big.csv.gz")
    >>> scan_csv("sales/*.csv") >> sink_csv("sales_by_store/", partition_by="store")
    """
    return _sink_verb("csv", path, partition_by, chunk_size, overwrite, options)
