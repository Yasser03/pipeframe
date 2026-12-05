---
name: pipeframe
description: Write, review and debug Python data-wrangling code that uses PipeFrame, the dplyr-style pipe library for pandas (`df >> filter(...) >> group_by(...) >> summarize(...)`), including joins, pivots, window functions, lazy plans, `scan_csv()` / `scan_parquet()`, streaming `collect(streaming=True)` and `sink_parquet()`. Use this skill whenever code imports pipeframe or chains data verbs with `>>`, when someone wants dplyr or tidyverse-style data manipulation in Python, or wants to filter, summarise or join CSV/Parquet files too large for memory with pipeframe, even if they only say "pipe verbs", "tidy pandas" or "R-style pipelines". Also use it when changing the pipeframe repository itself.
---

# PipeFrame

PipeFrame chains data verbs with `>>`, like dplyr and tidyr in R, on top of pandas.
Each verb is an object and `data >> verb` runs it. Verbs accept plain pandas
DataFrames and return a PipeFrame `DataFrame`: a thin wrapper on which every pandas
method still works, and `.to_pandas()` gives the plain frame back.

Requirements: Python 3.10+, pandas 2.0 - 3.x; `pyarrow` for Parquet, `matplotlib` for
`plot()`. Install with `pip install pipeframe`.

For the full list of verbs, arguments and expression functions, read
`references/verbs.md`. For lazy plans, file scans, streaming and sinks, read
`references/large-data.md`.

## Quick start

```python
import pandas as pd
from pipeframe import *

sales = pd.DataFrame({
    "store": ["a", "a", "b", "b", "c"],
    "month": [1, 2, 1, 2, 1],
    "revenue": [100.0, 150.0, 80.0, None, 120.0],
    "cost": [60.0, 90.0, 50.0, 40.0, 70.0],
})

report = (sales
    >> filter("revenue > 0")
    >> define(margin="(revenue - cost) / revenue")
    >> group_by("store")
    >> summarize(revenue="sum(revenue)", margin="mean(margin)", months="n()")
    >> arrange("-revenue"))
```

`report` prints like a pandas frame, has every pandas method, and
`report.to_pandas()` returns a `pandas.DataFrame`.

## How pipelines work

- A chain of verbs without data is a reusable `Pipeline`. `print()` shows its steps,
  and it applies to any number of frames:

  ```python
  clean = filter("revenue > 0") >> define(profit="revenue - cost")
  print(clean)        # filter('revenue > 0') >> define(profit='revenue - cost')
  sales >> clean
  ```
- Every verb also has an eager form that takes the data first:
  `left_join(sales, stores, by="store")`, `filter_rows(sales, "revenue > 0")`.
- `@verb` turns `def f(df, ...)` into a verb usable as `df >> f(...)` and `f(df, ...)`.
- `from pipeframe import *` replaces Python's built-in `filter`. That is the usual
  style in scripts and notebooks. In library or application modules, prefer
  `import pipeframe as pf` and `pf.filter(...)`, `pf.define(...)`, so the built-in
  stays available.
- Errors are PipeFrame exceptions (`PipeFrameColumnError`,
  `PipeFrameExpressionError`, ...). They say what went wrong and suggest close column
  names ("Did you mean 'salary'?"). On Python 3.11+, a note names the failing step.

## String expressions

Most verbs take expressions as strings, evaluated against the columns:

```python
limit = 100
sales >> filter("revenue > @limit", "store != 'c'")     # several conditions are AND-ed
sales >> define(profit="revenue - cost", big="revenue > 120")
sales >> filter("store in ['a', 'b'] and 50 <= cost < 100")
```

What to know when writing them:

- Text inside an expression needs its own quotes: `"store == 'a'"`. Without them,
  `a` is read as a column name.
- `@name` reads a local variable. The value is captured **when the verb is
  created**, not when it runs. That matters for pipelines built ahead of time or in a
  loop. Pass values with `@name` instead of f-strings: no quoting problems, and the
  value keeps its type.
- Quote awkward column names with backticks: ``"`unit price` * qty"``.
- Available:
  - arithmetic and comparisons, chained comparisons (`1 <= x < 10`);
  - `&` `|` `~` and `and` `or` `not`, element-wise; `in` / `not in`;
  - `"a if cond else b"`, element-wise; string `+`;
  - `.str` / `.dt` and other Series methods;
  - `np.*` and `pd.*`, and math names without `np.` (`abs`, `sqrt`, `log`, `round`,
    ...);
  - aggregates (`sum`, `mean`, `n()`, `n_distinct`, `quantile`, ...);
  - window functions (`lag`, `lead`, `cumsum`, `min_rank`, `rolling_mean`, ...).
