# PipeFrame 🔄

**Pipe Your Data Naturally**

[![PyPI version](https://img.shields.io/pypi/v/pipeframe.svg)](https://pypi.org/project/pipeframe/)
[![PyPI downloads](https://img.shields.io/pypi/dm/pipeframe.svg)](https://pypi.org/project/pipeframe/)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Tests](https://github.com/Yasser03/pipeframe/actions/workflows/tests.yml/badge.svg)](https://github.com/Yasser03/pipeframe/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)

A modern, intuitive data manipulation library for Python that makes your data workflows read like natural language. Built on pandas' robust foundation with a clean, pipe-based syntax inspired by R's dplyr and tidyverse.

```python
from pipeframe import *

# Your data pipeline reads like a story
result = (df
    >> filter('age > 21')
    >> group_by('city')  
    >> summarize(avg_income='mean(income)', count='count()')
    >> arrange('-avg_income')
)
```

> **💡 How to read `>>`:** Read the `>>` operator as **"pipe to"** or **"then"**. For example, the code above reads as: *"Take df, **then** filter for age > 21, **then** group by city, **then** summarize..."*

---

## 🌟 Why PipeFrame?

### **Readability First**
```python
# ❌ Traditional pandas: Hard to read
df[df['age'] > 30].groupby('dept')['salary'].mean().sort_values(ascending=False)

# ✅ PipeFrame: Clear and intuitive
df >> filter('age > 30') >> group_by('dept') >> summarize(avg='mean(salary)') >> arrange('-avg')
```

### **Key Features**

- 🔗 **Pipe Operator `>>`** - Natural method chaining without nested parentheses
- 📝 **String Expressions** - Write conditions as readable strings: `'age > 30 & salary > 50000'`
- ♻️ **Reusable Pipelines** - `filter(...) >> define(...)` is a value you can name, reuse and inspect
- 🤝 **Joins** - `left_join`, `inner_join`, `full_join`, `semi_join`, `anti_join`, `cross_join`, `bind_rows`
- 📅 **Inequality & Rolling Joins** - `join_by('between(date, start, end)')`, as-of matches with `closest(time >= quoted_at, max_gap='5min')`, overlapping ranges
- 🏷️ **Per-verb Grouping** - `summarize(..., by='store')`: grouped for one step, no `group_by()` / `ungroup()`
- 🪟 **Window Functions** - `lag`, `cumsum`, `min_rank`, `rolling_mean`, ... per group in `define` and `filter`
- 🧮 **Many Columns at Once** - `across(of_type('number'), 'mean(_)')`, `if_any(...)`, `if_all(...)`
- ⏱️ **Time Series** - rolling windows over time (`'7D'`), `floor_date()` buckets, `lag`, `pct_change`, `fill`
- 🧩 **Complete & Nest** - `complete()` adds the missing combinations (weeks without sales); `expand()` / `crossing()` build grids; `nest()` / `unnest()` for per-group models and list columns
- 📐 **Multi-row Summaries** - `reframe()` returns several rows per group: quantiles, top-n, distinct values
- 💤 **Lazy Pipelines** - `lazy(df)`, `scan_csv()` or `scan_parquet()` `>> ... >> collect()` reads only the columns a plan uses, moves filters early (into scans joined as right tables too) and runs `arrange() >> head()` as a top-n; `.explain()` shows the plan
- 🗂️ **Many Files, Larger than Memory** - `scan_csv('sales/*.csv')`, partitioned folders that open only the partitions a filter needs, Parquet files read in parallel, `collect(streaming=True)` to process files chunk by chunk (summaries, top-n and `head()` included), and `sink_parquet()` / `sink_csv()` to write results chunk by chunk, into `key=value` folders too
- 📈 **Charts in the Pipe** - `>> plot('date', 'revenue')` ends a pipeline with a matplotlib chart, one series per group, with `facet=` small multiples
- 🔒 **Validated Expressions** - String expressions are parsed and checked against an allow-list
- 🐼 **Pandas Compatible** - Pipe plain `pandas.DataFrame`s directly; every pandas method still works
- 🧪 **Tested on pandas 2.0 - 3.x** - and numpy 1.23 - 2.x, Python 3.10 - 3.14
- 🎯 **Type Safe** - Full type hints for excellent IDE support and autocomplete
- ⚡ **Performance** - Only ~5-15% overhead vs raw pandas
- 📊 **Rich I/O** - Read/write CSV, Excel, JSON, Parquet, SQL, and more
- 🔄 **Powerful Reshaping** - Tidyr-style pivoting, melting, and transformations
- 🛡️ **Production Ready** - Comprehensive error handling and validation

---

## 🚀 Quick Start

### Installation

```bash
# Basic installation
pip install pipeframe        # or: uv add pipeframe

# With all optional dependencies
pip install pipeframe[all]

# Specific features
pip install pipeframe[excel]      # Excel support
pip install pipeframe[parquet]    # Parquet files
pip install pipeframe[sql]        # SQL databases
pip install pipeframe[plot]       # Visualization
```

### Hello PipeFrame!

```python
from pipeframe import *

# Create a DataFrame
df = DataFrame({
    'name': ['Alice', 'Bob', 'Charlie', 'Diana'],
    'age': [25, 32, 37, 29],
    'salary': [50000, 65000, 72000, 58000],
    'dept': ['Engineering', 'Marketing', 'Engineering', 'Sales']
})

# Transform with intuitive verbs
result = (df
    >> filter('age > 30')
    >> define(
        bonus='salary * 0.1',
        total='salary + bonus'
    )
    >> select('name', 'dept', 'total')
    >> arrange('-total')
)

print(result)
#       name          dept    total
# 0  Charlie  Engineering  79200.0
# 1      Bob     Marketing  71500.0
```

---

## 📚 Core Concepts

### The Pipe Operator `>>`

Chain operations naturally without nested function calls:

```python
# Traditional approach (hard to read)
result = arrange(
    select(
        define(
            filter(df, 'age > 25'),
            experience='2024 - start_year'
        ),
        'name', 'experience', 'salary'
    ),
    '-salary'
)

# PipeFrame approach (reads like a recipe)
result = (df
    >> filter('age > 25')
    >> define(experience='2024 - start_year')
    >> select('name', 'experience', 'salary')
    >> arrange('-salary')
)
```

### Core Verbs

| Verb | Purpose | Example |
|------|---------|---------|
| `define()` | Create/modify columns | `>> define(total='price * quantity')` |
| `filter()` | Filter rows | `>> filter('age > 30 & city == "NYC"')` |
| `select()` | Choose columns | `>> select('name', 'age', 'salary')` |
| `arrange()` | Sort data | `>> arrange('-salary', 'name')` |
| `group_by()` | Group data | `>> group_by('category', 'region')` |
| `summarize()` | Aggregate | `>> summarize(total='sum(sales)', avg='mean(price)')` |
| `rename()` | Rename columns | `>> rename(customer_id='cid')` (new='old') |
| `distinct()` | Unique rows | `>> distinct('product', 'store')` |
| `left_join()` | Add columns from another table | `>> left_join(customers, by='customer_id')` |
| `count()` | Rows per value | `>> count('dept', sort=True)` |
| `drop()` | Remove columns | `>> drop('password', starts_with('tmp_'))` |

---

## ✨ New in 0.3.0

### Joins

```python
orders >> left_join(customers, by='customer_id')        # every order, plus customer columns
orders >> inner_join(catalog, by={'product_id': 'id'})   # key columns with different names
customers >> semi_join(orders, by='customer_id')         # customers who ordered...
customers >> anti_join(orders, by='customer_id')         # ...and those who never did
sizes >> cross_join(colours)                             # every combination
q1 >> bind_rows(q2, q3, id='quarter')                    # stack tables, numbered 1, 2, 3
```

Joins work piped or eagerly (`left_join(orders, customers, by='customer_id')`),
accept plain pandas frames and keep a single copy of the key columns. A misspelled
key or a failed `validate='many_to_one'` check raises a PipeFrame error.

### Inequality, range and rolling joins: `join_by()`

```python
# each event with the period(s) it falls in
events >> inner_join(periods, by=join_by('between(date, start, end)'))

# each trade with the latest quote at or before it (an as-of join)
trades >> left_join(quotes, by=join_by('ticker', 'closest(time >= quoted_at)'))
#   ticker                time  qty           quoted_at   price
# 0    BBB 2024-01-01 12:02:00   19 2024-01-01 11:52:00   92.12
# 1    BBB 2024-01-01 14:12:00   55 2024-01-01 13:59:00   93.17
# ...

# ...only when that quote is at most 5 minutes old
trades >> left_join(quotes, by=join_by('ticker', "closest(time >= quoted_at, max_gap='5min')"))

# sales made while their store ran a promotion
sales >> semi_join(promotions, by=join_by('store', 'between(date, promo_start, promo_end)'))

# bookings of the same room that overlap (ending at 10:00 and starting at 10:00 is fine)
bookings >> inner_join(bookings, by=join_by('room', "overlaps(start, end, start, end, bounds='[)')"))
```

Each condition compares a column of `x` (on the left) with a column of `y`: `'ticker'`
(equal values), `'date >= start'` (also `>`, `<=`, `<`), `'between(date, start, end)'`,
`'within(start, end, y_start, y_end)'` and `'overlaps(start, end, y_start, y_end)'`.
`bounds='[)'` (or `'(]'`, `'()'`) leaves ends out. `closest(...)` keeps only the nearest
match for each row (all of them on ties); `max_gap=` drops it when it is further away
than that (`'5min'`, `'2D'` for dates and times, a number for numeric columns). `x.` and `y.` prefixes name the table
explicitly (`'y.start <= x.date'`) and backticks quote unusual names.

All joins accept `join_by()`. Matches are found by sorted search, so no cross product is
built. Missing values never match. Columns compared with an inequality are kept from
both tables; equal keys appear once. A `join_by()` made only of equalities is an
ordinary join.

### Grouped `define` and window functions

```python
daily = (sales
    >> arrange('date')
    >> group_by('store')
    >> define(
        share='revenue / sum(revenue)',           # aggregates repeat on every row
        vs_avg='revenue - mean(revenue)',
        prev='lag(revenue)',                      # previous day of the same store
        growth='pct_change(revenue)',
        running='cumsum(revenue)',
        week_avg='rolling_mean(revenue, 7, min_periods=1)',
        best='min_rank(desc(revenue))',           # 1 = the store's best day
    )
    >> ungroup()
)

df >> group_by('dept') >> filter('salary == max(salary)')         # top earner per department
sales >> group_by('store') >> summarize(biggest_jump='max(diff(revenue))')
```

As in dplyr, `define`, `filter`, `arrange` and `select` keep the grouping, and
`summarize` removes it. Without `group_by`, the functions run over the whole frame.

| Kind | Functions |
|------|-----------|
| Aggregates (one value per group) | `n`, `sum`, `mean`, `median`, `min`, `max`, `std`, `var`, `quantile`, `n_distinct`, `first`, `last`, ... |
| Offsets | `lag`, `lead`, `diff`, `pct_change` |
| Running | `cumsum`, `cumprod`, `cummin`, `cummax`, `cummean` |
| Ranking | `row_number`, `min_rank`, `dense_rank`, `percent_rank`, `cume_dist`, `ntile`, `desc` |
| Rolling windows | `rolling_mean`, `rolling_sum`, `rolling_min`, `rolling_max`, `rolling_median`, `rolling_std`, `rolling_var` |
| Missing values | `coalesce` |
| Element-wise | `round(x, digits)`, `floor_date(x, 'month')`, `abs`, `sqrt`, `log`, ... |

An expression built from these functions, arithmetic and element-wise methods is
computed for all groups in one vectorised pass: about 15 ms for 200,000 rows in
10,000 groups. Other expressions are evaluated one group at a time.

### Grouping for one step: `by=`

```python
sales >> summarize(total='sum(revenue)', by='store')          # one row per store
sales >> define(share='revenue / sum(revenue)', by='store')   # rows keep their order
sales >> filter('revenue == max(revenue)', by=['store', 'month'])
sales >> slice_max('revenue', n=2, by='store')
```

`verb(..., by=cols)` is `group_by(cols) >> verb >> ungroup()`, as dplyr's `.by`: the result
is never grouped. `define`, `filter` / `where`, `summarize`, `reframe`, `slice_max` and
`slice_min` take it. On data that is already grouped it raises: leave out `by=` or
`ungroup()` first.

### Many columns at once: `across()`, `if_any()`, `if_all()`

In the expression, `_` stands for each column:

```python
df >> define(across(['price', 'tax'], 'round(_, 2)'))                  # replace columns
df >> define(across(of_type('number'), '_ / sum(_)', names='{col}_share'))
df >> group_by('dept') >> summarize(
    across(['salary', 'age'], {'mean': 'mean(_)', 'max': 'max(_)'}),   # salary_mean, salary_max, ...
    n='n()',
)
df >> filter(if_any(starts_with('score_'), '_ > 90'))                   # any score above 90
df >> filter(if_all(of_type('number'), '_.notna()'))                    # no missing numbers
```

Columns are chosen with names, lists, `'a:c'` ranges and selection helpers:
`starts_with`, `ends_with`, `contains`, `matches`, `one_of`, `everything()` and
`of_type('number' | 'string' | 'datetime' | 'bool' | ...)`. A `-` in front leaves
columns out: `select(of_type('number'), -starts_with('tmp_'))`. Grouping columns
are never included in `across()`.

### Time series

```python
daily = sales >> group_by('store') >> define(
    week_avg="rolling_mean(revenue, '7D', on=date)",    # the last 7 days, not the last 7 rows
    week_max="rolling_max(revenue, '7D', on=date)",
)

monthly = (sales
    >> define(month="floor_date(date, 'month')")
    >> group_by('store', 'month')
    >> summarize(revenue='sum(revenue)', days='n()'))
```

A time window (`'7D'`, `'12h'`, ...) needs `on=`, the dates. Rows are taken in
date order within each group, whatever the order of the frame, and gaps in the
dates are respected. `floor_date(x, unit)` gives the start of the year, quarter,
month, week (Monday), day, hour or minute, or of any pandas frequency such as `'15min'`.

### Missing combinations: `complete()`

```python
weekly = (sales
    >> define(week="floor_date(date, 'week')")
    >> group_by('store', 'week')
    >> summarize(revenue='sum(revenue)')
    >> complete('store', week=full_seq('week'), fill={'revenue': 0}))   # weeks without sales -> 0
```

Every combination of the values of the named columns gets a row; a tuple such as
`('city', 'country')` only uses combinations that already exist. `full_seq(step)`
fills the gaps between the smallest and largest value (`1`, `'day'`, `'week'`,
`'month'`, `'7D'`, ...). `fill=` replaces the `NA`s, and integer columns stay
integers. On grouped data each group is completed on its own.

### Nested data: `nest()` / `unnest()`

```python
per_store = sales >> group_by('store') >> nest()          # one row per store, a column of DataFrames
#   store                  data
# 0     a  <DataFrame [20 x 2]>

per_store >> define(days=lambda d: d['data'].map(len))     # work on each store's rows
per_store >> unnest('data')                                # and back

orders >> unnest('items')                                  # a column of lists: one row per item
```

### Charts: `plot()`

```python
sales >> group_by('store') >> plot('date', 'revenue')                     # one line per store
sales >> plot('date', "rolling_mean(revenue, '7D', on=date)", color='store')
sales >> group_by('store') >> summarize(total='sum(revenue)') >> plot('store', 'total', kind='bar')
employees >> plot(y='salary', kind='box', color='dept')
```

`plot()` ends a pipeline and returns the matplotlib `Axes`, so the chart can be
refined further. `kind` is `'line'`, `'scatter'`, `'bar'`, `'barh'`, `'area'`,
`'hist'` or `'box'`; `y` may be an expression or a list of columns. Lines are drawn
in `x` order, dates get compact labels, a legend appears when there are two or more
series, and styling follows your matplotlib settings. Extra keywords go to
matplotlib (`alpha=0.5`, `bins=20`, `ax=axes[1]`). Needs `pip install "pipeframe[plot]"`.

```python
sales >> plot('date', 'revenue', color='store', facet='month', ncols=2)   # one panel per month
```

`facet=` draws small multiples: one panel per value (or combination of values) of
the facet columns. The panels share their axes, histogram bins and bar categories,
the figure has one legend, and each series keeps its colour in every panel, so a
store is the same colour wherever it appears. It returns an array of the panels' Axes.

### Grids: `expand()` / `crossing()`

```python
sales >> expand('store', 'week')                    # every store x every week seen in the data
sales >> expand('store', 'week') >> anti_join(sales, by=['store', 'week'])   # store-weeks without sales
stock >> expand(('product', 'category'), size=['S', 'M', 'L'])   # existing pairs x a new column
crossing(store=['a', 'b'], size=['S', 'M', 'L'])    # a new DataFrame of every combination
```

`expand()` is the grid that `complete()` fills in, on its own: the other columns are
left out. Its arguments work as in `complete()`, and `column=values` may add a new
column. On grouped data each group gets its own grid. `crossing()` makes a frame from
scratch; its values are deduplicated and sorted (a categorical keeps its own order),
and tables passed to it take part with their distinct rows.

### Several rows per group: `reframe()`

```python
employees >> group_by('dept') >> reframe(q=[0.25, 0.5, 0.75], salary='quantile(salary, [0.25, 0.5, 0.75])')
#   dept     q     salary
# 0  Eng  0.25   67435.00
# 1  Eng  0.50   92944.50
# 2  Eng  0.75  113085.50
# 3   HR  0.25   93921.75
# ...
sales >> group_by('store') >> reframe(top='revenue.nlargest(3)')
```

Like `summarize()`, but each output may give any number of values: a list, an array or
a Series. Outputs of a group must have the same length, or length 1 (repeated). The
result is ungrouped.

### Lazy pipelines: `lazy()` / `collect()`

```python
plan = (lazy(orders)
    >> left_join(customers, by='customer_id')
    >> filter('order_amount > 100', "customer_city == 'Leeds'")
    >> group_by('customer_status')
    >> summarize(total='sum(order_amount)', orders='n()'))

print(plan.explain())
# lazy plan for data of 400 x 7: 5 steps
#   1. filter('order_amount > 100')
#        - moved before left_join(<table 39x5>, by='customer_id'): it only reads columns of the left table
#   2. left_join(<table 39x5>, by='customer_id')
#        - joins only the columns used later (and the keys): customer_city, customer_status, order_amount
#   3. filter("customer_city == 'Leeds'")
#   4. group_by('customer_status')
#   5. summarize(total='sum(order_amount)', orders='n()')

result = plan >> collect()          # or plan.collect()
```

`lazy()` records the verbs instead of running them; `collect()` runs an optimised
plan that gives the same result:

- a filter that looks at each row on its own runs before the sorts, groupings, joins,
  `define`s and `select`s in front of it. It does not pass a join if it reads columns of
  the right table, or a `define` that makes a column it reads or looks across rows. A
  filter on the right table of an inner join filters that table before the join;
- a filter that only reads the grouping columns also moves before the grouped steps it
  follows - `group_by() >> summarize()`, `summarize(by=)`, `count()`, `reframe()`,
  grouped `define`, `filter`, `head` and `slice_*` - so fewer rows are grouped;
- `arrange('col') >> head(n)` runs as a top-n: only the rows that can be among the first
  `n` are sorted (same rows, same order, ties included);
- when the pipeline ends with `select`, `summarize`, `count` or `pull`, the columns no
  later step reads are left out of both tables before each join;
- the right table of a join can itself be lazy - a scan or `lazy(df) >> ...` - and is read
  once, when the join runs, with the filters planned for it and only the columns the
  join needs (see [Joining a scan](#joining-a-scan)).

```python
plan = (lazy(orders)
    >> define(net='order_amount * 0.8')
    >> filter('product_id == 3')
    >> arrange('-net')
    >> head(5))
print(plan.explain())
# lazy plan for data of 400 x 7: 3 steps
#   1. filter('product_id == 3')
#        - moved before define(net='order_amount * 0.8'): it does not read the new columns
#   2. define(net='order_amount * 0.8')
#   3. arrange('-net') >> head(5)
#        - runs as a top-5: sorts only the rows that can be among the first 5
```

Filters that look across rows (`mean()`, `lag()`, ranks), `head()`, steps with `by=`,
callables and your own verbs stay where they are, and nothing moves across them. So does
a filter on categorical groups of a `summarize` or `reframe`, which keep a row for every
category. One visible difference: a filter moved before a `left_join` (or before a
grouped `define` when it removes rows whose group is missing) can leave integer columns
as integers, where the eager pipeline gives floats or nullable integers. `collect()` on data that is not lazy does nothing, so a pipeline ending
with it works both ways.

### Reading only what a plan uses: `scan_csv()` / `scan_parquet()`

```python
plan = (scan_parquet('events.parquet')
    >> filter("country == 'UK'", 'amount > 100')
    >> summarize(total='sum(amount)', sessions='n()', by='device'))

print(plan.explain())
# lazy plan for scan_parquet('events.parquet'): 3 steps
#   reads 3 of 6 columns: country, device, amount
#   filters while reading: "country == 'UK'"
#   filters while reading: 'amount > 100'
#   1. filter("country == 'UK'")
#   2. filter('amount > 100')
#   3. summarize(total='sum(amount)', sessions='n()', by='device')

plan >> collect()
#     device      total  sessions
# 0  desktop  107454.45       435
# 1   mobile  112405.23       447
# 2   tablet  108612.53       430
```

A scan is a lazy plan that starts by reading a file. When the pipeline ends with
`select`, `summarize`, `count` or `pull`, only the columns the plan reads are parsed
(`usecols=` for CSV, `columns=` for Parquet). Filters at the start of a Parquet plan that
compare a column with a value (`"country == 'UK'"`, `'x >= @low'`, `"region in ['N', 'S']"`)
also go to pyarrow, which skips the row groups they rule out. They run again on the rows
read, so missing values behave as in pandas. Rows read through such filters are numbered
`0..n-1`. Options go to `read_csv()` / `read_parquet()`; your own `usecols=` /
`index_col=` (CSV) or `columns=` (Parquet) turn the column selection off.

#### Many files and partitioned folders

```python
# every CSV file matching a pattern, stacked; id= adds the file each row came from
scan_csv('sales/*.csv', id='file') >> count('file') >> collect()
#                 file   n
# 0  sales/2024-01.csv  31
# 1  sales/2024-02.csv  29

# a folder partitioned as events/country=UK/part-0.parquet
plan = (scan_parquet('events/')
    >> filter("country == 'UK'", 'amount > 100')
    >> summarize(total='sum(amount)', sessions='n()', by='device'))
print(plan.explain())
# lazy plan for scan_parquet('events/'): 3 steps
#   reads 1 of 3 files (by their partition values: "country == 'UK'")
#   reads 3 of 6 columns: device, amount, country
#   filters while reading: 'amount > 100'
#   ...
```

`path` can be a pattern (`'sales/*.csv'`, `'logs/**/*.csv'`), a folder (every file of the
kind in it and its subfolders, leaving out names starting with `_` or `.`) or a list of
paths. The files are read in order (sorted for a pattern or folder) and stacked as
`bind_rows()` would: rows are numbered `0..n-1` and a column missing from a file is
missing in its rows. `key=value` folder names become columns, holding numbers when every
value is one (`hive_partitioning=False` turns this off). A filter on them at the start of
the plan leaves out the files it rules out without opening them. Unlike `read_parquet()`
on such a folder, partition columns hold plain values, not categories. CSV files get
their types file by file, so a column with no values in the files read comes out as
decimals. Parquet files are read several at a time, in threads (`threads=` sets how many;
by default as many as there are CPUs, at most 8). CSV files are read one at a time unless
you pass `threads=`: pandas parses them holding Python's GIL, so threads help only when
reading is slow, as on network drives or cloud storage.

#### Joining a scan

```python
# customers/customer_city=Leeds/part-0.parquet, customers/customer_city=York/part-0.parquet
plan = (lazy(orders)
    >> inner_join(scan_parquet('customers/'), by='customer_id')
    >> filter("customer_city == 'Leeds'")
    >> summarize(total='sum(order_amount)', orders='n()', by='customer_status'))
print(plan.explain())
# lazy plan for data of 400 x 7: 2 steps
#   1. inner_join(<lazy scan_parquet('customers/')>, by='customer_id')
#        - reads the right table, <lazy scan_parquet('customers/')>, once when it runs
#        - filters the right table first: "customer_city == 'Leeds'"
#        - joins only the columns used later (and the keys): customer_status, order_amount
#   2. summarize(total='sum(order_amount)', orders='n()', by='customer_status')
plan >> collect()   # opens customers/customer_city=Leeds/ only, reading 2 of its columns
```

Any join takes a scan or another lazy plan as its right table. In a lazy plan it is read
once, when the join runs (also when the left side streams), with the filters the planner
moved onto it - so a partitioned folder opens only the partitions they allow - and only
the columns the join and later steps use; a `semi_join()` or `anti_join()` reads just the
keys. The planner learns the right table's columns by running its plan on no rows (from
the file headers), without reading data. Outside a lazy plan the scan is read whole.

#### Files larger than memory: `collect(streaming=True)`

```python
plan = (scan_parquet('events/')
    >> filter('amount > 100')
    >> count('country', 'device', sort=True))
print(plan.explain(streaming=True))
# lazy plan for scan_parquet('events/'): 2 steps
#   reads 3 files, 3 at a time
#   reads 3 of 6 columns: device, amount, country
#   filters while reading: 'amount > 100'
#   streams chunks of up to 100,000 rows
#   step 1 runs on each chunk
#   step 2 adds up the results of each chunk (only those are kept)
#   ...
plan >> collect(streaming=True)              # chunk_size=100_000 rows by default
```

With `streaming=True` a scan reads its files in chunks. The first steps that work row by
row - filters, `define`s of row-wise expressions, `select`s of names, and left, inner,
semi and anti joins - run on each chunk, and only what they keep is held. Then:

- a `count()` or a `summarize` of `n()`, `count()`, `count(x)`, `sum`, `mean`, `min`,
  `max`, `first`, `last`, `any`, `all`, `prod`, `var`, `std` or `sem` of a column (with
  `group_by()`, `by=` or on the whole table) is computed per chunk and the partial
  results are combined, so only one row per group is held (`var`, `std` and `sem` from
  per-chunk counts, means and variances, which keeps their precision);
- a step that keeps only some rows keeps them as the chunks are read: `head(n)` (which
  then stops reading), `tail(n)`, `arrange(...) >> head(n)`, `slice_max()` /
  `slice_min()` with `n=` (also per group), `group_by() >> head(n)` and `distinct()`.

```python
top = (scan_parquet('events/')
    >> filter("device == 'mobile'")
    >> slice_max('amount', n=3, by='country'))
print(top.explain(streaming=True))
# lazy plan for scan_parquet('events/'): 2 steps
#   ...
#   step 1 runs on each chunk
#   step 2 keeps only the 3 rows with the largest amount of each group as the chunks are read
top >> collect(streaming=True)   # 9 rows held, however large the files
```

The rest of the plan runs on what was kept. The result is the same as `collect()`,
except that sums and means of decimals may differ in the last digits and CSV columns get
their types chunk by chunk (pass `dtype=` to fix them): when `head()` stops reading early,
a CSV column with no values in the rows read comes out as decimals.
`read_csv(path, chunksize=n)` gives the chunks of a CSV file directly.

#### Writing results: `sink_parquet()` / `sink_csv()`

```python
(scan_parquet('events/')
    >> filter('amount > 100')
    >> select('user_id', 'country', 'amount', 'date')
    >> sink_parquet('big_spends.parquet', compression='zstd'))   # returns None

scan_csv('sales/*.csv') >> sink_parquet('sales_by_store', partition_by='store')
# sales_by_store/store=a/part-0.parquet, sales_by_store/store=b/part-0.parquet, ...
scan_parquet('sales_by_store') >> filter("store == 'a'") >> collect()   # opens store=a/ only

scan_parquet('events/') >> count('country', 'device') >> sink_csv('counts.csv')
df >> sink_csv('snapshot.csv.gz')                     # eager data is written as it is
```

A sink ends a pipeline by writing its result to a file. When every step of a scan's
plan runs chunk by chunk (filters, row-wise `define`s, `select`s and left, inner, semi
and anti joins), each chunk is written as soon as it is ready, so neither the input nor
the result has to fit in memory. Other plans stream as far as they can, as
`collect(streaming=True)` does, and their result is written. The file has the column
types `collect()` would give: if a later chunk turns an integer column decimal or fills
in a column that was empty so far, the rows already written are written again with the
new type. `partition_by=` writes one file per value into `key=value` folders, all with the
same column types, which scans read back (and filter on without opening the other
folders). A folder that already holds files is replaced only with `overwrite=True`. Files
appear once they are complete; if the pipeline fails, nothing is left behind. Row labels
are not written; other options go to pyarrow's `ParquetWriter` or to `DataFrame.to_csv`.

### pandas-style expressions

```python
df >> filter('age > 30 and dept in ["Eng", "HR"]')        # and / or / not, in / not in
df >> filter('50_000 <= salary < 100_000')                # chained comparisons
df >> define(band='"senior" if age >= 40 else "junior"')  # element-wise if / else
```

Expressions are evaluated by PipeFrame itself, not `pandas.eval`, with pandas'
rules: `&` and `|` bind more loosely than comparisons, so `'a > 1 & b < 2'` means
`(a > 1) & (b < 2)`. An expression may span several lines.

### Tidy helpers

```python
df >> count('dept', sort=True)                     # rows per department, largest first
df >> drop('email', starts_with('tmp_'))           # the opposite of select()
df >> drop_na('salary')
df >> fill_na(0)                                   # fills numeric columns only
df >> fill_na(city='unknown')
readings >> arrange('time') >> group_by('sensor') >> fill('temp')   # carry the last reading forward
df >> group_by('dept') >> sample(n=1, random_state=0)               # one row per department
df >> group_by('dept') >> slice_max('salary', n=3)                  # three best paid per department
df >> slice_min('price / weight', prop=0.1)                         # cheapest 10% per kilo
df >> filter('active') >> pull('email')            # a Series
```

`where()` and `order_by()` are aliases of `filter()` and `arrange()`. `rename()`
also takes a `{old: new}` dict. Grouped data prints with a `# Groups: dept [3]` header.

### Reusable pipelines

Verbs are values. Compose them with `>>` *before* you have data, then apply the
pipeline to as many frames as you like:

```python
clean = filter('age > 0') >> define(salary_k='salary / 1000') >> arrange('-salary_k')
clean            # filter('age > 0') >> define(salary_k='salary / 1000') >> arrange('-salary_k')

q1_result = q1 >> clean
q2_result = q2 >> clean
report = clean >> group_by('dept') >> summarize(total='sum(salary_k)')
```

If a step fails, the error says which step and where (Python 3.11+):

```
PipeFrameExpressionError: Invalid expression: 'salry * 2' - name 'salry' is not defined. Did you mean 'salary'?
pipeframe: raised in pipeline step 2 of 3: define(z='salry * 2')
```

### Plain pandas in, PipeFrame out

```python
import pandas as pd

pd_df = pd.read_parquet('events.parquet')
pd_df >> filter('country == "UK"') >> head(5)     # no wrapping needed
```

Any pandas method that PipeFrame doesn't wrap is still available
(`df.nlargest(3, 'salary')`, `df['name'].str.len()`, ...).

### Local variables with `@`

```python
min_age = 30
depts = ['Eng', 'HR']
df >> filter('age > @min_age', 'dept in @depts')
```

`@` values are captured when the verb is created, so a reusable pipeline is not
changed by later reassignments.

### Expressions in `summarize`

```python
df >> group_by('store') >> summarize(
    revenue='sum(price * qty)',           # expression inside an aggregate
    margin_pct='mean(margin) * 100',      # arithmetic on aggregates
    spread='max(price) - min(price)',
    n='n()', products='n_distinct(sku)', p90='quantile(price, 0.9)',
)
```

### Your own verbs

```python
from pipeframe import verb

@verb
def add_bonus(df, rate=0.1):
    return df >> define(bonus=f'salary * {rate}')

df >> add_bonus(rate=0.2)      # pipe form
add_bonus(df, rate=0.2)        # eager form
```

### Column exclusion

```python
df >> select('-password', '-ssn')
df >> select('name:age', '-dept')
```

---

## 🔥 Advanced Features

### Conditional Logic

```python
# if_else for binary conditions
df >> define(
    status=if_else('salary > 60000', 'High', 'Standard'),
    category=if_else('age >= 30', 'Senior', 'Junior')
)

# case_when for multiple conditions
df >> define(
    grade=case_when(
        ('score >= 90', 'A'),
        ('score >= 80', 'B'),
        ('score >= 70', 'C'),
        ('score >= 60', 'D'),
        default='F'
    )
)
```

### GroupBy Operations

```python
# Summary by group
summary = (df
    >> group_by('department', 'location')
    >> summarize(
        headcount='count()',
        avg_salary='mean(salary)',
        total_sales='sum(sales)',
        top_performer='max(performance_score)'
    )
    >> arrange('-avg_salary')
)

# Multiple aggregations
analysis = (df
    >> group_by('product_category')
    >> summarize(
        units_sold='sum(quantity)',
        revenue='sum(price * quantity)',
        avg_price='mean(price)',
        num_transactions='count()'
    )
    >> define(
        avg_transaction_value='revenue / num_transactions'
    )
)
```

### Data Reshaping

```python
# Pivot wider (long to wide)
wide = (df
    >> pivot_wider(
        id_cols='student',
        names_from='subject',
        values_from='grade'
    )
)

# Pivot longer (wide to long)
long = (df
    >> pivot_longer(
        cols=['Q1_sales', 'Q2_sales', 'Q3_sales', 'Q4_sales'],
        names_to='quarter',
        values_to='sales'
    )
)

# Separate columns
separated = df >> separate('full_name', into=['first', 'last'], sep=' ')

# Unite columns
united = df >> unite('full_date', ['year', 'month', 'day'], sep='-')
```

### Column Selection Helpers

```python
# Select by pattern
df >> select(
    'id',
    starts_with('date_'),      # All columns starting with 'date_'
    ends_with('_amount'),      # All columns ending with '_amount'
    contains('price'),         # All columns containing 'price'
    matches(r'Q\d_sales')      # Regex pattern matching
)

# Column ranges
df >> select('id', 'name:salary')  # Select from 'name' to 'salary'

# By type, and leaving columns out
df >> select(of_type('number'), -starts_with('tmp_'))
```

### I/O Operations

```python
# Read from various sources
df = read_csv('data.csv')
df = read_excel('data.xlsx', sheet_name='Sales')
df = read_json('data.json', orient='records')
df = read_parquet('data.parquet')
df = read_sql('SELECT * FROM users', connection)
df = read_clipboard()  # Paste from spreadsheet!

# Write to different formats
df.to_csv('output.csv', index=False)
df.to_excel('report.xlsx', sheet_name='Results')
df.to_parquet('data.parquet', compression='gzip')
df.to_json('data.json', orient='records', lines=True)
```

---

## 🎯 Real-World Examples

### Sales Analysis Pipeline

```python
from pipeframe import *

# Load and analyze sales data
analysis = (
    read_csv('sales_data.csv')
    >> filter('date >= "2024-01-01" & revenue > 0')
    >> define(
        profit='revenue - cost',
        margin='profit / revenue * 100',
        quarter='pd.to_datetime(date).dt.quarter'
    )
    >> group_by('product_category', 'quarter')
    >> summarize(
        total_revenue='sum(revenue)',
        total_profit='sum(profit)',
        avg_margin='mean(margin)',
        num_sales='count()'
    )
    >> define(
        profit_per_sale='total_profit / num_sales'
    )
    >> arrange('-total_revenue')
)

# Export results
analysis.to_excel('quarterly_analysis.xlsx', sheet_name='Summary')
```

### Customer Segmentation

```python
# Segment customers by behavior
segments = (df
    >> filter('total_purchases > 0')
    >> define(
        avg_order_value='total_spent / total_purchases',
        recency_days='(pd.Timestamp.now() - last_purchase_date).dt.days',
        segment=case_when(
            ('avg_order_value > 100 & recency_days < 30', 'Premium Active'),
            ('avg_order_value > 100 & recency_days >= 30', 'Premium At Risk'),
            ('recency_days < 30', 'Standard Active'),
            ('recency_days < 90', 'At Risk'),
            default='Churned'
        )
    )
    >> group_by('segment')
    >> summarize(
        customers='count()',
        total_value='sum(total_spent)',
        avg_value='mean(total_spent)'
    )
)
```

### Data Cleaning Pipeline

```python
# Clean and standardize data
clean_data = (
    read_excel('messy_data.xlsx')
    >> filter('id.notna()')  # Remove rows without ID
    >> define(
        # Standardize text fields
        name='name.str.title().str.strip()',
        email='email.str.lower().str.strip()',
        # Parse dates
        signup_date='pd.to_datetime(signup_date)',
        # Fill missing values
        phone='phone.fillna("Not Provided")',
        # Create derived fields
        account_age_days='(pd.Timestamp.now() - signup_date).dt.days'
    )
    >> distinct('email', keep='first')  # Deduplicate by email
    >> arrange('signup_date')
)
```

---

## 🔒 Expression Validation

String expressions are parsed into a Python syntax tree and checked before
anything runs. They are then evaluated by PipeFrame, not `pandas.eval`, in a
namespace that holds only the referenced columns, `@variables`, PipeFrame's
functions and the `np`/`pd` proxies:

```python
# ✅ Allowed: column arithmetic, comparisons, numpy/pandas functions, string methods
df >> define(total='price * quantity', log_p='np.log(price)', up='name.str.upper()')
df >> filter('age > 30 & city == "NYC"')

# ❌ Rejected before execution
df >> define(bad="__import__('os').system('rm -rf /')")
# PipeFrameExpressionError: ... name '__import__' is not allowed
df >> define(bad="pd.io.common.os.getcwd()")
# PipeFrameExpressionError: ... module 'pandas.io' is not available
df >> define(bad="price.to_pickle('x.pkl')")
# PipeFrameExpressionError: ... attribute 'to_pickle' is not allowed in expressions
```

What is checked:

- Only expression syntax is accepted: no lambdas, comprehensions, walrus or f-strings.
- No private or dunder attributes, and no builtins.
- No file, pickle or network I/O. That rules out `read_*`, most `to_*`, `tofile` and `save`.
- No nested evaluation (`eval`, `query`, `pipe`), plotting or option changes.
- `np` and `pd` are proxies. Only an allow-list of submodules is exposed, such as `np.random`, `np.linalg` and `pd.api.types`.
- `@variables` must refer to data values (numbers, strings, lists, arrays), not modules or functions.

> ⚠️ Validation is defence in depth, **not a sandbox**. Expressions run in your
> Python process. Don't evaluate strings from untrusted users without your own
> review. Please report bypasses privately to the author.

---

## 📊 Performance

PipeFrame adds minimal overhead while dramatically improving code readability:

**Benchmarks (1M rows):**
- Filter operation: ~8% overhead
- GroupBy aggregation: ~12% overhead  
- Complex pipeline (5 operations): ~10% overhead

**Why the overhead is worth it:**
- 🧠 Reduced cognitive load
- 🐛 Fewer bugs from clearer intent
- ⚡ Faster development time
- 👥 Easier code review
- 📚 Better maintainability

---

## 🎓 Learning Resources

- **[Tutorial Notebook](examples/tutorial.ipynb)** - Complete walkthrough
- **[API Reference](docs/API.md)** - Detailed documentation
- **[Examples](examples/)** - Real-world use cases
- **[Contributing Guide](CONTRIBUTING.md)** - How to contribute
- **[Agent skill](skills/pipeframe/SKILL.md)** - Teaches AI coding agents to write correct PipeFrame code

### 🤖 PipeFrame for AI coding agents

[`skills/pipeframe/`](skills/pipeframe/) is an agent skill: a `SKILL.md` that coding
agents such as Claude Code load when a task involves PipeFrame. It covers the rules
agents most often get wrong:
- quoting text inside expressions, and passing values with `@variables`;
- which verbs keep the grouping;
- why `if_else()` values are constants;
- when to reach for scans, streaming and sinks.

Its `references/` folder lists every verb and explains large-data processing in
detail. Every example in it runs as part of the test suite. To use it with Claude
Code, copy the folder into your skills directory:

```bash
mkdir -p ~/.claude/skills && cp -r skills/pipeframe ~/.claude/skills/   # every project
mkdir -p .claude/skills && cp -r /path/to/pipeframe/skills/pipeframe .claude/skills/   # one project
```

---

## 🤝 Contributing

PipeFrame uses [uv](https://docs.astral.sh/uv/) for environments and
[ruff](https://docs.astral.sh/ruff/) for linting and formatting:

```bash
git clone https://github.com/Yasser03/pipeframe.git && cd pipeframe
uv sync                       # creates .venv with the dev tools
uv run pytest                 # tests
uv run ruff check --fix .     # lint (+ import sorting)
uv run ruff format .          # format
uv run mypy                   # types
uv run pre-commit install     # optional: run ruff on every commit
```

We welcome contributions! Here's how you can help:

1. 🐛 **Report bugs** - Open an issue
2. 💡 **Suggest features** - Share your ideas
3. 📝 **Improve docs** - Help others learn
4. 🔧 **Submit PRs** - Fix bugs or add features

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

---

## 📜 License

MIT License - see [LICENSE](LICENSE) file for details.

---

## 👨‍💻 Author

**Dr. Yasser Mustafa**

*AI & Data Science Specialist | Theoretical Physics PhD*

- 🎓 PhD in Theoretical Nuclear Physics
- 💼 10+ years in production AI/ML systems
- 🔬 48+ research publications
- 🏢 Experience: Government (Abu Dhabi), Media (Track24), Recruitment (Reed), Energy (ADNOC)
- 📍 Based in Newcastle Upon Tyne, UK
- ✉️ yasser.mustafan@gmail.com
- 🔗 [LinkedIn](https://www.linkedin.com/in/yasser-mustafa-phd-72886344/) | [GitHub](https://github.com/Yasser03)

**PipeFrame** was born from years of working with data pipelines in production environments, combining the elegance of R's tidyverse with Python's practicality.

---

## 🌟 Star History

If PipeFrame helps your work, please consider giving it a star! ⭐

---

## 📈 Roadmap

### Current (v0.3.0)
- ✅ Core verbs and operators
- ✅ Reusable, inspectable pipelines and custom `@verb`s
- ✅ AST-validated expressions with `@variables`, evaluated with pandas semantics
- ✅ Expression-aware `summarize`
- ✅ Joins: `left`, `right`, `inner`, `full`, `semi`, `anti` and `cross`, plus `bind_rows`/`bind_cols`
- ✅ Grouped `define`, `filter`, `arrange` and `select` with window functions
- ✅ Time-series helpers: `lag`/`lead`, `diff`, `pct_change`, rolling windows, `fill`
- ✅ `count`, `drop`, `pull`, `sample`, `drop_na`, `fill_na`
- ✅ `across()`, `if_any()`, `if_all()` and type-based selectors (`of_type`, `everything`, `-selector`)
- ✅ Time-based windows (`rolling_mean(x, '7D', on=date)`) and `floor_date()` time buckets
- ✅ `slice_max` / `slice_min`
- ✅ `complete()` / `full_seq()`, `nest()` / `unnest()` and the `plot()` verb
- ✅ Lazy pipelines that push filters before joins and drop unused columns
- ✅ Small multiples: `plot(..., facet='region')`
- ✅ `expand()` / `crossing()` grids and `reframe()` multi-row summaries
- ✅ Lazy scans: `scan_csv()` / `scan_parquet()` that read only the columns and rows a plan uses
- ✅ More lazy rewrites: filters past `define` and `select`, `arrange() >> head()` as a top-n
- ✅ Inequality and rolling joins: `join_by('date >= start')`, nearest-date (as-of) joins
- ✅ Per-verb grouping: `summarize(..., by='store')`, `define(..., by=...)`
- ✅ Multi-file scans: `scan_csv('sales/*.csv')` and partitioned folders, opening only the partitions a filter needs
- ✅ Streaming `collect(streaming=True)` for files larger than memory, with per-chunk summaries
- ✅ Rolling joins with a maximum gap: `closest(time >= quoted_at, max_gap='5min')`
- ✅ Sinks: `sink_parquet()` / `sink_csv()` write results chunk by chunk, with `partition_by=` folders
- ✅ Filters on grouping columns moved before grouped steps; column pruning for `join_by()` joins
- ✅ Streaming top-n, `head()` that stops reading, `slice_max()` / `slice_min()`, `distinct()`, and `var` / `std` / `sem` / `prod` combined per chunk
- ✅ Parquet files of a multi-file scan read in parallel (`threads=`)
- ✅ Scans as the right table of a join: `left_join(scan_parquet('customers/'), by='id')`, read with pushed filters and columns
- ✅ pandas 2.0 - 3.x support
- ✅ Comprehensive I/O and reshape operations

### Future (v1.0.0)
- [ ] Alternative backends running lazy plans (Polars, DuckDB)
- [ ] Distributed computing support
- [ ] Interactive data exploration tools
- [ ] SQL generation from pipes

---

## 💬 Community

- **Issues**: Report bugs or request features
- **Discussions**: Ask questions, share use cases

---

**Built with ❤️ for data scientists who value readability**

*Make your data speak naturally with PipeFrame* 🔄
