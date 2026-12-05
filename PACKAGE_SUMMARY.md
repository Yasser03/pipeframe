# PipeFrame - Complete GitHub Repository Package

**Version:** 0.3.0  
**Author:** Dr. Yasser Mustafa  
**Email:** yasser.mustafan@gmail.com  
**License:** MIT

---

## 📦 What's Included

This is a complete, production-ready Python package ready for GitHub and PyPI publication.

### Package Contents

```
pipeframe/
├── pipeframe/                  # Main package (~13,000 lines of Python)
│   ├── __init__.py            # Public API; __version__ read from package metadata
│   ├── _compat.py             # pandas 2.x / 3.x compatibility shims
│   ├── exceptions.py          # Custom exception hierarchy (with "did you mean" hints)
│   ├── py.typed               # PEP 561 type checking marker
│   ├── core/                  # Core data structures
│   │   ├── dataframe.py       # Enhanced DataFrame
│   │   ├── series.py          # Series wrapper
│   │   ├── index.py           # Index wrapper
│   │   ├── verb.py            # Verb / Pipeline objects and the @verb decorator
│   │   ├── expressions.py     # AST-validated expression engine (@variables, np/pd proxies)
│   │   ├── functions.py       # Aggregates and window functions (lag, cumsum, min_rank, ...)
│   │   └── _delegate.py       # Fallthrough to the full pandas API
│   ├── verbs/                 # Data manipulation verbs
│   │   ├── manipulate.py      # define, filter, select, arrange, summarize, ...
│   │   ├── groupby.py         # GroupBy object
│   │   ├── columns.py         # Selection helpers, across(), if_any(), if_all()
│   │   ├── join.py            # left/right/inner/full/semi/anti/cross joins, bind_rows/cols
│   │   ├── joinby.py          # join_by(): inequality, range and rolling (as-of) conditions, max_gap
│   │   ├── tidy.py            # count, drop, pull, sample, slice_max/min, drop_na, fill_na, fill
│   │   ├── structure.py       # complete, expand, crossing, full_seq, reframe, nest, unnest
│   │   ├── plot.py            # plot(): the pipeline-ending chart verb, with facet= panels
│   │   ├── lazy.py            # lazy(), scan_csv/parquet() (threaded reads), collect(streaming=): pushdown, top-n, pruning, lazy right tables
│   │   ├── sinks.py           # sink_parquet() / sink_csv(): chunk-by-chunk writes, partition_by= folders
│   │   └── reshape.py         # pivot_longer/wider, separate, unite, ...
│   ├── io/
│   │   └── readers.py         # Readers and writers
│   └── utils/
│       └── helpers.py         # Pipeline profiling / debugging helpers
├── tests/                     # 442 tests (pytest + Hypothesis)
│   ├── test_basic.py          # Core behaviour
│   ├── test_verbs.py          # Verbs, pipelines, pandas interop, @variables
│   ├── test_windows.py        # Grouped verbs, aggregates, window and time functions
│   ├── test_join.py           # Joins, bind_rows, bind_cols
│   ├── test_joinby.py         # join_by(): every condition, brute-force reference
│   ├── test_by.py             # by= per-verb grouping
│   ├── test_across.py         # Selectors, across(), if_any(), if_all()
│   ├── test_tidy.py           # count, drop, pull, sample, slice_max/min, missing values
│   ├── test_structure.py      # complete, expand, crossing, full_seq, reframe, nest, unnest
│   ├── test_plot.py           # plot() and facets (Agg backend)
│   ├── test_lazy.py           # lazy plans, multi-file scans, streaming, lazy joins: pushdown, top-n, pruning
│   ├── test_sinks.py          # sink_parquet() / sink_csv(): types across chunks, partitions, failures
│   ├── test_summarize.py      # Aggregation planner
│   ├── test_security.py       # Known expression-escape attempts
│   ├── test_compat.py         # pandas 2.0 - 3.x behaviour
│   ├── test_wrappers.py       # Series / Index / delegation
│   ├── test_skill.py          # The agent skill is well formed and its examples run
│   └── test_properties.py     # Property-based tests
├── skills/pipeframe/          # Agent skill for AI coding agents
│   ├── SKILL.md               # How to write PipeFrame code: expressions, grouping, joins, large data
│   └── references/            # verbs.md (every verb), large-data.md (lazy, scans, streaming, sinks)
├── examples/                  # Example scripts and notebooks
├── docs/API.md                # API reference
├── .github/workflows/
│   ├── tests.yml              # ruff, mypy, pytest matrix (3.10 - 3.14), lowest-deps job
│   └── publish.yml            # uv build + PyPI Trusted Publishing
├── pyproject.toml             # Metadata, uv_build backend, dependency groups, ruff/mypy/pytest config
├── uv.lock                    # Locked development environment
├── .pre-commit-config.yaml    # ruff + uv-lock hooks
├── README.md, QUICKSTART.md, INSTALLATION.md, CONTRIBUTING.md, CHANGELOG.md
└── LICENSE                    # MIT License
```

