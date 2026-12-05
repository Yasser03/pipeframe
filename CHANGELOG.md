# Changelog

All notable changes to PipeFrame will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.4.0] - Unreleased

### Added
- **Streaming keeps rows as it reads.** With `collect(streaming=True)`, a step that keeps
  only some rows runs on the rows it kept so far stacked with each new chunk, so only
  those are held: `head(n)` (which then stops reading files), `tail(n)`,
  `arrange(...) >> head(n)`, `slice_max()` / `slice_min()` with `n=` (per group too),
  `group_by() >> head(n)` and `distinct()`. `.explain(streaming=True)` says which step
  keeps which rows.
- **More aggregates combined per chunk.** Streaming summaries now also combine `prod`,
  `var`, `std` and `sem`; the spreads are combined from each chunk's count, mean and
  variance, which keeps their precision.
- **Parallel reads.** The files of a multi-file scan are read in threads while the plan
  works on those already read: by default Parquet uses as many threads as there are
  CPUs (at most 8) and CSV one. `scan_csv(..., threads=n)` / `scan_parquet(..., threads=n)`
  set the number. Results, row order and errors (the first failing file in file order)
  are the same as reading one file at a time; `.explain()` shows `reads 3 files, 3 at a time`.
- **Scans as the right table of a join.** Any join takes a scan or another lazy plan as
  its right table: `lazy(orders) >> left_join(scan_parquet('customers/'), by='customer_id')`.
  In a lazy plan it is read once, when the join runs (also while the left side streams),
  with the filters moved onto it - a partitioned folder opens only the partitions they
  allow - and only the columns the join and later steps use (just the keys for
  `semi_join()` / `anti_join()`). The planner learns its columns from the file headers
  or schema, without reading data. Eagerly the lazy table is collected whole.

### Fixed
- `.iloc`, `.loc` and `.plot` of a PipeFrame Series or DataFrame are no longer wrapped
  as methods (they are callable, but also indexed or with attributes of their own), so
  `series.iloc[0]`, `series.loc['x']` and `series.plot.line()` work.
- An error reading one file of a multi-file scan names the file (pandas 2.x and CSV
  errors did not), and a damaged Parquet file raises a `PipeFrameIOError` when
  streaming too, as it does without streaming.

## [0.3.0] - Unreleased

### ⚠️ Breaking changes
- **Python 3.10+ is required** (3.8 and 3.9 are end-of-life). Python 3.10 - 3.14 are tested.
- `count(col)` in `summarize` now counts **non-null** values of `col`, as in pandas.
  `n()` and `count()` count rows.
- `summarize` output columns follow the order of the keyword arguments.
- `pivot_longer` now uses the documented default `cols_vary="fastest"`: all values of
  one input row come first. Pass `cols_vary="slowest"` for the old order.
- `info()` prints and then passes the data through, so `df >> info() >> head()` works.
  It used to return `None`.
- Expressions are validated more strictly. The following are rejected:
  - private and dunder attributes;
  - I/O methods (`read_*`, most `to_*`, `tofile`, ...);
  - `eval`/`query`/`pipe`, plotting and option changes;
  - lambdas and comprehensions;
  - non-allow-listed `np`/`pd` submodules.
- `@variables` are captured when the verb is created, not when it runs, and must be
  data values (not modules or functions).
- `fillna(downcast=...)` raises a clear error. pandas removed the argument.
- The unused `performance` extra was removed.

### Added
- **Joins.** `left_join`, `right_join`, `inner_join`, `full_join`, `semi_join`, `anti_join`
  and `cross_join`:
  - piped (`orders >> left_join(customers, by="customer_id")`) or eager
    (`left_join(orders, customers, by="customer_id")`);
  - `by` as a name, a list, a `{left: right}` dict or omitted (common columns); also
    `on`, `left_on`/`right_on`, `suffix`, `validate` and `keep`;
  - one copy of the key columns; `full_join` and `right_join` fill the key from `y`;
  - filtering joins keep the rows, order and index of `x` and never duplicate rows.
