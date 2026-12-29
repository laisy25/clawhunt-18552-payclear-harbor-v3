"""Error types and stable exit codes for the clearing CLI."""

from __future__ import annotations


class ClearingError(Exception):
    """Base class for errors that should be reported to the caller."""

    exit_code = 2


class DataError(ClearingError):
    """The input data or fee schedule is invalid."""


class StateError(ClearingError):
    """The requested state transition is not allowed."""

    exit_code = 3


class ConflictError(ClearingError):
    """Two inputs disagree about the same natural key."""

    exit_code = 3


class InternalInvariantError(ClearingError):
    """The pipeline produced a result that violates an accounting invariant."""

    exit_code = 1
