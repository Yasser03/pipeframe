"""
Custom exception hierarchy for the PipeFrame package.

This module defines all custom exceptions used throughout PipeFrame,
providing better error messages and exception handling.
"""

import difflib
from collections.abc import Hashable, Sequence
from typing import Any


class PipeFrameError(Exception):
    """Base exception for all PipeFrame-related errors."""


class PipeFrameTypeError(PipeFrameError, TypeError):
    """Raised when an operation receives an argument of inappropriate type."""

    def __init__(
        self, message: str, expected_type: type | None = None, got_type: type | None = None
    ):
        if expected_type and got_type:
            message = f"{message} Expected {expected_type.__name__}, got {got_type.__name__}"
        super().__init__(message)


class PipeFrameValueError(PipeFrameError, ValueError):
    """Raised when an operation receives an argument with inappropriate value."""


class PipeFrameColumnError(PipeFrameError, KeyError):
    """Raised when a referenced column doesn't exist in the DataFrame."""

    def __init__(
        self, column: Hashable | Sequence[Hashable], available: Sequence[Any] | None = None
    ):
        missing = list(column) if isinstance(column, list | tuple) else [column]
        if len(missing) == 1:
            message = f"Column {missing[0]!r} not found"
        else:
            message = f"Columns {missing} not found"
        if available is not None:
            candidates = [str(col) for col in available]
            hints = [
                hint
                for col in missing
                for hint in difflib.get_close_matches(str(col), candidates, n=1, cutoff=0.6)
            ]
            if hints:
                message += f". Did you mean {' or '.join(repr(h) for h in dict.fromkeys(hints))}?"
            message += f" Available columns: {list(available)}"
        self.column = column
        self.message = message
        super().__init__(message)

    def __str__(self) -> str:
        # KeyError.__str__ wraps the message in quotes; show it as written.
        return self.message


class PipeFrameExpressionError(PipeFrameError):
    """Raised when an expression cannot be evaluated."""

    def __init__(self, expression: str, reason: str | None = None):
        message = f"Invalid expression: '{expression}'"
        if reason:
            message += f" - {reason}"
        super().__init__(message)


class PipeFrameGroupByError(PipeFrameError):
    """Raised when a group-by operation fails."""


class PipeFrameIOError(PipeFrameError, IOError):
    """Raised when an I/O operation fails."""


class PipeFrameEmptyDataError(PipeFrameError):
    """Raised when an operation requires non-empty data but receives empty DataFrame."""

    def __init__(self, operation: str):
        super().__init__(f"Cannot perform '{operation}' on empty DataFrame")