- `bind_rows(*tables, id=None)` and `bind_cols(*tables)`.
- **Grouped `define`, `filter`, `arrange` and `select`.** They keep the grouping, as in
  dplyr. `summarize`, `head`, `tail`, `sample` and `count` return ungrouped frames.
  `if_else`, `case_when` and callables are evaluated per group.
- **Aggregate and window functions in expressions**, per group after `group_by`:
  - aggregates repeat on every row (`'revenue / sum(revenue)'`, `'n()'`);
  - offsets: `lag`, `lead`, `diff`, `pct_change`;
  - running: `cumsum`, `cumprod`, `cummin`, `cummax`, `cummean`;
  - ranking: `row_number`, `min_rank`, `dense_rank`, `percent_rank`, `cume_dist`,
    `ntile`, `desc`;
  - rolling windows: `rolling_mean`, `rolling_sum`, `rolling_min`, `rolling_max`,
    `rolling_median`, `rolling_std`, `rolling_var`;
  - `coalesce`.

  Expressions made of these functions are computed for all groups in one vectorised
  pass. Other expressions fall back to one group at a time.
- **Tidy verbs:**
  - `count(*cols, sort=, name=, wt=)`, `drop(*cols)` and `pull(col)`;
  - `sample(n=, frac=)`, per group on grouped data;
  - `drop_na(*cols, how=)`, and `fill_na(value)`, which fills only columns of a
    compatible type (alias `replace_na`);
  - `fill(*cols, direction=)` carries values down or up within groups;
  - `where` and `order_by` aliases.
- **`across()`** applies one expression (or a `{label: expression}` dict) to many
  columns in `define` and `summarize`, with `_` standing for the column:
  `across(of_type("number"), "mean(_)")`. `names=` builds the output names from
  `{col}` and `{fn}`. **`if_any()` / `if_all()`** combine a condition over many
  columns in `filter`, `if_else` and `case_when`.
- Selection helpers:
  - `everything()` and `of_type("number" | "string" | "datetime" | "bool" | ...)`;
  - `-selector` leaves columns out (`select(of_type("number"), -starts_with("tmp_"))`);
  - lists can mix names and selectors;
  - helpers print as the call that made them, e.g. `select(starts_with('x'))`.
- **`slice_max()` / `slice_min()`**: the rows with the largest or smallest values, per
  group, by `n` or `prop`, with or without ties. `order_by` can be an expression.
- **Time-based windows**: `rolling_mean(x, '7D', on=date)` and the other `rolling_*`
  functions take a time window and the dates, per group and in date order.
- `floor_date(x, unit)` buckets dates by year, quarter, month, week, day, hour,
  minute or any pandas frequency; `round(x, digits)` in expressions.
- **`complete()`** adds the missing combinations of values (e.g. weeks without sales),
  with `fill=` values and tuples for combinations that exist. Integer columns stay
  integers. Grouped data is completed group by group. **`full_seq(step)`** fills the
  gaps between the smallest and largest value of a number or date column (`1`,
  `'week'`, `'month'`, `'7D'`, ...) and rejects values that are off the grid.
- **`nest()` / `unnest()`**: one row per group with a column of DataFrames, and back.
  `unnest()` also expands list columns (several side by side), with `keep_empty=`.
  Tables held in cells print as `<DataFrame [rows x columns]>`.
- **`plot()`** ends a pipeline with a matplotlib chart and returns the Axes:
  - `kind` is line, scatter, bar, barh, area, hist or box;
  - `y` may be an expression (evaluated per group) or a list of columns;
  - one series per group or `color=` value, with a legend from two series on;
  - lines are drawn in `x` order, dates get compact labels;
  - styling comes from matplotlib, and extra keywords are passed through;
  - `facet=` draws small multiples (`ncols=` panels per row). The panels share axes,
    histogram bins and bar categories, and there is one legend for the figure. A
    series keeps its colour in every panel. It returns an array of Axes.

  Needs the `plot` extra (`pip install "pipeframe[plot]"`).
