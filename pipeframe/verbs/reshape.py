"""
Reshape operations for PipeFrame - transform data between wide and long formats.

This module provides functions for reshaping DataFrames, including:
- Pivoting (wide to long and long to wide)
- Melting and stacking
- Separating and uniting columns
- Tidyr-style reshaping operations

Every function works in a pipe (``df >> stack()``); functions that historically
took the DataFrame as first argument (``pivot``, ``pivot_table``, ``stack``,
``unstack``, ``transpose``) also still work when called eagerly
(``stack(df)``).
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from .. import _compat
from ..core.dataframe import DataFrame
from ..core.verb import verb
from ..exceptions import PipeFrameValueError
from ._common import _check_columns, _frame

_ROW_ID = "_pf_row_id"


def _is_missing(value: Any) -> bool:
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):  # list-like cell
        return False


def _as_list(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


# ============================================================================
# Pivot Operations
# ============================================================================


@verb
def pivot_wider(
    df: DataFrame | pd.DataFrame,
    id_cols: str | list[str] | None = None,
    names_from: str | list[str] | None = None,
    values_from: str | list[str] | None = None,
    values_fill: Any | None = None,
    names_sep: str = "_",
    names_prefix: str = "",
) -> DataFrame:
    """
    Pivot data from long to wide format (tidyr-style).

    Parameters
    ----------
    df : DataFrame
        Input DataFrame (long format)
    id_cols : str or list of str, optional
        Columns that identify observations. Defaults to every column not used
        by ``names_from`` or ``values_from``.
    names_from : str or list of str
        Column(s) whose values become new column names
    values_from : str or list of str
        Column(s) whose values fill the new columns
    values_fill : scalar, optional
        Value to use for missing combinations
    names_sep : str, default '_'
        Separator for column names built from several columns
    names_prefix : str, default ''
        Prefix added to new column names

    Examples
    --------
    >>> df = DataFrame(
    ...     {
    ...         "id": [1, 1, 2, 2],
    ...         "measure": ["height", "weight", "height", "weight"],
    ...         "value": [170, 70, 180, 80],
    ...     }
    ... )
    >>> df >> pivot_wider(id_cols="id", names_from="measure", values_from="value")
    #    id  height  weight
    # 0   1     170      70
    # 1   2     180      80
    """
    data = _frame(df, "pivot_wider")
    if names_from is None:
        raise PipeFrameValueError("names_from is required for pivot_wider")
    if values_from is None:
        raise PipeFrameValueError("values_from is required for pivot_wider")

    names_cols = _as_list(names_from)
    values_cols = _as_list(values_from)
    if id_cols is None:
        used = set(names_cols) | set(values_cols)
        id_list = [col for col in data.columns if col not in used]
    else:
        id_list = _as_list(id_cols)
    _check_columns(data, names_cols + values_cols + id_list)

    result = data.pivot(
        index=id_list or None,
        columns=names_cols[0] if len(names_cols) == 1 else names_cols,
        values=values_cols[0] if len(values_cols) == 1 else values_cols,
    )

    if isinstance(result.columns, pd.MultiIndex):
        result.columns = [names_sep.join(map(str, col)).strip() for col in result.columns]
    if names_prefix:
        result.columns = [f"{names_prefix}{col}" for col in result.columns]
    result.columns.name = None
    if values_fill is not None:
        result = result.fillna(values_fill)

    return DataFrame(result.reset_index() if id_list else result.reset_index(drop=True))


@verb
def pivot_longer(
    df: DataFrame | pd.DataFrame,
    cols: str | list[str] | None = None,
    cols_vary: str = "fastest",
    names_to: str | list[str] = "variable",
    values_to: str = "value",
    names_prefix: str = "",
    names_sep: str | None = None,
    names_pattern: str | None = None,
    values_drop_na: bool = False,
) -> DataFrame:
    """
    Pivot data from wide to long format (tidyr-style).

    Parameters
    ----------
    df : DataFrame
        Input DataFrame (wide format)
    cols : str, list of str, or None
        Columns to pivot. If None, uses all numeric columns.
    cols_vary : {'fastest', 'slowest'}, default 'fastest'
        'fastest' keeps the values of each input row together; 'slowest'
        keeps the values of each pivoted column together.
    names_to : str or list of str, default 'variable'
        Name of the new column holding the old column names. Give a list
        together with ``names_sep`` or ``names_pattern`` to split names into
        several columns.
    values_to : str, default 'value'
        Name of the new column holding the values
    names_prefix : str, default ''
        Prefix removed from the old column names
    names_sep : str, optional
        Separator used to split column names into ``names_to`` columns
    names_pattern : str, optional
        Regex with one capture group per ``names_to`` column
    values_drop_na : bool, default False
        Drop rows whose value is missing

    Examples
    --------
    >>> df = DataFrame({"id": [1, 2], "height": [170, 180], "weight": [70, 80]})
    >>> df >> pivot_longer(cols=["height", "weight"], names_to="measure", values_to="value")
    #    id measure  value
    # 0   1  height    170
    # 1   1  weight     70
    # 2   2  height    180
    # 3   2  weight     80
    >>> scores = DataFrame({"id": [1], "math_2023": [90], "math_2024": [95]})
    >>> scores >> pivot_longer(
    ...     cols=["math_2023", "math_2024"], names_to=["subject", "year"], names_sep="_"
    ... )
    """
    data = _frame(df, "pivot_longer")
    if cols_vary not in ("fastest", "slowest"):
        raise PipeFrameValueError("cols_vary must be 'fastest' or 'slowest'")
    if names_sep is not None and names_pattern is not None:
        raise PipeFrameValueError("Use either names_sep or names_pattern, not both")

    value_cols = (
        data.select_dtypes(include="number").columns.tolist() if cols is None else _as_list(cols)
    )
    _check_columns(data, value_cols)
    id_vars = [col for col in data.columns if col not in value_cols]

    renamed = {
        col: col[len(names_prefix) :]
        for col in value_cols
        if names_prefix and isinstance(col, str) and col.startswith(names_prefix)
    }
    work = data.rename(columns=renamed).assign(**{_ROW_ID: np.arange(len(data))})
    value_cols = [renamed.get(col, col) for col in value_cols]

    split = names_sep is not None or names_pattern is not None
    var_name = _ROW_ID + "_name" if split else str(names_to)
    result = work.melt(
        id_vars=[*id_vars, _ROW_ID], value_vars=value_cols, var_name=var_name, value_name=values_to
    )
    if cols_vary == "fastest":
        result = result.sort_values(_ROW_ID, kind="stable")

    if split:
        targets = _as_list(names_to)
        names = result[var_name].astype(str)
        if names_sep is not None:
            parts = names.str.split(names_sep, n=len(targets) - 1, expand=True, regex=False)
        else:
            parts = names.str.extract(names_pattern)
        if parts.shape[1] != len(targets):
            raise PipeFrameValueError(
                f"names_to has {len(targets)} names but the column names split into "
                f"{parts.shape[1]} pieces"
            )
        for position, target in enumerate(targets):
            result[target] = parts.iloc[:, position].to_numpy()
        result = result[[*id_vars, _ROW_ID, *targets, values_to]]

    if values_drop_na:
        result = result.dropna(subset=[values_to])

    return DataFrame(result.drop(columns=_ROW_ID).reset_index(drop=True))


@verb
def pivot(
    df: DataFrame | pd.DataFrame,
    index: str | list[str] | None = None,
    columns: str | list[str] | None = None,
    values: str | list[str] | None = None,
) -> DataFrame:
    """
    Pivot DataFrame (pandas-style).

    Examples
    --------
    >>> df >> pivot(index="date", columns="type", values="value")
    >>> pivot(df, index="date", columns="type", values="value")  # eager form
    """
    result = _frame(df, "pivot").pivot(index=index, columns=columns, values=values)
    result.columns.name = None
    return DataFrame(result.reset_index())


@verb
def pivot_table(
    df: DataFrame | pd.DataFrame,
    values: str | list[str] | None = None,
    index: str | list[str] | None = None,
    columns: str | list[str] | None = None,
    aggfunc: str | list[str] | Callable[..., Any] = "mean",
    fill_value: Any | None = None,
    margins: bool = False,
    dropna: bool = True,
    margins_name: str = "All",
) -> DataFrame:
    """
    Create a pivot table with aggregation.

    Examples
    --------
    >>> df >> pivot_table(values="sales", index="date", columns="category", aggfunc="sum")
    """
    result = pd.pivot_table(
        _frame(df, "pivot_table"),
        values=values,
        index=index,
        columns=columns,
        aggfunc=aggfunc,
        fill_value=fill_value,
        margins=margins,
        dropna=dropna,
        margins_name=margins_name,
        observed=False,
    )
    return DataFrame(result.reset_index())


# ============================================================================
# Melt and Stack Operations
# ============================================================================


@verb
def melt(
    df: DataFrame | pd.DataFrame,
    id_vars: str | list[str] | None = None,
    value_vars: str | list[str] | None = None,
    var_name: str = "variable",
    value_name: str = "value",
    col_level: int | str | None = None,
    ignore_index: bool = True,
) -> DataFrame:
    """
    Unpivot DataFrame from wide to long format (pandas ``melt`` semantics).

    Examples
    --------
    >>> df = DataFrame({"id": [1, 2], "A": [10, 20], "B": [30, 40]})
    >>> df >> melt(id_vars="id", var_name="letter", value_name="number")
    """
    result = pd.melt(
        _frame(df, "melt"),
        id_vars=id_vars,
        value_vars=value_vars,
        var_name=var_name,
        value_name=value_name,
        col_level=col_level,
        ignore_index=ignore_index,
    )
    return DataFrame(result)


# Alias for tidyr compatibility
gather = melt


@verb
def stack(
    df: DataFrame | pd.DataFrame, level: int | str | list[Any] = -1, dropna: bool = True
) -> DataFrame:
    """
    Stack DataFrame columns into rows.

    Examples
    --------
    >>> DataFrame({"A": [1, 2], "B": [3, 4]}) >> stack()
    """
    return DataFrame(_compat.stack(_frame(df, "stack"), level=level, dropna=dropna).reset_index())


@verb
def unstack(
    df: DataFrame | pd.DataFrame,
    level: int | str | list[Any] = -1,
    fill_value: Any | None = None,
) -> DataFrame:
    """
    Unstack the innermost index level into columns.

    Examples
    --------
    >>> stacked >> unstack()
    """
    return DataFrame(
        _frame(df, "unstack").unstack(level=level, fill_value=fill_value).reset_index()
    )


# Alias for tidyr compatibility
spread = pivot_wider


# ============================================================================
# Column Operations
# ============================================================================


@verb
def separate(
    df: DataFrame | pd.DataFrame,
    col: str,
    into: list[str],
    sep: str = r"\s+",
    remove: bool = True,
    convert: bool = False,
    extra: str = "warn",
    fill: str = "warn",
) -> DataFrame:
    """
    Separate one column into multiple columns (tidyr-style).

    Parameters
    ----------
    df : DataFrame
        Input DataFrame
    col : str
        Column to separate
    into : list of str
        Names of new columns
    sep : str, default r'\\s+'
        Separator (regex when longer than one character)
    remove : bool, default True
        Remove original column
    convert : bool, default False
        Convert columns whose values are all numeric to numbers
    extra : {'warn', 'drop', 'merge'}, default 'warn'
        Too many pieces: warn and drop, drop silently, or keep the remainder
        (unsplit) in the last column
    fill : {'warn', 'right'}, default 'warn'
        Too few pieces: warn and fill with missing values on the right, or do
        so silently

    Examples
    --------
    >>> df = DataFrame({"name": ["John Doe", "Jane Smith", "Bob Jones"]})
    >>> df >> separate("name", into=["first", "last"], sep=" ")
    #   first   last
    # 0  John    Doe
    # 1  Jane  Smith
    # 2   Bob  Jones
    """
    result = _frame(df, "separate").copy()
    _check_columns(result, [col])
    if extra not in ("warn", "drop", "merge"):
        raise PipeFrameValueError("extra must be 'warn', 'drop' or 'merge'")

    text = result[col].astype("string")
    if extra == "merge":
        pieces = text.str.split(sep, n=len(into) - 1, expand=True)
    else:
        pieces = text.str.split(sep, expand=True)
        if pieces.shape[1] > len(into):
            if extra == "warn":
                warnings.warn(
                    f"separate(): more pieces than columns in {into}; extra pieces dropped",
                    stacklevel=2,
                )
            pieces = pieces.iloc[:, : len(into)]

    if pieces.shape[1] < len(into):
        if fill == "warn":
            warnings.warn(
                f"separate(): fewer pieces than columns in {into}; filling with missing values",
                stacklevel=2,
            )
        for position in range(pieces.shape[1], len(into)):
            pieces[position] = pd.NA

    pieces.columns = into
    for new_col in into:
        values = [None if _is_missing(v) else v for v in pieces[new_col]]
        series = pd.Series(values, index=result.index, dtype=object)
        result[new_col] = _compat.to_numeric_if_possible(series) if convert else series

    if remove and col not in into:
        result = result.drop(columns=[col])
    return DataFrame(result)


@verb
def unite(
    df: DataFrame | pd.DataFrame,
    col: str,
    columns: list[str],
    sep: str = "_",
    remove: bool = True,
    na_rm: bool = False,
) -> DataFrame:
    """
    Unite multiple columns into one (tidyr-style).

    Missing values are written as ``'nan'`` unless ``na_rm=True`` skips them.

    Examples
    --------
    >>> df = DataFrame({"year": [2024, 2024], "month": [1, 2], "day": [15, 20]})
    >>> df >> unite("date", ["year", "month", "day"], sep="-")
    #         date
    # 0  2024-1-15
    # 1  2024-2-20
    """
    result = _frame(df, "unite").copy()
    _check_columns(result, list(columns))

    rows = result[columns].itertuples(index=False, name=None)
    if na_rm:
        united = [sep.join(str(v) for v in row if not _is_missing(v)) for row in rows]
    else:
        united = [sep.join("nan" if _is_missing(v) else str(v) for v in row) for row in rows]
    values = pd.Series(united, index=result.index, dtype=object)

    if remove:
        result = result.drop(columns=[c for c in columns if c != col])
    result[col] = values
    return DataFrame(result)


# ============================================================================
# Transpose
# ============================================================================


@verb
def transpose(df: DataFrame | pd.DataFrame) -> DataFrame:
    """
    Transpose DataFrame (swap rows and columns).

    Examples
    --------
    >>> DataFrame({"A": [1, 2, 3], "B": [4, 5, 6]}) >> transpose()
    """
    return DataFrame(_frame(df, "transpose").T)
