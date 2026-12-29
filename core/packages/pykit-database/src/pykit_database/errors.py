"""Translate SQLAlchemy errors into pykit-errors AppError subtypes."""

from __future__ import annotations

from sqlalchemy.exc import (
    DBAPIError,
    IntegrityError,
    InterfaceError,
    NoResultFound,
    OperationalError,
)
from sqlalchemy.exc import (
    TimeoutError as PoolTimeoutError,
)

from pykit_errors import AppError, NotFoundError, ServiceUnavailableError
from pykit_errors.codes import ErrorCode


def is_connection_error(err: BaseException) -> bool:
    """Return ``True`` if *err* indicates the database could not be reached.

    Failures while executing a statement (bad SQL, missing table, lock waits) are
    not connection errors unless the driver invalidated the connection.
    """
    if isinstance(err, PoolTimeoutError):
        return True
    if isinstance(err, DBAPIError) and err.connection_invalidated:
        return True
    return isinstance(err, (OperationalError, InterfaceError)) and not err.statement


def is_not_found_error(err: BaseException) -> bool:
    """Return ``True`` if *err* indicates a missing row."""
    return isinstance(err, NoResultFound)


def is_duplicate_error(err: BaseException) -> bool:
    """Return ``True`` if *err* indicates a unique-constraint violation."""
    if isinstance(err, IntegrityError):
        msg = str(err.orig).lower()
        return "unique" in msg or "duplicate" in msg
    return False


def translate_error(err: BaseException, resource: str = "") -> AppError:
    """Convert a SQLAlchemy exception into the corresponding :class:`AppError`.

    Messages never include SQL, parameters or driver text; the original error is
    kept as the cause.
    """
    error: AppError
    if is_not_found_error(err):
        error = NotFoundError(resource or "record")
    elif is_connection_error(err):
        error = ServiceUnavailableError(resource or "database")
    elif is_duplicate_error(err):
        error = AppError(ErrorCode.ALREADY_EXISTS, f"duplicate {resource or 'record'}")
    else:
        error = AppError(ErrorCode.DATABASE_ERROR, "database operation failed")
    if isinstance(err, Exception):
        error.with_cause(err)
    return error