---

## ✨ Key Features

### 1. Complete Implementation (~13,000 lines)
- ✅ Core DataFrame, Series, Index classes
- ✅ 107 exported verbs, helpers and classes
- ✅ Joins, grouped verbs, window functions and `across()`
- ✅ `complete()`, `expand()` / `crossing()`, `reframe()`, `nest()` / `unnest()` and the `plot()` verb with small multiples
- ✅ Lazy pipelines with filter pushdown, top-n sorts and column pruning (`lazy()` / `collect()` / `.explain()`), and file scans that read only what a plan uses (`scan_csv()` / `scan_parquet()`), over many files and partitioned folders
- ✅ Streaming `collect(streaming=True)` for files larger than memory, combining per-chunk summaries (`var` / `std` too) and keeping top-n, `head()` and `distinct()` rows as it reads
- ✅ Parquet files of a multi-file scan read in parallel (`threads=`), and scans as the right table of a join, read with pushed filters and columns
- ✅ Sinks (`sink_parquet()` / `sink_csv()`) that write results chunk by chunk, into `partition_by=` folders too
- ✅ Inequality, range and rolling joins (`join_by()`, with `max_gap=`) and per-verb grouping (`by=`)
- ✅ 11 data readers + 4 writers
- ✅ 11 reshape operations
- ✅ Complete GroupBy functionality
- ✅ Security hardening throughout
- ✅ 100% type hint coverage

### 2. Production Ready
- ✅ Comprehensive error handling
- ✅ Custom exception hierarchy
- ✅ Input validation on all functions
- ✅ Security features (expression validation)
- ✅ Performance optimized (~10% overhead)

### 3. Professional Documentation
- ✅ 13KB comprehensive README
- ✅ Complete tutorial Jupyter notebook
- ✅ Quick start guide
- ✅ Installation & publishing guide
- ✅ Contributing guidelines
- ✅ Changelog

### 4. Developer Experience
- ✅ Modern packaging (pyproject.toml)
- ✅ GitHub Actions CI/CD
- ✅ Pre-commit hooks support
- ✅ Comprehensive test suite
- ✅ Example scripts
- ✅ Type checking support

### 5. Innovation: Utility Module
NEW! Additional helper functions:
- `@timer` - Profile function execution
- `@catch_empty` - Handle empty DataFrames
- `@validate_columns` - Validate required columns
- `Snapshot` - Track pipeline changes
- `profile_pipeline()` - Identify bottlenecks
- `peek()` - Debug pipelines
- `check_data_quality()` - Data validation

---

## 🚀 Quick Start

### Installation (once published to PyPI)

```bash
pip install pipeframe
```

### First Pipeline

```python
from pipeframe import *

df = DataFrame({
    'name': ['Alice', 'Bob', 'Charlie'],
    'age': [25, 32, 37],
    'salary': [50000, 65000, 72000]
})

result = (df
    >> filter('age > 30')
    >> define(bonus='salary * 0.1')
    >> arrange('-salary')
)
```

---

## 📋 Pre-Publication Checklist

### Code Quality
- [x] Formatted with `ruff format`
- [x] Linted and import-sorted with `ruff check` (pyflakes, pycodestyle, bugbear, bandit, pyupgrade, ...)
- [x] `mypy` clean
- [x] Type hints on all public APIs
- [x] Docstrings (Google style) on all functions

### Testing
- [x] Test suite created
- [x] Core functionality tested
- [x] Security features tested
- [x] GitHub Actions configured

### Documentation
- [x] Comprehensive README
- [x] Tutorial notebook
- [x] Quick start guide
- [x] Installation guide
- [x] Contributing guide
- [x] Changelog
- [x] Example scripts

### Packaging
- [x] pyproject.toml (PEP 621, `uv_build` backend, PEP 735 dependency groups)
- [x] uv.lock committed
- [x] LICENSE file (MIT)
- [x] .gitignore configured
- [x] py.typed marker

### Repository
- [x] README badges ready
- [x] GitHub Actions workflows
- [x] Issue templates (optional)
- [x] Code of conduct (optional)

---

## 📝 Next Steps to Publish

### 1. Create GitHub Repository

