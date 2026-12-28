"""Framera API client for Python: films, avatars, UGC ads, images, tools and swaps.

    from framera import Framera

    client = Framera()  # reads FRAMERA_API_KEY
    job = client.videos.create(prompt="…", duration_seconds=30)
    done = client.jobs.wait(job["id"])
    print(done["price"]["amount"], done["outputs"][0]["url"])
"""

from . import types, webhooks
from ._base_client import DEFAULT_BASE_URL
from ._client import AsyncFramera, Framera
from ._errors import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    ConflictError,
    ContentRefusedError,
    FeatureRemovedError,
    FrameraError,
    IdempotencyConflictError,
    InsufficientBalanceError,
    InvalidRequestError,
    JobNotCancellableError,
    ModelPausedError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    WaitTimeoutError,
    WebhookVerificationError,
)
from ._version import __version__
from .pagination import AsyncPage, AsyncPaginator, SyncPage

__all__ = [
    "__version__",
    "DEFAULT_BASE_URL",
    "Framera",
    "AsyncFramera",
    "SyncPage",
    "AsyncPage",
    "AsyncPaginator",
    "types",
    "webhooks",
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
