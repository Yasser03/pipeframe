# Frequently Asked Questions

## General Questions

### What is PipeFrame?

PipeFrame is a Python library for data manipulation that uses the pipe operator (`>>`) to create readable, chainable data workflows. It's built on pandas but provides a more intuitive syntax inspired by R's dplyr and tidyverse.

### Why use PipeFrame instead of pandas?

PipeFrame doesn't replace pandas - it enhances it! benefits:
- **More Readable**: Workflows read like natural language
- **Less Nesting**: No more deeply nested function calls
- **Easier to Learn**: Consistent verb-based API
- **Compatible**: Pipe plain pandas DataFrames, and call any pandas method on PipeFrame ones

You can mix PipeFrame and pandas freely in the same code.

### Is PipeFrame production-ready?

Yes! PipeFrame is:
- ✅ Tested thoroughly
- ✅ Type-hinted
- ✅ Well-documented
- ✅ Built on proven pandas foundation
- ✅ MIT licensed

---

## Installation & Setup

### How do I install PipeFrame?

```bash
pip install pipeframe
```

### What are the dependencies?

Core dependencies:
- pandas >= 2.0 (pandas 3 is supported)
- numpy >= 1.23

Optional dependencies available through extras like `pip install pipeframe[excel]`.

### Which Python versions are supported?

Python 3.10 or higher. Python 3.10 - 3.14 are tested on every change.

---

## Usage

### How do I read the `>>` operator?

Read `>>` as **"then"** or **"pipe to"**:

```python
df >> filter('x > 5')  
# "Take df, THEN filter where x > 5"
```

### Can I use pandas methods with PipeFrame?

Absolutely! A PipeFrame `DataFrame` wraps a pandas DataFrame. Every pandas
method that PipeFrame doesn't wrap itself is forwarded to pandas, and plain
pandas DataFrames can be piped directly:

```python
import pandas as pd
from pipeframe import DataFrame, filter, select

df = DataFrame({'x': [1, 2, 3]})

# Mix PipeFrame and pandas (note the parentheses around the pipe)
result = (df >> filter('x > 1')).reset_index(drop=True) >> select('x')

# Plain pandas in, PipeFrame out
pd.DataFrame({'x': [1, 2, 3]}) >> filter('x > 1')

# Back to pandas when a library needs it
result.to_pandas()
```

### How do I debug a pipeline?

Use `peek()` to view intermediate results:

```python
result = (df
    >> filter('age > 25')
    >> peek(n=5)  # Shows first 5 rows
    >> define(category='age // 10')
    >> peek()  # Shows first 5 rows again
    >> group_by('category')
)
```

### Can I save intermediate results?

Yes, save to variables:

```python
filtered = df >> filter('age > 25')
with_bonus = filtered >> define(bonus='salary * 0.1')
final = with_bonus >> select('name', 'bonus')
```

---

## Syntax Questions

### What type of expressions can I use in `filter()`?

Any valid pandas query expression:

```python
# Comparisons
df >> filter('age > 25')
df >> filter('name == "Alice"')

# Logic
df >> filter('age > 25 & salary > 50000')
df >> filter('age > 60 | salary > 100000')

# String operations
df >> filter('name.str.startswith("A")')
df >> filter('name.str.contains("Smith")')

# In operator
df >> filter('department in ["Sales", "IT"]')
```

### How do I create calculated columns?

Use `define()` (alias for `mutate()`):

```python
df >> define(
    bonus='salary * 0.1',
    total='salary + bonus',
    is_senior='age > 35'
)
```

### Can I drop columns while selecting?

Yes, use `select()` with exclusion:

```python
# Select everything except id
df >> select('-id')

# Select everything except id and temp columns
df >> select('-id', '-temp')
```

---

## Performance

### Is PipeFrame slower than pandas?

