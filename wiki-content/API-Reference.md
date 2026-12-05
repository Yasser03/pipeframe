# API Reference

Complete reference for all PipeFrame functions and classes.

## Table of Contents

- [Core Classes](#core-classes)
- [Data Selection](#data-selection)
- [Data Filtering](#data-filtering)
- [Data Transformation](#data-transformation)
- [Grouping & Aggregation](#grouping--aggregation)
- [Window Functions](#window-functions)
- [Many Columns at Once](#many-columns-at-once)
- [Joining & Combining](#joining--combining)
- [Sorting & Ordering](#sorting--ordering)
- [Reshaping](#reshaping)
- [Charts](#charts)
- [Lazy Pipelines](#lazy-pipelines)
- [Utilities](#utilities)

---

## Core Classes

### DataFrame

PipeFrame's enhanced DataFrame class.

```python
from pipeframe import DataFrame

df = DataFrame(data, columns=None, index=None)
```

**Arguments:**
- `data`: dict, array, or pandas DataFrame
- `columns`: column labels (optional)
- `index`: row labels (optional)

**Returns:** PipeFrame DataFrame (fully compatible with pandas)

**Example:**
```python
df = DataFrame({'x': [1, 2, 3], 'y': [4, 5, 6]})
```

### Series

Enhanced Series class with pipe support.

```python
from pipeframe import Series

s = Series(data, index=None, name=None)
```

---

## Data Selection

### select()

Select columns from DataFrame.

```python
df >> select(*columns)
```

**Arguments:**
- `*columns`: Column names to select

**Special patterns:**
- `starts_with('prefix')`: Columns starting with prefix
- `ends_with('suffix')`: Columns ending with suffix
- `contains('text')`: Columns containing text
- `matches('regex')`: Columns matching regex
- `-column`: Exclude column

**Examples:**
```python
# Select specific columns
df >> select('name', 'age', 'salary')

# Select with patterns
df >> select(starts_with('sales_'))

# Exclude columns
df >> select('-temp', '-id')
```

---

## Data Filtering

### filter() / where()

Filter rows based on conditions.

```python
df >> filter(condition, ..., by=None)
df >> where(condition)  # Alias
```

**Arguments:**
- `condition`: String expression for filtering
- `by`: group for this step only: `filter('revenue == max(revenue)', by='store')`

**Examples:**
```python
# Simple condition
df >> filter('age > 25')

# Multiple conditions with &
df >> filter('age > 25 & salary > 50000')

# Or conditions with |
df >> filter('department == "Sales" | department == "IT"')

# String operations
df >> filter('name.str.startswith("A")')
df >> filter('city.str.contains("York")')

# IN operator
df >> filter('status in ["Active", "Pending"]')
```

---

## Data Transformation

### define() / mutate()

Create or modify columns.

```python
df >> define(**kwargs, by=None)
df >> mutate(**kwargs)  # Alias
```

**Arguments:**
- `**kwargs`: name=expression pairs
- `by`: group for this step only: `define(share='revenue / sum(revenue)', by='store')`

**Examples:**
```python
# Create new column
df >> define(bonus='salary * 0.1')

# Multiple columns
df >> define(
    bonus='salary * 0.1',
    total='salary + bonus',
    is_senior='age > 35'
)

# Complex expressions
df >> define(
    category='''
        "High" if amount > 1000 else
        "Medium" if amount > 500 else
        "Low"
    '''
)
```

### drop()

Drop columns.

```python
df >> drop(*columns)
```

**Examples:**
```python
df >> drop('temp_column')
df >> drop('col1', 'col2', 'col3')
df >> drop(starts_with('tmp_'))
```

### pull()

Extract one column as a Series.

```python
df >> pull(column=-1)   # a name or a position; the last column by default
```

### rename()

Rename columns.

```python
df >> rename(mapping=None, **kwargs)
```

**Examples:**
```python
# Using a dict: {old: new}
df >> rename({'old_name': 'new_name'})

# Using keywords: new='old', as in dplyr
df >> rename(new_name='old_name')
```

---

## Grouping & Aggregation

### group_by()

Group DataFrame by columns.

```python
df >> group_by(*columns)
```

**Examples:**
```python
df >> group_by('department')
df >> group_by('department', 'location')
```

Grouped data keeps its grouping through `define`, `filter`, `arrange` and
`select`, as in dplyr, so aggregates and [window functions](#window-functions)
work within each group:

```python
df >> group_by('department') >> filter('salary == max(salary)')   # top earner per department
df >> group_by('department') >> define(share='salary / sum(salary)')
```

### summarize() / summarise()

Aggregate grouped data.

```python
grouped_df >> summarize(**kwargs)
grouped_df >> summarise(**kwargs)  # British spelling
df >> summarize(**kwargs, by='store')  # grouped for this step only
```

**Arguments:**
- `**kwargs`: name='aggregation_function(column)' pairs
- `by`: column(s) to group by for this step only. `verb(..., by=cols)` is
  `group_by(cols) >> verb >> ungroup()`; `define`, `filter`, `reframe`, `slice_max`
  and `slice_min` take it too. It raises on data that is already grouped.

**Common aggregations:**
- `mean(column)`: Average
- `sum(column)`: Total
- `count()`: Count rows
- `min(column)`: Minimum
- `max(column)`: Maximum
- `std(column)`: Standard deviation
- `nunique(column)` / `n_distinct(column)`: Count unique values
- `median`, `var`, `quantile(column, q)`, `first`, `last`, ...

Aggregates can be combined: `'sum(price * qty)'`, `'max(x) - min(x)'`.

**Examples:**
```python
result = (df
    >> group_by('department')
    >> summarize(
        avg_salary='mean(salary)',
        total_employees='count()',
        max_salary='max(salary)'
    )
)
```

### count()

Count observations.

```python
df >> count(*columns, name='n', sort=False, wt=None)
```

**Examples:**
```python
# Count all rows
df >> count()

# Count by group
df >> count('department')
df >> count('department', 'location', sort=True)   # largest counts first

# Sum a column instead of counting rows
df >> count('department', wt='salary')
```

---

## Window Functions

Inside `define` and `filter` expressions, one value per row, computed within each
group after `group_by` (or over the whole frame):

| Function | Result |
|----------|--------|
| `lag(x, n=1)`, `lead(x, n=1)` | value `n` rows earlier / later |
| `diff(x)`, `pct_change(x)` | change since the previous row |
| `cumsum`, `cumprod`, `cummin`, `cummax`, `cummean` | running totals |
| `row_number()`, `min_rank(x)`, `dense_rank(x)`, `percent_rank(x)`, `cume_dist(x)`, `ntile(x, n)` | ranking; `desc(x)` ranks largest first |
| `rolling_mean(x, window)`, `rolling_sum`, `rolling_min`, `rolling_max`, `rolling_median`, `rolling_std`, `rolling_var` | moving windows; `window` is a row count, or a time span like `'7D'` with `on=date` |
| `coalesce(x, y, ...)` | first non-missing value |
| `round(x, digits)`, `floor_date(x, 'month')` | element-wise: rounding; start of the year / quarter / month / week / day / hour |

Aggregates such as `mean(x)` or `n()` are repeated on every row of the group.

```python
(sales
    >> arrange('date')
    >> group_by('store')
    >> define(
        prev='lag(revenue)',
        growth='pct_change(revenue)',
        running='cumsum(revenue)',
        week_avg='rolling_mean(revenue, 7, min_periods=1)',
        best='min_rank(desc(revenue))',
    ))

# Windows over time: the last 7 days, whatever the row order or gaps
sales >> group_by('store') >> define(week_avg="rolling_mean(revenue, '7D', on=date)")

# Monthly totals
sales >> define(month="floor_date(date, 'month')") >> group_by('store', 'month') >> summarize(revenue='sum(revenue)')
```

---

## Many Columns at Once

### across()

Apply one expression to several columns in `define()` or `summarize()`. `_`
stands for the column.

```python
across(columns, functions, names=None)   # inside define() or summarize()
```

**Examples:**
```python
# Replace columns
df >> define(across(['price', 'tax'], 'round(_, 2)'))

# New columns, named from {col} (and {fn} for several functions)
df >> define(across(of_type('number'), '_ / sum(_)', names='{col}_share'))

# Several summaries per column: salary_mean, salary_max, age_mean, age_max
df >> group_by('department') >> summarize(
    across(['salary', 'age'], {'mean': 'mean(_)', 'max': 'max(_)'})
)
```

### if_any() / if_all()

One condition over several columns, in `filter()`, `if_else()` or `case_when()`.

```python
df >> filter(if_any(starts_with('score_'), '_ > 90'))   # any score above 90
df >> filter(if_all(of_type('number'), '_ >= 0'))       # no negative numbers
```

---

## Joining & Combining

### left_join()

Left outer join.

```python
df >> left_join(y, by=None, *, left_on=None, right_on=None, suffix=('_x', '_y'), validate=None)
```

### right_join()

Right outer join.

```python
df >> right_join(y, by=None, *, left_on=None, right_on=None, suffix=('_x', '_y'), validate=None)
```

### inner_join()

Inner join.

```python
df >> inner_join(y, by=None, *, left_on=None, right_on=None, suffix=('_x', '_y'), validate=None)
```

### full_join()

Full outer join.

```python
df >> full_join(y, by=None, *, left_on=None, right_on=None, suffix=('_x', '_y'), validate=None)
```

`by` is a column name, a list of names, a `{x_name: y_name}` dict or a
[`join_by()`](#join_by); `on` is an alias. Without `by`, the columns the tables share
are used. The key columns appear once.

**Examples:**
```python
# Join on common column
result = orders >> left_join(customers, by='customer_id')

# Join on different column names
result = orders >> left_join(customers, by={'cust_id': 'id'})
result = orders >> left_join(customers, left_on='cust_id', right_on='id')

# Eager form
result = left_join(orders, customers, by='customer_id')
```

### semi_join() / anti_join()

Keep the rows of `x` that have (`semi_join`) or don't have (`anti_join`) a match
in `y`. No columns are added and rows are never duplicated.

```python
customers >> semi_join(orders, by='customer_id')   # customers who ordered
customers >> anti_join(orders, by='customer_id')   # customers who never did
```

### join_by()

Inequality, range and rolling (as-of) conditions for the `by=` of any join. Each
condition compares a column of `x` (on the left) with a column of `y`.

```python
join_by('store', 'date >= start')           # equal keys and an inequality (>, >=, <, <=)
join_by('between(date, start, end)')        # start <= date <= end
join_by('within(start, end, y_start, y_end)')   # x's range inside y's
join_by('overlaps(start, end, y_start, y_end)') # the ranges overlap
join_by('ticker', 'closest(time >= quoted_at)') # only the nearest match (ties kept)
join_by('ticker', "closest(time >= quoted_at, max_gap='5min')")  # ...if at most 5 minutes away
```

`bounds='[)'` (or `'(]'`, `'()'`) leaves the ends of `between`, `within` and `overlaps`
out. `x.` / `y.` prefixes name the table (`'y.start <= x.date'`) and backticks quote
unusual names. `max_gap=` drops the nearest match when it is further away (a time span
such as `'5min'` for dates and times, a number for numbers). Missing values never
match, matches are found by sorted search (no cross product), and columns compared
with an inequality are kept from both tables.

```python
events >> inner_join(periods, by=join_by('between(date, start, end)'))
trades >> left_join(quotes, by=join_by('ticker', 'closest(time >= quoted_at)'))
sales >> semi_join(promotions, by=join_by('store', 'between(date, promo_start, promo_end)'))
```

### cross_join()

Every combination of the rows of both tables.

```python
sizes >> cross_join(colours)
```

### bind_rows()

Concatenate DataFrames vertically.

```python
df >> bind_rows(*others, id=None)   # id='source' numbers the tables 1, 2, ...
```

### bind_cols()

Concatenate DataFrames horizontally.

```python
df >> bind_cols(*others)   # rows matched by position
```

---

## Sorting & Ordering

### arrange() / order_by()

Sort DataFrame by columns.

```python
df >> arrange(*columns)
df >> order_by(*columns)  # Alias
```

**Arguments:**
- `*columns`: Column names (prefix with `-` for descending)

**Examples:**
```python
# Ascending
df >> arrange('age')

# Descending (use - prefix)
df >> arrange('-salary')

# Multiple columns
df >> arrange('department', '-salary')
```

---

## Reshaping

### pivot_wider()

Pivot from long to wide format.

```python
df >> pivot_wider(id_cols, names_from, values_from)
```

### pivot_longer()

Pivot from wide to long format.

```python
df >> pivot_longer(cols, names_to='name', values_to='value')
```

**Examples:**
```python
# Wide to long
long_df = (wide_df
    >> pivot_longer(
        cols=['Q1', 'Q2', 'Q3', 'Q4'],
        names_to='quarter',
        values_to='sales'
    )
)

# Long to wide
wide_df = (long_df
    >> pivot_wider(
        id_cols='product',
        names_from='quarter',
        values_from='sales'
    )
)
```

### complete() / full_seq()

Add a row for every missing combination of values, e.g. weeks without sales.

```python
df >> complete(*columns, fill=None, explicit=True, **values)
```

**Examples:**
```python
# Every store in every week seen, with NA where there were no sales
sales >> complete('store', 'week')

# Every week from the first to the last, gaps filled with 0
sales >> complete('store', week=full_seq('week'), fill={'revenue': 0})

# Only the product/category pairs that exist, in every size
stock >> complete(('product', 'category'), size=['S', 'M', 'L'])
```

`full_seq(step)` takes a number (`1`, `0.5`) or a date unit (`'day'`, `'week'`,
`'month'`, `'quarter'`, `'year'`, `'hour'`, or a pandas frequency such as `'7D'`).

### nest() / unnest()

One row per group with a column of DataFrames, and back. `unnest()` also expands
list columns into one row per element.

```python
per_store = sales >> group_by('store') >> nest()        # store | data
per_store >> define(days=lambda d: d['data'].map(len))
per_store >> unnest('data')
orders >> unnest('items', keep_empty=True)               # keep orders without items
```

### expand() / crossing()

The grid of combinations that `complete()` fills in, without the other columns;
`crossing()` builds one from scratch.

```python
df >> expand(*columns, **values)
crossing(*tables, **values)          # returns a DataFrame
```

**Examples:**
```python
# Every store x every week seen
sales >> expand('store', 'week')

# Store-weeks with no sales
sales >> expand('store', 'week') >> anti_join(sales, by=['store', 'week'])

# A new column of values in the order given
stock >> expand(('product', 'category'), size=['S', 'M', 'L'])

# Every combination, deduplicated and sorted
crossing(store=['a', 'b'], size=['S', 'M', 'L'])
```

### reframe()

Like `summarize()`, but each output may give several rows per group: quantiles,
top-n values, distinct values. Length-1 outputs are repeated; the result is ungrouped.

```python
df >> group_by(*cols) >> reframe(**outputs)
```

**Examples:**
```python
# Three quantiles per department, labelled
employees >> group_by('dept') >> reframe(q=[0.25, 0.5, 0.75], salary='quantile(salary, [0.25, 0.5, 0.75])')

# The three best days of each store
sales >> group_by('store') >> reframe(top='revenue.nlargest(3)')
```

---

## Charts

### plot()

End a pipeline with a matplotlib chart; returns the Axes. Needs `pip install "pipeframe[plot]"`.

```python
df >> plot(x=None, y=None, kind='line', color=None, facet=None, ncols=None, title=None, ax=None, **kwargs)
```

`kind` is `'line'`, `'scatter'`, `'bar'`, `'barh'`, `'area'`, `'hist'` or `'box'`.
`facet=` draws small multiples, one panel per value, with shared axes, one legend
and the same colour for a series in every panel; it returns an array of Axes.

**Examples:**
```python
# One line per store, drawn in date order
sales >> group_by('store') >> plot('date', 'revenue')

# Expressions work as in define()
sales >> plot('date', "rolling_mean(revenue, '7D', on=date)", color='store')

# Bars of a summary
sales >> group_by('store') >> summarize(total='sum(revenue)') >> plot('store', 'total', kind='bar')

# Distributions
employees >> plot(y='salary', kind='box', color='dept')

# Small multiples: one panel per month, two per row
sales >> plot('date', 'revenue', color='store', facet='month', ncols=2)
```

---

## Lazy Pipelines

### lazy() / collect()

Record the verbs, then run an optimised plan with the same result: row-wise filters
move before joins, sorts, groupings, row-wise `define`s and `select`s, and filters on
grouping columns move before the grouped steps (`summarize`, `count`, ...);
`arrange('col') >> head(n)` runs as a top-n that sorts only the rows that can be among
the first `n`; and joins only carry the columns used later (when the pipeline ends
with `select`, `summarize`, `count` or `pull`). The right table of a join can be a scan
or another lazy plan: it is read once, when the join runs, with the filters moved onto
it and only the columns the join needs.

```python
plan = lazy(df) >> verb >> ...
plan.explain()          # the plan, and why each step moved
plan >> collect()       # or plan.collect()
```

**Examples:**
```python
plan = (lazy(orders)
    >> left_join(customers, by='customer_id')
    >> filter('order_amount > 100', "customer_city == 'Leeds'")
    >> group_by('customer_status')
    >> summarize(total='sum(order_amount)'))
print(plan.explain())   # order_amount > 100 runs before the join
result = plan >> collect()

# collect() does nothing on data that is not lazy
orders >> filter('order_amount > 100') >> collect()
```

### scan_csv() / scan_parquet()

Start a lazy plan from files and read only what the plan uses: the columns it reads
(when it ends with `select`, `summarize`, `count` or `pull`) and, for Parquet, the row
groups that simple filters at its start (`"country == 'UK'"`, `'amount > @low'`) do
not rule out. Options go to `read_csv()` / `read_parquet()`.

`path` can also be a pattern (`'sales/*.csv'`), a folder or a list of paths: the files
are stacked as `bind_rows()` would, and `id='file'` adds the file of each row.
`key=value` folder names (`events/country=UK/part-0.parquet`) become columns, and
filters on them leave out the files they rule out (`hive_partitioning=False` turns
this off). Parquet files are read several at a time, in threads (`threads=` sets how
many; by default the number of CPUs, at most 8); CSV files one at a time unless you pass
`threads=`, which helps when reading waits on network drives or cloud storage.

```python
plan = (scan_parquet('events.parquet')
    >> filter("country == 'UK'", 'amount > 100')
    >> summarize(total='sum(amount)', by='device'))
print(plan.explain())   # reads 3 of 6 columns; filters while reading
result = plan >> collect()

scan_csv('sales.csv') >> filter('revenue > 0') >> count('store') >> collect()
scan_csv('sales/*.csv', id='file') >> count('file') >> collect()
scan_parquet('events/') >> filter("country == 'UK'") >> collect()   # opens country=UK only

# a scan as the right table of a join: opens customers/customer_city=Leeds/ only
(lazy(orders)
    >> inner_join(scan_parquet('customers/'), by='customer_id')
    >> filter("customer_city == 'Leeds'")
    >> count('customer_status')
    >> collect())
```

### collect(streaming=True)

Read a scan in chunks, for files larger than memory. Filters, row-wise `define`s,
`select`s and left, inner, semi and anti joins at the start of the plan run on each
chunk. Right after them:

- a `count()` or a `summarize` of `n()`, `sum`, `mean`, `min`, `max`, `first`, `last`,
  `any`, `all`, `prod`, `var`, `std` or `sem` is computed per chunk and combined;
- `head(n)` (which stops reading), `tail(n)`, `arrange() >> head(n)`, `slice_max()` /
  `slice_min()` with `n=`, `group_by() >> head(n)` and `distinct()` keep their rows as
  the chunks are read.

The result is the same as `collect()` (sums of decimals may differ in the last digits).

```python
plan = scan_parquet('events/') >> filter('amount > 100') >> count('country', 'device')
print(plan.explain(streaming=True))   # which steps run on each chunk
plan >> collect(streaming=True, chunk_size=100_000)

# the 3 largest amounts per country, holding only those rows
scan_parquet('events/') >> slice_max('amount', n=3, by='country') >> collect(streaming=True)
```

### sink_parquet() / sink_csv()

End a pipeline by writing its result to a file (the pipeline returns `None`). When
every step of a scan's plan runs on each chunk, each chunk is written as soon as it is
ready, so neither the input nor the result has to fit in memory; other plans stream as
far as they can and their result is written. The file has the column types `collect()`
would give. `partition_by=` writes `key=value` folders with one file per value, which
the scans read back; `overwrite=True` replaces a folder that already holds files.
Files appear only once complete. Options go to pyarrow's `ParquetWriter` or to
`DataFrame.to_csv`.

```python
(scan_csv('sales/*.csv')
    >> filter('revenue > 500')
    >> sink_parquet('big_sales.parquet', compression='zstd'))

scan_parquet('events/') >> sink_parquet('by_device', partition_by='device')
scan_parquet('by_device') >> filter("device == 'mobile'") >> collect()   # opens device=mobile only

scan_parquet('events/') >> count('country') >> sink_csv('countries.csv')
scan_csv('sales.csv').sink_csv('sales.csv.gz')   # LazyFrame method; gzip from the name
```

---

## Utilities

### head()

Return first n rows.

```python
df >> head(n=5)
```

### tail()

Return last n rows.

```python
df >> tail(n=5)
```

### sample()

Random sample of rows.

```python
df >> sample(n=None, frac=None, *, replace=False, weights=None, random_state=None)
```

**Examples:**
```python
# Sample 10 rows
df >> sample(n=10)

# Sample 10% of rows, reproducibly
df >> sample(frac=0.1, random_state=0)

# Two rows from every group
df >> group_by('department') >> sample(n=2)
```

### slice_max() / slice_min()

The rows with the largest / smallest values, per group on grouped data.

```python
df >> slice_max(order_by, n=1, prop=None, with_ties=True)
```

**Examples:**
```python
df >> slice_max('salary', n=3)                    # three best paid
df >> group_by('department') >> slice_max('salary')   # best paid per department
df >> slice_min('price / weight', prop=0.1)       # cheapest 10% per kilo
```

### distinct()

Remove duplicate rows.

```python
df >> distinct(*columns)
```

**Examples:**
```python
# Remove all duplicate rows
df >> distinct()

# Remove duplicates based on columns
df >> distinct('customer_id', 'date')
```

### drop_na()

Drop rows with missing values.

```python
df >> drop_na(*columns, how='any')
```

**Examples:**
```python
# Drop rows with any NA
df >> drop_na()

# Drop rows with NA in specific columns
df >> drop_na('critical_column')
```

### fill_na()

Fill missing values.

```python
df >> fill_na(value, **kwargs)   # alias: replace_na
```

**Examples:**
```python
# Fill missing numbers with 0 (text columns are left alone)
df >> fill_na(0)

# Fill specific columns
df >> fill_na(age=0, salary=50000)
```

### fill()

Carry the previous (or next) known value into gaps, within groups.

```python
df >> fill(*columns, direction='down')   # 'down', 'up', 'downup' or 'updown'
```

**Example:**
```python
readings >> arrange('time') >> group_by('sensor') >> fill('temp')
```

### peek()

View intermediate results (for debugging).

```python
df >> peek(arg=None, n=5, where='head')   # arg: a message or a row count
```

**Example:**
```python
result = (df
    >> filter('age > 25')
    >> peek(n=3)  # Shows first 3 rows
    >> define(bonus='salary * 0.1')
    >> peek()  # Shows first 5 rows
)
```

---

## Column Selectors

### starts_with()

Select columns starting with prefix.

```python
df >> select(starts_with('sales_'))
```

### ends_with()

Select columns ending with suffix.

```python
df >> select(ends_with('_total'))
```

### contains()

Select columns containing text.

```python
df >> select(contains('amount'))
```

### matches()

Select columns matching regex pattern.

```python
df >> select(matches(r'\d{4}'))  # Columns with 4 digits
```

### everything() / of_type()

Every column, or the columns of a kind: `'number'`, `'string'`, `'datetime'`,
`'timedelta'`, `'bool'` or `'category'`.

```python
df >> select(of_type('number'))
df >> summarize(across(of_type('number'), 'mean(_)'))
```

### Leaving columns out

A `-` in front of a selector, or of a column name, excludes its columns:

```python
df >> select(of_type('number'), -starts_with('tmp_'))
df >> select('-password')
```

---

## More Information

- [Quick Start Guide](Quick-Start) - Learn the basics
- [Examples](Examples) - Real-world use cases
- [FAQ](FAQ) - Common questions

**Need help?** Open an issue https://github.com/Yasser03/pipeframe/issues