- Not available, by design:
  - Python built-ins (`len`, `str`, `max(a, b)`);
  - imports and dunder or private attributes;
  - pickle I/O.

  Expressions are checked against an allow-list before they run. This is a
  security boundary, so work with it rather than around it:
  - `np.maximum(a, b)` gives an element-wise max;
  - `name.str.len()` gives string lengths;
  - for arbitrary Python, pass a callable instead of a string, for example
    `define(words=lambda d: d["text"].str.split().map(len))` or
    `filter(lambda d: d["cost"] > 50)`.
- An aggregate inside `define` or `filter` repeats its value on every row, per group
  after `group_by`. So `filter("revenue > mean(revenue)")` keeps the above-average
  rows.
- Missing values: test them with `"revenue.isna()"` / `"revenue.notna()"`. A comparison
  with a missing value is false, as in pandas.

## Verb cheat sheet

| Task | Verb |
|------|------|
| Keep rows | `filter("cond", ...)` (alias `where`) |
| Add or change columns | `define(name="expr")` (alias `mutate`) |
| Choose columns | `select("a", "b")`, `select("-tmp")`, `select("a:d")`, `select(starts_with("q"), of_type("number"))` |
| Sort | `arrange("col", "-other")` or `arrange(desc("col"))` |
| Rename | `rename(new="old")` or `rename({"old": "new"})` |
| Unique rows | `distinct()`, `distinct("col")` |
| Group and summarise | `group_by("g") >> summarize(x="sum(v)")`, or `summarize(x="sum(v)", by="g")` |
| Count rows | `count("g", sort=True)`, `count("g", wt="v")` |
| Some rows | `head(n)`, `tail(n)`, `slice_max("v", n=3, by="g")`, `slice_min(...)`, `sample(n=5)` |
| One column out | `pull("col")` (a Series) |
| Drop columns | `drop("a", "b")` |
| Missing values | `drop_na("col")`, `fill_na(0)` or `fill_na(col=0)`, `fill("col")` (carry the last value forward) |
| Several rows per group | `reframe(q=[0.25, 0.75], v="quantile(v, [0.25, 0.75])", by="g")` |
| Missing combinations | `complete("store", "month", fill={"revenue": 0})` |
| Reshape | `pivot_longer(["q1", "q2"], names_to="quarter", values_to="sales")`, `pivot_wider(names_from="k", values_from="v")` |
| Split or paste columns | `separate("col", into=["a", "b"], sep="-")`, `unite("col", ["a", "b"], sep="-")` |
| Combine tables | `left_join(y, by="id")` and the other joins, `bind_rows(other, id="source")`, `bind_cols(other)` |
| One expression, many columns | `define(across(["a", "b"], "round(_, 2)"))`, `filter(if_any(starts_with("q"), "_ > 0"))` |
| Nest per group | `nest("g")`, `unnest("data")` |
| Look mid-pipeline | `peek()` (prints, then passes the data on) |
| Chart | `plot("month", "revenue", color="store")` (returns the matplotlib Axes) |

## Grouping

- After `group_by()`, verbs work per group:
  - these keep the grouping: `define`, `filter`, `arrange`, `select`, `drop`,
    `slice_max` / `slice_min`, `drop_na`, `fill_na`, `fill` and `complete`;
  - these return ungrouped data: `summarize`, `count`, `reframe`, `head`, `tail`,
    `sample` and `nest`.
- Other verbs (joins, `rename`, `distinct`, pivots) raise an error asking for
  `ungroup()` first. Call `ungroup()` when you are done with the groups.
- For a single grouped step, `by=` is simpler and leaves nothing grouped:
  `define(share="revenue / sum(revenue)", by="store")`. It raises on data that is
  already grouped.
- Window functions use the current row order, so `arrange()` first:

```python
trend = (sales
    >> arrange("month")
    >> group_by("store")
    >> define(
        prev="lag(revenue)",
        growth="pct_change(revenue)",
        running="cumsum(revenue)",
        best="min_rank(desc(revenue))",   # 1 = the store's best month
    )
    >> ungroup())
```

## Summaries

```python
by_store = sales >> summarize(
    total="sum(revenue)",
    rows="n()",                       # number of rows
    with_revenue="count(revenue)",    # non-missing values, as in pandas
    margin="sum(revenue - cost) / sum(revenue)",
    top=lambda g: g["revenue"].max(), # a callable gets each group as a DataFrame
    by="store",
)
```

- `n()` and `count()` count rows; `count(x)` counts the non-missing values of `x`.
- Expressions mix aggregates and arithmetic. Output columns come in keyword order.
- Missing values are skipped, as in pandas.

## Conditional columns

```python
sales >> define(
    size=if_else("revenue >= 100", "large", "small"),
    band=case_when(("revenue >= 140", "top"), ("revenue >= 100", "mid"), default="low"),
    capped="revenue if revenue < 140 else 140",
)
```