PipeFrame has small overhead. Every verb is a thin layer over a pandas
operation, so the cost per verb is roughly constant and matters mainly for
tiny frames. Use `profile_pipeline` to time each step of your own pipeline.

### Can I use PipeFrame with large datasets?

Yes! PipeFrame uses pandas under the hood, so it handles large datasets as efficiently as pandas does. For very large data (>RAM), consider dask or polars.

### Does PipeFrame support parallel processing?

PipeFrame inherits pandas' performance characteristics. For parallel processing, integrate with dask:

```python
import dask.dataframe as dd
from pipeframe import filter, select

ddf = dd.read_csv('large_file.csv')
result = ddf.compute() >> filter('x > 5') >> select('a', 'b')
```

---

## Errors & Troubleshooting

### Do I need to convert pandas DataFrames first?

No. Since 0.3.0, `pandas_df >> filter(...)` works directly and returns a
PipeFrame `DataFrame`. Converting explicitly is still possible:

```python
from pipeframe import DataFrame
df = DataFrame(pandas_df)
pandas_again = df.to_pandas()
```

### I get "'Verb' object has no attribute ..." or "requires a verb or callable"

The right-hand side of `>>` must be a verb or a function. A common cause is
calling a pandas method on a verb instead of on the result:

```python
df >> filter('x > 1').head()      # ✗ .head() is applied to the verb
(df >> filter('x > 1')).head()    # ✓
df >> filter('x > 1') >> head()   # ✓
```

### An error says "Did you mean ...?"

Column names are checked. A misspelled column in an expression or in
`select()` raises an error that suggests the closest existing column.

### My filter expression doesn't work

Check for:
- String values need quotes: `'name == "Alice"'`
- Combine conditions with `&` / `|` (or `and` / `or`) and use parentheses when in doubt
- Column names with spaces need backticks: `` `column name` ``
- Local Python variables need `@`: `'age > @min_age'`
- Expressions are validated. File I/O, private attributes (`__class__`) and
  builtins such as `open` or `eval` are rejected on purpose.

### How do I handle missing values in expressions?

```python
# Filter out NA values
df >> filter('column.notna()')

# Replace NA before filtering
df >> define(column='column.fillna(0)') >> filter('column > 0')
```

---

## Integration

### Can I use PipeFrame in Jupyter notebooks?

Yes! PipeFrame works great in Jupyter. DataFrames render as the same HTML tables as pandas.
The tutorials in `examples/` are notebooks. Install the notebook tools with
`uv sync --group notebooks`.

### Does PipeFrame work with plotting libraries?

Yes. The `plot()` verb ends a pipeline with a matplotlib chart and returns the Axes
(install with `pip install "pipeframe[plot]"`):

```python
import matplotlib.pyplot as plt

ax = (df
    >> filter('year == 2024')
    >> group_by('month')
    >> summarize(total='sum(sales)')
    >> plot('month', 'total', kind='bar'))
plt.show()
```

pandas' `.plot()` method, seaborn and plotnine work on PipeFrame DataFrames too
(`seaborn.lineplot(data=df.to_pandas(), ...)`).

### Can I use PipeFrame with sklearn?

Absolutely:

```python
from sklearn.model_selection import train_test_split
from pipeframe import *

# Prepare data (convert to pandas for third-party libraries)
X = (data >> select('-target')).to_pandas()
y = data['target'].to_pandas()

X_train, X_test, y_train, y_test = train_test_split(X, y)
```

---

## Contributing

### How can I contribute?

See our [Contributing Guide](Contributing) for:
- Reporting bugs
- Suggesting features
- Submitting pull requests
- Writing documentation

### Where do I report bugs?

Open an issue on GitHub: https://github.com/Yasser03/pipeframe/issues

---

## More Questions?

- Check the [API Reference](API-Reference)
- Join [Discussions](https://github.com/Yasser03/pipeframe/discussions)
- Open an [Issue](https://github.com/Yasser03/pipeframe/issues)
