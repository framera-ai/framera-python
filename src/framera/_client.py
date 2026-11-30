"""The two clients: ``Framera`` (sync) and ``AsyncFramera`` (asyncio)."""

from __future__ import annotations

from types import TracebackType
from typing import Awaitable, Optional, Type

import httpx

from ._base_client import AsyncTransport, SyncTransport
from .resources import (
    AsyncEvents,
    AsyncJobs,
    AsyncUploads,
    AsyncWebhookEndpoints,
    AsyncWebhooks,
    Audio,
    Avatars,
    BalanceResource,
    Events,
    Images,
    Jobs,
    Models,
    Quotes,
    Swap,
    Tools,
    Ugc,
    Uploads,
    Videos,
    WebhookEndpoints,
    Webhooks,
)
from .types import Balance, Job, ModelList, Quote

__all__ = ["Framera", "AsyncFramera"]


class Framera:
    """Sync client.

    >>> from framera import Framera
    >>> client = Framera()  # reads FRAMERA_API_KEY
    >>> job = client.videos.create(model="odyssey-1-ultra", prompt="…", duration_seconds=30)
    >>> done = client.jobs.wait(job["id"])

    ``api_key`` defaults to ``FRAMERA_API_KEY``; ``base_url`` to https://api.framera.ai;
    ``timeout`` (seconds) to 60; ``max_retries`` (on 429, 5xx and network errors) to 2.
    Pass your own ``http_client`` (an ``httpx.Client``) for proxies or tests.
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        self._transport = SyncTransport(api_key, base_url, timeout, max_retries, http_client)
        t = self._transport
        self.models: Models[ModelList] = Models(t)
        self.quotes: Quotes[Quote] = Quotes(t)
        self.videos: Videos[Job] = Videos(t)
        self.avatars: Avatars[Job] = Avatars(t)
        self.ugc: Ugc[Job] = Ugc(t)
        self.images: Images[Job] = Images(t)
        self.tools: Tools[Job] = Tools(t)
        self.audio: Audio[Job] = Audio(t)
        self.swap: Swap[Job] = Swap(t)
        self.uploads = Uploads(t)
        self.jobs = Jobs(t)
        self.balance: BalanceResource[Balance] = BalanceResource(t)
        self.webhook_endpoints = WebhookEndpoints(t)
        self.events = Events(t)
        self.webhooks = Webhooks(t)

    @property
    def base_url(self) -> str:
        return self._transport.base_url

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> "Framera":
        return self

    def __exit__(
        self, exc_type: Optional[Type[BaseException]], exc: Optional[BaseException], tb: Optional[TracebackType]
    ) -> None:
        self.close()


class AsyncFramera:
    """Asyncio client: the same resources as :class:`Framera`, every call awaited.

    >>> async with AsyncFramera() as client:
    ...     job = await client.videos.create(model="odyssey-1-ultra", prompt="…", duration_seconds=30)
    ...     done = await client.jobs.wait(job["id"])
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._transport = AsyncTransport(api_key, base_url, timeout, max_retries, http_client)
        t = self._transport
        self.models: Models[Awaitable[ModelList]] = Models(t)
        self.quotes: Quotes[Awaitable[Quote]] = Quotes(t)
        self.videos: Videos[Awaitable[Job]] = Videos(t)
        self.avatars: Avatars[Awaitable[Job]] = Avatars(t)
        self.ugc: Ugc[Awaitable[Job]] = Ugc(t)
        self.images: Images[Awaitable[Job]] = Images(t)
        self.tools: Tools[Awaitable[Job]] = Tools(t)
        self.audio: Audio[Awaitable[Job]] = Audio(t)
        self.swap: Swap[Awaitable[Job]] = Swap(t)
        self.uploads = AsyncUploads(t)
        self.jobs = AsyncJobs(t)
        self.balance: BalanceResource[Awaitable[Balance]] = BalanceResource(t)
        self.webhook_endpoints = AsyncWebhookEndpoints(t)
        self.events = AsyncEvents(t)
        self.webhooks = AsyncWebhooks(t)

    @property
    def base_url(self) -> str:
        return self._transport.base_url

    async def aclose(self) -> None:
        await self._transport.aclose()

    async def __aenter__(self) -> "AsyncFramera":
        return self

    async def __aexit__(
        self, exc_type: Optional[Type[BaseException]], exc: Optional[BaseException], tb: Optional[TracebackType]
    ) -> None:
        await self.aclose()
