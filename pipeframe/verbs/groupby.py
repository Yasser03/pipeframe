"""
GroupBy implementation for PipeFrame.

Provides group-by-apply-combine functionality with verb interface.
"""

from __future__ import annotations

import html
from collections.abc import Callable
from typing import Any

import pandas as pd

from ..core.dataframe import DataFrame
from ..core.series import Series
from ..core.verb import pipe
from ..exceptions import PipeFrameGroupByError


class GroupBy:
    """
    GroupBy object for aggregation operations.

    Created by DataFrame.groupby() or group_by() verb.

    Examples
    --------
    >>> df >> group_by("category") >> summarize(avg="mean(value)")
    """

    def __init__(
        self,
        df: DataFrame,
        by: str | list[str],
        level: int | str | list | None = None,
        as_index: bool = True,
        sort: bool = True,
        group_keys: bool = True,
        observed: bool = False,
        dropna: bool = True,
    ):
        """Initialize GroupBy."""
        self._df = df if isinstance(df, DataFrame) else DataFrame(df)
        self._by = [by] if isinstance(by, str) else by
        self._level = level
        # Kept so verbs such as summarize() can regroup derived columns consistently.
        self._options: dict[str, Any] = {
            "sort": sort,
            "observed": observed,
            "dropna": dropna,
        }
        self._grouped = self._df._data.groupby(
            by=by,
            level=level,
            as_index=as_index,
            sort=sort,
            group_keys=group_keys,
            observed=observed,
            dropna=dropna,
        )

    def __rshift__(self, other: Callable[[Any], Any]) -> Any:
        """Enable piping from grouped data: ``grouped >> summarize(...)``."""
        if not callable(other):
            raise PipeFrameGroupByError(f"Cannot pipe to non-callable: {type(other).__name__}")
        return pipe(self, other)

    def _header(self) -> str:
        keys = self._by if self._by is not None else [f"level {self._level}"]
        return f"# Groups: {', '.join(map(str, keys))} [{self.ngroups}]"

    def __repr__(self) -> str:
        return f"{self._header()}\n{self._df!r}"

    def _repr_html_(self) -> str:
        table = self._df._repr_html_() or f"<pre>{html.escape(repr(self._df))}</pre>"
        return f"<p><code>{html.escape(self._header())}</code></p>{table}"

    def _with_data(self, data: Any) -> GroupBy:
        """The same grouping applied to new rows/columns (used by grouped verbs)."""
        return GroupBy(data, self._by, level=self._level, **self._options)

    @property
    def group_columns(self) -> list[Any]:
        """Columns the data is grouped by."""
        return list(self._by or [])

    def __len__(self) -> int:
        """Number of groups."""
        return self.ngroups

    @property
    def groups(self) -> dict:
        """Return groups dictionary."""
        return self._grouped.groups

    @property
    def ngroups(self) -> int:
        """Return number of groups."""
        return self._grouped.ngroups

    def size(self) -> Series:
        """Return size of each group."""
        return Series(self._grouped.size())

    def count(self) -> DataFrame:
        """Count non-NA values in each group."""
        return DataFrame(self._grouped.count())

    def sum(self, numeric_only: bool = True) -> DataFrame:
        """Sum values in each group."""
        return DataFrame(self._grouped.sum(numeric_only=numeric_only))

    def mean(self, numeric_only: bool = True) -> DataFrame:
        """Mean of each group."""
        return DataFrame(self._grouped.mean(numeric_only=numeric_only))

    def median(self, numeric_only: bool = True) -> DataFrame:
        """Median of each group."""
        return DataFrame(self._grouped.median(numeric_only=numeric_only))

    def min(self, numeric_only: bool = True) -> DataFrame:
        """Minimum of each group."""
        return DataFrame(self._grouped.min(numeric_only=numeric_only))

    def max(self, numeric_only: bool = True) -> DataFrame:
        """Maximum of each group."""
        return DataFrame(self._grouped.max(numeric_only=numeric_only))

    def std(self, ddof: int = 1, numeric_only: bool = True) -> DataFrame:
        """Standard deviation of each group."""
        return DataFrame(self._grouped.std(ddof=ddof, numeric_only=numeric_only))

    def var(self, ddof: int = 1, numeric_only: bool = True) -> DataFrame:
        """Variance of each group."""
        return DataFrame(self._grouped.var(ddof=ddof, numeric_only=numeric_only))

    def first(self) -> DataFrame:
        """First value in each group."""
        return DataFrame(self._grouped.first())

    def last(self) -> DataFrame:
        """Last value in each group."""
        return DataFrame(self._grouped.last())

    def head(self, n: int = 5) -> DataFrame:
        """First n rows of each group."""
        return DataFrame(self._grouped.head(n))

    def tail(self, n: int = 5) -> DataFrame:
        """Last n rows of each group."""
        return DataFrame(self._grouped.tail(n))

    def apply(self, func: Callable, *args: Any, **kwargs: Any) -> DataFrame:
        """Apply function to each group."""
        result = self._grouped.apply(func, *args, **kwargs)
        if isinstance(result, pd.DataFrame):
            return DataFrame(result)
        if isinstance(result, pd.Series):
            return DataFrame(result.to_frame())
        return result

    def agg(self, func: str | list | dict, **kwargs: Any) -> DataFrame:
        """Aggregate using one or more operations."""
        result = self._grouped.agg(func, **kwargs)
        return DataFrame(result.reset_index())

    def aggregate(self, func: str | list | dict, **kwargs: Any) -> DataFrame:
        """Alias for agg."""
        return self.agg(func, **kwargs)

    def transform(self, func: str | Callable, *args: Any, **kwargs: Any) -> DataFrame:
        """Transform values in each group."""
        result = self._grouped.transform(func, *args, **kwargs)
        return DataFrame(result)

    def filter(self, func: Callable, dropna: bool = True) -> DataFrame:
        """Filter groups based on function."""
        result = self._grouped.filter(func, dropna=dropna)
        return DataFrame(result)

    def ungroup(self) -> DataFrame:
        """Return ungrouped DataFrame."""
        return self._df
