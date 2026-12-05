# PipeFrame API Reference

**Version:** 0.3.0 (unreleased)

Complete API documentation for PipeFrame - the modern, intuitive data manipulation library for Python.

---

## Table of Contents

0. [Verbs and Pipelines](#verbs-and-pipelines)

1. [Core Classes](#core-classes)
   - [DataFrame](#dataframe)
   - [Series](#series)
   - [GroupBy](#groupby)
2. [Data Manipulation Verbs](#data-manipulation-verbs)
   - [filter()](#filter)
   - [define()](#define)
   - [select()](#select)
   - [arrange()](#arrange)
   - [rename()](#rename)
   - [distinct()](#distinct)
3. [Aggregation Verbs](#aggregation-verbs)
   - [group_by()](#group_by)
   - [summarize()](#summarize)
   - [ungroup()](#ungroup)
   - [Grouped verbs](#grouped-verbs)
   - [Grouping for one step: by=](#grouping-for-one-step-by)
4. [Expression Functions](#expression-functions)
   - [Aggregates](#aggregates)
   - [Window functions](#window-functions)
   - [Element-wise helpers](#element-wise-helpers)
   - [Operators](#operators)
5. [Joins](#joins)
   - [Mutating joins](#mutating-joins)
   - [Filtering joins](#filtering-joins)
   - [join_by(): inequality, range and rolling joins](#join_by-inequality-range-and-rolling-joins)
   - [cross_join()](#cross_join)
   - [bind_rows() and bind_cols()](#bind_rows-and-bind_cols)
6. [Rows, Columns and Missing Values](#rows-columns-and-missing-values)
   - [count()](#count)
   - [drop() and pull()](#drop-and-pull)
   - [sample()](#sample)
   - [slice_max() and slice_min()](#slice_max-and-slice_min)
   - [drop_na(), fill_na() and fill()](#drop_na-fill_na-and-fill)
   - [complete() and full_seq()](#complete-and-full_seq)
   - [expand() and crossing()](#expand-and-crossing)
   - [reframe()](#reframe)
   - [nest() and unnest()](#nest-and-unnest)
7. [Reshape Operations](#reshape-operations)
   - [pivot_longer()](#pivot_longer)
   - [pivot_wider()](#pivot_wider)
   - [melt()](#melt)
   - [separate()](#separate)
   - [unite()](#unite)
8. [Conditional Functions](#conditional-functions)
   - [if_else()](#if_else)
   - [case_when()](#case_when)
9. [Column Selection Helpers](#column-selection-helpers)
   - [across()](#across)
   - [if_any() and if_all()](#if_any-and-if_all)
10. [Charts](#charts)
    - [plot()](#plot)
11. [Lazy Pipelines](#lazy-pipelines)
    - [lazy() and collect()](#lazy-and-collect)
    - [scan_csv() and scan_parquet()](#scan_csv-and-scan_parquet)
    - [Joining a scan](#joining-a-scan)
    - [Streaming: collect(streaming=True)](#streaming-collectstreamingtrue)
    - [Sinks: sink_parquet() and sink_csv()](#sinks-sink_parquet-and-sink_csv)
12. [I/O Operations](#io-operations)
13. [Utility Functions](#utility-functions)

---

## Verbs and Pipelines

Every verb (`filter`, `define`, `select`, ...) returns a `Verb`: a reusable,
printable step. Verbs compose with `>>` into a `Pipeline` before any data is
involved:

```python
from pipeframe import Pipeline, Verb, verb

clean = filter('revenue > 0') >> define(margin='profit / revenue')
clean                 # filter('revenue > 0') >> define(margin='profit / revenue')
len(clean)            # 2
clean[0]              # filter('revenue > 0')
q1 >> clean           # apply to a PipeFrame or plain pandas DataFrame
```

Custom verbs work piped and eager:

```python
@verb
def top_n(df, column, n=5):
    return df >> arrange(f'-{column}') >> head(n)

df >> top_n('salary', n=3)
top_n(df, 'salary', n=3)
```

When a step fails, the exception carries a note naming the step (Python 3.11+).

---

## Core Classes

### DataFrame

The main data structure in PipeFrame, wrapping pandas DataFrame with enhanced functionality.

#### Constructor

```python
DataFrame(data=None, index=None, columns=None, **kwargs)
```

**Parameters:**
- `data` : dict, list, ndarray, DataFrame, or Series
  - Data to construct DataFrame from
- `index` : Index or array-like
  - Index to use for resulting frame
- `columns` : Index or array-like
  - Column labels
- `**kwargs` : Additional arguments passed to pandas DataFrame

**Returns:**
- `DataFrame` : PipeFrame DataFrame object

**Examples:**

```python
from pipeframe import DataFrame

# From dictionary
df = DataFrame({
    'name': ['Alice', 'Bob', 'Charlie'],
    'age': [25, 30, 35],
    'salary': [50000, 60000, 70000]
})

# From pandas DataFrame
import pandas as pd
pdf = pd.DataFrame({'x': [1, 2, 3], 'y': [4, 5, 6]})
df = DataFrame(pdf)

# From list of dictionaries
df = DataFrame([
    {'name': 'Alice', 'age': 25},
    {'name': 'Bob', 'age': 30}
])
```

#### Pipe Operator (`>>`)

Chain operations using the `>>` operator.

```python
df >> operation
```

**Parameters:**
- `operation` : Callable
  - Function to apply to the DataFrame

**Returns:**
- `DataFrame` or `GroupBy` : Result of the operation

**Examples:**

```python
result = (df
    >> filter('age > 25')
    >> define(bonus='salary * 0.1')
    >> select('name', 'bonus')
)
```

#### Properties

- **`shape`** : tuple - Dimensions of the DataFrame (rows, columns)
- **`columns`** : Index - Column labels  
- **`index`** : Index - Row labels
- **`dtypes`** : Series - Data types of each column
- **`empty`** : bool - Whether DataFrame is empty
- **`size`** : int - Number of elements

#### Methods

**`head(n=5)`**
- Return first `n` rows
- **Returns:** DataFrame

**`tail(n=5)`**
- Return last `n` rows  
- **Returns:** DataFrame

**`copy()`**
- Make a deep copy
- **Returns:** DataFrame

**`to_pandas()`**
- Convert to pandas DataFrame
- **Returns:** pd.DataFrame

**I/O Methods:**
- `to_csv(path, **kwargs)` - Write to CSV file
- `to_excel(path, **kwargs)` - Write to Excel file
- `to_json(path, **kwargs)` - Write to JSON file
- `to_parquet(path, **kwargs)` - Write to Parquet file

---

### Series

One-dimensional labeled array, similar to pandas Series.

#### Constructor

```python
Series(data=None, index=None, name=None, **kwargs)
```

**Parameters:**
- `data` : array-like, dict, or scalar
  - Data for the Series
- `index` : array-like or Index
  - Index labels
- `name` : str
  - Name for the Series
- `**kwargs` : Additional arguments

**Examples:**

```python
from pipeframe import Series

# From list
s = Series([1, 2, 3, 4, 5])

# From dict
s = Series({'a': 1, 'b': 2, 'c': 3})

# With index and name
s = Series([10, 20, 30], index=['x', 'y', 'z'], name='values')
```

#### Methods

**`to_frame(name=None)`**
- Convert Series to DataFrame
- **Parameters:** `name` (str) - Column name for resulting DataFrame
- **Returns:** DataFrame

**`to_pandas()`**
- Convert to pandas Series
- **Returns:** pd.Series

---

### GroupBy

Grouped data structure for split-apply-combine operations. It prints with a
`# Groups: dept [3]` header and keeps its grouping through `define`, `filter`,
`arrange`, `select`, `drop`, `drop_na`, `fill_na` and `fill`
(see [Grouped verbs](#grouped-verbs)).

#### Properties

**`group_columns`**
- The grouping columns, as a list

#### Methods

**`summarize(**aggregations)`**
- Aggregate grouped data
- See [summarize()](#summarize) for details

**`ungroup()`**
- Remove grouping
- **Returns:** DataFrame

**`head(n=5)`**
- First `n` rows of each group
- **Returns:** DataFrame

**`tail(n=5)`**
- Last `n` rows of each group
- **Returns:** DataFrame

---

## Data Manipulation Verbs

### filter()

Filter rows based on conditions.

```python
filter(*conditions: str | Callable, by=None) -> Verb
filter_rows(df, *conditions) -> DataFrame      # eager form
```

**Parameters:**
- `*conditions` : str or callable
  - Boolean expressions or functions `df -> boolean Series`. Several conditions are combined with AND.
  - Missing values (`NA`) in the result count as `False`.
- `by` : str or list, optional - [group for this step only](#grouping-for-one-step-by)

**Returns:**
- `Verb` : Reusable step that filters a DataFrame

**Examples:**

```python
# Single condition
df >> filter('age > 30')

# Multiple conditions with &
df >> filter('age > 30 & salary > 50000')

# Using OR
df >> filter('(age < 25) | (age > 60)')

# String matching
df >> filter('name.str.contains("Alice")')

# Not null
df >> filter('email.notna()')

# Several conditions (AND) and callables
df >> filter('age > 30', lambda d: d['salary'] > d['salary'].median())

# Local variables
min_age, cities = 30, ['NYC', 'LA']
df >> filter('age > @min_age & city in @cities')
```

**Notes:**
- Expressions are validated, then evaluated by PipeFrame with pandas' rules
  (see [Operators](#operators)).
- Supports all pandas comparison operators: `>`, `<`, `>=`, `<=`, `==`, `!=`
- Use `&` / `and` for AND, `|` / `or` for OR, `~` / `not` for NOT
- `&` and `|` bind more loosely than comparisons: `'a > 1 & b < 2'` is `(a > 1) & (b < 2)`
- Aggregates compare each row with its group after `group_by`:
  `df >> group_by('dept') >> filter('salary > mean(salary)')`
- One condition over many columns: `filter(if_any(starts_with('score_'), '_ > 90'))`
  (see [if_any() and if_all()](#if_any-and-if_all))
- `where()` is an alias

---

### define()

Create or modify columns.

```python
define(*across_items, by=None, **columns) -> Verb
```

**Parameters:**
- `**columns` : str or Callable
  - Column definitions as keyword arguments
  - Values can be string expressions or callable functions
- `*across_items` : [`across()`](#across) items
- `by` : str or list, optional - [group for this step only](#grouping-for-one-step-by)

**Returns:**
- `Verb` : a step that adds/modifies columns in a DataFrame

**Examples:**

```python
# Simple arithmetic
df >> define(total='price * quantity')

# Multiple columns
df >> define(
    revenue='price * quantity',
    profit='revenue - cost',
    margin='profit / revenue * 100'
)

# Using pandas functions
df >> define(
    month='pd.to_datetime(date).dt.month',
    year='pd.to_datetime(date).dt.year'
)

# String operations
df >> define(
    upper_name='name.str.upper()',
    email='name.str.lower() + "@example.com"'
)

# Callable functions
df >> define(
    category=lambda df: df['value'].apply(lambda x: 'high' if x > 100 else 'low')
)

# Conditional with if_else, or a Python conditional expression
df >> define(
    status=if_else('age >= 18', 'adult', 'minor'),
    band='"senior" if age >= 40 else "junior"',
)

# Aggregates and window functions (per group after group_by)
df >> group_by('dept') >> define(
    vs_avg='salary - mean(salary)',
    rank='min_rank(desc(salary))',
)
```

**Supported in Expressions:**
- Pandas module functions: `pd.to_datetime()`, `pd.cut()`, etc.
- NumPy functions: `np.sqrt()`, `np.log()`, etc.
- DataFrame column operations
- String methods: `.str.upper()`, `.str.contains()`, etc.
- DateTime methods: `.dt.year`, `.dt.month`, etc.
- [Aggregates and window functions](#expression-functions): `mean()`, `lag()`, `cumsum()`, ...

Columns are created in order, so a later column can use an earlier one.

---

### select()

Choose columns to keep.

```python
select(*columns) -> Verb
```

**Parameters:**
- `*columns` : str
  - Column names or selection helpers

**Returns:**
- `Verb` : a step that selects columns from a DataFrame

**Examples:**

```python
# Basic selection
df >> select('name', 'age', 'salary')

# Using helpers
df >> select(
    'id',
    starts_with('date_'),
    ends_with('_amount'),
    contains('price')
)

# Column ranges
df >> select('name:salary')  # All columns from 'name' to 'salary'

# Regex patterns
df >> select('id', matches(r'Q\d_sales'))

# Everything except
df >> select('-age', '-salary')  # Remove these columns
```

**Selection Helpers:**
- `starts_with(prefix)` - Columns starting with prefix
- `ends_with(suffix)` - Columns ending with suffix  
- `contains(pattern)` - Columns containing pattern
- `matches(pattern)` - Columns matching regex pattern

---

### arrange()

Sort rows by column values.

```python
arrange(*columns) -> Verb
```

**Parameters:**
- `*columns` : str
  - Column names to sort by
  - Prefix with `-` for descending order

**Returns:**
- `Verb` : a step that sorts a DataFrame

**Examples:**

```python
# Single column ascending
df >> arrange('age')

# Descending
df >> arrange('-salary')

# Multiple columns
df >> arrange('department', '-salary', 'name')

# Mixed ascending/descending
df >> arrange('city', '-age', 'name')
```

---

### rename()

Rename columns.

```python
rename(mapping=None, /, **renames) -> Verb
```

**Parameters:**
- `mapping` : dict, optional
  - `{old_name: new_name}`, as in `pandas.DataFrame.rename`
- `**renames` : str
  - `new_name='old_name'` pairs, as in dplyr

**Returns:**
- `Verb` : a step that renames columns in a DataFrame

**Examples:**

```python
# Single column
df >> rename(customer_name='name')

# Multiple columns
df >> rename(
    emp_id='id',
    emp_name='name',
    emp_age='age'
)

# Chain with other operations
df >> rename(total_sales='sales') >> filter('total_sales > 1000')

# A dict maps old names to new ones
df >> rename({'id': 'emp_id', 'name': 'emp_name'})
```

---

### distinct()

Keep only unique rows.

```python
distinct(*columns, keep='first') -> Verb
```

**Parameters:**
- `*columns` : str, optional
  - Columns to consider for uniqueness
  - If empty, considers all columns
- `keep` : {'first', 'last', False}, default 'first'
  - Which duplicate to keep

**Returns:**
- `Verb` : a step that removes duplicates from a DataFrame

**Examples:**

```python
# All columns
df >> distinct()

# Specific columns
df >> distinct('customer_id')

# Multiple columns
df >> distinct('product', 'store', 'date')

# Keep last occurrence
df >> distinct('email', keep='last')

# Remove all duplicates
df >> distinct('id', keep=False)
```

---

## Aggregation Verbs

### group_by()

Group data by column values.

```python
group_by(*columns) -> Verb
```

**Parameters:**
- `*columns` : str
  - Column names to group by

**Returns:**
- `Verb` : a step that creates a GroupBy object

**Examples:**

```python
# Single column
df >> group_by('category')

# Multiple columns
df >> group_by('category', 'region', 'year')

# Combined with summarize
df >> group_by('department') >> summarize(
    avg_salary='mean(salary)',
    count='count()'
)
```

---

### summarize()

Aggregate grouped data.

```python
summarize(*across_items, by=None, **aggregations) -> Verb
```

**Parameters:**
- `**aggregations` : str
  - Aggregation specifications as keyword arguments
  - Format: `new_col='function(column)'`
- `by` : str or list, optional - [group for this step only](#grouping-for-one-step-by):
  `summarize(total='sum(revenue)', by='store')`

**Returns:**
- `Verb` : a step that aggregates a GroupBy or DataFrame

**Aggregation Functions:**
- `n()` / `count()` - Count rows
- `count(col)` - Count non-null values of `col`
- `n_distinct(col)` / `nunique(col)` - Number of distinct values
- `sum(col)` - Sum values
- `mean(col)` - Average
- `median(col)` - Median
- `min(col)` - Minimum
- `max(col)` - Maximum
- `std(col)` - Standard deviation
- `var(col)` - Variance
- `first(col)` - First value
- `last(col)` - Last value
- `quantile(col, q)` - Quantile (`q` is a number)
- `prod`, `sem`, `skew`, `any`, `all`

Aggregates can be combined with arithmetic and can take expressions:
`'sum(price * qty)'`, `'mean(margin) * 100'`, `'max(x) - min(x)'`,
`'sum(sales) * @fx_rate'`. A callable receives each group as a DataFrame:
`top=lambda g: g['score'].nlargest(3).mean()`. Output columns follow the
argument order.

**Examples:**

```python
# Basic aggregation
df >> group_by('category') >> summarize(
    total='sum(sales)',
    avg='mean(price)',
    count='count()'
)

# Multiple aggregations
df >> group_by('region', 'product') >> summarize(
    total_revenue='sum(revenue)',
    total_units='sum(units)',
    avg_price='mean(price)',
    max_price='max(price)',
    min_price='min(price)',
    num_transactions='count()'
)

# Without grouping (overall statistics)
df >> summarize(
    total_sales='sum(sales)',
    avg_price='mean(price)'
)

# With post-aggregation calculations
df >> group_by('category') >> summarize(
    total='sum(sales)',
    count='count()'
) >> define(
    avg_per_item='total / count'
)

# Or directly, in one step
df >> group_by('category') >> summarize(avg_per_item='sum(sales) / n()')
```

---

### ungroup()

Remove grouping from a GroupBy object.

```python
ungroup() -> Verb
```

**Returns:**
- `Verb` : a step that converts GroupBy to DataFrame

**Examples:**

```python
df >> group_by('category') >> ungroup()

# After aggregation
result = (df
    >> group_by('dept')
    >> summarize(avg='mean(salary)')
    >> ungroup()
    >> arrange('-avg')
)
```

---

### Grouped verbs

After `group_by()`, these verbs work within each group and keep the grouping, as in dplyr:

| Verb | Per group |
|------|-----------|
| `define()` | aggregates and window functions use the rows of the group; `if_else`, `case_when` and callables are evaluated per group |
| `filter()` | aggregates compare each row with its group |
| `arrange()` | sorts the whole frame; `by_group=True` sorts by the grouping columns first |
| `select()`, `drop()` | grouping columns are always kept |
| `fill()` | values are carried only within a group |

`summarize()`, `count()`, `head()`, `tail()` and `sample()` return ungrouped frames.
Rows whose grouping value is missing belong to no group. Aggregates and window
functions give `NA` on such rows.

```python
(sales
    >> group_by('store')
    >> filter('n() >= 7')                     # stores with at least a week of data
    >> arrange('date', by_group=True)
    >> define(prev='lag(revenue)', growth='pct_change(revenue)')
    >> ungroup())
```

### Grouping for one step: by=

`define`, `filter` / `where`, `summarize`, `reframe`, `slice_max` and `slice_min` take
`by=`, a column name or a list of names. `verb(..., by=cols)` is
`group_by(cols) >> verb >> ungroup()`, like dplyr's `.by`: the verb runs per group
and the result is never grouped. Rows keep their order and index (except for
`summarize` and `reframe`, which give one or more rows per group).

```python
sales >> summarize(total='sum(revenue)', days='n()', by='store')
sales >> define(share='revenue / sum(revenue)', by='store')
sales >> filter('revenue == max(revenue)', by=['store', 'month'])
sales >> slice_max('revenue', n=2, by='store')
sales >> reframe(top='revenue.nlargest(3)', by='store')
```

On grouped data `by=` raises a `PipeFrameValueError`: leave it out, or `ungroup()`
first. An empty list or a missing column also raises.

---

## Expression Functions

These functions can be used in the string expressions of `define`, `filter`,
`summarize`, `if_else` and `case_when`. After `group_by` they work within each
group; without it they use the whole frame.

### Aggregates

One value per group. In `define` and `filter` it is repeated on every row of
the group. In `summarize` it becomes one row per group.

| Function | Result |
|----------|--------|
| `n()` / `count()` | number of rows |
| `count(x)` | number of non-missing values |
| `n_distinct(x)` / `nunique(x)` | number of distinct values |
| `sum`, `mean`, `median`, `min`, `max`, `prod` | as in pandas, missing values skipped |
| `std`, `var`, `sem`, `skew` | spread and shape |
| `quantile(x, q)` | the `q` quantile |
| `first(x)`, `last(x)` | first / last value |
| `any(x)`, `all(x)` | for boolean columns |

`max(a, b)` and `min(a, b)` are errors: use `np.maximum(a, b)` / `np.minimum(a, b)`
for the element-wise version.

### Window functions

One value per row, computed from the rows of the group in their current order.
Use `arrange()` first when order matters.

| Function | Result |
|----------|--------|
| `lag(x, n=1, default=None)` | value `n` rows earlier |
| `lead(x, n=1, default=None)` | value `n` rows later |
| `diff(x, n=1)` | change since `n` rows earlier |
| `pct_change(x, n=1)` | relative change since `n` rows earlier |
| `cumsum`, `cumprod`, `cummin`, `cummax`, `cummean` | running totals |
| `row_number()` / `row_number(x)` | 1, 2, 3, ... (in row order, or by `x`) |
| `min_rank(x)` | rank with gaps for ties (1, 2, 2, 4) |
| `dense_rank(x)` | rank without gaps (1, 2, 2, 3) |
| `percent_rank(x)`, `cume_dist(x)` | rank scaled to 0 - 1 |
| `ntile(x, n)` | bucket number 1 - `n` |
| `desc(x)` | reverses the order of a ranking: `min_rank(desc(x))` |
| `rolling_mean(x, window, min_periods=None, center=False, on=None)` | moving average; also `rolling_sum`, `rolling_min`, `rolling_max`, `rolling_median`, `rolling_std`, `rolling_var` |
| `coalesce(x, y, ...)` | first non-missing value |

```python
(prices
    >> arrange('date')
    >> group_by('ticker')
    >> define(
        ret='pct_change(close)',
        ma_20='rolling_mean(close, 20)',
        drawdown='close / cummax(close) - 1',
        best_day='min_rank(desc(ret))',
    ))
```

`window` is a number of rows, or a time span such as `'7D'`, `'12h'` or `'30min'`
together with `on=`, the dates (a column, or its name). With `on=`, rows are taken
in date order within each group, whatever the order of the frame:

```python
sales >> group_by('store') >> define(
    week_avg="rolling_mean(revenue, '7D', on=date)",   # the last 7 days, gaps respected
    last_3="rolling_sum(revenue, 3, on=date)",          # the last 3 rows by date
)
```

Expressions built from these functions, arithmetic, numpy ufuncs and element-wise
methods (`.str`, `.dt`, `.abs()`, ...) are computed for all groups in one vectorised
pass. Other expressions, such as `'x - x.mean()'`, are evaluated one group at a time.
The result is the same, only slower.

### Element-wise helpers

| Function | Result |
|----------|--------|
| `round(x, digits=0)` | rounded numbers |
| `floor_date(x, unit)` | the start of the period each date falls in. `unit` is `'year'`, `'quarter'`, `'month'`, `'week'` (weeks start on Monday), `'day'`, `'hour'`, `'minute'`, `'second'` or a pandas frequency such as `'15min'` or `'W-SUN'` |

```python
monthly = (sales
    >> define(month="floor_date(date, 'month')")
    >> group_by('store', 'month')
    >> summarize(revenue='sum(revenue)'))
```

The math names `abs`, `sqrt`, `exp`, `log`, `log1p`, `expm1`, `log10`, `sin`, `cos`,
`tan`, `arcsin`, `arccos`, `arctan`, `arctan2`, `sinh`, `cosh`, `tanh`, `arcsinh`,
`arccosh`, `arctanh`, `floor` and `ceil` work without `np.`.

A column with the same name as a function still works: in `'lag(lag)'` the outer
`lag` is the function and the inner one the column.

### Operators

Expressions follow pandas' rules:

- `&`, `|`, `~` and `and`, `or`, `not` are element-wise. `&` and `|` bind more loosely
  than comparisons.
- `x in [1, 2]`, `x not in @values` and `x == [1, 2]` test membership.
- Chained comparisons: `'1 <= x < 10'`.
- `'"big" if x > 100 else "small"'` is evaluated element-wise and can be chained.
- Strings concatenate with `+`; expressions may span several lines.
- `@name` refers to a local variable (captured when the verb is created).

---

## Joins

Joins work piped and eagerly, and accept PipeFrame and pandas DataFrames:

```python
orders >> left_join(customers, by='customer_id')     # piped
left_join(orders, customers, by='customer_id')       # eager
orders >> left_join(customers, 'customer_id')        # `by` given by position
```

The right table can also be lazy - a [scan](#scan_csv-and-scan_parquet) or a `lazy()`
plan. Eagerly it is collected whole; in a lazy plan it is read once, when the join
runs, with only the rows and columns the join needs (see
[Joining a scan](#joining-a-scan)).

### Mutating joins

```python
left_join(y, by=None, *, on=None, left_on=None, right_on=None,
          suffix=('_x', '_y'), validate=None, keep=False) -> Verb
```

`right_join`, `inner_join` and `full_join` take the same arguments.

| Join | Keeps |
|------|-------|
| `left_join` | every row of `x` |
| `right_join` | every row of `y` |
| `inner_join` | rows with a match in both |
| `full_join` | every row of both |

**Parameters:**
- `y` : DataFrame - the table to join
- `by` : str, list, dict or `join_by(...)`, optional
  - A column name, a list of names, or `{x_name: y_name}` for keys named differently.
  - [`join_by()`](#join_by-inequality-range-and-rolling-joins) for inequality, range and rolling conditions.
  - If omitted, the columns the two tables share are used.
  - `on` is an alias.
- `left_on`, `right_on` : alternative to a dict `by`
- `suffix` : tuple of str, default `('_x', '_y')` - added to other columns present in both tables
- `validate` : `'one_to_one'` / `'1:1'`, `'one_to_many'`, `'many_to_one'`, `'many_to_many'` - check the key relationship
- `keep` : bool, default False - keep the key columns of `y` when they are named differently

The key columns appear once. `right_join` and `full_join` fill keys that exist
only in `y` into the `x` key column. Grouped data must be ungrouped first.

Rows come in the order of `x`; a row of `x` with several matches in `y` repeats in
the order of `y`. The order is the same on every supported pandas version.

```python
orders >> left_join(customers, by='customer_id')
orders >> inner_join(products, by={'product_id': 'id'})
orders >> left_join(customers, by='customer_id', validate='many_to_one')
sales >> full_join(targets, by=['store', 'month'], suffix=('', '_target'))
```

### Filtering joins

```python
semi_join(y, by=None, ...) -> Verb      # rows of x with a match in y
anti_join(y, by=None, ...) -> Verb      # rows of x without a match in y
```

Only the columns of `x` are returned. Its rows keep their order and index, and
are never duplicated, even if a key appears several times in `y`.

```python
customers >> semi_join(orders, by='customer_id')    # customers who ordered
customers >> anti_join(orders, by='customer_id')    # customers who never did
```

### join_by(): inequality, range and rolling joins

```python
join_by(*conditions: str) -> JoinBy
```

Conditions for the `by=` of any join, beyond equal keys. Each condition compares a
column of `x` (written on the left) with a column of `y`:

| Condition | Matches when |
|-----------|--------------|
| `'store'` or `'store == shop'` | the values are equal |
| `'date >= start'` (also `>`, `<=`, `<`) | the inequality holds |
| `'between(date, start, end)'` | `start <= date <= end` |
| `'within(start, end, y_start, y_end)'` | x's range lies inside y's |
| `'overlaps(start, end, y_start, y_end)'` | the two ranges overlap |
| `'closest(time >= quoted_at)'` | of the rows that match everything else, the nearest one (all of them on ties) |
| `"closest(time >= quoted_at, max_gap='5min')"` | the nearest one, if it is at most that far away |

- `between`, `within` and `overlaps` include both ends. `bounds='[)'` (or `'(]'`,
  `'()'`) leaves ends out. For `overlaps`, ranges that only touch overlap only
  with `'[]'`.
- `max_gap=` is a time span (`'5min'`, `'2D'`, anything `pd.Timedelta` reads) for
  dates and times, or a number for numeric columns. The nearest match is found
  first and dropped when it is further away; a gap of the wrong kind for the
  columns raises a `PipeFrameTypeError`, a negative one a `PipeFrameValueError`.
- `x.` and `y.` prefixes name the table explicitly (`'y.start <= x.date'`), and
  backticks quote unusual names (`` '`day of year` >= `from`' ``).
- Columns compared with an inequality are kept from both tables, with `suffix`
  when the names clash. Equal keys appear once (both with `keep=True`).
- Rows come in the order of `x`, then of `y` (`right_join`: of `y`, then of `x`).
- Missing values never match. Dates with time zones are compared in UTC; comparing
  them with dates without one raises a `PipeFrameTypeError`.
- Matches are found by sorted search within the equal keys, so no cross product is
  built.
- A `join_by()` made only of equalities is an ordinary join, so `validate=` works
  with it. With inequalities, `validate=` raises.

```python
events >> inner_join(periods, by=join_by('between(date, start, end)'))
trades >> left_join(quotes, by=join_by('ticker', 'closest(time >= quoted_at)'))
trades >> left_join(quotes, by=join_by('ticker', "closest(time >= quoted_at, max_gap='5min')"))
sales >> semi_join(promotions, by=join_by('store', 'between(date, promo_start, promo_end)'))
bookings >> inner_join(bookings, by=join_by('room', "overlaps(start, end, start, end, bounds='[)')"))
```

### cross_join()

```python
cross_join(y, *, suffix=('_x', '_y')) -> Verb
```

Every row of `x` paired with every row of `y`:

```python
sizes >> cross_join(colours)
```

### bind_rows() and bind_cols()

```python
bind_rows(*others, id=None) -> Verb
bind_cols(*others) -> Verb
```

`bind_rows` stacks tables vertically, matching columns by name. A column missing
from a table is filled with `NA`. `id='source'` adds a column numbering the tables
from 1, and the result gets a fresh `0..n-1` index.

`bind_cols` places tables side by side, matching rows by position. The tables
must have the same number of rows and no duplicate column names.

```python
q1 >> bind_rows(q2, q3, id='quarter')
features >> bind_cols(predictions)
```

---

## Rows, Columns and Missing Values

### count()

```python
count(*columns, name='n', sort=False, wt=None) -> Verb
```

Number of rows for each combination of values. Missing values form their own
group. On grouped data the grouping columns come first.

```python
df >> count()                          # total number of rows
df >> count('dept')                    # rows per department
df >> count('dept', 'city', sort=True) # largest counts first
df >> count('dept', wt='salary')       # sum of salary instead of a row count
df >> group_by('dept') >> count('city')
```

### drop() and pull()

```python
drop(*columns) -> Verb
pull(column=-1) -> Verb
```

`drop` removes columns. It takes names, `'a:c'` ranges, lists and selection
helpers. `pull` returns one column as a `Series`: a name, or a position (the last
column by default).

```python
df >> drop('password', starts_with('tmp_'))
df >> filter('active') >> pull('email')
```

### sample()

```python
sample(n=None, frac=None, *, replace=False, weights=None, random_state=None) -> Verb
```

Random rows. On grouped data, `n` rows (or the fraction `frac`) of every group.

```python
df >> sample(n=100, random_state=0)
df >> group_by('dept') >> sample(frac=0.1)
```

### slice_max() and slice_min()

```python
slice_max(order_by, n=1, *, prop=None, with_ties=True, by=None) -> Verb
slice_min(order_by, n=1, *, prop=None, with_ties=True, by=None) -> Verb
```

The rows with the largest (smallest) values of `order_by`, a column or an
expression, per group on grouped data.

- `n` rows, or a fraction `prop` of the rows (rounded down), per group.
- `with_ties=True` also keeps rows tied with the last one, so more than `n` rows
  can come back. `False` breaks ties by row order.
- Rows come out largest (smallest) first, group by group. They keep their index
  and the grouping, like `filter()`.
- Rows where `order_by` is missing are never kept.

```python
df >> slice_max('salary', n=3)                        # three best paid
df >> group_by('dept') >> slice_max('salary')         # best paid per department
df >> slice_max('salary', by='dept')                  # the same, ungrouped afterwards
df >> slice_min('price / weight', prop=0.1)           # cheapest 10% per kilo
```

### drop_na(), fill_na() and fill()

```python
drop_na(*columns, how='any') -> Verb
fill_na(value=None, /, **columns) -> Verb      # alias: replace_na
fill(*columns, direction='down') -> Verb
```

- `drop_na` removes rows with a missing value in `columns` (or any column).
  `how='all'` removes a row only if all of them are missing.
- `fill_na(value)` fills every column that can hold `value`: numbers fill numeric
  columns, strings fill text columns. `fill_na(age=0, city='unknown')` fills
  specific columns.
- `fill` replaces missing values with the previous (`'down'`) or next (`'up'`) value.
  `'downup'` and `'updown'` do one and then the other. On grouped data, values never
  cross from one group to another.

```python
df >> drop_na('customer_id')
df >> fill_na(0)
readings >> arrange('time') >> group_by('sensor') >> fill('temp')
```

### complete() and full_seq()

```python
complete(*columns, fill=None, explicit=True, **values) -> Verb
full_seq(step) -> FullSeq
```

Adds a row for every combination of values that is missing, like tidyr's
`complete()`. The added rows have `NA` in the other columns.

- A column name combines all of its values (all categories of a categorical column).
- A tuple of names, `('city', 'country')`, only combines the pairs that already exist.
- `column=values` uses other values: a list, an array, a `pandas.date_range`, or
  `full_seq(step)`, every value from the smallest to the largest. Rows whose values
  are not among them are kept, at the end.
- `fill={'revenue': 0}` replaces the `NA`s. Integer and boolean columns get their
  type back once nothing is missing. `explicit=False` fills only the rows that
  `complete()` added and leaves the `NA`s that were already in the data.
- Rows come out sorted by the completed columns, with a fresh index. On grouped data
  each group is completed on its own (with its own `full_seq` range) and the
  result stays grouped.

`full_seq(step)` takes a number for numeric columns, and a unit (`'second'`,
`'minute'`, `'hour'`, `'day'`, `'week'`, `'month'`, `'quarter'`, `'year'`) or a pandas
frequency (`'7D'`, `'MS'`, `'15min'`) for dates and durations. `'month'`, `'quarter'`
and `'year'` step from the first day of the period, `'week'` from the earliest date
in steps of 7 days. Every value must already be on that grid: round dates with
`floor_date()` first, or `complete()` raises an error naming the column.

```python
sales >> complete('store', 'week')                                  # stores x weeks seen
sales >> complete('store', week=full_seq('week'), fill={'revenue': 0})
stock >> complete(('product', 'category'), size=['S', 'M', 'L'])
scores >> group_by('student') >> complete(year=full_seq(1))         # each student's own years
```

### nest() and unnest()

```python
nest(*columns, name='data') -> Verb
unnest(*columns, keep_empty=False) -> Verb
```

`nest()` folds the rows into one row per group, with a column (`name`) that holds
each group's rows as a PipeFrame `DataFrame`:

- on grouped data, every column but the grouping columns is nested;
- on ungrouped data, the named `columns` (names, ranges or selection helpers) are
  nested and the remaining columns form the groups.

Nested tables print as `<DataFrame [rows x columns]>`. Each one can be piped
(`cell >> summarize(...)`) or passed to a model.

`unnest()` turns a column back into rows:

- a column of DataFrames is replaced by their columns, in its place, and the other
  columns are repeated for each of their rows;
- a column of lists (or tuples, arrays) gets one row per element. Several list
  columns expand side by side, so their lists must have the same lengths;
- rows with an empty or missing list or table are dropped, unless `keep_empty=True`.

```python
per_store = sales >> group_by('store') >> nest()
per_store >> define(days=lambda d: d['data'].map(len))
per_store >> unnest('data')
orders >> unnest('items')                         # one row per item
orders >> unnest('items', 'quantities')
```

### expand() and crossing()

```python
expand(*columns, **values) -> Verb
crossing(*tables, **values) -> DataFrame
```

`expand()` returns the grid of combinations that `complete()` fills in, without the
other columns, like tidyr's `expand()`. Arguments work as in `complete()`:

- a column name combines all of its values (all categories of a categorical column);
- a tuple of names only uses the combinations that exist;
- `column=values` gives the values (a list, an array, `full_seq(step)`), in their
  order. A name that is not a column adds a new column.

Rows come out sorted by the values found in the data, with a fresh index. On grouped
data each group gets its own grid, the grouping columns come first and the result
stays grouped.

`crossing()` is not a verb: it builds a new DataFrame of every combination of the
values given as `column=values`. Values are deduplicated and sorted (a categorical
keeps the order of its categories); the first column varies slowest. A table passed
positionally takes part with its distinct rows.

```python
sales >> expand('store', 'week')
sales >> expand('store', 'week') >> anti_join(sales, by=['store', 'week'])   # store-weeks without sales
sales >> group_by('store') >> expand(week=full_seq('week'))                 # each store's own range
stock >> expand(('product', 'category'), size=['S', 'M', 'L'])
crossing(store=['a', 'b'], week=pd.date_range('2024-01-01', periods=4, freq='7D'))
crossing(sizes, colours)                                                     # every size in every colour
```

### reframe()

```python
reframe(*, by=None, **outputs) -> Verb
```

Like `summarize()`, but each output may give any number of rows per group, like
dplyr's `reframe()`. Each `name=value` is one of:

- an expression evaluated on each group: `'quantile(salary, [0.25, 0.5, 0.75])'`,
  `'revenue.nlargest(3)'`, `'status.unique()'`, or a single value such as `'mean(x)'`;
- a callable receiving each group as a DataFrame;
- a constant list, such as `q=[0.25, 0.5, 0.75]`, which labels the rows.

The outputs of a group must have the same length, or length 1 (repeated); otherwise
the error names the group and the lengths. A group may give no rows. The grouping
columns are repeated on every row, and the result is ungrouped with a fresh index.

```python
employees >> group_by('dept') >> reframe(q=[0.25, 0.5, 0.75], salary='quantile(salary, [0.25, 0.5, 0.75])')
sales >> group_by('store') >> reframe(top='revenue.nlargest(3)')
orders >> reframe(customer_id='customer_id.unique()')
sales >> reframe(top='revenue.nlargest(3)', by='store')
```

---

## Reshape Operations

### pivot_longer()

Convert wide data to long format.

```python
pivot_longer(
    cols,
    names_to='name',
    values_to='value',
    names_prefix=None
) -> Verb
```

**Parameters:**
- `cols` : list of str
  - Columns to pivot longer
- `names_to` : str, default 'name'
  - Name for the new column containing column names
- `values_to` : str, default 'value'
  - Name for the new column containing values
- `names_prefix` : str, optional
  - Prefix to remove from column names

**Examples:**

```python
# Basic pivot
df >> pivot_longer(
    cols=['Q1', 'Q2', 'Q3', 'Q4'],
    names_to='quarter',
    values_to='sales'
)

# Remove prefix
df >> pivot_longer(
    cols=['revenue_2021', 'revenue_2022', 'revenue_2023'],
    names_to='year',
    values_to='revenue',
    names_prefix='revenue_'
)
```

---

### pivot_wider()

Convert long data to wide format.

```python
pivot_wider(
    id_cols=None,
    names_from='name',
    values_from='value',
    values_fill=None
) -> Verb
```

**Parameters:**
- `id_cols` : str or list of str
  - Columns to use as identifiers
- `names_from` : str, default 'name'
  - Column to get new column names from
- `values_from` : str, default 'value'
  - Column to get values from
- `values_fill` : scalar, optional
  - Value to fill for missing combinations

**Examples:**

```python
# Basic pivot
df >> pivot_wider(
    id_cols='student',
    names_from='subject',
    values_from='grade'
)

# With fill value
df >> pivot_wider(
    id_cols=['year', 'month'],
    names_from='category',
    values_from='sales',
    values_fill=0
)
```

---

### melt()

Unpivot DataFrame (similar to pivot_longer).

```python
melt(
    id_vars=None,
    value_vars=None,
    var_name='variable',
    value_name='value'
) -> Verb
```

**Parameters:**
- `id_vars` : list of str, optional
  - Columns to keep as identifiers
- `value_vars` : list of str, optional
  - Columns to unpivot
- `var_name` : str, default 'variable'
  - Name for variable column
- `value_name` : str, default 'value'
  - Name for value column

**Examples:**

```python
df >> melt(
    id_vars=['id', 'name'],
    value_vars=['math', 'science', 'english'],
    var_name='subject',
    value_name='score'
)
```

---

### separate()

Split one column into multiple columns.

```python
separate(
    col,
    into,
    sep='_',
    remove=True
) -> Verb
```

**Parameters:**
- `col` : str
  - Column to separate
- `into` : list of str
  - Names for new columns
- `sep` : str or regex, default '_'
  - Separator pattern
- `remove` : bool, default True
  - Whether to remove original column

**Examples:**

```python
# Split by underscore
df >> separate('full_name', into=['first', 'last'], sep=' ')

# Split by regex
df >> separate('date', into=['year', 'month', 'day'], sep='-')

# Keep original column
df >> separate('code', into=['prefix', 'number'], sep='_', remove=False)
```

---

### unite()

Combine multiple columns into one.

```python
unite(
    col,
    cols,
    sep='_',
    remove=True,
    na_rm=False
) -> Verb
```

**Parameters:**
- `col` : str
  - Name for new combined column
- `cols` : list of str
  - Columns to combine
- `sep` : str, default '_'
  - Separator to use
- `remove` : bool, default True
  - Whether to remove original columns
- `na_rm` : bool, default False
  - Whether to remove NaN values before uniting

**Examples:**

```python
# Combine columns
df >> unite('full_name', ['first', 'last'], sep=' ')

# Custom separator
df >> unite('date', ['year', 'month', 'day'], sep='-')

# Keep original columns
df >> unite('full_address', ['street', 'city', 'zip'], sep=', ', remove=False)
```

---

## Conditional Functions

### if_else()

Vectorized if-else condition.

```python
if_else(condition, true_value, false_value)
```

**Parameters:**
- `condition` : str
  - Boolean expression
- `true_value` : scalar or str
  - Value when condition is True
- `false_value` : scalar or str
  - Value when condition is False

**Returns:**
- Expression that can be used in `define()`

**Examples:**

```python
df >> define(
    status=if_else('age >= 18', 'adult', 'minor'),
    category=if_else('salary > 60000', 'high', 'standard'),
    eligible=if_else('score >= 70', True, False)
)
```

---

### case_when()

Multiple conditional statements (like SQL CASE WHEN).

```python
case_when(*conditions, default=None)
```

**Parameters:**
- `*conditions` : tuple
  - Tuples of (condition, value)
- `default` : scalar, optional
  - Default value when no conditions match

**Returns:**
- Expression for use in `define()`

**Examples:**

```python
df >> define(
    grade=case_when(
        ('score >= 90', 'A'),
        ('score >= 80', 'B'),
        ('score >= 70', 'C'),
        ('score >= 60', 'D'),
        default='F'
    )
)

df >> define(
    segment=case_when(
        ('revenue > 10000 & age < 30', 'Young High Value'),
        ('revenue > 10000 & age >= 30', 'Mature High Value'),
        ('revenue <= 10000 & age < 30', 'Young Standard'),
        default='Mature Standard'
    )
)
```

---

## Column Selection Helpers

Selection helpers choose columns in `select()`, `drop()`, `drop_na()`, `fill()`,
`across()`, `if_any()` and `if_all()`. They can be mixed with names, `'a:c'`
ranges and lists, and a `-` in front leaves their columns out.

| Helper | Columns |
|--------|---------|
| `starts_with(prefix)` | names starting with `prefix` |
| `ends_with(suffix)` | names ending with `suffix` |
| `contains(text)` | names containing `text` |
| `matches(pattern)` | names matching a regular expression (from the start) |
| `one_of(*names)` | the listed names that exist |
| `everything()` | every column |
| `of_type(*kinds)` | columns of a kind: `'number'`, `'string'`, `'datetime'`, `'timedelta'`, `'bool'`, `'category'` |

**Examples:**

```python
df >> select(
    'id',
    starts_with('date_'),
    ends_with('_total'),
    contains('revenue'),
    matches(r'Q[1-4]_\d{4}')
)
df >> select(of_type('number'), -starts_with('tmp_'))   # numbers, except temporary columns
df >> select(['id', starts_with('score_')])             # names and helpers in one list
```

Helpers print as the call that made them: `select(starts_with('x'))`.

### across()

Apply the same expression to several columns, in `define()` and `summarize()`.

```python
across(columns, functions, *, names=None) -> Across
```

**Parameters:**
- `columns` : a name, a list, a `'a:c'` range or a selection helper. Grouping
  columns are never included.
- `functions` : an expression in which `_` stands for the column (`'_ * 100'`,
  `'mean(_)'`, `'_.str.strip()'`), a callable receiving the column as a Series,
  or a `{label: function}` dict to apply several.
- `names` : how to name the results, from `{col}` and `{fn}` (the dict label).
  The default is `'{col}'` for one function, so the columns are replaced, and
  `'{col}_{fn}'` for a dict.

`across()` items come before the keyword arguments: `define(across(...), total='a + b')`.

```python
df >> define(across(['price', 'tax'], 'round(_, 2)'))
df >> define(across(starts_with('name_'), '_.str.strip().str.title()'))
df >> group_by('dept') >> define(across(of_type('number'), '_ - mean(_)', names='{col}_centred'))
df >> group_by('dept') >> summarize(
    across(['salary', 'age'], {'mean': 'mean(_)', 'max': 'max(_)'}),
    n='n()',
)
df >> summarize(across(of_type('number'), lambda s: s.isna().sum()))   # missing values per column
```

### if_any() and if_all()

A condition over several columns, for `filter()`, `if_else()` and `case_when()`:

```python
if_any(columns, condition) -> Across     # true where any column meets the condition
if_all(columns, condition) -> Across     # true where every column does
```

```python
df >> filter(if_any(starts_with('score_'), '_ > 90'))
df >> filter(if_all(['q1', 'q2', 'q3', 'q4'], '_ > 0'))
df >> filter(if_any(everything(), '_.isna()'))          # rows with a missing value
df >> define(flag=if_else(if_any(starts_with('test_'), '_ == "fail"'), 'check', 'ok'))
```

---

## Charts

### plot()

```python
plot(x=None, y=None, *, kind='line', color=None, facet=None, ncols=None,
     title=None, ax=None, **kwargs) -> Verb
```

Ends a pipeline with a matplotlib chart and returns the `Axes` (with `facet`, an
array of the panels' Axes). Needs matplotlib:
`pip install "pipeframe[plot]"`.

| Argument | Meaning |
|----------|---------|
| `x` | Column for the horizontal axis (the index if omitted). The categories for bars; for `'hist'` and `'box'`, the column to show when `y` is not given. |
| `y` | A column, an expression (`'revenue / 1000'`, `'revenue - mean(revenue)'`) or a list of them. Defaults to every other numeric column. |
| `kind` | `'line'`, `'scatter'`, `'bar'`, `'barh'`, `'area'`, `'hist'` or `'box'`. |
| `color` | Column(s) that split the rows into series, one colour and legend entry each. On grouped data the groups are the series. |
| `facet` | Column(s) that split the rows into small multiples, one panel per value. |
| `ncols` | Panels per row with `facet` (default: up to 3). |
| `title`, `ax` | Chart title (the figure title with `facet`); an existing Axes to draw on (not with `facet`). |
| `**kwargs` | Passed to the matplotlib call: `alpha=0.5`, `marker='o'`, `bins=20`, `linewidth=2`, ... |

- Expressions are evaluated like in `define()`, per group on grouped data, and may
  use `@variables`.
- Lines and areas are drawn in `x` order. Dates on the `x` axis get compact labels.
- Bars of the same category and series are summed. Several series are drawn side by
  side. Horizontal bars list the first category at the top.
- A legend appears when there are two or more series. With more series than colours
  in the matplotlib colour cycle, a warning suggests filtering or splitting the chart.
- Colours, fonts and sizes come from your matplotlib style (`plt.style.use(...)`).
- With `facet`, the panels share their axes, histogram bins and bar categories, and
  the figure has one legend. Each series keeps the same colour in every panel. Panels
  are titled by their value, with the column name for numbers and dates
  (`month = 3`). Unused cells of the grid are removed.

```python
sales >> group_by('store') >> plot('date', 'revenue')
sales >> plot('date', "rolling_mean(revenue, '7D', on=date)", color='store')
sales >> group_by('store') >> summarize(total='sum(revenue)') >> plot('store', 'total', kind='bar')
employees >> plot(y='salary', kind='hist', color='dept', bins=20, alpha=0.6)
ax = sales >> plot('date', 'revenue', kind='scatter')
ax.set_ylim(0, None)
panels = sales >> plot('date', 'revenue', color='store', facet='month', ncols=2)
panels[0].set_ylim(0, None)                     # the panels share their axes
```

---

## Lazy Pipelines

### lazy() and collect()

```python
lazy(data) -> LazyFrame
collect(*, streaming=False, chunk_size=100_000) -> Verb
LazyFrame.collect(*, streaming=False, chunk_size=100_000)
LazyFrame.explain(*, streaming=False, chunk_size=100_000) -> str
```

`lazy(data)` records the verbs piped into it instead of running them. `collect()`
(or `.collect()`) plans them and runs the plan; the result is the same as running
the verbs in order. `.explain()` returns the plan as text, with a note on each step
that the planner changed. `collect()` piped into data that is not lazy does nothing.

The planner makes these changes:

- **Filters move earlier.** A condition that looks at each row on its own (no
  aggregates such as `mean()`, no window functions such as `lag()` or ranks) moves
  before the steps in front of it that it can pass:
  - `filter` (conditions keep their order), `arrange` and `group_by`;
  - `semi_join` / `anti_join`, and `left_join` / `inner_join` when it only reads
    columns of the left table. With a `join_by()` join, only columns of `x`;
  - `define` when every new column is computed row by row (no aggregates, windows,
    callables or arrays) and the condition reads none of them;
  - `select` of plain names that include every column the condition reads.

  A condition that only reads the grouping columns also moves before the grouped
  steps it follows: `group_by() >> summarize()`, `summarize(by=)`, `count()`,
  `reframe()`, and grouped `define`, `filter`, `head`/`tail` and `slice_*` (callables
  only in `summarize` and `reframe`, which receive one group at a time). Before a
  `summarize` or `reframe` the grouping columns must not be categorical: those keep
  a row for every category, even one the filter removes (`count()` does not).

  A condition that only reads columns of the right table of an inner join filters
  that table before the join. A `filter()` with several conditions is split, unless
  one of them looks across rows. An `@variable` holding several values that meets
  the rows position by position (`'x > @limits'`) keeps the condition in place; sets
  of values (`'x in @codes'`, `'x.isin(@codes)'`) move. Consecutive conditions run
  in one pass.
- **`arrange() >> head(n)` runs as a top-n.** A sort on one column, numbers or dates,
  missing values last, followed by `head(n)` finds the n-th value with a partial
  sort and sorts only the rows up to it. The rows and their order are those of the
  full stable sort, ties included. Grouped data and other types fall back to the
  full sort.
- **Unused columns are dropped before joins.** When the pipeline ends with `select`,
  `summarize`, `count` or `pull`, each mutating join only takes the keys and the
  columns that later steps read, from both tables. A column made by a suffix
  (`amount_x`) keeps its source column. `join_by()` joins keep their condition
  columns as well.
- **Lazy right tables are narrowed.** When the right table of a join is a scan or
  another lazy plan, the conditions moved onto it and a `select` of the columns the
  join needs are added to its plan, which runs once, when the join runs (see
  [Joining a scan](#joining-a-scan)).

Nothing moves across a step the planner does not understand: `head`/`tail`, steps
with `by=`, callables, filters with callables, joins with `validate=`, right and full
joins and your own verbs. When a filter moves before a join, the rows are numbered
`0..n-1` as the join numbers them, where running the steps in order leaves gaps. A
filter moved before a `left_join` can also leave the joined integer columns as
integers, where running the steps in order gives floats (because of the rows that
found no match). Likewise, new integer or boolean columns of a grouped `define` can
stay `int64` / `bool` when the moved filter removes the rows whose group is missing. If a step fails, the error notes which step (or run of conditions)
of the plan raised it (Python 3.11+).

```python
plan = (lazy(orders)
    >> left_join(customers, by='customer_id')
    >> filter('order_amount > 100', "customer_city == 'Leeds'")
    >> group_by('customer_status')
    >> summarize(total='sum(order_amount)'))
print(plan.explain())
result = plan >> collect()

report = filter('order_amount > 100') >> count('customer_id') >> collect()
orders >> report              # works eagerly too
lazy(orders) >> report        # and lazily
```

### scan_csv() and scan_parquet()

```python
scan_csv(path, *, id=None, hive_partitioning=True, threads=None, **options) -> LazyFrame
scan_parquet(path, *, id=None, hive_partitioning=True, threads=None, **options) -> LazyFrame
```

A lazy plan that starts by reading files; `collect()` gives the same result as
`read_csv(path, **options) >> ...` (or `read_parquet`).

- **Files.** `path` is a file, a pattern (`'sales/*.csv'`, `'logs/**/*.csv'`), a
  folder (every file of the kind in it and its subfolders: `.csv`, `.tsv` and
  compressed CSV, or `.parquet` / `.pq` / `.parq`; names starting with `_` or `.` are
  left out) or a list of paths. A pattern or folder is read in sorted order, a list
  in the order given; finding no file raises a `PipeFrameIOError`. The files are
  stacked as `bind_rows()` would: rows are numbered `0..n-1` (unless CSV
  `index_col=` is given), a column missing from a file is missing in its rows, and
  a column with no values in one file takes its type from the others. `id='file'`
  adds a column holding each row's file.
- **Partitions.** With `hive_partitioning=True`, `key=value` folder names below the
  pattern's fixed part, the folder or the lists' common folder
  (`events/country=UK/day=3/part-0.parquet`) become columns, after the files'
  own. Values are URL-decoded; `__HIVE_DEFAULT_PARTITION__` is a missing value.
  A column holds integers when every value is one (floats with missing values),
  decimals when every value is a number, text otherwise - plain values, not the
  categories `read_parquet()` gives for a folder. Files at different depths give
  no partition columns, and a file column of the same name wins.
- **Files left out.** The conditions at the start of the plan that only read
  partition columns (or the `id` column) are checked against each file's values,
  and the files they rule out are not opened. The conditions still run on the rows
  read. When every file is ruled out, the columns are typed as in the first file
  that has rows.

- **Columns.** When the pipeline ends with `select`, `summarize`, `count` or `pull`
  and every step before it is understood, only the columns the plan reads are read
  (`usecols=` for CSV, `columns=` for Parquet), in file order. At least one column is
  read, so `count()` still counts rows. CSV columns named in `parse_dates=` are
  always read. Your own `usecols=` / `index_col=` (CSV) or `columns=` (Parquet), or a
  file object instead of a path, turn this off.
- **Rows (Parquet).** The conditions at the start of the plan, after filters have
  moved as early as they can, that compare a column with a value (`==`, `!=`, `<`,
  `<=`, `>`, `>=`, `in`, `not in`, `and`, `or`, `@variables`) also go to pyarrow, so it
  skips row groups whose statistics rule them out. They still run on the rows read,
  so missing values behave as in pandas (`!=` and `not in` keep them). Rows read
  through such filters are numbered `0..n-1`. Your own `filters=`, or
  `engine='fastparquet'`, turn this off.
- **Threads.** The files of a multi-file scan are read in `threads` threads, while
  the plan works on the files already read; the result and its row order are the
  same, and an error is raised for the first failing file in file order, naming it. By default
  Parquet files use as many threads as there are CPUs (at most 8) and CSV files one:
  pandas parses CSV holding Python's GIL, so threads help only when reading waits on
  the disk or network (network drives, cloud storage). `threads` must be a whole
  number of at least 1; `.explain()` shows `reads 3 files, 3 at a time`.

CSV files get their types file by file (and chunk by chunk when streaming), so a
column with no values in the files read comes out as decimals; pass `dtype=` to
fix it.

`.explain()` lists the files and columns read and the conditions used while reading:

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

scan_csv('sales.csv') >> filter('revenue > 0') >> count('store') >> collect()
scan_csv('sales/*.csv', id='file') >> count('file') >> collect()
scan_parquet('events/') >> filter("country == 'UK'") >> collect()   # opens events/country=UK/ only
scan_csv('sales/*.csv', threads=2) >> count('store') >> collect()
```

### Joining a scan

Any join takes a scan or another lazy plan as its right table, piped or eagerly.
Outside a lazy plan the right table is collected whole. In a lazy plan:

- **Read once, when the join runs.** Also when the left side streams: the right table
  is read when the first chunk reaches the join and kept for the others.
- **Rows.** Conditions that only read columns of the right table of an inner join
  move onto the right table's plan, so a partitioned folder opens only the
  partitions they allow and Parquet row groups are skipped.
- **Columns.** The right table's plan selects the join keys and the columns later
  steps read (when the pipeline ends with `select`, `summarize`, `count` or `pull`);
  `semi_join()` and `anti_join()` read just the keys.
- **Planning reads no data.** The planner learns the right table's columns by running
  its plan on no rows, built from the file headers (CSV) or schema (Parquet).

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
plan >> collect()

lazy(orders) >> anti_join(scan_parquet('customers/'), by='customer_id') >> collect()   # reads the keys only
```

### Streaming: collect(streaming=True)

```python
plan >> collect(streaming=True, chunk_size=100_000)
plan.collect(streaming=True)
print(plan.explain(streaming=True))
```

For a plan that starts with `scan_csv()` or `scan_parquet()`: read the files in chunks
of about `chunk_size` rows, so files larger than memory can be processed.

- **Steps run on each chunk.** The first steps of the plan that work row by row run
  on each chunk, and only their results are kept: conditions that move (see
  above), `define` with row-wise expressions or constants, `select` of plain names,
  `semi_join` / `anti_join`, and `left_join` / `inner_join` (also with `join_by()`;
  `validate=` only `'m:1'` or `'m:m'`). Rows are numbered as without streaming.
- **Summaries are combined.** When the next step is a `count()` (with `wt=`,
  `sort=` and on grouped data too) or a `summarize` (with `group_by()`, `by=` or on
  the whole table) of `n()`, `count()`, `count(x)`, `sum(x)`, `mean(x)`, `min(x)`,
  `max(x)`, `first(x)`, `last(x)`, `any(x)`, `all(x)`, `prod(x)`, `var(x)`, `std(x)`
  or `sem(x)` of a column, each chunk is summarised and the partial results are
  combined (sums of sums, `mean` as a sum over a count, `var`/`std`/`sem` from each
  chunk's count, mean and variance, which keeps their precision), so only one row
  per group and chunk is kept. Grouping columns must not be categorical. If
  combining fails, the plan runs again on the stacked chunks.
- **Rows are kept as they are read.** When the next step keeps only some rows, it runs
  on the rows it kept so far stacked with each new chunk, so only those are held:
  - `head(n)`, which then stops reading files, and `tail(n)`;
  - `arrange(...) >> head(n)` (a top-n), sorting by names or `desc()` of names;
  - `slice_max()` / `slice_min()` with `n=` (not `prop=`), ordered by a column or a
    row-wise expression, per group with `by=` or `group_by()` (grouping columns must
    not be categorical);
  - `group_by(...) >> head(n)`;
  - `distinct()` keeping the first of each (the default).
- **The rest** of the plan runs on what was kept, as `collect()` would.

The result is the same as `collect()`: sums and means of decimals may differ in the
last digits, and CSV columns are typed chunk by chunk (when `head()` stops reading
early, a CSV column with no values in the rows read comes out as decimals). Parquet files are read in
batches of row groups; files with category columns, a stored index or options
pyarrow cannot apply batch by batch are read whole, as are CSV files with
`skipfooter=`, `engine='pyarrow'` or category types. On data in memory, streaming
makes no difference. `.explain(streaming=True)` shows which steps run on each chunk:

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
#   1. filter('amount > 100')
#   2. count('country', 'device', sort=True)
plan >> collect(streaming=True)

top = (scan_parquet('events/')
    >> filter("device == 'mobile'")
    >> slice_max('amount', n=3, by='country'))
print(top.explain(streaming=True))
# ...
#   step 2 keeps only the 3 rows with the largest amount of each group as the chunks are read
top >> collect(streaming=True)   # 3 rows per country held, however large the files
```

### Sinks: sink_parquet() and sink_csv()

```python
sink_parquet(path, *, partition_by=None, chunk_size=100_000, overwrite=False, **options) -> Verb
sink_csv(path, *, partition_by=None, chunk_size=100_000, overwrite=False, **options) -> Verb
LazyFrame.sink_parquet(path, **options) -> None
LazyFrame.sink_csv(path, **options) -> None
```

End a pipeline by writing its result to a file; the pipeline returns `None`.

- **Chunk by chunk.** After `scan_csv()` or `scan_parquet()`, when every step of the
  plan runs on each chunk (filters, row-wise `define`s, `select`s of names, and left,
  inner, semi and anti joins; see [Streaming](#streaming-collectstreamingtrue)), each
  chunk is written as soon as it is ready: one row group per chunk in a Parquet
  file, the rows appended to a CSV file. Neither the input nor the result has to fit
  in memory. `.explain(streaming=True)` says when this happens ("the chunks are
  stacked at the end (a sink writes each one as it comes)").
- **Other plans** stream as far as they can, as `collect(streaming=True)` does, and
  their result is written. On data in memory, lazy or not, the data or the result of
  the plan is written; grouped data is written ungrouped and a Series as one column.
- **Types.** The file has the column types `collect()` would give. When a later chunk
  changes a column's type (an integer column gets missing values, a column empty so
  far gets text), the rows already written to a Parquet file are written again with
  the new type; in a CSV file, integers written earlier keep their integer form.
- **`partition_by=`** (a column or a list of them) writes a folder with one file per
  combination of values, `path/store=a/part-0.parquet`, leaving those columns out of
  the files. All files get the same column types. Values are URL-encoded, and missing
  values written as `__HIVE_DEFAULT_PARTITION__`, as the scans expect; reading the
  folder back with `scan_parquet()` / `scan_csv()` gives the columns again (as numbers
  when every value is one), and a filter on them opens only the matching folders. A
  folder that already holds files raises unless `overwrite=True`, which replaces it.
  At most 256 files are kept open at once; when more partitions come up, the file
  used longest ago is finished and a later chunk for it starts `part-1`.
- **Files appear once complete.** Rows are written to a hidden file (or folder)
  beside the target, which takes its place at the end; if the pipeline fails, it is
  removed. A single target file is always replaced, even the one the plan reads (with
  `partition_by=` and `overwrite=True`, the folder it reads).
- **Options.** `sink_parquet()` passes them to `pyarrow.parquet.ParquetWriter`
  (`compression=`, `use_dictionary=`, ...; each chunk is a row group); `sink_csv()` to
  `DataFrame.to_csv` (`sep=`, `na_rep=`, `float_format=`, `compression=`, inferred
  from `'.csv.gz'`, `'.bz2'`, ...). Row labels are never written, so `index=` is
  refused, as are `header=`, `mode=`, `partition_cols=` (use `partition_by=`) and zip
  compression, which cannot take chunks.

```python
(scan_csv('sales/*.csv')
    >> filter('revenue > 500')
    >> define(margin='revenue * 0.2')
    >> sink_parquet('big_sales.parquet', compression='zstd'))

scan_parquet('events/') >> sink_parquet('by_device', partition_by=['device', 'country'])
scan_parquet('by_device') >> filter("device == 'mobile'") >> count('country') >> collect()

scan_parquet('events/') >> summarize(spend='sum(amount)', by='user_id') >> sink_csv('spend.csv')
scan_csv('sales/*.csv').sink_csv('sales.tsv', sep='\t')
```

---

## I/O Operations

### Reading Data

**`read_csv(filepath, **kwargs)`**
- Read CSV file
- **Returns:** DataFrame (with `chunksize=n`, an iterator of DataFrames of up to `n` rows)

**`read_excel(filepath, **kwargs)`**
- Read Excel file
- **Returns:** DataFrame

**`read_json(filepath, **kwargs)`**
- Read JSON file
- **Returns:** DataFrame

**`read_parquet(filepath, **kwargs)`**
- Read Parquet file
- **Returns:** DataFrame

**`read_sql(query, connection, **kwargs)`**
- Read from SQL database
- **Returns:** DataFrame

**`read_clipboard(**kwargs)`**
- Read from clipboard
- **Returns:** DataFrame

**Examples:**

```python
from pipeframe import read_csv, read_excel, read_json

# CSV
df = read_csv('data.csv')
df = read_csv('data.csv', sep=';', encoding='utf-8')

# Excel
df = read_excel('data.xlsx', sheet_name='Sheet1')
df = read_excel('data.xlsx', sheet_name=0)

# JSON
df = read_json('data.json', orient='records')

# Parquet
df = read_parquet('data.parquet')

# SQL
from sqlalchemy import create_engine
engine = create_engine('sqlite:///database.db')
df = read_sql('SELECT * FROM users', engine)

# Clipboard
df = read_clipboard()  # Paste data from Excel/spreadsheet
```

### Writing Data

All write methods are available on DataFrame objects:

**`df.to_csv(filepath, **kwargs)`**
**`df.to_excel(filepath, **kwargs)`**
**`df.to_json(filepath, **kwargs)`**
**`df.to_parquet(filepath, **kwargs)`**

**Examples:**

```python
# CSV
df.to_csv('output.csv', index=False)

# Excel
df.to_excel('report.xlsx', sheet_name='Results', index=False)

# JSON
df.to_json('data.json', orient='records', lines=True)

# Parquet
df.to_parquet('data.parquet', compression='gzip')
```

---

## Utility Functions

### peek()

Quick look at intermediate data in pipelines.

```python
peek(arg=None, n=5, where='head') -> Verb
```

**Parameters:**
- `arg` : str or int, optional
  - A message to print above the rows, or the number of rows
- `n` : int, default 5
  - Number of rows to display
- `where` : {'head', 'tail', 'sample'}, default 'head'
  - Which rows to show

**Examples:**

```python
result = (df
    >> filter('age > 30')
    >> peek(3)  # Shows first 3 rows
    >> define(bonus='salary * 0.1')
    >> peek(5, where='tail')  # Shows last 5 rows
)
```

### Snapshot

Capture and compare DataFrame states.

```python
from pipeframe.utils import Snapshot

snap = Snapshot()

result = (df
    >> snap.capture('after_filter')
    >> filter('x > 50')
    >> snap.capture('after_group')
    >> group_by('category')
)

# Compare snapshots
stats = snap.compare('after_filter', 'after_group')
```

### Decorators

**`@timer`**
- Time function execution

**`@catch_empty(default=None)`**
- Handle empty DataFrames gracefully

**`@validate_columns(*required_cols)`**
- Validate required columns exist

**Examples:**

```python
from pipeframe.utils import timer, catch_empty, validate_columns

@timer
def process_data(df):
    return df >> filter('x > 100') >> group_by('category')

@catch_empty(default=DataFrame())
def get_filtered_data(df):
    return df >> filter('value > 1000')

@validate_columns('name', 'age', 'salary')
def process_employees(df):
    return df >> filter('age > 30')
```

---

## Error Handling

PipeFrame provides custom exceptions for clear error messages:

- **`PipeFrameError`** - Base exception
- **`PipeFrameTypeError`** - Type-related errors
- **`PipeFrameValueError`** - Invalid values
- **`PipeFrameExpressionError`** - Expression evaluation errors
- **`PipeFrameIOError`** - I/O operations errors

**Example:**

```python
from pipeframe.exceptions import PipeFrameExpressionError

try:
    df >> define(bad="__import__('os').system('ls')")
except PipeFrameExpressionError as e:
    print(f"Dangerous expression blocked: {e}")
```

---

## Security Features

Every string expression (`filter`, `define`, `if_else`, `case_when`,
`summarize`) is parsed into a Python syntax tree and checked **before**
evaluation:

- Only expressions are accepted. Statements, lambdas, comprehensions, f-strings and `:=` are rejected.
- No dunder or private attributes (`x.__class__`, `df._data`).
- No builtins (`__import__`, `eval`, `exec`, `open`, `getattr`, ...).
- No I/O, nested evaluation or global state:
  - `read_*` and most `to_*` (`to_pickle`, `to_csv`, ...), `tofile`, `save`, `load`;
  - `eval`, `query`, `pipe`;
  - plotting and `set_option`.
- `np` and `pd` are proxies exposing only an allow-list of submodules, such as `np.random`,
  `np.linalg` and `pd.api.types`. `pd.io.common.os` is unreachable.
- `@name` values must be data (numbers, strings, dates, lists, arrays, Series).
  They are captured when the verb is created.

Validation is defence in depth, not an OS-level sandbox. Do not evaluate
expressions from untrusted users.

---

## Best Practices

### 1. Use Pipe Operator for Readability

```python
# ✅ Good - readable pipeline
result = (df
    >> filter('age > 25')
    >> define(bonus='salary * 0.1')
    >> select('name', 'salary', 'bonus')
    >> arrange('-bonus')
)

# ❌ Avoid - nested functions
result = arrange(
    select(
        define(
            filter(df, 'age > 25'),
            bonus='salary * 0.1'
        ),
        'name', 'salary', 'bonus'
    ),
    '-bonus'
)
```

### 2. Break Long Pipelines

```python
# Filter and transform
processed = (df
    >> filter('date >= "2024-01-01"')
    >> define(
        revenue='price * quantity',
        profit='revenue - cost'
    )
)

# Aggregate
summary = (processed
    >> group_by('category')
    >> summarize(
        total_revenue='sum(revenue)',
        total_profit='sum(profit)'
    )
)
```

### 3. Use peek() for Debugging

```python
result = (df
    >> filter('value > 0')
    >> peek(3)  # Debug checkpoint
    >> group_by('category')
    >> peek(5, where='tail')  # Check aggregation
    >> summarize(total='sum(value)')
)
```

### 4. Leverage String Expressions

```python
# ✅ Readable and concise
df >> filter('age > 30 & salary > 50000')

# ❌ More verbose
df >> filter(lambda df: (df['age'] > 30) & (df['salary'] > 50000))
```

---

## Complete Example

```python
from pipeframe import *

# Load data
sales = read_csv('sales_data.csv')

# Full analysis pipeline
analysis = (sales
    # Data cleaning
    >> filter('order_date >= "2024-01-01" & revenue > 0')
    >> define(
        quarter='pd.to_datetime(order_date).dt.quarter',
        profit='revenue - cost',
        margin='(profit / revenue) * 100'
    )

    # Categorization
    >> define(
        customer_segment=case_when(
            ('total_orders > 10 & revenue > 10000', 'VIP'),
            ('total_orders > 5', 'Regular'),
            default='New'
        )
    )

    # Aggregation
    >> group_by('product_category', 'quarter', 'customer_segment')
    >> summarize(
        total_revenue='sum(revenue)',
        total_profit='sum(profit)',
        avg_margin='mean(margin)',
        num_orders='count()',
        unique_customers='nunique(customer_id)'
    )

    # Post-aggregation
    >> define(
        profit_per_order='total_profit / num_orders',
        revenue_per_customer='total_revenue / unique_customers'
    )

    # Final formatting
    >> arrange('-total_revenue')
    >> select(
        'product_category',
        'quarter',
        'customer_segment',
        'total_revenue',
        'total_profit',
        'avg_margin',
        'num_orders'
    )
)

# Export results
analysis.to_excel('quarterly_analysis.xlsx', sheet_name='Summary')
```

---

## Version History

See [CHANGELOG.md](../CHANGELOG.md) for detailed version history.

---

## Getting Help

- **GitHub Issues**: https://github.com/Yasser03/pipeframe/issues
- **Discussions**: https://github.com/Yasser03/pipeframe/discussions
- **Email**: yasser.mustafan@gmail.com

---

**Last Updated:** 2026-12-03  
**Version:** 0.3.0 (unreleased)  
**License:** MIT