- **`expand()`** gives the grid of combinations that `complete()` fills in, without the
  other columns (per group on grouped data). `column=values` may add a new column.
  **`crossing(*tables, **values)`** builds a DataFrame of every combination of the
  values given (deduplicated and sorted); tables take part with their distinct rows.
- **`reframe()`**: summaries that return any number of rows per group, such as
  `reframe(q=[0.25, 0.5, 0.75], salary='quantile(salary, [0.25, 0.5, 0.75])')`.
  Outputs of length 1 are repeated; mismatched lengths raise an error naming the group.
- **Lazy pipelines.** `lazy(df) >> ... >> collect()` records the verbs, then runs an
  optimised plan with the same result:
  - row-wise filters run before the sorts, groupings, filtering joins and joins in
    front of them, when they only read columns of the left table;
  - they also pass row-wise `define`s that make no column they read, and `select`s of
    plain names that keep their columns. An `@variable` that meets the rows position
    by position keeps a filter in place; sets of values (`x in @codes`) move;
  - a filter on the right table of an inner join filters that table before the join;
  - `arrange('col') >> head(n)` runs as a top-n: a partial sort finds the n-th value
    and only the rows up to it are sorted, with the same rows and order (ties
    included) as the full sort;
  - consecutive conditions run in one pass;
  - when the pipeline ends with `select`, `summarize`, `count` or `pull`, columns that
    no later step reads are left out of both tables before each join.

  `.explain()` prints the plan and why each step moved. `collect()` on data that is not
  lazy does nothing, so a pipeline ending with it works both ways. A filter moved before
  a `left_join` can leave the joined integer columns as integers where the eager
  pipeline gives floats.
- **Lazy scans.** `scan_csv(path)` and `scan_parquet(path)` start a lazy plan from a
  file. When the plan ends with `select`, `summarize`, `count` or `pull`, only the
  columns it reads are parsed (`usecols=` / `columns=`). For Parquet, the filters at the
  start of the plan that compare a column with a value are also handed to pyarrow,
  which skips the row groups they rule out; they run again on the rows read, so missing
  values behave as in pandas. `.explain()` lists the columns read and the filters used.
- **`join_by()`**: inequality, range and rolling joins for every join verb.
  - Conditions: equal keys, `>=`, `>`, `<=`, `<`, `between()`, `within()` and
    `overlaps()` (with `bounds=`).
  - `closest(time >= quoted_at)` keeps only the nearest match (an as-of join, ties kept).
  - `x.` / `y.` prefixes and backticks are supported.
  - Matches are found by sorted search within the equal keys, without a cross product.
  - Missing values never match; time zones are compared in UTC.
  - A `join_by()` of equalities only is an ordinary join (`validate=` included).
- **Per-verb grouping with `by=`** on `define`, `filter` / `where`, `summarize`,
  `reframe`, `slice_max` and `slice_min`: `summarize(total='sum(revenue)', by='store')`
  is `group_by('store') >> summarize(...) >> ungroup()`. It raises on data that is
  already grouped.
- **Multi-file and partitioned scans.** `scan_csv()` and `scan_parquet()` take a
  pattern (`'sales/*.csv'`, `'logs/**/*.csv'`), a folder or a list of paths. The files
  are stacked as `bind_rows` would (rows numbered `0..n-1`, a column missing from a
  file is missing in its rows); `id='file'` adds the file each row came from.
  `key=value` folder names (`events/country=UK/part-0.parquet`) become columns
  (`hive_partitioning=True`), with plain values rather than categories, and filters on
  them at the start of the plan leave out the files they rule out without opening
  them: `.explain()` shows "reads 1 of 3 files". pandas' own `read_parquet` on such a
  folder fails when a partition value is missing; a scan reads it as a missing value.
