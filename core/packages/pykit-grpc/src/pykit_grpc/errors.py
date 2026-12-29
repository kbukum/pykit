"""Bidirectional mapping between gRPC status codes and pykit AppError types."""

from __future__ import annotations

import json
from collections.abc import Callable

import grpc

from pykit_errors import AppError, InvalidInputError, NotFoundError, ProblemDetail, ServiceUnavailableError
from pykit_errors.base import TimeoutError as AppTimeoutError
from pykit_errors.codes import ErrorCode

# ---------------------------------------------------------------------------
# gRPC status → AppError
# ---------------------------------------------------------------------------

_GRPC_TO_APP: dict[grpc.StatusCode, Callable[[str], AppError]] = {
    grpc.StatusCode.NOT_FOUND: lambda details: NotFoundError(resource=details or "resource"),
    grpc.StatusCode.INVALID_ARGUMENT: lambda details: InvalidInputError(details or "invalid argument"),
    grpc.StatusCode.UNAVAILABLE: lambda details: ServiceUnavailableError(service=details or "service"),
    grpc.StatusCode.DEADLINE_EXCEEDED: lambda details: AppTimeoutError(
        operation=details or "rpc",
        timeout_seconds=0,
    ),
}

_GRPC_TO_CODE: dict[grpc.StatusCode, ErrorCode] = {
    grpc.StatusCode.UNAUTHENTICATED: ErrorCode.UNAUTHORIZED,
    grpc.StatusCode.PERMISSION_DENIED: ErrorCode.FORBIDDEN,
    grpc.StatusCode.RESOURCE_EXHAUSTED: ErrorCode.RATE_LIMITED,
    grpc.StatusCode.ALREADY_EXISTS: ErrorCode.ALREADY_EXISTS,
    grpc.StatusCode.ABORTED: ErrorCode.CONFLICT,
    grpc.StatusCode.FAILED_PRECONDITION: ErrorCode.CONFLICT,
    grpc.StatusCode.OUT_OF_RANGE: ErrorCode.INVALID_INPUT,
    grpc.StatusCode.CANCELLED: ErrorCode.CANCELLED,
}


def grpc_error_to_app_error(rpc_error: grpc.RpcError) -> AppError:
    """Convert a :class:`grpc.RpcError` to an :class:`AppError`.

    Known status codes keep their meaning; everything else falls back to a
    generic internal :class:`AppError`. The RPC error is kept as the cause.
    """
    code: grpc.StatusCode = rpc_error.code()
    details: str = rpc_error.details()
    factory = _GRPC_TO_APP.get(code)
    if factory is not None:
        error = factory(details)
    else:
        error = AppError(_GRPC_TO_CODE.get(code, ErrorCode.INTERNAL), details or f"gRPC error: {code.name}")
    return error.with_cause(rpc_error)


# ---------------------------------------------------------------------------
# AppError → gRPC status
# ---------------------------------------------------------------------------

_APP_TO_GRPC: dict[type[AppError], grpc.StatusCode] = {
    NotFoundError: grpc.StatusCode.NOT_FOUND,
    InvalidInputError: grpc.StatusCode.INVALID_ARGUMENT,
    ServiceUnavailableError: grpc.StatusCode.UNAVAILABLE,
    AppTimeoutError: grpc.StatusCode.DEADLINE_EXCEEDED,
}


def app_error_to_grpc_status(app_error: AppError) -> tuple[grpc.StatusCode, str]:
    """Return the ``(StatusCode, message)`` pair for *app_error*.

    Falls back to ``INTERNAL`` for unmapped error types.
    """
    for err_cls, status_code in _APP_TO_GRPC.items():
        if isinstance(app_error, err_cls):
            return status_code, str(app_error)

    # Use the to_grpc_status() method if available.
    try:
        grpc_status = app_error.to_grpc_status()
        if grpc_status != grpc.StatusCode.INTERNAL:
            return grpc_status, str(app_error)
    except (AttributeError, KeyError):
        return grpc.StatusCode.INTERNAL, str(app_error)

    return grpc.StatusCode.INTERNAL, str(app_error)


def app_error_to_grpc_trailing_metadata(app_error: AppError, instance: str = "") -> tuple[tuple[str, bytes]]:
    """Return gRPC trailing metadata containing an RFC 9457 ProblemDetail.

    Embeds a JSON-encoded :class:`~pykit_errors.ProblemDetail` in the binary
    metadata key ``x-error-details-bin`` so that clients can reconstruct rich
    error context beyond the gRPC status code and message.

    Args:
        app_error: The application error to serialize.
        instance: Optional URI reference identifying this specific occurrence.

    Returns:
        A one-element tuple of ``(key, value)`` pairs suitable for passing to
        ``grpc.ServicerContext.set_trailing_metadata``.
    """
    pd = ProblemDetail.from_app_error(app_error, instance=instance)
    payload = json.dumps(pd.to_dict(), separators=(",", ":")).encode()
    return (("x-error-details-bin", payload),)
