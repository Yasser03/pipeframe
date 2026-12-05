# PipeFrame Quick Start Guide

Get up and running with PipeFrame in 5 minutes!

## Installation

```bash
pip install pipeframe     # or: uv add pipeframe
```

Requires Python 3.10+ and pandas 2.0+ (pandas 3 supported).

## Your First Pipeline

```python
from pipeframe import *

# Create data
df = DataFrame({
    'name': ['Alice', 'Bob', 'Charlie'],
    'age': [25, 32, 37],
    'salary': [50000, 65000, 72000]
})

# Transform with pipes
result = (df
    >> filter('age > 30')
    >> define(bonus='salary * 0.1')
    >> select('name', 'salary', 'bonus')
    >> arrange('-salary')
)

print(result)
```

## Core Concepts

### 1. The Pipe Operator `>>`

Chain operations naturally:

```python
df >> operation1 >> operation2 >> operation3
```

### 2. String Expressions

Write conditions as readable strings:

```python
df >> filter('age > 30 & salary > 50000')
df >> define(bonus='salary * 0.1')
```

### 3. Reusable Pipelines

Chain verbs without data to get a pipeline you can reuse:

```python
top_earners = filter('age > 30') >> arrange('-salary') >> head(3)
df >> top_earners
pandas_df >> top_earners    # plain pandas works too
```

### 4. Essential Verbs

| Verb | What It Does |
|------|--------------|
| `filter()` | Keep rows matching condition |
| `define()` | Create/modify columns |
| `select()` | Choose columns |
| `arrange()` | Sort rows |
| `group_by()` | Group data |
| `summarize()` | Aggregate groups |
| `left_join()` | Add columns from another table |
| `count()` | Count rows per value |

## Common Patterns

### Filter and Transform

```python
result = (df
    >> filter('status == "active"')
    >> define(total='quantity * price')
    >> select('customer', 'total')
)
```

### Group and Aggregate

```python
summary = (df
    >> group_by('category')
    >> summarize(
        count='count()',
        total='sum(amount)',
        average='mean(amount)'
    )
)

# or group for this step only
summary = df >> summarize(total='sum(amount)', by='category')
```

### Per-Group Calculations

```python
ranked = (df
    >> group_by('category')
    >> define(
        share='amount / sum(amount)',       # share of the category total
        rank='min_rank(desc(amount))',      # 1 = largest in its category
        prev='lag(amount)',                 # previous row of the same category
    )
    >> ungroup()
)
```

### Join Tables

```python
orders >> left_join(customers, by='customer_id')

# the latest price at or before each order (an as-of join)
orders >> left_join(prices, by=join_by('product_id', 'closest(date >= valid_from)'))
# ...as long as it is at most 30 days old
orders >> left_join(prices, by=join_by('product_id', "closest(date >= valid_from, max_gap='30D')"))
```

### Sort and Limit

```python
top_10 = (df
    >> arrange('-revenue')
    >> slice_rows(0, 10)
)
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

## Next Steps

- 📘 **Full Tutorial**: `examples/tutorial.ipynb`
- 📚 **Documentation**: https://pipeframe.readthedocs.io
- 💡 **Examples**: `examples/` directory
- ❓ **Questions**: Open an issue on GitHub

---

**Author**: Dr. Yasser Mustafa  
**Email**: yasser.mustafan@gmail.com