- **Streaming `collect(streaming=True, chunk_size=100_000)`** for scans of files larger
  than memory. Filters, row-wise `define`s, `select`s of names and left, inner, semi and
  anti joins at the start of the plan run on each chunk. A `summarize` of `n()`,
  `count()`, `sum`, `mean`, `min`, `max`, `first`, `last`, `any` or `all` (grouped or
  not) or a `count()` right after them is computed per chunk and the partial results
  combined, so only one row per group is kept. The result is the same as without
  streaming (sums of decimals may differ in the last digits). `.explain(streaming=True)`
  shows how a plan streams. `read_csv(..., chunksize=n)` returns an iterator of
  DataFrames.
- **Sinks: `sink_parquet(path)` / `sink_csv(path)`** end a pipeline by writing its
  result (also as `LazyFrame.sink_parquet()` / `.sink_csv()`). After a scan whose
  steps all run chunk by chunk, each chunk is written as soon as it is ready (a row
  group per chunk in Parquet), so neither the input nor the result has to fit in
  memory; other plans stream as far as they can and their result is written. The file
  has the column types `collect()` would give: rows already written are written again
  if a later chunk changes a type. `partition_by=` writes `key=value` folders with one
  file per value and the same column types in every file, which the scans read back;
  `overwrite=True` replaces a folder that already holds files. Files appear only once
  complete, and nothing is left behind when the pipeline fails. Options go to
  `pyarrow.parquet.ParquetWriter` or `DataFrame.to_csv` (gzip and other compressions
  are inferred from the name).
- **Rolling joins with a maximum gap**:
  `join_by('ticker', "closest(time >= quoted_at, max_gap='5min')")` drops the nearest
  match when it is further away than the gap (a number for numeric columns).
- **More lazy rewrites.** A filter that only reads the grouping columns now moves before
  the grouped steps it follows (`group_by() >> summarize()`, `summarize(by=)`,
  `count()`, `reframe()`, grouped `define`, `filter`, `head` and `slice_*`), so fewer
  rows are grouped. It stays in place for `summarize`/`reframe` on categorical groups,
  which keep a row for every category. `join_by()` joins now carry only the columns
  used later, as other joins do.
- `pyarrow` joined the `test` dependency group, so the Parquet paths are tested
  (pyarrow 12 in the lowest-dependencies job).
- Verbs carry a `meta` description of what they do, which the lazy planner reads.
- `rename({old: new})` accepts a dict as well as `new='old'` keywords.
- `summarize` accepts method-style aggregates (`'sku.nunique()'`, `'(price * qty).sum()'`).
- Grouped data prints with a `# Groups: dept [3]` header, also in notebooks.
- **Reusable pipelines.** Verbs are objects: `clean = filter(...) >> define(...)`
  builds a `Pipeline` you can apply to any number of frames, slice
  (`clean[:2]`), iterate and print (`filter('x > 1') >> define(y='x * 2')`).
- Errors raised inside a pipeline name the failing step (PEP 678 notes, Python 3.11+).
- `@verb` decorator for custom verbs that work both piped and eager.
- **Plain pandas interop.** `pd.DataFrame >> verb` works without wrapping, and
  every pandas method that PipeFrame does not wrap is reached through delegation.
- `@variable` references to local variables in `filter`, `define`, `if_else`,
  `case_when` and `summarize`.
- `summarize` accepts expressions:
  - `sum(price * qty)`, `mean(x) * 100`, `max(x) - min(x)`;
  - `n()`, `n_distinct(col)`, `quantile(col, q)`, `first`/`last`/`any`/`all`/`skew`/`sem`/`prod`;
  - callables per group.
- `filter` accepts several conditions (AND-ed) and callables. `filter_rows(df, ...)` is the eager form.
- `select('-col')` excludes columns, also combined with ranges (`'a:d', '-c'`).
- "Did you mean ...?" suggestions for misspelled columns in expressions and `select`.
- Expressions are evaluated by PipeFrame instead of `pandas.eval`, with pandas' semantics:
  - `&` and `|` bind more loosely than comparisons, also next to `np.*` calls;
  - `and`, `or`, `not`, `in`/`not in`, chained comparisons and `a if cond else b`
    work element-wise;
  - string concatenation (`'name.str.lower() + "@example.com"'`) and multi-line
    expressions work;
  - the math names (`abs`, `sqrt`, `log10`, ...) mix with `np`/`pd` calls.
