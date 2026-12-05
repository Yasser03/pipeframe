"""
PipeFrame: Pipe Your Data Naturally
====================================

A comprehensive data manipulation library with grammar-based syntax.
Transform your data workflows into readable, maintainable code using
the power of the pipe operator.

Basic usage:
    >>> from pipeframe import *
    >>> result = (
    ...     df
    ...     >> filter("age > 21")
    ...     >> group_by("city")
    ...     >> summarize(avg_income="mean(income)")
    ...     >> arrange("-avg_income")
    ... )

Reusable pipelines:
    >>> clean = filter("revenue > 0") >> define(margin="profit / revenue")
    >>> df >> clean  # PipeFrame DataFrame
    >>> pandas_df >> clean  # plain pandas DataFrames work too

Core verbs:
    define()    : Create or modify columns
    filter()    : Filter rows based on conditions
    select()    : Choose specific columns
    arrange()   : Sort data
    group_by()  : Group data for aggregation
    summarize() : Reduce groups to summaries
    rename()    : Rename columns
    distinct()  : Get unique rows
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("pipeframe")
except PackageNotFoundError:  # pragma: no cover - running from a source checkout
    __version__ = "0.0.0+unknown"

__author__ = "PipeFrame Team"
__email__ = "team@pipeframe.dev"
__license__ = "MIT"

# Core data structures
from .core.dataframe import DataFrame
from .core.index import Index
from .core.series import Series
from .core.verb import Pipeline, Verb, verb

# I/O operations
from .io.readers import (
    read_clipboard,
    read_csv,
    read_excel,
    read_feather,
    read_html,
    read_json,
    read_parquet,
    read_sql,
    read_sql_query,
    read_sql_table,
    read_tsv,
    to_csv,
    to_excel,
    to_json,
    to_parquet,
)

# Utility operations
from .utils.helpers import (
    Snapshot,
    peek,
    profile_pipeline,
)

# Core verbs
from .verbs.columns import (
    across,
    contains,
    ends_with,
    everything,
    if_all,
    if_any,
    matches,
    of_type,
    one_of,
    starts_with,
)

# GroupBy
from .verbs.groupby import GroupBy
from .verbs.join import (
    anti_join,
    bind_cols,
    bind_rows,
    cross_join,
    full_join,
    inner_join,
    left_join,
    right_join,
    semi_join,
)
from .verbs.joinby import JoinBy, join_by
from .verbs.lazy import LazyFrame, collect, lazy, scan_csv, scan_parquet
from .verbs.manipulate import (
    arrange,
    case_when,
    define,
    desc,
    describe,
    distinct,
    filter,
    filter_rows,
    group_by,
    head,
    if_else,
    info,
    mutate,
    order_by,
    rename,
    select,
    shape,
    slice_rows,
    summarise,
    summarize,
    tail,
    ungroup,
    where,
)
from .verbs.plot import plot

# Reshape operations
from .verbs.reshape import (
    gather,
    melt,
    pivot,
    pivot_longer,
    pivot_table,
    pivot_wider,
    separate,
    spread,
    stack,
    transpose,
    unite,
    unstack,
)
from .verbs.sinks import sink_csv, sink_parquet
from .verbs.structure import complete, crossing, expand, full_seq, nest, reframe, unnest
from .verbs.tidy import (
    count,
    drop,
    drop_na,
    fill,
    fill_na,
    pull,
    replace_na,
    sample,
    slice_max,
    slice_min,
)

# Export public interface
__all__ = [
    # Core classes
    "DataFrame",
    "Series",
    "Index",
    # Pipelines
    "Verb",
    "Pipeline",
    "verb",
    # Version info
    "__version__",
    # Manipulation verbs
    "define",
    "mutate",
    "select",
    "filter",
    "filter_rows",
    "where",
    "order_by",
    "arrange",
    "group_by",
    "summarize",
    "summarise",
    "head",
    "tail",
    "shape",
    "info",
    "describe",
    "ungroup",
    "rename",
    "distinct",
    "count",
    "drop",
    "drop_na",
    "fill",
    "fill_na",
    "pull",
    "replace_na",
    "sample",
    "slice_max",
    "slice_min",
    "complete",
    "full_seq",
    "expand",
    "crossing",
    "reframe",
    "nest",
    "unnest",
    "plot",
    "lazy",
    "scan_csv",
    "scan_parquet",
    "sink_csv",
    "sink_parquet",
    "join_by",
    "JoinBy",
    "collect",
    "LazyFrame",
    "anti_join",
    "bind_cols",
    "bind_rows",
    "cross_join",
    "full_join",
    "inner_join",
    "left_join",
    "right_join",
    "semi_join",
    "slice_rows",
    # Conditional functions
    "if_else",
    "case_when",
    # Selection helpers
    "starts_with",
    "ends_with",
    "contains",
    "matches",
    "one_of",
    "everything",
    "of_type",
    "across",
    "if_any",
    "if_all",
    "desc",
    # GroupBy
    "GroupBy",
    # Reshape operations
    "pivot_wider",
    "pivot_longer",
    "pivot",
    "pivot_table",
    "melt",
    "gather",
    "stack",
    "unstack",
    "spread",
    "separate",
    "unite",
    "transpose",
    # I/O operations
    "read_csv",
    "read_tsv",
    "read_excel",
    "read_json",
    "read_parquet",
    "read_feather",
    "read_sql",
    "read_sql_table",
    "read_sql_query",
    "read_clipboard",
    "read_html",
    "to_csv",
    "to_excel",
    "to_json",
    "to_parquet",
    # Utilities
    "peek",
    "Snapshot",
    "profile_pipeline",
]