```bash
# Initialize git (if not already done)
git init
git add .
git commit -m "Initial commit: PipeFrame v0.2.0"

# Create repo on GitHub, then:
git remote add origin https://github.com/Yasser03/pipeframe.git
git branch -M main
git push -u origin main
```

### 2. Test Locally

```bash
uv sync
uv run pytest
uv run python examples/quickstart.py
```

### 3. Build Package

```bash
uv build
```

### 4. Publish to PyPI

Create a GitHub release. `.github/workflows/publish.yml` builds the package and
uploads it with Trusted Publishing. To upload manually instead, run `uv publish`.

### 5. Create GitHub Release

```bash
# Tag version
git tag v0.3.0
git push --tags

# Create release on GitHub with:
# - Release notes from CHANGELOG.md
# - Upload built distributions
```

---

## 🎯 Marketing & Promotion

### Package Description (for PyPI)

> PipeFrame: Pipe Your Data Naturally
>
> A modern, intuitive data manipulation library for Python that makes your data workflows read like natural language. Built on pandas with a clean, pipe-based syntax inspired by R's dplyr.
>
> Features:
> - Natural pipe operator >>
> - Readable string expressions
> - Security hardened
> - Pandas compatible
> - Full type hints
> - Production ready

### Keywords (for PyPI)

data, manipulation, pandas, dplyr, pipe, dataframe, tidyverse, grammar, data-science, analysis, etl, data-wrangling

### Social Media Post

> 🔄 Introducing PipeFrame!
>
> Make your Python data pipelines readable:
>
> df >> filter('age > 30') >> group_by('dept') >> summarize(avg='mean(salary)')
>
> ✅ Natural syntax
> ✅ Pandas compatible  
> ✅ Security hardened
> ✅ Type safe
>
> pip install pipeframe
>
> #Python #DataScience #pandas

---

## 👨‍💻 About the Author

**Dr. Yasser Mustafa**

*AI & Data Science Specialist*

- 🎓 **Education**: PhD in Theoretical Nuclear Physics
- 📊 **Experience**: 10+ years in production AI/ML systems
- 🔬 **Research**: 48+ published papers
- 💼 **Industry Experience**:
  - Government: Abu Dhabi Sports Council (policy analysis, predictive models)
  - Media: Track24 (global news monitoring, NLP systems)
  - Recruitment: Reed (semantic CV matching for 300K+ candidates)
  - Energy: ADNOC (data analytics, ML pipelines)
- 🛠️ **Expertise**:
  - NLP & LLMs (LangChain, RAG systems, Transformers)
  - Production ML systems (AWS, Docker, CI/CD)
  - Data pipeline architecture
  - Technical leadership & mentoring
- 📍 **Location**: Newcastle Upon Tyne, UK (hybrid/remote work)
- 🌐 **Languages**: English (fluent), Arabic (native)

**PipeFrame** was born from a decade of building data pipelines in production environments, combining the elegance of R's tidyverse with Python's practicality and modern security standards.

---

## 📊 Package Statistics

- **Python Code**: ~13,000 lines in the package
- **Documentation**: 50+ KB
- **Tests**: 410 (pytest + Hypothesis), on pandas 2.0 - 3.x and numpy 1.23 - 2.x
- **Type Hints**: 100% (checked with mypy)
- **Dependencies**: pandas, numpy (+ optional: openpyxl, pyarrow, sqlalchemy, matplotlib)
- **Python Support**: 3.10, 3.11, 3.12, 3.13, 3.14
- **OS Support**: Linux, macOS, Windows

---

## 📞 Support & Contact

- **GitHub**: https://github.com/Yasser03/pipeframe
- **Issues**: https://github.com/Yasser03/pipeframe/issues
- **Discussions**: https://github.com/Yasser03/pipeframe/discussions
- **Email**: yasser.mustafan@gmail.com
- **LinkedIn**: [Dr. Yasser Mustafa](https://www.linkedin.com/in/yasser-mustafa-phd-72886344/)

---

## 📄 License

MIT License - Free for commercial and personal use.

Copyright (c) 2024-2026 Dr. Yasser Mustafa

---

## 🌟 Contributing

Contributions are welcome! See CONTRIBUTING.md for guidelines.

Areas we especially welcome contributions:
- Performance optimizations
- Additional verbs (`complete`, `nest` / `unnest`)
- Backend support (Polars, DuckDB)
- Documentation improvements
- Example notebooks
- Bug fixes

---

## 🙏 Acknowledgments

- **Inspiration**: R's dplyr and tidyverse
- **Foundation**: pandas library
- **Community**: All contributors and users

---

**Built with ❤️ for data scientists who value readability**

*Make your data speak naturally with PipeFrame* 🔄