- Clearer expression errors, e.g. `max(a, b)` suggests `np.maximum(a, b)`, and Python
  built-ins are reported as unavailable.
- `pivot_longer`: `names_sep` and `names_pattern` now split names into several `names_to` columns.
- `summarise` alias; `Verb`, `Pipeline` and `verb` exported at top level.
- `DataFrame.map` (pandas >= 2.1 name; `applymap` kept as an alias). `Series` gained
  reflected arithmetic, logical operators, `all`, `any` and `between`.
- Property-based tests (Hypothesis) and a security test suite of known escape attempts.

### Fixed
- `count()` keeps the type of a key column with only missing values (pandas 2 turned
  it into float64).
- `reframe()` on no rows keeps the types of its outputs.
- `peek(n=3)` ignored `n` and always showed 5 rows.
- **Security:** string expressions could reach `os` through module attributes
  (`pd.io.common.os...`, `np.lib.format.os...`). They could also call `read_pickle`/`to_pickle`.
  Expressions are now parsed and checked against an AST allow-list before evaluation.
- `summarize` silently ignored arithmetic around aggregates (`'mean(x) * 100'` returned `mean(x)`).
- Ungrouped `summarize` could aggregate the wrong column. A duplicate count column was dropped.
- Verbs applied after a filter that matched no rows raised `PipeFrameEmptyDataError`. Empty frames now flow through.
- The documented pipe forms of `pivot`, `pivot_table`, `stack`, `unstack`,
  `transpose`, `slice_rows` and `ungroup()` raised `TypeError`. They now work both piped and eager.
- pandas 3 compatibility:
  - `read_csv` passed `sep` and `delimiter` together;
  - `read_json` forwarded deprecated arguments;
  - `fillna(method=...)` was removed;
  - `stack` warned about `future_stack`;
  - `separate` produced `NaN` instead of `None` for missing pieces.
- `pivot_table` and grouped operations no longer emit `observed=` FutureWarnings.
- `separate(extra="merge")` and `convert=True` behaved incorrectly. Its warnings now point at the caller.
- `__version__` is read from the installed package metadata instead of a hard-coded string.
- Inner joins keep the row order of `x`, then of `y` for a row with several matches, on
  every pandas version. pandas < 2.2 grouped the rows by key, and later versions mixed
  up the matches on some inputs, such as a filtered `x` with repeated keys in `y`.
- Joins on an empty table keep the usual column order on pandas 2.0.
- `unnest()` of cells holding plain pandas DataFrames dropped rows on pandas 2.
- `read_parquet()` failed on pandas 3 (it passed the removed `use_nullable_dtypes`
  argument) and warned on pandas 2. `use_nullable_dtypes=True` now asks for
  `dtype_backend="numpy_nullable"`, and `engine="auto"` (deprecated in pandas 3.1) is
  no longer passed on.

### Changed
- Project management moved to **uv**:
  - `uv_build` backend;
  - PEP 735 dependency groups (`test`, `lint`, `notebooks`, `dev`);
  - committed `uv.lock`;
  - `setup.py`, `requirements*.txt` and `MANIFEST.in` removed.
- Linting and formatting moved to **ruff** (replaces black, isort and flake8). `mypy` is clean.
- CI:
  - lint/type job;
  - pytest on Python 3.10 - 3.14 plus Windows and macOS;
  - a lowest-supported-dependencies job (pandas 2.0, numpy 1.23);
  - a build smoke test;
  - publishing via `uv build` and Trusted Publishing.
- pandas `FutureWarning`s fail the test suite.
- Added a pre-commit configuration (ruff, uv-lock, basic hygiene hooks).

---

## [0.2.1] - 2024-02-18

### Added
- **Pedagogical Utilities**
  - Updated `peek()` to support custom message strings (e.g., `peek("Checking results")`)
  - Added `Snapshot` and `profile_pipeline` to top-level `pipeframe` namespace exports

