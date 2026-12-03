"""
PipeFrame Series implementation - enhanced pandas Series wrapper.

This module provides a Series class that wraps pandas Series and integrates
with the PipeFrame ecosystem.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from .._compat import fill_missing
from ._delegate import delegate

if TYPE_CHECKING:
    from .dataframe import DataFrame


class Series:
    """
    PipeFrame Series - A grammar-compatible one-dimensional labeled array.

    Wraps pandas Series to provide consistent interface with DataFrame.

    Parameters
    ----------
    data : array-like, Iterable, dict, or scalar value
        Contains data stored in Series
    index : array-like or Index
        Index to use for resulting Series
    dtype : str, numpy.dtype, or ExtensionDtype, optional
        Data type for the output Series
    name : str, optional
        Name to give to the Series
    copy : bool, default False
        Copy input data

    Examples
    --------
    >>> s = Series([1, 2, 3, 4])
    >>> s = Series({"a": 1, "b": 2, "c": 3})
    >>> s = Series(5, index=["a", "b", "c"])
    """

    def __init__(
        self,
        data: Any = None,
        index: Any | None = None,
        dtype: Any | None = None,
        name: str | None = None,
        copy: bool = False,
    ):
        """Initialize a PipeFrame Series."""
        if isinstance(data, pd.Series):
            self._data = data.copy() if copy else data
        else:
            self._data = pd.Series(data, index=index, dtype=dtype, name=name, copy=copy)

    # ======================================================================
    # Magic Methods
    # ======================================================================

    def __getitem__(self, key: Any) -> Series | Any:
        """Get item from Series."""
        result = self._data[key]
        if isinstance(result, pd.Series):
            return Series(result)
        return result

    def __setitem__(self, key: Any, value: Any) -> None:
        """Set item in Series."""
        self._data[key] = value

    def __getattr__(self, name: str) -> Any:
        """Fall back to pandas for anything PipeFrame does not wrap explicitly."""
        return delegate(self, name)

    def __dir__(self) -> list[str]:
        return sorted(
            set(super().__dir__()) | {n for n in dir(self._data) if not n.startswith("_")}
        )

    def __len__(self) -> int:
        """Return length of Series."""
        return len(self._data)

    def __repr__(self) -> str:
        """String representation."""
        return f"<pipeframe.Series>\n{self._data.__repr__()}"

    def __str__(self) -> str:
        """String representation for printing."""
        return self._data.__str__()

    def __iter__(self):
        """Iterate over values in the Series."""
        return iter(self._data)

    def __array__(self, dtype: Any = None, copy: bool | None = None) -> np.ndarray:
        """Support ``np.asarray(series)`` and numpy ufuncs."""
        return np.asarray(self._data, dtype=dtype)

    def _repr_html_(self) -> str | None:
        """Rich rendering in Jupyter notebooks."""
        return self._data.to_frame()._repr_html_()

    # Arithmetic operations (PipeFrame operands are unwrapped so pandas aligns on index)
    def __add__(self, other: Any) -> Series:
        return Series(self._data + _unwrap(other))

    def __radd__(self, other: Any) -> Series:
        return Series(_unwrap(other) + self._data)

    def __sub__(self, other: Any) -> Series:
        return Series(self._data - _unwrap(other))

    def __rsub__(self, other: Any) -> Series:
        return Series(_unwrap(other) - self._data)

    def __mul__(self, other: Any) -> Series:
        return Series(self._data * _unwrap(other))

    def __rmul__(self, other: Any) -> Series:
        return Series(_unwrap(other) * self._data)

    def __truediv__(self, other: Any) -> Series:
        return Series(self._data / _unwrap(other))

    def __rtruediv__(self, other: Any) -> Series:
        return Series(_unwrap(other) / self._data)

    def __floordiv__(self, other: Any) -> Series:
        return Series(self._data // _unwrap(other))

    def __rfloordiv__(self, other: Any) -> Series:
        return Series(_unwrap(other) // self._data)

    def __mod__(self, other: Any) -> Series:
        return Series(self._data % _unwrap(other))

    def __rmod__(self, other: Any) -> Series:
        return Series(_unwrap(other) % self._data)

    def __pow__(self, other: Any) -> Series:
        return Series(self._data ** _unwrap(other))

    def __rpow__(self, other: Any) -> Series:
        return Series(_unwrap(other) ** self._data)

    def __neg__(self) -> Series:
        return Series(-self._data)

    def __abs__(self) -> Series:
        return Series(self._data.abs())

    # Logical operations
    def __and__(self, other: Any) -> Series:
        return Series(self._data & _unwrap(other))

    def __or__(self, other: Any) -> Series:
        return Series(self._data | _unwrap(other))

    def __xor__(self, other: Any) -> Series:
        return Series(self._data ^ _unwrap(other))

    def __invert__(self) -> Series:
        return Series(~self._data)

    # Comparison operations
    def __eq__(self, other: Any) -> Series:  # type: ignore[override]
        return Series(self._data == _unwrap(other))

    def __ne__(self, other: Any) -> Series:  # type: ignore[override]
        return Series(self._data != _unwrap(other))

    def __lt__(self, other: Any) -> Series:
        return Series(self._data < _unwrap(other))

    def __le__(self, other: Any) -> Series:
        return Series(self._data <= _unwrap(other))

    def __gt__(self, other: Any) -> Series:
        return Series(self._data > _unwrap(other))

    def __ge__(self, other: Any) -> Series:
        return Series(self._data >= _unwrap(other))

    __hash__ = None  # type: ignore[assignment]  # like pandas: mutable, compares element-wise

    def all(self, skipna: bool = True) -> bool:
        """Return True if all values are truthy."""
        return bool(self._data.all(skipna=skipna))

    def any(self, skipna: bool = True) -> bool:
        """Return True if any value is truthy."""
        return bool(self._data.any(skipna=skipna))

    def between(self, left: Any, right: Any, inclusive: str = "both") -> Series:
        """Return boolean Series equivalent to ``left <= series <= right``."""
        return Series(self._data.between(left, right, inclusive=inclusive))

    # ======================================================================
    # Properties
    # ======================================================================

    @property
    def values(self) -> np.ndarray:
        """Return numpy array representation."""
        return self._data.values

    @property
    def index(self) -> pd.Index:
        """Return the index."""
        return self._data.index

    @property
    def dtype(self) -> Any:
        """Return the data type."""
        return self._data.dtype

    @property
    def shape(self) -> tuple:
        """Return shape of Series."""
        return self._data.shape

    @property
    def name(self) -> str | None:
        """Return the name of the Series."""
        return self._data.name

    @name.setter
    def name(self, value: str) -> None:
        """Set the name of the Series."""
        self._data.name = value

    @property
    def size(self) -> int:
        """Return the number of elements."""
        return self._data.size

    # ======================================================================
    # Conversion Methods
    # ======================================================================

    def to_pandas(self) -> pd.Series:
        """Convert to pandas Series."""
        return self._data.copy()

    @classmethod
    def from_pandas(cls, series: pd.Series) -> Series:
        """Create from pandas Series."""
        return cls(series)

    def to_numpy(self) -> np.ndarray:
        """Convert to numpy array."""
        return self._data.to_numpy()

    def to_list(self) -> list[Any]:
        """Convert to Python list."""
        return self._data.tolist()

    def to_frame(self, name: str | None = None) -> DataFrame:
        """
        Convert Series to DataFrame.

        Parameters
        ----------
        name : str, optional
            Name to use for the column. If None, uses the current series name.

        Returns
        -------
        DataFrame
            DataFrame representation of the Series
        """
        from .dataframe import DataFrame

        return DataFrame(self._data.to_frame(name))

    def copy(self, deep: bool = True) -> Series:
        """Copy Series."""
        return Series(self._data.copy(deep=deep))

    # ======================================================================
    # Aggregation Methods
    # ======================================================================

    def sum(self, skipna: bool = True) -> Any:
        """Return sum of values."""
        return self._data.sum(skipna=skipna)

    def mean(self, skipna: bool = True) -> float:
        """Return mean of values."""
        return self._data.mean(skipna=skipna)

    def median(self, skipna: bool = True) -> float:
        """Return median of values."""
        return self._data.median(skipna=skipna)

    def std(self, skipna: bool = True, ddof: int = 1) -> float:
        """Return standard deviation."""
        return self._data.std(skipna=skipna, ddof=ddof)

    def var(self, skipna: bool = True, ddof: int = 1) -> float:
        """Return variance."""
        return self._data.var(skipna=skipna, ddof=ddof)

    def min(self, skipna: bool = True) -> Any:
        """Return minimum value."""
        return self._data.min(skipna=skipna)

    def max(self, skipna: bool = True) -> Any:
        """Return maximum value."""
        return self._data.max(skipna=skipna)

    def count(self) -> int:
        """Count non-NA values."""
        return self._data.count()

    def nunique(self, dropna: bool = True) -> int:
        """Count unique values."""
        return self._data.nunique(dropna=dropna)

    # ======================================================================
    # Information Methods
    # ======================================================================

    def head(self, n: int = 5) -> Series:
        """Return first n values."""
        return Series(self._data.head(n))

    def tail(self, n: int = 5) -> Series:
        """Return last n values."""
        return Series(self._data.tail(n))

    def describe(self, percentiles: list[float] | None = None) -> Series:
        """Generate descriptive statistics."""
        return Series(self._data.describe(percentiles=percentiles))

    def unique(self) -> np.ndarray:
        """Return unique values."""
        return self._data.unique()

    def value_counts(
        self,
        normalize: bool = False,
        sort: bool = True,
        ascending: bool = False,
        dropna: bool = True,
    ) -> Series:
        """Return value counts."""
        return Series(
            self._data.value_counts(
                normalize=normalize, sort=sort, ascending=ascending, dropna=dropna
            )
        )

    # ======================================================================
    # Missing Data
    # ======================================================================

    def isna(self) -> Series:
        """Detect missing values."""
        return Series(self._data.isna())

    def isnull(self) -> Series:
        """Detect missing values (alias for isna)."""
        return self.isna()

    def notna(self) -> Series:
        """Detect non-missing values."""
        return Series(self._data.notna())

    def fillna(
        self, value: Any = None, method: str | None = None, inplace: bool = False
    ) -> Series | None:
        """Fill missing values with ``value`` or by ``method`` ('ffill'/'bfill')."""
        result = fill_missing(self._data, value, method, inplace=inplace)
        return None if inplace else Series(result)

    def dropna(self, inplace: bool = False) -> Series | None:
        """Remove missing values."""
        if inplace:
            self._data.dropna(inplace=True)
            return None
        return Series(self._data.dropna())

    # ======================================================================
    # Apply & Transform
    # ======================================================================

    def apply(
        self,
        func: Callable[..., Any],
        convert_dtype: bool | None = None,
        args: tuple[Any, ...] = (),
        **kwargs: Any,
    ) -> Series:
        """Apply a function to each value.

        ``convert_dtype=False`` keeps results as objects (pandas removed the
        parameter in 3.0; it is emulated here).
        """
        data = self._data.astype(object) if convert_dtype is False else self._data
        return Series(data.apply(func, args=args, **kwargs))

    def map(self, arg: dict | Callable, na_action: str | None = None) -> Series:
        """Map values using a mapping correspondence."""
        return Series(self._data.map(arg, na_action=na_action))

    # ======================================================================
    # Sorting
    # ======================================================================

    def sort_values(
        self, ascending: bool = True, inplace: bool = False, na_position: str = "last"
    ) -> Series | None:
        """Sort by values."""
        if inplace:
            self._data.sort_values(ascending=ascending, inplace=True, na_position=na_position)
            return None
        return Series(self._data.sort_values(ascending=ascending, na_position=na_position))

    def sort_index(
        self, ascending: bool = True, inplace: bool = False, na_position: str = "last"
    ) -> Series | None:
        """Sort by index."""
        if inplace:
            self._data.sort_index(ascending=ascending, inplace=True, na_position=na_position)
            return None
        return Series(self._data.sort_index(ascending=ascending, na_position=na_position))

    # ======================================================================
    # String Methods (for object dtype)
    # ======================================================================

    @property
    def str(self) -> Any:
        """Accessor for string methods."""
        return self._data.str


def _unwrap(value: Any) -> Any:
    """Return the pandas object behind a PipeFrame Series/DataFrame/Index."""
    return (
        getattr(value, "_data", value) if type(value).__module__.startswith("pipeframe") else value
    )
