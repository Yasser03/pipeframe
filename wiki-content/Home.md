# Welcome to PipeFrame! 🔄

**Pipe Your Data Naturally**

PipeFrame is a modern, intuitive data manipulation library for Python that makes your data workflows read like natural language. Built on pandas' robust foundation with a clean, pipe-based syntax inspired by R's dplyr and tidyverse.

## Quick Links

- 📦 **[Installation](Installation)** - Get started in seconds
- 🚀 **[Quick Start](Quick-Start)** - Your first pipeline in 5 minutes
- 📚 **[API Reference](API-Reference)** - Complete function documentation
- 💡 **[Examples](Examples)** - Real-world use cases
- 🤝 **[Contributing](Contributing)** - Join the community
- ❓ **[FAQ](FAQ)** - Common questions answered

## Installation

```bash
pip install pipeframe     # or: uv add pipeframe
```

Requires Python 3.10+ and pandas 2.0+ (pandas 3 supported).

## Example

```python
from pipeframe import *

# Read like a story!
result = (df
    >> filter('age > 21')
    >> group_by('city')
    >> summarize(avg_income='mean(income)', count='count()')
    >> arrange('-avg_income')
)
```

> **💡 How to read `>>`:** Read the `>>` operator as **"pipe to"** or **"then"**.

## Key Features

- 🔗 **Intuitive Pipe Operator** (`>>`) - Chain operations naturally
- 📊 **dplyr-Style Verbs** - `filter()`, `select()`, `mutate()`, and more
- ♻️ **Reusable Pipelines** - `clean = filter(...) >> define(...)` is a value you can apply to many tables
- 🤝 **Joins** - `left_join`, `inner_join`, `semi_join`, `anti_join`, ... and `bind_rows`
- 🪟 **Window Functions** - `lag`, `cumsum`, `min_rank`, `rolling_mean`, ... within groups
- 🧮 **Many Columns at Once** - `across(of_type('number'), 'mean(_)')`, `if_any()`, `if_all()`
- 🧩 **Complete & Nest** - `complete()` fills in missing combinations; `expand()` / `crossing()` build grids; `nest()` / `unnest()` for per-group models
- 📐 **Multi-row Summaries** - `reframe()` for quantiles, top-n and distinct values per group
- 💤 **Lazy Pipelines** - `lazy(df)` or `scan_csv()` / `scan_parquet()` `>> ... >> collect()` reads only the columns a plan uses, moves filters early (into scans joined as right tables too) and runs `arrange() >> head()` as a top-n
- 🗂️ **Many Files, Larger than Memory** - `scan_csv('sales/*.csv')`, partitioned folders that open only the partitions a filter needs, Parquet files read in parallel, `collect(streaming=True)` with per-chunk summaries and top-n, and `sink_parquet()` / `sink_csv()` to write results chunk by chunk
- 📅 **Inequality & Rolling Joins** - `join_by('between(date, start, end)')`, as-of matches with `closest(time >= quoted_at, max_gap='5min')`
- 🏷️ **Per-verb Grouping** - `summarize(..., by='store')`, no `group_by()` / `ungroup()` needed
- 📈 **Charts in the Pipe** - `>> plot('date', 'revenue')`, one series per group, `facet=` small multiples
- 🐼 **Pandas Compatible** - Pipe plain `pandas.DataFrame`s; every pandas method still works
- 🔒 **Validated Expressions** - String expressions are checked against an allow-list before they run
- 🎯 **Readable Syntax** - Code that reads like English
- 🚀 **Tested** - pandas 2.0 - 3.x, Python 3.10 - 3.14, type-hinted

## Resources

- **GitHub**: https://github.com/Yasser03/pipeframe
- **PyPI**: https://pypi.org/project/pipeframe/
- **Issues**: https://github.com/Yasser03/pipeframe/issues
- **Discussions**: https://github.com/Yasser03/pipeframe/discussions

## Community

Join our growing community of data scientists and engineers using PipeFrame!

- Share your pipelines
- Ask questions
- Contribute code
- Report bugs
- Suggest features

**Start Building Better Pipelines Today!** 🚀
