"""
Core manipulation verbs for PipeFrame.

This module provides all the data manipulation verbs including:
- Column operations (define, select, rename)
- Row operations (filter, arrange, slice, distinct)
- GroupBy operations
- Reshape operations
"""

from .groupby import GroupBy
from .manipulate import (
    arrange,
    case_when,
    contains,
    define,
    desc,
    describe,
    distinct,
    ends_with,
    filter,
    filter_rows,
    group_by,
    head,
    if_else,
    info,
    matches,
    mutate,
    one_of,
    rename,
    select,
    shape,
    slice_rows,
    starts_with,
    summarise,
    summarize,
    tail,
    ungroup,
)
from .reshape import (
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

__all__ = [
    # Manipulation verbs
    "define",
    "mutate",
    "select",
    "filter",
    "filter_rows",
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
    "slice_rows",
    "if_else",
    "case_when",
    "starts_with",
    "ends_with",
    "contains",
    "matches",
    "one_of",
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
]
