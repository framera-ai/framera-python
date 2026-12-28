"""Errors raised by the Framera SDK.

Every API error is a :class:`FrameraError` subclass picked by the error ``code`` the API sends
(falling back to the HTTP status), so you can catch exactly what you care about.
"""

from __future__ import annotations

import time
from email.utils import parsedate_to_datetime
from typing import Any, Dict, Mapping, Optional, Type

__all__ = [
    "FrameraError",
    "InvalidRequestError",
    "AuthenticationError",
    "InsufficientBalanceError",
    "PermissionDeniedError",
    "NotFoundError",
    "ConflictError",
    "IdempotencyConflictError",
    "JobNotCancellableError",
    "FeatureRemovedError",
    "ContentRefusedError",
    "RateLimitError",
    "ModelPausedError",
    "ServerError",
    "APIConnectionError",
    "APITimeoutError",
    "WaitTimeoutError",
    "WebhookVerificationError",
]


def parse_retry_after(headers: Optional[Mapping[str, str]]) -> Optional[float]:
    """Retry-After in seconds (a number or an HTTP date), or None."""
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
    except (TypeError, ValueError, IndexError):
        return None


class FrameraError(Exception):
    """Base class for every error the client raises.

    ``status`` is the HTTP status (0 when no answer came back), ``code`` the machine-readable
    error code, ``details`` anything extra the API sent (None when it sent nothing).
    """

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        code: str = "error",
        details: Any = None,
        headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.details = details
        self.headers: Dict[str, str] = dict(headers or {})

    def __repr__(self) -> str:
        return f"{type(self).__name__}(status={self.status}, code={self.code!r}, message={self.message!r})"


class InvalidRequestError(FrameraError):
    """400 ``invalid_request``: ``message`` says what to fix."""


class AuthenticationError(FrameraError):
    """401 ``unauthorized``: missing, wrong or revoked key (or ``missing_api_key`` locally)."""


class InsufficientBalanceError(FrameraError):
    """402 ``insufficient_balance``: top up or turn on auto-recharge. ``details`` has ``required``,
    ``available`` and ``currency``."""


class PermissionDeniedError(FrameraError):
    """403 ``permission_denied``: the key lacks the permission, a monthly limit was hit, or the IP is not allowed."""

    @property
    def reason(self) -> Optional[str]:
        """``details["reason"]``: ``key_monthly_limit``, ``monthly_limit``, ``key_permission`` or ``ip_not_allowed``."""
        reason = self.details.get("reason") if isinstance(self.details, dict) else None
        return reason if isinstance(reason, str) else None


class NotFoundError(FrameraError):
    """404 ``not_found``."""


class ConflictError(FrameraError):
    """409: the request conflicts with the current state."""


class IdempotencyConflictError(ConflictError):
    """409 ``idempotency_conflict``: the key was used before with a different request (or that request is still running)."""


class JobNotCancellableError(ConflictError):
    """409 ``job_not_cancellable``: only a queued job can be cancelled."""


class FeatureRemovedError(FrameraError):
    """410 ``feature_removed``: this product or operation is no longer offered. Nothing was started or charged."""


class ContentRefusedError(FrameraError):
    """422 ``content_refused``: the request breaks the use rules."""


class RateLimitError(FrameraError):
    """429 ``rate_limited``."""

    @property
    def retry_after(self) -> Optional[float]:
        """Seconds the API asked us to wait (Retry-After), or None."""
        return parse_retry_after(self.headers)


class ModelPausedError(FrameraError):
    """503 ``model_paused``: try again shortly or pick another model."""


class ServerError(FrameraError):
    """500/503 ``server_error``: a problem on our side, safe to retry."""


class APIConnectionError(FrameraError):
    """No answer came back: DNS, connection or TLS failure."""


class APITimeoutError(APIConnectionError):
    """The request took longer than the timeout."""


class WaitTimeoutError(FrameraError):
    """``jobs.wait`` gave up before the job finished. ``job`` is the last state seen."""

    def __init__(self, message: str, *, job: Any = None) -> None:
        super().__init__(message, code="wait_timeout", details={"job": job})
        self.job = job


class WebhookVerificationError(ValueError):
    """A webhook's Framera-Signature is missing, malformed, too old or does not match."""


_BY_CODE: Dict[str, Type[FrameraError]] = {
    "invalid_request": InvalidRequestError,
    "unauthorized": AuthenticationError,
    "insufficient_balance": InsufficientBalanceError,
    "permission_denied": PermissionDeniedError,
    "not_found": NotFoundError,
    "idempotency_conflict": IdempotencyConflictError,
    "job_not_cancellable": JobNotCancellableError,
    "feature_removed": FeatureRemovedError,
    "content_refused": ContentRefusedError,
    "rate_limited": RateLimitError,
    "model_paused": ModelPausedError,
    "server_error": ServerError,
}

_BY_STATUS: Dict[int, Type[FrameraError]] = {
    400: InvalidRequestError,
    401: AuthenticationError,
    402: InsufficientBalanceError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    410: FeatureRemovedError,
    422: ContentRefusedError,
    429: RateLimitError,
}


def make_error(
    status: int,
    code: Optional[str],
    message: str,
    details: Any = None,
    headers: Optional[Mapping[str, str]] = None,
) -> FrameraError:
    """The right FrameraError subclass for an API error answer (by code, then by status)."""
    cls = (_BY_CODE.get(code) if code else None) or _BY_STATUS.get(status)
    if cls is None:
        cls = ServerError if status >= 500 else FrameraError
    final_code = code or ("server_error" if status >= 500 else f"http_{status}")
    return cls(message, status=status, code=final_code, details=details, headers=headers)
