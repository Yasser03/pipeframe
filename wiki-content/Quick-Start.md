# Quick Start Guide

Get up and running with PipeFrame in 5 minutes!

## Your First Pipeline

```python
from pipeframe import DataFrame, filter, select, arrange

# Create a DataFrame
df = DataFrame({
    'name': ['Alice', 'Bob', 'Charlie', 'David'],
    'age': [25, 30, 35, 28],
    'salary': [50000, 60000, 70000, 55000],
    'department': ['Sales', 'IT', 'Sales', 'IT']
})

# Build a pipeline
result = (df
    >> filter('age > 27')
    >> select('name', 'salary', 'department')
    >> arrange('-salary')
)

print(result)
```

**Output:**
```
      name  salary department
2  Charlie   70000      Sales
1      Bob   60000         IT
3    David   55000         IT
```

Like pandas, rows keep their original index labels. Add
`.reset_index(drop=True)` if you want `0, 1, 2`.

## Core Concepts

### 1. The Pipe Operator (`>>`)

Read `>>` as **"then"** or **"pipe to"**:

```python
df >> filter('x > 5')  # Take df, THEN filter where x > 5
```

### 2. Import Everything

```python
from pipeframe import *
```

This imports all data manipulation functions. Note that it replaces Python's
built-in `filter` with PipeFrame's verb. If you need the built-in, import
names explicitly: `from pipeframe import DataFrame, select, arrange`.

### 3. String Expressions

Most operations use simple string expressions:

```python
df >> filter('age > 30 & salary > 50000')
df >> define(bonus='salary * 0.1')

# Refer to Python variables with @
min_age = 30
df >> filter('age > @min_age')
```

### 4. Pipelines Are Reusable

Verbs can be chained *without* data. The result is a pipeline you can name,
print and apply to any number of DataFrames, including plain pandas ones:

```python
senior_staff = filter('age > 30') >> select('name', 'salary') >> arrange('-salary')
print(senior_staff)   # filter('age > 30') >> select('name', 'salary') >> arrange('-salary')

df >> senior_staff
other_df >> senior_staff
```

## Common Operations

### Filtering Rows

```python
# Single condition
df >> filter('age > 30')

# Multiple conditions
df >> filter('age > 30 & department == "Sales"')

# String operations
df >> filter('name.str.startswith("A")')
```

### Creating Columns

```python
df >> define(
    bonus='salary * 0.1',
    total='salary + bonus',
    senior='age > 35'
)
```

### Selecting Columns

```python
# Select specific columns
df >> select('name', 'salary')

# Select columns by pattern
df >> select(starts_with('sal'))
```

### Sorting

```python
# Ascending
df >> arrange('age')

# Descending (use minus sign)
df >> arrange('-salary')

# Multiple columns
df >> arrange('department', '-salary')
```

### Grouping and Summarizing

```python
result = (df
    >> group_by('department')
    >> summarize(
        avg_salary='mean(salary)',
        count='count()',
        total='sum(salary)'
    )
)
```

### Calculations Within Groups

After `group_by`, `define` and `filter` work within each group:

```python
result = (df
    >> group_by('department')
    >> define(
        vs_avg='salary - mean(salary)',      # compared with the department average
        rank='min_rank(desc(salary))',       # 1 = best paid in the department
    )
    >> filter('rank <= 3')                   # top three per department
    >> ungroup()
)
```

Window functions such as `lag`, `cumsum`, `pct_change` and `rolling_mean` are
listed in the [API Reference](API-Reference#window-functions).

### Joining Tables

```python
orders >> left_join(customers, by='customer_id')    # add customer columns
customers >> anti_join(orders, by='customer_id')    # customers who never ordered
```

### Large and Many Files

```python
# read only the columns and files a plan needs; stack every CSV file in a folder
(scan_csv('sales/*.csv')
    >> filter('revenue > 0')
    >> summarize(total='sum(revenue)', by='store')
    >> collect())

# files larger than memory: filter and summarise chunk by chunk
(scan_parquet('events/')
    >> filter('amount > 100')
    >> count('device')
    >> collect(streaming=True))

# write the result chunk by chunk, one folder per store
(scan_csv('sales/*.csv')
    >> filter('revenue > 0')
    >> sink_parquet('sales_by_store', partition_by='store'))
```

## Complete Example

Here's a realistic data analysis pipeline:

```python
from pipeframe import *

# Sales data analysis
sales_analysis = (sales_data
    # Data cleaning
    >> filter('revenue > 0 & date >= "2024-01-01"')
    >> define(
        quarter='pd.to_datetime(date).dt.quarter',
        profit='revenue - cost',
        margin='(profit / revenue) * 100'
    )

    # Grouping and aggregation
    >> group_by('product', 'quarter')
    >> summarize(
        total_revenue='sum(revenue)',
        total_profit='sum(profit)',
        avg_margin='mean(margin)',
        num_sales='count()'
    )

    # Final touches
    >> arrange('-total_revenue')
    >> select('product', 'quarter', 'total_revenue', 'total_profit')
)

print(sales_analysis)
```

## Tips for Beginners

1. **Start Simple**: Begin with single operations, then chain them
2. **Use peek()**: Debug your pipeline with `>> peek(n=3)`
3. **Read Aloud**: Say "then" when you see `>>`
4. **Test Expressions**: Try expressions in Python first if unsure

## Next Steps

- [Examples](Examples) - See more real-world examples
- [API Reference](API-Reference) - Learn all available functions
- [FAQ](FAQ) - Common questions answered

**Happy piping!** 🔄
