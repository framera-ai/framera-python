"""HTTP transport: auth, JSON, retries with backoff, Retry-After, idempotency keys."""

from __future__ import annotations

import asyncio
import json
import os
import random
import time
import uuid
from typing import IO, Any, Dict, Mapping, Optional, Union

import httpx

from ._errors import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    FrameraError,
    make_error,
    parse_retry_after,
)
from ._version import __version__

DEFAULT_BASE_URL = "https://api.framera.ai"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RETRIES = 2
MAX_RETRY_DELAY = 60.0
USER_AGENT = f"framera-python/{__version__}"

# Module-level so tests can swap them out.
_sleep = time.sleep
_asleep = asyncio.sleep

FileSource = Union[bytes, bytearray, memoryview, str, "os.PathLike[str]", IO[bytes]]

# The file types POST /v1/uploads accepts, by extension.
_MIME = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "mp4": "video/mp4",
    "mov": "video/quicktime",
}


def guess_content_type(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return _MIME.get(ext, "application/octet-stream")


def read_source(source: FileSource, filename: Optional[str]) -> "tuple[bytes, str]":
    """Bytes and a file name from bytes, a path, or a binary file object."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return bytes(source), filename or "upload"
    if isinstance(source, (str, os.PathLike)):
        path = os.fspath(source)
        with open(path, "rb") as fh:
            return fh.read(), filename or os.path.basename(path)
    data = source.read()
    if isinstance(data, str):
        data = data.encode("utf-8")
    name = filename or os.path.basename(str(getattr(source, "name", "") or "")) or "upload"
    return bytes(data), name


def backoff(attempt: int) -> float:
    base: float = min(8.0, 0.5 * float(2**attempt))
    return base * (0.75 + random.random() * 0.5)


def retry_delay(attempt: int, headers: Optional[Mapping[str, str]]) -> float:
    wait = parse_retry_after(headers)
    return backoff(attempt) if wait is None else min(wait, MAX_RETRY_DELAY)


def strip_none(params: Mapping[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in params.items() if v is not None}


def new_idempotency_key() -> str:
    return str(uuid.uuid4())


def should_retry(status: int, can_retry: bool) -> bool:
    """A 429 was refused before anything ran, so it is always safe to repeat; a 5xx only when the call is."""
    return status == 429 or (status >= 500 and can_retry)


def error_from_response(response: httpx.Response) -> FrameraError:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    err = payload.get("error") if isinstance(payload, dict) else None
    err = err if isinstance(err, dict) else {}
    return make_error(
        response.status_code,
        err.get("code"),
        err.get("message") or f"Framera API answered HTTP {response.status_code}",
        err.get("details"),
        dict(response.headers),
    )


def _put_headers(content_type: str, data: bytes) -> Dict[str, str]:
    return {"Content-Type": content_type, "Content-Length": str(len(data))}


def decode(response: httpx.Response) -> Any:
    if not response.content:
        return {}
    return json.loads(response.content)


class _BaseClient:
    def __init__(
        self,
        api_key: Optional[str],
        base_url: Optional[str],
        timeout: Optional[float],
        max_retries: Optional[int],
    ) -> None:
        key = api_key if api_key is not None else os.environ.get("FRAMERA_API_KEY")
        if not key:
            raise AuthenticationError(
                "Pass api_key or set FRAMERA_API_KEY. Create a key in the Framera developer console.",
                code="missing_api_key",
            )
        self.api_key = key
        self.base_url = (base_url or os.environ.get("FRAMERA_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = DEFAULT_TIMEOUT if timeout is None else timeout
        self.max_retries = DEFAULT_MAX_RETRIES if max_retries is None else max_retries

    def _headers(self, idempotency_key: Optional[str], has_body: bool) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if has_body:
            headers["Content-Type"] = "application/json"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    @staticmethod
    def _query(query: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        if not query:
            return None
        return {k: v for k, v in query.items() if v is not None and v != ""} or None

    @staticmethod
    def _retriable(method: str, retriable: Optional[bool]) -> bool:
        """Safe to repeat after a 5xx or a network failure: GETs and DELETEs, plus the calls that say so
        (creates with an Idempotency-Key, quotes, cancels, updates, upload reservations)."""
        if retriable is not None:
            return retriable
        return method in ("GET", "DELETE")


class SyncTransport(_BaseClient):
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> None:
        super().__init__(api_key, base_url, timeout, max_retries)
        self._owns_http = http_client is None
        self._http = http_client or httpx.Client(timeout=self.timeout)

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        body: Optional[Mapping[str, Any]] = None,
        query: Optional[Mapping[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        retriable: Optional[bool] = None,
    ) -> Any:
        can_retry = self._retriable(method, retriable)
        headers = self._headers(idempotency_key, body is not None)
        content = json.dumps(body).encode("utf-8") if body is not None else None
        attempt = 0
        while True:
            try:
                response = self._http.request(
                    method, self._url(path), headers=headers, content=content, params=self._query(query), timeout=self.timeout
                )
            except httpx.TimeoutException as exc:
                if can_retry and attempt < self.max_retries:
                    _sleep(backoff(attempt))
                    attempt += 1
                    continue
                raise APITimeoutError(f"Request timed out after {self.timeout} s", code="timeout") from exc
            except httpx.TransportError as exc:
                if can_retry and attempt < self.max_retries:
                    _sleep(backoff(attempt))
                    attempt += 1
                    continue
                raise APIConnectionError(str(exc) or type(exc).__name__, code="network_error") from exc

            if response.is_success:
                return decode(response)
            if should_retry(response.status_code, can_retry) and attempt < self.max_retries:
                _sleep(retry_delay(attempt, response.headers))
                attempt += 1
                continue
            raise error_from_response(response)

    def put_bytes(self, url: str, data: bytes, content_type: str) -> None:
        """PUT to a signed URL (no API key) with exactly the reserved Content-Type and Content-Length,
        retrying network failures and 5xx."""
        attempt = 0
        while True:
            try:
                response = self._http.put(url, content=data, headers=_put_headers(content_type, data), timeout=self.timeout * 5)
            except httpx.TransportError as exc:
                if attempt < self.max_retries:
                    _sleep(backoff(attempt))
                    attempt += 1
                    continue
                raise APIConnectionError(f"Upload failed: {exc}", code="network_error") from exc
            if response.is_success:
                return
            if response.status_code >= 500 and attempt < self.max_retries:
                _sleep(backoff(attempt))
                attempt += 1
                continue
            raise make_error(response.status_code, None, f"Upload PUT answered HTTP {response.status_code}", response.text)


class AsyncTransport(_BaseClient):
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        super().__init__(api_key, base_url, timeout, max_retries)
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=self.timeout)

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        body: Optional[Mapping[str, Any]] = None,
        query: Optional[Mapping[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        retriable: Optional[bool] = None,
    ) -> Any:
        can_retry = self._retriable(method, retriable)
        headers = self._headers(idempotency_key, body is not None)
        content = json.dumps(body).encode("utf-8") if body is not None else None
        attempt = 0
        while True:
            try:
                response = await self._http.request(
                    method, self._url(path), headers=headers, content=content, params=self._query(query), timeout=self.timeout
                )
            except httpx.TimeoutException as exc:
                if can_retry and attempt < self.max_retries:
                    await _asleep(backoff(attempt))
                    attempt += 1
                    continue
                raise APITimeoutError(f"Request timed out after {self.timeout} s", code="timeout") from exc
            except httpx.TransportError as exc:
                if can_retry and attempt < self.max_retries:
                    await _asleep(backoff(attempt))
                    attempt += 1
                    continue
                raise APIConnectionError(str(exc) or type(exc).__name__, code="network_error") from exc

            if response.is_success:
                return decode(response)
            if should_retry(response.status_code, can_retry) and attempt < self.max_retries:
                await _asleep(retry_delay(attempt, response.headers))
                attempt += 1
                continue
            raise error_from_response(response)

    async def put_bytes(self, url: str, data: bytes, content_type: str) -> None:
        attempt = 0
        while True:
            try:
                response = await self._http.put(url, content=data, headers=_put_headers(content_type, data), timeout=self.timeout * 5)
            except httpx.TransportError as exc:
                if attempt < self.max_retries:
                    await _asleep(backoff(attempt))
                    attempt += 1
                    continue
                raise APIConnectionError(f"Upload failed: {exc}", code="network_error") from exc
            if response.is_success:
                return
            if response.status_code >= 500 and attempt < self.max_retries:
                await _asleep(backoff(attempt))
                attempt += 1
                continue
            raise make_error(response.status_code, None, f"Upload PUT answered HTTP {response.status_code}", response.text)
