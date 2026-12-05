"""Fallback from PipeFrame wrappers to the wrapped pandas object."""

from __future__ import annotations

import functools
import inspect
from typing import Any

import pandas as pd


def wrap(value: Any) -> Any:
    """Wrap pandas results as PipeFrame objects."""
    from .dataframe import DataFrame
    from .series import Series

    if isinstance(value, pd.DataFrame):
        return DataFrame(value)
    if isinstance(value, pd.Series):
        return Series(value)
    return value


def unwrap(value: Any) -> Any:
    """Return the pandas object behind a PipeFrame wrapper."""
    if type(value).__module__.startswith("pipeframe.core"):
        return getattr(value, "_data", value)
    return value


def delegate(owner: Any, name: str) -> Any:
    """
    Look up ``name`` on the wrapped pandas object.

    Methods are wrapped so PipeFrame arguments are unwrapped and pandas
    results are wrapped; private names are never delegated.
    """
    if name.startswith("_"):
        raise AttributeError(f"{type(owner).__name__!r} object has no attribute {name!r}")
    try:
        data = object.__getattribute__(owner, "_data")
    except AttributeError:
        raise AttributeError(name) from None
    attr = getattr(data, name)
    if not inspect.isroutine(attr):  # values, and objects such as .iloc and .plot that are
        return wrap(attr)  # callable but also indexed or have attributes of their own

    @functools.wraps(attr)
    def method(*args: Any, **kwargs: Any) -> Any:
        args = tuple(unwrap(arg) for arg in args)
        kwargs = {key: unwrap(value) for key, value in kwargs.items()}
        return wrap(attr(*args, **kwargs))

    return method
