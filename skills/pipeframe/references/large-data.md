# Lazy plans, file scans, streaming and sinks

How PipeFrame handles data from files and data larger than memory: what each entry
point does, what the planner rewrites, what streams, and the limits.

## Contents

- [Choosing an approach](#choosing-an-approach)
- [lazy() and collect()](#lazy-and-collect)
- [scan_csv() and scan_parquet()](#scan_csv-and-scan_parquet)
- [Joining a scan](#joining-a-scan)
- [Streaming: collect(streaming=True)](#streaming-collectstreamingtrue)
- [Sinks: sink_parquet() and sink_csv()](#sinks-sink_parquet-and-sink_csv)
- [Differences from running the verbs eagerly](#differences-from-running-the-verbs-eagerly)

## Choosing an approach

| Situation | Use |
|-----------|-----|
| Data already in memory, small or medium | Eager pipelines: `df >> filter(...) >> ...` |
| Several joins or filters on in-memory data, and speed matters | `lazy(df) >> ... >> collect()` |
| Data in CSV/Parquet files, result fits in memory | `scan_parquet(path) >> ... >> collect()` |
| Files larger than memory, small result (counts, sums, top rows) | `scan_...(path) >> ... >> collect(streaming=True)` |
| Files larger than memory, large result | `scan_...(path) >> ... >> sink_parquet(path)` |

Every lazy plan gives the same result as running its verbs one by one (see the last
section for the few visible differences), so it is safe to switch between them.

```python
import pandas as pd
from pipeframe import *

events = pd.DataFrame({
    "user": [1, 2, 1, 3, 2, 1],
    "country": ["UK", "FR", "UK", "UK", "FR", "UK"],
    "device": ["mobile", "desktop", "desktop", "mobile", "mobile", "mobile"],
    "amount": [120.0, 80.0, 35.0, 300.0, 15.0, 60.0],
})
events.to_parquet("events.parquet")
```

## lazy() and collect()

- `lazy(data)` returns a `LazyFrame` that records the verbs piped into it.
- `collect(*, streaming=False, chunk_size=100_000)` is a verb that plans and runs the
  recording; `plan.collect(...)` does the same. `collect()` piped into data that is
  not lazy does nothing, so one pipeline can serve both.
- `plan.explain(*, streaming=False)` returns the optimised plan as text, with a note
  on each step the planner changed.

```python
plan = (lazy(events)
    >> filter("country == 'UK'")
    >> summarize(total="sum(amount)", sessions="n()", by="device"))
print(plan.explain())
result = plan >> collect()
```

What the planner changes:

- **Filters move earlier.** A condition that looks at each row on its own (no
  aggregates, windows or callables) moves before:
  - `arrange` and `group_by`;
  - `semi_join` / `anti_join`, and `left_join` / `inner_join` when it reads only
    columns of the left table;
  - row-wise `define`s whose new columns it does not read;
  - `select`s of plain names.

  A condition on grouping columns moves before the grouped steps it follows
  (`summarize`, `count`, `reframe`, ...). A condition that reads only the right
  table's columns of an inner join filters that table before the join.
- **`arrange("col") >> head(n)` runs as a top-n:** only the rows that can be among the
  first `n` are sorted.
- **Unused columns are dropped before joins.** When the pipeline ends with `select`,
  `summarize`, `count` or `pull`, each join takes only the keys and the columns used
  later.
- **Lazy right tables are narrowed** (see [Joining a scan](#joining-a-scan)).

Nothing moves across `head` / `tail`, steps with `by=`, callables, joins with
`validate=`, right and full joins, or your own `@verb`s.

## scan_csv() and scan_parquet()

`scan_csv(path, *, id=None, hive_partitioning=True, threads=None, **options)` and
`scan_parquet(...)` with the same arguments start a lazy plan from files. Options go
to `read_csv` / `read_parquet`.

- **Paths.** `path` is one of:
  - a file;
  - a pattern (`"sales/*.csv"`, `"logs/**/*.csv"`);
  - a folder: every CSV (`.csv`, `.tsv`, compressed) or Parquet (`.parquet`, `.pq`)
    file in it and below. Names starting with `_` or `.` are skipped;
  - a list of paths.

  The files are stacked as `bind_rows()` would. `id="file"` adds each row's file.
- **Partitions.** `key=value` folder names (`events/country=UK/part-0.parquet`) become
  columns. Filters on them at the start of the plan skip the files they rule out,
  without opening them. `hive_partitioning=False` turns this off.
- **Columns.** When the plan ends with `select`, `summarize`, `count` or `pull`, only
  the columns it reads are parsed. Your own `usecols=` / `columns=`, or a file object
  instead of a path, turn this off.
- **Rows (Parquet).** Simple comparisons at the start of the plan
  (`"country == 'UK'"`, `"amount > @low"`, `in`, `and` / `or`) also go to pyarrow,
  which skips row groups their statistics rule out. The conditions still run on the
  rows read.
- **Threads.** The files of a multi-file scan are read in `threads` threads while the
  plan works on those already read. Parquet uses one per CPU, at most 8; CSV uses 1,
  because pandas parses CSV holding the GIL. Raise `threads=` for CSV only when
  reading waits on a network drive or cloud storage. Results and errors are the same
  as with one thread; an error names the failing file.
- **Types.** CSV columns get their types file by file (and chunk by chunk when
  streaming). Pass `dtype=` when a column could be empty in some files, or it comes
  out as decimals.

```python
uk = scan_parquet("events.parquet") >> filter("country == 'UK'") >> count("device") >> collect()
print(scan_parquet("events.parquet") >> select("user", "amount") >> collect())
```

## Joining a scan

Any join accepts a scan or another lazy plan as its right table. In a lazy plan, the
right table is read **once, when the join runs** (also while the left side
streams):

- with the filters the planner moved onto it, so a partitioned folder opens only the
  partitions they allow;
- with only the join keys and the columns later steps use (`semi_join` and
  `anti_join` read just the keys).

The planner learns the right table's columns from file headers or schemas, without
reading data. Outside a lazy plan, the right table is collected whole.

```python
users = pd.DataFrame({"user": [1, 2, 3], "plan": ["pro", "free", "pro"], "age": [31, 45, 22]})
users.to_parquet("users.parquet")

by_plan = (lazy(events)
    >> inner_join(scan_parquet("users.parquet"), by="user")
    >> filter("plan == 'pro'")
    >> summarize(spend="sum(amount)", by="plan")
    >> collect())
```

## Streaming: collect(streaming=True)

For a plan that starts with a scan, `collect(streaming=True, chunk_size=100_000)`
reads the files in chunks of about `chunk_size` rows.

1. **Per chunk.** The first steps that work row by row run on each chunk, and only
   what they keep is held:
   - filters, `define`s of row-wise expressions or constants, `select`s of names;
   - `semi_join` / `anti_join`;
   - `left_join` / `inner_join`, also with `join_by()`, and with `validate=` only
     `"m:1"` or `"m:m"`.
2. **Then one of these** reduces what is held:
   - **Combined summaries:** a `count()`, or a `summarize` of `n()`, `count()`,
     `count(x)`, `sum`, `mean`, `min`, `max`, `first`, `last`, `any`, `all`, `prod`,
     `var`, `std` or `sem` of a column. Each chunk is summarised and the partial
     results are combined (grouped with `group_by()` / `by=`, or overall). Grouping
     columns must not be categorical.
   - **Kept rows:** steps that keep only some rows hold only those as chunks arrive:
     - `head(n)`, which then stops reading files, and `tail(n)`;
     - `arrange(...) >> head(n)`;
     - `slice_max()` / `slice_min()` with `n=` (per group too);
     - `group_by() >> head(n)` and `distinct()`.
3. **The rest** of the plan runs on what was kept, as `collect()` would.

`plan.explain(streaming=True)` says which steps run per chunk and what is kept:

```python
top = scan_parquet("events.parquet") >> slice_max("amount", n=2, by="country")
print(top.explain(streaming=True))
top >> collect(streaming=True, chunk_size=2)
```

Limits:
- Parquet files are read in batches of row groups. A file with category columns, a
  stored index, or options pyarrow cannot apply batch by batch is read whole.
- CSV files are read whole with `skipfooter=`, `engine="pyarrow"` or category types.
- On data in memory, streaming makes no difference.

## Sinks: sink_parquet() and sink_csv()

`sink_parquet(path, *, partition_by=None, chunk_size=100_000, overwrite=False,
**options)` and `sink_csv(...)` end a pipeline by writing its result; the pipeline
returns `None`. `plan.sink_parquet(path)` does the same on a lazy plan.

- **Chunk by chunk.** When every step after a scan runs per chunk, each chunk is
  written as soon as it is ready, so neither input nor output has to fit in memory.
  Otherwise the plan streams as far as it can and its result is written.
- **Types.** The file gets the types `collect()` would give, even when a later chunk
  changes a column's type.
- **`partition_by="col"`** (or a list) writes `path/col=value/part-0.parquet`
  folders, which the scans read back with a filter opening only the matching folders.
  A folder that already holds files raises unless `overwrite=True`.
- **Safety.** Files appear only once complete; nothing is left behind if the pipeline
  fails.
- **Options.** `sink_parquet` passes them to `pyarrow.parquet.ParquetWriter`
  (`compression="zstd"`, ...), and `sink_csv` to `DataFrame.to_csv` (`sep=`, `na_rep=`;
  compression is inferred from `.csv.gz`). `index=` and `header=` are refused.

```python
scan_parquet("events.parquet") >> filter("amount > 50") >> sink_parquet("big.parquet")
scan_parquet("events.parquet") >> sink_parquet("by_country", partition_by="country")
scan_parquet("by_country") >> filter("country == 'UK'") >> count("device") >> collect()
scan_parquet("events.parquet") >> summarize(spend="sum(amount)", by="user") >> sink_csv("spend.csv")
```

## Differences from running the verbs eagerly

The values are the same. These details can differ:
- When a filter moves before a join, rows are numbered `0..n-1`, where the eager
  pipeline leaves gaps.
- A filter moved before a `left_join` can leave joined integer columns as integers,
  where the eager pipeline gives floats.
- Column pruning can avoid a duplicate-suffix error that the eager join would raise.
- When streaming:
  - sums and means of decimals can differ in the last digits;
  - CSV columns are typed chunk by chunk. If `head()` stops reading early, a CSV
    column with no values in the rows read comes out as decimals.