### Fixed
- Fixed missing exports in `pipeframe/__init__.py` ensuring `peek`, `Snapshot`, and `profile_pipeline` are available via `from pipeframe import *`.
- Standardized variable names in Chapter 4 documentation and tutorial notebooks to prevent `KeyError` in piped expressions.

---

## [0.2.0] - 2024-02-14

### 🎉 Initial Public Release

First production-ready release of PipeFrame - a modern data manipulation library for Python.

### Added
- **Core Data Structures**
  - Complete DataFrame implementation with 80+ methods
  - Series wrapper with full pandas compatibility
  - Index implementation
  - Custom exception hierarchy for clear error messages

- **Manipulation Verbs**
  - `define()` / `mutate()` - Create/modify columns with security hardening
  - `filter()` - Filter rows with validated expressions
  - `select()` - Column selection with pattern matching
  - `arrange()` - Intuitive sorting
  - `group_by()` / `summarize()` - Powerful aggregation
  - `rename()`, `distinct()`, `slice_rows()` - Essential operations

- **Conditional Functions**
  - `if_else()` - Vectorized conditional logic
  - `case_when()` - Multiple conditions (optimized with np.select)

- **Selection Helpers**
  - `starts_with()`, `ends_with()`, `contains()` - Pattern matching
  - `matches()` - Regex support
  - `one_of()` - List membership
  - `desc()` - Descending sort helper

- **GroupBy Operations**
  - Complete GroupBy class with all aggregation methods
  - Group manipulation (first, last, head, tail)
  - Apply/transform/filter operations
  - Pipe operator support

- **Reshape Operations** (11 functions)
  - `pivot_wider()` / `pivot_longer()` - Tidyr-style pivoting
  - `pivot()` / `pivot_table()` - Traditional pivoting
  - `melt()` / `gather()` - Unpivot operations
  - `stack()` / `unstack()` - Stack operations
  - `separate()` / `unite()` - Column splitting/combining
  - `transpose()` - Row/column swap

- **I/O Operations** (11 readers, 4 writers)
  - Readers: CSV, TSV, Excel, JSON, Parquet, Feather, SQL, HTML, Clipboard
  - Writers: CSV, Excel, JSON, Parquet
  - Comprehensive parameter support
  - Optional dependencies for different formats

- **Security Features**
  - Expression validation to prevent code injection
  - Blocked patterns: `__import__`, `exec()`, `eval()`, `compile()`, `open()`, `file()`
  - Input type checking
  - Column existence validation
  - Safe expression evaluation with restricted environment

- **Developer Experience**
  - 100% type hints for excellent IDE support
  - Google-style docstrings throughout
  - Comprehensive error messages with suggestions
  - Modern packaging with pyproject.toml

- **Documentation**
  - Complete README with examples
  - Tutorial Jupyter notebook
  - API documentation
  - Contributing guidelines

### Performance
- ~5-15% overhead vs raw pandas
- Vectorized operations where possible
- Efficient column selection
- Memory-conscious design

### Security
- Expression validation prevents code injection attacks
- Comprehensive input sanitization
- Safe evaluation environment

---

## [0.1.0] - 2024-01-15

### Added
- Initial development version
- Basic proof of concept
- Core pipe operator implementation

---

## Upcoming Releases

### Later
- Alternative backends running lazy plans (Polars, DuckDB)
- SQL generation from pipes
- Stable 1.0 API

---

## Support

For questions, issues, or suggestions:
- **GitHub Issues**: https://github.com/Yasser03/pipeframe/issues
- **Discussions**: https://github.com/Yasser03/pipeframe/discussions
- **Email**: yasser.mustafan@gmail.com

---

[0.4.0]: https://github.com/Yasser03/pipeframe/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Yasser03/pipeframe/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/Yasser03/pipeframe/releases/tag/v0.2.1
[0.2.0]: https://github.com/Yasser03/pipeframe/releases/tag/v0.2.0
[0.1.0]: https://github.com/Yasser03/pipeframe/releases/tag/v0.1.0
