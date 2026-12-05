# PipeFrame verb reference

Signatures and behaviour of every verb, with the functions available inside string
expressions. Every verb works piped (`df >> verb(...)`) and eagerly (`verb(df, ...)`,
or `filter_rows(df, ...)` for `filter`).

## Contents

- [Rows](#rows)
- [Columns](#columns)
- [Grouping and summaries](#grouping-and-summaries)
- [Expression functions](#expression-functions)
- [Joins and binding](#joins-and-binding)
- [Reshaping and structure](#reshaping-and-structure)
- [Charts](#charts)
- [Reading and writing](#reading-and-writing)
- [Debugging helpers](#debugging-helpers)

## Rows

| Signature | Notes |
|-----------|-------|
| `filter(*conditions, by=None)` | Strings or callables (`lambda d: d["x"] > 0`), AND-ed. Alias `where`. A filter matching no rows gives an empty frame, which later verbs accept. |
| `arrange(*columns)` | `"col"` ascending, `"-col"` or `desc("col")` descending; stable sort. |
| `distinct(*columns, keep="first")` | Unique rows, or unique values of the given columns. |
| `head(n=5)`, `tail(n=5)` | Per group after `group_by` (the result is ungrouped). |
| `slice_max(order_by, n=1, *, prop=None, with_ties=True, by=None)` | The `n` (or `prop` share of) rows with the largest values; `slice_min` the smallest. Ties are kept by default. |
| `sample(n=None, frac=None, *, replace=False, weights=None, random_state=None)` | Random rows. |
| `drop_na(*columns, how="any")` | Rows with missing values in the columns (all columns if none given). |
| `fill_na(value=None, /, **columns)` | `fill_na(0)` or `fill_na(revenue=0, note="")`. Alias `replace_na`. |
| `fill(*columns, direction="down")` | Carry values over gaps: `"down"`, `"up"`, `"downup"`, `"updown"`; per group after `group_by`. |

## Columns

| Signature | Notes |
|-----------|-------|
| `define(*across_items, by=None, **columns)` | Alias `mutate`. A value can be an expression string, a constant, a list/array/Series, a callable receiving the frame, or `if_else(...)` / `case_when(...)`. Later columns can use earlier ones in the same call. |
| `select(*columns)` | Names, `"-name"` to drop, `"a:d"` ranges, and helpers. Combine freely, also in a list. |
| `rename(mapping=None, /, **renames)` | `rename(new="old")` or `rename({"old": "new"})`. |
| `drop(*columns)` | Remove columns. |
| `pull(column=-1)` | One column as a Series (the last by default). |
| `across(columns, functions, *, names=None)` | In `define` and `summarize`: `_` stands for each column (`"round(_, 2)"`, `"mean(_)"`). `functions` may be a callable or a `{label: function}` dict. `names` uses `{col}` and `{fn}` (default `"{col}"`, or `"{col}_{fn}"` for a dict). `across()` items come before keyword arguments. |
| `if_any(columns, condition)`, `if_all(columns, condition)` | In `filter`, `if_else` and `case_when`: `filter(if_any(starts_with("q"), "_ > 90"))`. |
| `if_else(condition, true_value, false_value)` | Values are constants or arrays, never column names. |
| `case_when((condition, value), ..., default=None)` | The first matching condition wins. |
| `separate(col, into, sep=r"\s+", remove=True, convert=False, extra="warn", fill="warn")` | Split a text column; `sep` is a regex. |
| `unite(col, columns, sep="_", remove=True, na_rm=False)` | Paste columns into one. |

Selection helpers: `starts_with`, `ends_with`, `contains`, `matches` (regex),
`one_of`, `everything()`, and `of_type("number" | "string" | "datetime" | "timedelta" |
"bool" | "category")`. Prefix a helper with `-` to exclude its columns:
`select(of_type("number"), -starts_with("tmp_"))`.

## Grouping and summaries

| Signature | Notes |
|-----------|-------|
| `group_by(*columns)` | Kept by `define`, `filter`, `arrange`, `select`, `drop`, `slice_*`, `drop_na`, `fill_na`, `fill`, `complete`. `summarize`, `count`, `reframe`, `head`, `tail`, `sample`, `nest` work per group and return ungrouped data. Other verbs (joins, `rename`, `distinct`, pivots) ask for `ungroup()` first. |
| `ungroup()` | Remove the grouping. |
| `summarize(*across_items, by=None, **aggregations)` | Alias `summarise`. One row per group, ungrouped. Values: expressions mixing aggregates and arithmetic, or callables receiving each group. |
| `count(*columns, name="n", sort=False, wt=None)` | Rows per combination; `wt=` sums a column instead; `sort=True` puts the largest first. |
| `reframe(*, by=None, **outputs)` | Like `summarize` but any number of rows per group: `reframe(q=[0.25, 0.5, 0.75], v="quantile(v, [0.25, 0.5, 0.75])", by="g")`, `reframe(top="revenue.nlargest(3)", by="store")`. |

`by=` on `define`, `filter`, `summarize`, `reframe`, `slice_max` and `slice_min`
groups for that step only, and raises on data that is already grouped.

## Expression functions

Inside `define`, `filter`, `summarize`, `if_else` and `case_when`. After `group_by`
(or with `by=`) they work per group.

**Aggregates** give one value per group, repeated on each row in `define` and
`filter`:

| Function | Result |
|----------|--------|
| `n()`, `count()` | number of rows |
| `count(x)` | non-missing values of `x` |
| `n_distinct(x)`, `nunique(x)` | distinct values |
| `sum`, `mean`, `median`, `min`, `max`, `prod` | missing values skipped |
| `std`, `var`, `sem`, `skew` | spread and shape |
| `quantile(x, q)` | the `q` quantile (a list of `q` in `reframe`) |
| `first(x)`, `last(x)` | first / last value |
| `any(x)`, `all(x)` | for boolean columns |

**Window functions** give one value per row, in the current row order. Call
`arrange()` first:

| Function | Result |
|----------|--------|
| `lag(x, n=1, default=None)`, `lead(x, n=1, default=None)` | value `n` rows earlier / later |
| `diff(x, n=1)`, `pct_change(x, n=1)` | change since `n` rows earlier |
| `cumsum`, `cumprod`, `cummin`, `cummax`, `cummean` | running values |
| `row_number()`, `row_number(x)` | 1, 2, 3, ... |
| `min_rank(x)`, `dense_rank(x)` | ranks with / without gaps for ties |
| `percent_rank(x)`, `cume_dist(x)`, `ntile(x, n)` | scaled ranks, buckets |
| `desc(x)` | reverse a ranking: `min_rank(desc(x))` is 1 for the largest |
| `rolling_mean(x, window, min_periods=None, center=False, on=None)` | also `rolling_sum`, `rolling_min`, `rolling_max`, `rolling_median`, `rolling_std`, `rolling_var`. `window` is a number of rows, or a time span (`'7D'`, `'12h'`) with `on=` the date column. |

**Element-wise helpers**:
- `round(x, digits=0)` and `coalesce(x, y, ...)` (the first non-missing value);
- `floor_date(x, unit)`: the start of each date's period. `unit` is `'year'`,
  `'quarter'`, `'month'`, `'week'` (weeks start on Monday), `'day'`, `'hour'`, ...,
  or a pandas frequency such as `'15min'`;
- the math names without `np.`: `abs`, `sqrt`, `exp`, `log`, `log1p`, `log10`,
  `floor`, `ceil`, the trigonometric functions, and the rest of `np.*` / `pd.*`.

**Operators** follow pandas:
- `&` and `|` bind more loosely than comparisons; `and`, `or`, `not` are element-wise;
- `x in [1, 2]` and `x not in @codes` test membership;
- `'1 <= x < 10'` chains comparisons;
- `'"big" if x > 100 else "small"'` is evaluated element-wise;
- strings concatenate with `+`, and an expression may span several lines.

## Joins and binding

| Signature | Notes |
|-----------|-------|
| `left_join(y, by=None, *, on=None, left_on=None, right_on=None, suffix=("_x", "_y"), validate=None, keep=False)` | Also `right_join`, `inner_join`, `full_join`. |
| `semi_join(y, by=None, ...)`, `anti_join(y, by=None, ...)` | Rows of `x` with / without a match; no columns added. |
| `cross_join(y, *, suffix=("_x", "_y"))` | Every pair of rows. |
| `bind_rows(*others, id=None)` | Stack tables; `id="source"` labels each row's table. |
| `bind_cols(*others)` | Side by side. |

How joins behave:
- **Keys.** `by` is a name, a list, `{"x_col": "y_col"}` or `join_by(...)`; without it
  the shared columns are used.
- **Columns.** Key columns appear once. `keep=True` keeps `y`'s keys when they are
  named differently.
- **Checks.** `validate=` is `"1:1"`, `"1:m"`, `"m:1"` or `"m:m"`.
- **Order.** Rows come in the order of `x`; several matches come in the order of `y`.
- **Grouping.** The left table must not be grouped.
- **Lazy right tables.** `y` may be a scan or another lazy plan (see
  `large-data.md`).

`join_by(*conditions)` covers inequality, range and rolling joins. Each condition
compares a column of `x` (left) with one of `y`:

- `'key'`: equal values;
- `'date >= start'`, also `>`, `<=`, `<`;
- `'between(date, start, end)'`;
- `'within(start, end, y_start, y_end)'`, `'overlaps(start, end, y_start, y_end)'`,
  with `bounds='[)'` (or `'(]'`, `'()'`) to leave ends out;
- `'closest(time >= quoted_at)'`: the nearest match only (an as-of join);
  `max_gap='5min'` drops matches further away than that.

`x.` / `y.` prefixes name a side, and backticks quote odd names. Missing values never
match.

```python
import pandas as pd
from pipeframe import *

trades = pd.DataFrame({"ticker": ["A", "A", "B"],
                       "time": pd.to_datetime(["2024-01-01 10:03", "2024-01-01 10:20", "2024-01-01 10:05"])})
quotes = pd.DataFrame({"ticker": ["A", "A", "B"],
                       "quoted_at": pd.to_datetime(["2024-01-01 10:00", "2024-01-01 10:10", "2024-01-01 09:00"]),
                       "price": [10.0, 10.5, 20.0]})
latest = trades >> left_join(quotes, by=join_by("ticker", "closest(time >= quoted_at, max_gap='15min')"))
# A 10:03 -> 10.0; A 10:20 -> 10.5; B 10:05 -> no quote within 15 minutes (missing)
```

## Reshaping and structure

| Signature | Notes |
|-----------|-------|
| `pivot_longer(cols=None, cols_vary="fastest", names_to="variable", values_to="value", names_prefix="", names_sep=None, names_pattern=None, values_drop_na=False)` | Wide to long. `names_sep` / `names_pattern` split names into several `names_to` columns. |
| `pivot_wider(id_cols=None, names_from=None, values_from=None, values_fill=None, names_sep="_", names_prefix="")` | Long to wide. Alias `spread`. |
| `melt(...)`, `pivot(...)`, `pivot_table(...)`, `stack()`, `unstack()`, `transpose()` | pandas equivalents, pipeable. `gather` is `melt`. |
| `complete(*columns, fill=None, explicit=True, **values)` | Add missing combinations. A tuple `("city", "country")` keeps existing pairs; `col=full_seq(step)` fills a range; `fill={"revenue": 0}`. |
| `full_seq(step)` | Every value from min to max: a number, or `'day'`, `'week'`, `'month'`, `'7D'`, ... |
| `expand(*columns, **values)` | Only the combinations (the grid). |
| `crossing(*tables, **values)` | A grid from values or tables (not a verb: returns a frame). |
| `nest(*columns, name="data")` | One row per group with a column of sub-frames. |
| `unnest(*columns, keep_empty=False)` | Back to rows; also expands list columns. |

## Charts

`plot(x=None, y=None, *, kind="line", color=None, facet=None, ncols=None, title=None,
ax=None, **kwargs)` ends a pipeline and returns the matplotlib Axes (an array of Axes
with `facet=`). It draws one series per value of `color`, or per group of grouped
data, and one small chart per value of `facet`. `kind` is any pandas plot kind:
`"line"`, `"bar"`, `"scatter"`, `"hist"`, ...

## Reading and writing

- **Readers.** `read_csv`, `read_tsv`, `read_excel`, `read_json`, `read_parquet`,
  `read_feather`, `read_sql`, `read_sql_table`, `read_sql_query`, `read_clipboard`
  and `read_html` take pandas' arguments and return PipeFrame frames.
  `read_csv(path, chunksize=n)` gives an iterator of chunks.
- **Writers.** Use the pandas methods on the result (`df.to_csv(path, index=False)`,
  `df.to_parquet(path)`), or `to_csv(df, path)` and friends.
- **Large files.** `scan_csv()` / `scan_parquet()` and `sink_csv()` /
  `sink_parquet()` are in `large-data.md`.

## Debugging helpers

- `peek(arg=None, n=5, where="head")` prints rows mid-pipeline and passes the data on.
  `arg` is a message or a row count; `where` is `"head"`, `"tail"` or `"sample"`.
- `print(pipeline)` shows the steps of a reusable pipeline.
- `info()` prints a summary and passes the data on: `df >> info() >> head()`.
- `from pipeframe.utils import Snapshot`: `snap.capture("name")` inside a pipeline
  records the data at that point, and `snap.compare(a, b)` compares two captures.
