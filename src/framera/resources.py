"""API resources. Create resources are shared by the sync and async clients: on ``Framera``
they return the object, on ``AsyncFramera`` an awaitable of it."""

from __future__ import annotations

import inspect
import time
from typing import Any, Callable, Dict, Generic, List, Mapping, Optional, TypeVar, Union, cast
from urllib.parse import quote

from . import _base_client as _bc
from . import webhooks as _webhooks
from ._base_client import AsyncTransport, FileSource, SyncTransport, guess_content_type, new_idempotency_key, read_source, strip_none
from ._errors import WaitTimeoutError
from .pagination import AsyncPaginator, SyncPage
from .types import (
    TERMINAL_STATUSES,
    DeletedObject,
    Event,
    EventType,
    Job,
    JobStatus,
    JobType,
    ListPage,
    Operation,
    Product,
    UgcProduct,
    Upload,
    VideoReferences,
    WebhookEndpoint,
)

_R = TypeVar("_R")
Transport = Union[SyncTransport, AsyncTransport]
MIN_WAIT_INTERVAL = 1.0

#: Leave a field as it is (``webhook_endpoints.update``); ``None`` clears it.
_UNSET: Any = object()


def _id(value: str) -> str:
    return quote(str(value), safe="")


def _camel(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def _endpoint_update_body(url: Optional[str], events: Optional[List[str]], description: Any, disabled: Optional[bool]) -> Dict[str, Any]:
    body = strip_none({"url": url, "events": events, "disabled": disabled})
    if description is not _UNSET:
        body["description"] = description
    return body


class _Resource:
    def __init__(self, transport: Transport) -> None:
        self._t = transport

    def _create(
        self,
        path: str,
        body: Mapping[str, Any],
        webhook_url: Optional[str],
        metadata: Optional[Mapping[str, str]],
        idempotency_key: Optional[str],
        extra_body: Optional[Mapping[str, Any]],
    ) -> Any:
        payload = strip_none({**body, "webhookUrl": webhook_url, "metadata": dict(metadata) if metadata is not None else None})
        if extra_body:
            payload.update(extra_body)
        return self._t.request("POST", path, body=payload, idempotency_key=idempotency_key or new_idempotency_key(), retriable=True)


# ---------------------------------------------------------------------- shared (sync + async)


class Models(_Resource, Generic[_R]):
    def list(self) -> _R:
        """Every model, grouped by product (video, avatar, ugc, image, tool, audio, swap), with its
        settings and ``pricing``."""
        return cast(_R, self._t.request("GET", "/v1/models"))


class Quotes(_Resource, Generic[_R]):
    def create(self, product: Product, operation: Optional[Operation] = None, *, body: Optional[Mapping[str, Any]] = None, **params: Any) -> _R:
        """What a request would cost without starting it: the create's parameters plus ``product``,
        and ``operation`` for ``tool`` (upscale, remove-background, inpaint) and ``audio`` (speech,
        voice-change, translate).

        Pass the create's parameters as keywords, or as ``body`` (a dict). A UGC create has its own
        ``product`` field, so a UGC quote passes ``body``. Either way the SDK sends
        ``{ product, operation?, body: { ...createBody } }``.

        Keyword names may be snake_case (``duration_seconds``) or the API's camelCase. To price a
        file you have not uploaded yet, add ``duration_seconds`` (avatar from audio, voice change,
        translate, swap) or ``width`` / ``height`` (upscale, inpaint).
        """
        loose = strip_none({_camel(k): v for k, v in params.items()})
        nested = strip_none({_camel(k): v for k, v in (body if body is not None else loose).items()})
        # With ``body`` given, other keywords go beside it as they are (the API answers 400 to both at once).
        payload = {"product": product, "operation": operation, "body": nested, **(loose if body is not None else {})}
        return cast(_R, self._t.request("POST", "/v1/quotes", body=strip_none(payload), retriable=True))

    def video(self, *, duration_seconds: int, model: Optional[str] = None, resolution: Optional[str] = None, sound: Optional[bool] = None) -> _R:
        """Older shortcut for ``POST /v1/quotes/video``."""
        body = strip_none({"model": model, "durationSeconds": duration_seconds, "resolution": resolution, "sound": sound})
        return cast(_R, self._t.request("POST", "/v1/quotes/video", body=body, retriable=True))

    def image(self, *, model: str, size: Optional[str] = None, count: Optional[int] = None) -> _R:
        """Older shortcut for ``POST /v1/quotes/image``."""
        body = strip_none({"model": model, "size": size, "count": count})
        return cast(_R, self._t.request("POST", "/v1/quotes/image", body=body, retriable=True))


class Videos(_Resource, Generic[_R]):
    def create(
        self,
        *,
        prompt: str,
        duration_seconds: int,
        model: Optional[str] = None,
        resolution: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        sound: Optional[bool] = None,
        image: Optional[str] = None,
        end_image: Optional[str] = None,
        references: Optional[VideoReferences] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """Text-to-video, or image-to-video when you pass ``image`` (a URL or ``upload_…`` id).

        ``model`` defaults to ``odyssey-1-ultra``; ``duration_seconds`` is 5 to 60 in steps of 5;
        ``end_image`` needs ``image`` and at most 15 s; ``references`` are for films from text only.
        """
        body = {
            "model": model,
            "prompt": prompt,
            "durationSeconds": duration_seconds,
            "resolution": resolution,
            "aspectRatio": aspect_ratio,
            "sound": sound,
            "image": image,
            "endImage": end_image,
            "references": references,
        }
        return cast(_R, self._create("/v1/videos", body, webhook_url, metadata, idempotency_key, extra_body))


class Avatars(_Resource, Generic[_R]):
    def create(
        self,
        *,
        image: str,
        script: Optional[str] = None,
        voice: Optional[str] = None,
        audio: Optional[str] = None,
        language: Optional[str] = None,
        resolution: Optional[str] = None,
        music: Optional[bool] = None,
        aspect_ratio: Optional[str] = None,
        duration_seconds: Optional[float] = None,
        model: Optional[str] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """A photo that talks: ``script`` (read in ``voice``, default ``English_expressive_narrator``),
        or your own ``audio``. ``resolution`` 720p or 1080p. ``duration_seconds`` prices ``audio``
        in a quote without reading it."""
        body = {
            "model": model,
            "image": image,
            "script": script,
            "voice": voice,
            "audio": audio,
            "language": language,
            "resolution": resolution,
            "music": music,
            "aspectRatio": aspect_ratio,
            "durationSeconds": duration_seconds,
        }
        return cast(_R, self._create("/v1/avatars", body, webhook_url, metadata, idempotency_key, extra_body))


class Ugc(_Resource, Generic[_R]):
    def create(
        self,
        *,
        product: UgcProduct,
        brief: Optional[str] = None,
        script: Optional[str] = None,
        avatar: Optional[str] = None,
        voice: Optional[str] = None,
        duration_seconds: Optional[int] = None,
        resolution: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """A UGC-style product ad: we write the script (or use yours), then a presenter reads it.

        ``product`` is ``{"name", "description"?, "images": [1 to 4]}``. With ``avatar`` (a photo) it is
        a talking ad; without, a video of the first product picture. ``duration_seconds`` 15 or 30.
        """
        body = {
            "product": dict(product),
            "brief": brief,
            "script": script,
            "avatar": avatar,
            "voice": voice,
            "durationSeconds": duration_seconds,
            "resolution": resolution,
            "aspectRatio": aspect_ratio,
        }
        return cast(_R, self._create("/v1/ugc", body, webhook_url, metadata, idempotency_key, extra_body))


class Images(_Resource, Generic[_R]):
    def create(
        self,
        *,
        model: str,
        prompt: str,
        size: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        count: Optional[int] = None,
        references: Optional[List[str]] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """``size`` 1k (default), 2k or 4k; ``count`` 1 to 4; up to 8 ``references``."""
        body = {"model": model, "prompt": prompt, "size": size, "aspectRatio": aspect_ratio, "count": count, "references": references}
        return cast(_R, self._create("/v1/images", body, webhook_url, metadata, idempotency_key, extra_body))


class Tools(_Resource, Generic[_R]):
    def upscale(
        self,
        *,
        image: str,
        factor: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """``factor`` 2 (default) or 4. ``width`` / ``height`` price it in a quote without reading it."""
        body = {"image": image, "factor": factor, "width": width, "height": height}
        return cast(_R, self._create("/v1/tools/upscale", body, webhook_url, metadata, idempotency_key, extra_body))

    def remove_background(
        self,
        *,
        image: str,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        return cast(_R, self._create("/v1/tools/remove-background", {"image": image}, webhook_url, metadata, idempotency_key, extra_body))

    def inpaint(
        self,
        *,
        image: str,
        mask: str,
        prompt: str,
        count: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """``mask`` is white where the picture should change; ``count`` 1 to 4."""
        body = {"image": image, "mask": mask, "prompt": prompt, "count": count, "width": width, "height": height}
        return cast(_R, self._create("/v1/tools/inpaint", body, webhook_url, metadata, idempotency_key, extra_body))


class Audio(_Resource, Generic[_R]):
    def speech(
        self,
        *,
        text: str,
        voice: Optional[str] = None,
        language: Optional[str] = None,
        emotion: Optional[str] = None,
        speed: Optional[float] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """``voice`` defaults to ``English_expressive_narrator``; ``speed`` 0.5 to 2."""
        body = {"text": text, "voice": voice, "language": language, "emotion": emotion, "speed": speed}
        return cast(_R, self._create("/v1/audio/speech", body, webhook_url, metadata, idempotency_key, extra_body))

    def voice_change(
        self,
        *,
        audio: str,
        voice: str,
        duration_seconds: Optional[float] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """``voice`` from the voice changer's list in ``models.list()``."""
        body = {"audio": audio, "voice": voice, "durationSeconds": duration_seconds}
        return cast(_R, self._create("/v1/audio/voice-change", body, webhook_url, metadata, idempotency_key, extra_body))

    def translate(
        self,
        *,
        target_language: str,
        audio: Optional[str] = None,
        video: Optional[str] = None,
        voice: Optional[str] = None,
        duration_seconds: Optional[float] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """Send ``audio`` or ``video``; the result is the translated speech as audio, and the job has
        ``transcript``, ``translation`` and ``sourceLanguage``."""
        body = {"audio": audio, "video": video, "targetLanguage": target_language, "voice": voice, "durationSeconds": duration_seconds}
        return cast(_R, self._create("/v1/audio/translate", body, webhook_url, metadata, idempotency_key, extra_body))


class Swap(_Resource, Generic[_R]):
    def create(
        self,
        *,
        video: str,
        image: str,
        duration_seconds: Optional[float] = None,
        webhook_url: Optional[str] = None,
        metadata: Optional[Mapping[str, str]] = None,
        idempotency_key: Optional[str] = None,
        extra_body: Optional[Mapping[str, Any]] = None,
    ) -> _R:
        """Puts the person in ``image`` into ``video`` (a clip of 3 to 14 s)."""
        body = {"video": video, "image": image, "durationSeconds": duration_seconds}
        return cast(_R, self._create("/v1/swap", body, webhook_url, metadata, idempotency_key, extra_body))


class BalanceResource(_Resource, Generic[_R]):
    def get(self) -> _R:
        return cast(_R, self._t.request("GET", "/v1/balance"))


# ---------------------------------------------------------------------- sync only


def _jobs_query(limit: Optional[int], starting_after: Optional[str], type: Optional[str], status: Optional[str]) -> Dict[str, Any]:
    return {"limit": limit, "starting_after": starting_after, "type": type, "status": status}


class Jobs(_Resource):
    _t: SyncTransport

    def get(self, job_id: str) -> Job:
        return cast(Job, self._t.request("GET", f"/v1/jobs/{_id(job_id)}"))

    def list(
        self,
        *,
        limit: Optional[int] = None,
        starting_after: Optional[str] = None,
        type: Optional[JobType] = None,
        status: Optional[JobStatus] = None,
    ) -> SyncPage[Job]:
        """Your API jobs, newest first. ``page.data`` is one page; ``for job in page`` walks them all."""

        def fetch(cursor: Optional[str]) -> Mapping[str, Any]:
            return cast(ListPage, self._t.request("GET", "/v1/jobs", query=_jobs_query(limit, cursor, type, status)))

        return SyncPage(fetch(starting_after), fetch)

    def cancel(self, job_id: str) -> Job:
        """Cancels a job that is still queued (the hold is released); otherwise JobNotCancellableError (409)."""
        return cast(Job, self._t.request("POST", f"/v1/jobs/{_id(job_id)}/cancel", retriable=True))

    def wait(
        self,
        job_id: str,
        *,
        interval: float = 5.0,
        timeout: Optional[float] = 3600.0,
        on_update: Optional[Callable[[Job], Any]] = None,
    ) -> Job:
        """Polls until the job is succeeded, failed or cancelled, and returns it.

        Raises WaitTimeoutError after ``timeout`` seconds (None waits forever).
        """
        interval = max(MIN_WAIT_INTERVAL, interval)
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            job = self.get(job_id)
            if on_update is not None:
                on_update(job)
            if job.get("status") in TERMINAL_STATUSES:
                return job
            if deadline is not None and time.monotonic() + interval > deadline:
                raise WaitTimeoutError(f"Job {job_id} is still {job.get('status')}", job=job)
            _bc._sleep(interval)


class Uploads(_Resource):
    _t: SyncTransport

    def create(self, *, content_type: str, size: int, filename: Optional[str] = None) -> Upload:
        """Reserves an upload; PUT the bytes to ``uploadUrl`` with exactly ``contentType`` and ``size``
        (Content-Length)."""
        body = strip_none({"filename": filename, "contentType": content_type, "size": size})
        return cast(Upload, self._t.request("POST", "/v1/uploads", body=body, retriable=True))

    def upload(self, file: FileSource, *, filename: Optional[str] = None, content_type: Optional[str] = None) -> Upload:
        """Sends a file in one call (bytes, a path, or a binary file object) and returns the upload.

        Pass ``upload["id"]`` (``upload_…``) wherever a request takes a file.
        """
        data, name = read_source(file, filename)
        ctype = content_type or guess_content_type(name)
        upload = self.create(filename=name, content_type=ctype, size=len(data))
        self._t.put_bytes(upload["uploadUrl"], data, upload.get("contentType") or ctype)
        return upload


class WebhookEndpoints(_Resource):
    _t: SyncTransport

    def create(
        self,
        *,
        url: str,
        events: Optional[List[EventType]] = None,
        description: Optional[str] = None,
    ) -> WebhookEndpoint:
        """Returns the endpoint with its ``secret`` (``whsec_…``), shown only here and on ``roll_secret``.

        ``events`` defaults to ``["*"]``. Retried only on 429 (it is not idempotent).
        """
        body = strip_none({"url": url, "events": events, "description": description})
        return cast(WebhookEndpoint, self._t.request("POST", "/v1/webhook-endpoints", body=body))

    def list(self) -> SyncPage[WebhookEndpoint]:
        """Your webhook endpoints: ``page.data`` (or ``page["data"]``), or iterate for every one."""

        def fetch(cursor: Optional[str]) -> Mapping[str, Any]:
            return cast(ListPage, self._t.request("GET", "/v1/webhook-endpoints", query={"starting_after": cursor}))

        return SyncPage(fetch(None), fetch)

    def get(self, endpoint_id: str) -> WebhookEndpoint:
        return cast(WebhookEndpoint, self._t.request("GET", f"/v1/webhook-endpoints/{_id(endpoint_id)}"))

    def update(
        self,
        endpoint_id: str,
        *,
        url: Optional[str] = None,
        events: Optional[List[EventType]] = None,
        description: Any = _UNSET,
        disabled: Optional[bool] = None,
    ) -> WebhookEndpoint:
        """Changes the URL, events or description (``description=None`` clears it), or disables it."""
        body = _endpoint_update_body(url, events, description, disabled)
        return cast(WebhookEndpoint, self._t.request("POST", f"/v1/webhook-endpoints/{_id(endpoint_id)}", body=body, retriable=True))

    def delete(self, endpoint_id: str) -> DeletedObject:
        return cast(DeletedObject, self._t.request("DELETE", f"/v1/webhook-endpoints/{_id(endpoint_id)}"))

    def roll_secret(self, endpoint_id: str) -> WebhookEndpoint:
        """A new secret; the old one stops working. Not retried on 5xx (it is not idempotent)."""
        return cast(WebhookEndpoint, self._t.request("POST", f"/v1/webhook-endpoints/{_id(endpoint_id)}/roll-secret"))


class Events(_Resource):
    _t: SyncTransport

    def list(self, *, limit: Optional[int] = None, starting_after: Optional[str] = None, type: Optional[EventType] = None) -> SyncPage[Event]:
        """Your events, newest first."""

        def fetch(cursor: Optional[str]) -> Mapping[str, Any]:
            return cast(ListPage, self._t.request("GET", "/v1/events", query={"limit": limit, "starting_after": cursor, "type": type}))

        return SyncPage(fetch(starting_after), fetch)

    def get(self, event_id: str) -> Event:
        return cast(Event, self._t.request("GET", f"/v1/events/{_id(event_id)}"))


class Webhooks(_Resource):
    _t: SyncTransport
    verify = staticmethod(_webhooks.verify)
    sign = staticmethod(_webhooks.sign)

    def secret(self) -> str:
        """The account secret that per-request ``webhook_url`` deliveries are signed with."""
        return str(self._t.request("GET", "/v1/webhook-secret")["secret"])


# ---------------------------------------------------------------------- async only


class AsyncJobs(_Resource):
    _t: AsyncTransport

    async def get(self, job_id: str) -> Job:
        return cast(Job, await self._t.request("GET", f"/v1/jobs/{_id(job_id)}"))

    def list(
        self,
        *,
        limit: Optional[int] = None,
        starting_after: Optional[str] = None,
        type: Optional[JobType] = None,
        status: Optional[JobStatus] = None,
    ) -> AsyncPaginator[Job]:
        """``await`` for one page, or ``async for job in client.jobs.list()`` for them all."""

        async def fetch(cursor: Optional[str]) -> Mapping[str, Any]:
            return cast(ListPage, await self._t.request("GET", "/v1/jobs", query=_jobs_query(limit, cursor, type, status)))

        return AsyncPaginator(fetch, starting_after)

    async def cancel(self, job_id: str) -> Job:
        return cast(Job, await self._t.request("POST", f"/v1/jobs/{_id(job_id)}/cancel", retriable=True))

    async def wait(
        self,
        job_id: str,
        *,
        interval: float = 5.0,
        timeout: Optional[float] = 3600.0,
        on_update: Optional[Callable[[Job], Any]] = None,
    ) -> Job:
        """Polls until the job finishes. ``on_update`` may be a plain function or a coroutine function."""
        interval = max(MIN_WAIT_INTERVAL, interval)
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            job = await self.get(job_id)
            if on_update is not None:
                result = on_update(job)
                if inspect.isawaitable(result):
                    await result
            if job.get("status") in TERMINAL_STATUSES:
                return job
            if deadline is not None and time.monotonic() + interval > deadline:
                raise WaitTimeoutError(f"Job {job_id} is still {job.get('status')}", job=job)
            await _bc._asleep(interval)


class AsyncUploads(_Resource):
    _t: AsyncTransport

    async def create(self, *, content_type: str, size: int, filename: Optional[str] = None) -> Upload:
        body = strip_none({"filename": filename, "contentType": content_type, "size": size})
        return cast(Upload, await self._t.request("POST", "/v1/uploads", body=body, retriable=True))

    async def upload(self, file: FileSource, *, filename: Optional[str] = None, content_type: Optional[str] = None) -> Upload:
        data, name = read_source(file, filename)
        ctype = content_type or guess_content_type(name)
        upload = await self.create(filename=name, content_type=ctype, size=len(data))
        await self._t.put_bytes(upload["uploadUrl"], data, upload.get("contentType") or ctype)
        return upload


class AsyncWebhookEndpoints(_Resource):
    _t: AsyncTransport

    async def create(
        self,
        *,
        url: str,
        events: Optional[List[EventType]] = None,
        description: Optional[str] = None,
    ) -> WebhookEndpoint:
        body = strip_none({"url": url, "events": events, "description": description})
        return cast(WebhookEndpoint, await self._t.request("POST", "/v1/webhook-endpoints", body=body))

    def list(self) -> AsyncPaginator[WebhookEndpoint]:
        """``await`` for the page, or ``async for`` over every endpoint."""

        async def fetch(cursor: Optional[str]) -> Mapping[str, Any]:
            return cast(ListPage, await self._t.request("GET", "/v1/webhook-endpoints", query={"starting_after": cursor}))

        return AsyncPaginator(fetch, None)

    async def get(self, endpoint_id: str) -> WebhookEndpoint:
        return cast(WebhookEndpoint, await self._t.request("GET", f"/v1/webhook-endpoints/{_id(endpoint_id)}"))

    async def update(
        self,
        endpoint_id: str,
        *,
        url: Optional[str] = None,
        events: Optional[List[EventType]] = None,
        description: Any = _UNSET,
        disabled: Optional[bool] = None,
    ) -> WebhookEndpoint:
        body = _endpoint_update_body(url, events, description, disabled)
        return cast(WebhookEndpoint, await self._t.request("POST", f"/v1/webhook-endpoints/{_id(endpoint_id)}", body=body, retriable=True))

    async def delete(self, endpoint_id: str) -> DeletedObject:
        return cast(DeletedObject, await self._t.request("DELETE", f"/v1/webhook-endpoints/{_id(endpoint_id)}"))

    async def roll_secret(self, endpoint_id: str) -> WebhookEndpoint:
        return cast(WebhookEndpoint, await self._t.request("POST", f"/v1/webhook-endpoints/{_id(endpoint_id)}/roll-secret"))


class AsyncEvents(_Resource):
    _t: AsyncTransport

    def list(self, *, limit: Optional[int] = None, starting_after: Optional[str] = None, type: Optional[EventType] = None) -> AsyncPaginator[Event]:
        async def fetch(cursor: Optional[str]) -> Mapping[str, Any]:
            return cast(ListPage, await self._t.request("GET", "/v1/events", query={"limit": limit, "starting_after": cursor, "type": type}))

        return AsyncPaginator(fetch, starting_after)

    async def get(self, event_id: str) -> Event:
        return cast(Event, await self._t.request("GET", f"/v1/events/{_id(event_id)}"))


class AsyncWebhooks(_Resource):
    _t: AsyncTransport
    verify = staticmethod(_webhooks.verify)
    sign = staticmethod(_webhooks.sign)

    async def secret(self) -> str:
        return str((await self._t.request("GET", "/v1/webhook-secret"))["secret"])


__all__ = [
    "Models",
    "Quotes",
    "Videos",
    "Avatars",
    "Ugc",
    "Images",
    "Tools",
    "Audio",
    "Swap",
    "BalanceResource",
    "Jobs",
    "Uploads",
    "WebhookEndpoints",
    "Events",
    "Webhooks",
    "AsyncJobs",
    "AsyncUploads",
    "AsyncWebhookEndpoints",
    "AsyncEvents",
    "AsyncWebhooks",
]
