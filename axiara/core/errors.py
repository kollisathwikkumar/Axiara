"""Structured domain errors carrying stable machine-readable reason codes."""

from __future__ import annotations

from typing import Any


class AxiaraError(Exception):
    """Base error mapped cleanly to HTTP status codes without leaking internals."""

    def __init__(
        self,
        reason_code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class AuthenticationError(AxiaraError):
    def __init__(self, reason_code: str = "AUTH_REQUIRED", message: str = "Authentication required") -> None:
        super().__init__(reason_code=reason_code, message=message, status_code=401)


class AuthorizationError(AxiaraError):
    def __init__(self, reason_code: str = "ACCESS_DENIED", message: str = "Access denied") -> None:
        super().__init__(reason_code=reason_code, message=message, status_code=403)


class NotFoundError(AxiaraError):
    def __init__(self, reason_code: str = "RESOURCE_NOT_FOUND", message: str = "Resource not found") -> None:
        super().__init__(reason_code=reason_code, message=message, status_code=404)


class ConflictError(AxiaraError):
    def __init__(self, reason_code: str = "CONFLICT", message: str = "Resource conflict") -> None:
        super().__init__(reason_code=reason_code, message=message, status_code=409)


class ValidationError(AxiaraError):
    def __init__(
        self,
        reason_code: str = "VALIDATION_FAILED",
        message: str = "Validation failed",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            reason_code=reason_code,
            message=message,
            status_code=422,
            details=details,
        )


class PolicyDeniedError(AxiaraError):
    def __init__(
        self,
        reason_code: str = "POLICY_DENIED",
        message: str = "Request denied by policy",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            reason_code=reason_code,
            message=message,
            status_code=403,
            details=details,
        )


class RateLimitError(AxiaraError):
    def __init__(self, reason_code: str = "RATE_LIMITED", message: str = "Budget or rate limit exceeded") -> None:
        super().__init__(reason_code=reason_code, message=message, status_code=429)


class StaleLeaseError(AxiaraError):
    def __init__(self, reason_code: str = "STALE_LEASE", message: str = "Worker lease is stale or revoked") -> None:
        super().__init__(reason_code=reason_code, message=message, status_code=409)