The values of `if_else` and `case_when` are constants (or arrays), never column names.
So `if_else("x > 0", "cost", 0)` puts the text `"cost"` in the column. To take values
from columns, write a single expression instead:
`"revenue if revenue < 140 else 140"` or `"np.where(revenue < 140, revenue, 140)"`.

## Joins

```python
stores = pd.DataFrame({"store": ["a", "b", "d"], "city": ["Leeds", "York", "Hull"]})
sales >> left_join(stores, by="store")      # every row of sales
sales >> inner_join(stores, by="store")     # rows with a match in both
sales >> anti_join(stores, by="store")      # sales of stores not in the table
```

- `by=` takes a name, a list, or `{"x_col": "y_col"}`. Without it, the shared columns
  are used.
- Key columns appear once; other shared names get `suffix=("_x", "_y")`.
- `validate="m:1"` checks the relationship. Rows keep the order of `x`.
- `join_by()` handles inequality, range and as-of joins, without building a cross
  product:

```python
prices = pd.DataFrame({"store": ["a", "a", "b"], "from_month": [1, 2, 1], "price": [9.0, 9.5, 7.0]})
sales >> left_join(prices, by=join_by("store", "closest(month >= from_month)"))
```

Other conditions are `'date >= start'`, `'between(date, start, end)'`, `within(...)`,
`overlaps(...)`, and `closest(..., max_gap='5min')`; see `references/verbs.md`.

## Large data and lazy plans

`lazy()` records verbs, optimises the plan, and runs it on `collect()`. The result is
the same as running the verbs directly. A scan starts a plan from files:
- it reads only the columns the plan uses;
- it skips Parquet row groups and partition folders that the filters rule out;
- it can stream chunk by chunk.

```python
plan = lazy(sales) >> filter("revenue > 0") >> summarize(total="sum(revenue)", by="store")
print(plan.explain())     # the optimised plan, with notes on what moved
plan >> collect()

sales.to_parquet("sales.parquet")
(scan_parquet("sales.parquet")
    >> filter("store == 'a'")
    >> count("month")
    >> collect(streaming=True))          # in chunks: only the counts are held
scan_parquet("sales.parquet") >> filter("revenue > 100") >> sink_parquet("big_sales.parquet")
```

Use scans for files and for data larger than memory. Patterns
(`scan_csv("logs/*.csv")`) and partitioned folders (`scan_parquet("events/")`) are
supported, and so is `sink_parquet(path, partition_by="store")`. For small in-memory
frames, eager pipelines are simpler and as fast. What streams, what the planner
rewrites, and the limits are in `references/large-data.md`.

## Common mistakes

- `filter("store == a")`: quote the text, as in `"store == 'a'"`.
- `"x == None"` or `"x == np.nan"`: use `"x.isna()"`.
- `count(col)` counts non-missing values; use `n()` for rows.
- `lag`, `cumsum` or `rolling_*` without `arrange()` first.
- Joining, renaming or pivoting a grouped frame: `ungroup()` first, or use `by=` on
  the grouped step so nothing stays grouped.
- Expecting `if_else` / `case_when` values to be columns.
- Built-ins in expressions (`len(x)`, `max(a, b)`), or f-strings to put values into
  expressions: use `.str.len()`, `np.maximum()` and `@variables`.
- `from pipeframe import *` in a module that also needs the built-in `filter`.
- pandas `.groupby()` on a PipeFrame frame works (pandas methods are delegated) but
  returns pandas objects. Stay with `group_by()` inside pipelines.

## Working on the pipeframe repository

When the task changes pipeframe itself:

- Commands (uv):
  - `uv sync` to set up;
  - `uv run pytest` for the tests;
  - `uv run ruff check .` and `uv run ruff format .`;
  - `uv run mypy pipeframe`;
  - `uv run pre-commit run --all-files`.
- Layout:
  - `pipeframe/core/`: the DataFrame and Series wrappers, `Verb` / `Pipeline`,
    expression parsing and the allow-list (`expressions.py`), and expression
    functions (`functions.py`);
  - `pipeframe/verbs/`: one module per family (`manipulate`, `join`, `joinby`,
    `tidy`, `reshape`, `structure`, `columns`, `lazy`, `sinks`, `plot`);
  - `pipeframe/io/readers.py`;
  - `tests/`, with Hypothesis property tests and `test_security.py`.
- pandas 2.0 - 3.x and Python 3.10 - 3.14 are supported. CI includes a
  lowest-dependencies job (pandas 2.0, pyarrow 12), so guard or avoid newer pandas
  APIs.
- Anything that changes what expressions may do touches the security allow-list. Add
  escape attempts to `tests/test_security.py`.
- A lazy plan must give the same result as running its verbs eagerly. Test both.
- Document user-facing changes in `README.md`, `docs/API.md`, `wiki-content/`,
  `CHANGELOG.md` and this skill. `tests/test_skill.py` runs the skill's examples.
