"""A fake Framera API (httpx.MockTransport) shared by the sync and async tests.

Shapes follow the real API (ai-video-api src/routes/v1.ts and src/developer/*).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional
from urllib.parse import unquote

import httpx
import pytest

import framera
from framera import _base_client

KEY = "fr_live_abc123"
BASE = "https://api.test.framera"
LIVE_ID = "3f6c2a8e-1b7d-4c9e-9a2f-5d4e8b7c6a10"

# path -> (type, operation)
CREATE_ROUTES = {
    "/v1/videos": ("video", None),
    "/v1/avatars": ("avatar", None),
    "/v1/ugc": ("ugc", None),
    "/v1/images": ("image", None),
    "/v1/tools/upscale": ("tool", "upscale"),
    "/v1/tools/remove-background": ("tool", "remove-background"),
    "/v1/tools/inpaint": ("tool", "inpaint"),
    "/v1/audio/speech": ("audio", "speech"),
    "/v1/audio/voice-change": ("audio", "voice-change"),
    "/v1/audio/translate": ("audio", "translate"),
    "/v1/swap": ("swap", None),
}

OUTPUT_URLS = {
    "video": "https://media.framera.ai/api/out/video.mp4?sig=abc",
    "image": "https://media.framera.ai/api/out/image.jpg?sig=abc",
    "audio": "https://media.framera.ai/api/out/audio.mp3?sig=abc",
}
EXPIRES_AT = "2026-11-29T23:00:00.000Z"


def _output_type(type_: str) -> str:
    return "image" if type_ in ("image", "tool") else "audio" if type_ == "audio" else "video"


def make_job(job_id: str, type_: str = "video", status: str = "succeeded", **extra: Any) -> Dict[str, Any]:
    """A job as the API presents it. Finished jobs have signed output links that expire after an hour."""
    out = _output_type(type_)
    errors = {
        "failed": {"code": "generation_failed", "message": "The generation failed for technical reasons. You were not charged."},
        "cancelled": {"code": "cancelled", "message": "The job was cancelled. You were not charged."},
    }
    job: Dict[str, Any] = {"id": job_id, "object": "job", "type": type_, "status": status, "model": "odyssey-1-ultra" if type_ == "video" else "m"}
    job.update({k: v for k, v in extra.items() if k != "metadata"})
    job.update(
        {
            "price": {"amount": 7.85, "currency": "usd"},
            "outputs": [{"type": out, "url": OUTPUT_URLS[out], "expiresAt": EXPIRES_AT}] if status == "succeeded" else [],
            "error": errors.get(status),
            "metadata": extra.get("metadata", {}),
            "createdAt": "2026-11-29T22:00:00.000Z",
            "completedAt": None if status in ("queued", "running") else "2026-11-29T22:00:00.000Z",
        }
    )
    return job


JOBS = [make_job(f"job_{i}") for i in range(1, 6)]
EVENTS = [
    {"id": f"evt_{i}", "object": "event", "type": "job.succeeded", "createdAt": "2026-11-29T22:00:00.000Z", "data": JOBS[i - 1]}
    for i in range(1, 4)
]
ENDPOINT = {
    "id": "we_1",
    "object": "webhook_endpoint",
    "url": "https://app.example/hook",
    "events": ["job.succeeded"],
    "description": None,
    "disabled": False,
    "createdAt": "2026-11-29T22:00:00.000Z",
}

MODELS = {
    "object": "list",
    "video": [
        {
            "id": "odyssey-1-ultra", "object": "model", "type": "video", "name": "Odyssey 1 Ultra",
            "modes": ["text-to-video", "image-to-video"], "resolutions": ["480p", "720p", "1080p"],
            "aspectRatios": ["16:9", "9:16"], "durations": [5, 10, 60], "maxDurationSeconds": 60, "endImageMaxSeconds": 15,
            "sound": True, "references": {"images": 4, "clips": 3, "voices": 3}, "paused": False,
            "pricing": {
                "currency": "usd", "unit": "second", "perSecond": {"480p": 0.063, "720p": 0.131, "1080p": 0.212},
                "billedPer": "5 seconds", "examples": [{"durationSeconds": 60, "resolution": "720p", "amount": 7.85}],
            },
        }
    ],
    "avatar": [
        {
            "id": "odyssey-avatar", "object": "model", "type": "avatar", "name": "Odyssey Avatar", "resolutions": ["720p", "1080p"],
            "maxDurationSeconds": 60, "minBilledSeconds": 10, "music": True, "paused": False,
            "pricing": {"currency": "usd", "unit": "second", "perSecond": {"720p": 0.106, "1080p": 0.2}, "minBilledSeconds": 10, "musicAddOn": 0.1, "examples": []},
        }
    ],
    "ugc": [{"id": "ugc", "object": "model", "type": "ugc", "name": "UGC ads", "durations": [15, 30], "resolutions": ["720p", "1080p"], "pricing": {"currency": "usd", "unit": "ad", "examples": []}}],
    "image": [
        {
            "id": "nano-banana-pro", "object": "model", "type": "image", "name": "Nano Banana Pro", "sizes": ["1k", "2k", "4k"], "aspectRatios": ["1:1"],
            "maxCount": 4, "maxReferences": 8, "paused": False, "pricing": {"currency": "usd", "unit": "image", "perImage": {"1k": 0.2}},
        }
    ],
    "tool": [
        {"id": "upscale", "object": "model", "type": "tool", "name": "Upscale", "factors": [2, 4], "paused": False, "pricing": {"currency": "usd", "unit": "image", "byOutputMegapixels": [{"upToMegapixels": 24, "amount": 0.05}]}},
        {"id": "remove-background", "object": "model", "type": "tool", "name": "Remove background", "paused": False, "pricing": {"currency": "usd", "unit": "image", "perImage": 0.024}},
        {"id": "inpaint", "object": "model", "type": "tool", "name": "Inpaint", "maxCount": 4, "paused": False, "pricing": {"currency": "usd", "unit": "megapixel per image", "perMegapixel": 0.05}},
    ],
    "audio": [
        {
            "id": "speech-2.8-hd", "object": "model", "type": "audio", "operation": "speech", "name": "Speech 2.8 HD", "maxCharacters": 5000, "emotions": ["happy"],
            "voices": [{"id": "English_expressive_narrator", "name": "Narrator", "language": "English"}], "pricing": {"currency": "usd", "unit": "1000 characters", "per1000Characters": 0.13},
        },
        {
            "id": "voice-change", "object": "model", "type": "audio", "operation": "voice-change", "name": "Voice changer", "maxDurationSeconds": 300,
            "voices": [{"id": "Rachel", "name": "Rachel", "description": "calm"}], "pricing": {"currency": "usd", "unit": "started minute", "perMinute": 0.39},
        },
        {
            "id": "translate", "object": "model", "type": "audio", "operation": "translate", "name": "Translate", "maxDurationSeconds": 180,
            "languages": [{"code": "es", "name": "Spanish"}], "pricing": {"currency": "usd", "unit": "minute", "perMinute": 0.2},
        },
    ],
    "swap": [
        {"id": "framera-swap", "object": "model", "type": "swap", "name": "Swap", "minDurationSeconds": 3, "maxDurationSeconds": 14, "pricing": {"currency": "usd", "unit": "clip", "examples": [{"durationSeconds": 5, "amount": 0.5}]}}
    ],
}


class Call:
    def __init__(self, request: httpx.Request) -> None:
        self.method = request.method
        self.path = request.url.path
        self.query = dict(request.url.params)
        self.url = request.url
        self.headers = request.headers
        self.raw = request.content
        ctype = request.headers.get("content-type", "")
        self.body: Optional[Dict[str, Any]] = json.loads(self.raw) if self.raw and "json" in ctype else None


class FakeAPI:
    def __init__(self) -> None:
        self.calls: List[Call] = []
        self.failures: Dict[str, int] = {}  # path -> 5xx/429 answers to give first
        self.network_failures: Dict[str, int] = {}  # path -> connection errors to raise first
        self.timeouts: Dict[str, int] = {}
        self.polls = 0

    @property
    def last(self) -> Call:
        return self.calls[-1]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        call = Call(request)
        self.calls.append(call)
        path, method, body = call.path, call.method, call.body

        def send(status: int, obj: Any = None, headers: Optional[Dict[str, str]] = None) -> httpx.Response:
            return httpx.Response(status, json=obj, headers=headers) if obj is not None else httpx.Response(status, headers=headers)

        # The API always sends ``details`` (null when empty).
        def err(status: int, code: str, message: str, details: Any = None, headers: Optional[Dict[str, str]] = None) -> httpx.Response:
            return send(status, {"error": {"code": code, "message": message, "details": details}}, headers)

        if self.network_failures.get(path, 0) > 0:
            self.network_failures[path] -= 1
            raise httpx.ConnectError("connection refused", request=request)
        if self.timeouts.get(path, 0) > 0:
            self.timeouts[path] -= 1
            raise httpx.ReadTimeout("read timed out", request=request)

        # the signed upload target: no API key here
        if method == "PUT" and path.startswith("/storage/"):
            if self.failures.get(path, 0) > 0:
                self.failures[path] -= 1
                return send(502)
            return send(200)

        if request.headers.get("authorization") != f"Bearer {KEY}":
            return err(401, "unauthorized", "Use an API key: Authorization: Bearer <your key>.")

        if self.failures.get(path, 0) > 0:
            self.failures[path] -= 1
            if path in ("/v1/balance", "/v1/webhook-endpoints"):
                return err(429, "rate_limited", "slow down", headers={"Retry-After": "2"})
            return err(503, "server_error", "busy")

        if path == "/v1/models":
            return send(200, MODELS)
        if path == "/v1/quotes":
            # As v1.ts: the create body nested as ``body``, or beside ``product``, never both.
            product, operation, nested = body["product"], body.get("operation"), body.get("body")
            rest = {k: v for k, v in body.items() if k not in ("product", "operation", "body")}
            if nested is not None and rest:
                return err(400, "invalid_request", "Send the request either as `body` or beside `product`, not both")
            if product in ("tool", "audio") and not operation:
                return err(400, "invalid_request", "operation must be one of: ...")
            create = nested if nested is not None else rest
            if product == "ugc" and not isinstance((create.get("product") or {}).get("images"), list):
                return err(400, "invalid_request", "Invalid request", {"issues": [{"path": "product", "message": "Required"}]})
            model = "odyssey-1-ultra" if product == "video" else operation if operation else create.get("model", product)
            quote = {"object": "quote", "product": product, "model": model, "price": {"amount": 7.85, "currency": "usd"}}
            if operation:
                quote["operation"] = operation
            return send(200, quote)
        if path == "/v1/quotes/video":
            return send(200, {"object": "quote", "type": "video", "product": "video", "model": "odyssey-1-ultra", "price": {"amount": 0.55, "currency": "usd"}, "credits": 50})
        if path == "/v1/quotes/image":
            return send(200, {"object": "quote", "type": "image", "product": "image", "model": body["model"], "price": {"amount": 0.2, "currency": "usd"}, "credits": 4})

        if path in CREATE_ROUTES and method == "POST":
            if not request.headers.get("idempotency-key"):
                return err(400, "invalid_request", "no idempotency key")
            prompt = (body or {}).get("prompt")
            if prompt == "refuse":
                return err(422, "content_refused", "This request breaks the use rules.")
            if prompt == "broke":
                return err(402, "insufficient_balance", "Top up", {"required": 7.85, "available": 5, "currency": "usd"})
            if prompt == "nope":
                return err(403, "permission_denied", "This key can't create video jobs.", {"reason": "key_permission", "needed": "films"})
            if prompt == "limit":
                return err(403, "permission_denied", "Monthly limit reached", {"reason": "monthly_limit"})
            if prompt == "paused":
                return err(503, "model_paused", "Paused")
            if prompt == "dup":
                return err(409, "idempotency_conflict", "This Idempotency-Key was already used with a different request body")
            if prompt == "bad":
                return err(400, "invalid_request", "Invalid request", {"issues": [{"path": "durationSeconds", "message": "Expected number"}]})
            type_, operation = CREATE_ROUTES[path]
            settings = {k: v for k, v in (body or {}).items() if k not in ("webhookUrl", "metadata")}
            if operation:
                settings["operation"] = operation
            if type_ == "ugc":
                settings["script"] = "Hi, try this."
            if operation == "translate":
                settings.update({"transcript": "Hello and welcome to the show.", "translation": "Hola.", "sourceLanguage": "English", "durationSeconds": 12})
            return send(201, make_job("job_new", type_, "queued", metadata=(body or {}).get("metadata", {}), **settings))

        if path == "/v1/uploads" and method == "POST":
            return send(
                201,
                {"id": "upload_1", "object": "upload", "uploadUrl": f"{BASE}/storage/upload_1?sig=abc", "expiresAt": "2026-11-29T22:15:00.000Z", "contentType": body["contentType"], "size": body["size"]},
            )

        if path == "/v1/jobs" and method == "GET":
            return send(200, page(JOBS, call.query))
        if path == f"/v1/jobs/{LIVE_ID}":
            self.polls += 1
            return send(200, make_job(LIVE_ID, status="succeeded" if self.polls >= 3 else "running"))
        if path == "/v1/jobs/job_slow":
            return send(200, make_job("job_slow", status="running"))
        if path == "/v1/jobs/job_boom":
            return err(500, "server_error", "boom")
        if path == "/v1/jobs/job_queued/cancel" and method == "POST":
            return send(200, make_job("job_queued", status="cancelled"))
        if path == "/v1/jobs/job_running/cancel":
            return err(409, "job_not_cancellable", "Only a queued job can be cancelled; this one is running.", {"status": "running"})
        if path.startswith("/v1/jobs/") and method == "GET":
            job_id = unquote(path[len("/v1/jobs/"):])
            found = next((j for j in JOBS if j["id"] == job_id), None)
            return send(200, found) if found else err(404, "not_found", "Job not found")

        if path == "/v1/balance":
            return send(200, {"object": "balance", "available": 42.5, "held": 7.85, "currency": "usd", "autoRecharge": {"enabled": True, "threshold": 10, "amount": 50}})

        if path == "/v1/webhook-endpoints" and method == "POST":
            if (body or {}).get("url") == "https://down.example/h":
                return err(500, "server_error", "boom")
            return send(201, {**ENDPOINT, "events": ["*"], **(body or {}), "secret": "whsec_one"})
        if path == "/v1/webhook-endpoints" and method == "GET":
            return send(200, {"object": "list", "data": [ENDPOINT], "hasMore": False})
        if path == "/v1/webhook-endpoints/we_1" and method == "GET":
            return send(200, ENDPOINT)
        if path == "/v1/webhook-endpoints/we_1" and method == "POST":
            return send(200, {**ENDPOINT, **(body or {})})
        if path == "/v1/webhook-endpoints/we_1" and method == "DELETE":
            return send(200, {"id": "we_1", "object": "webhook_endpoint", "deleted": True})
        if path == "/v1/webhook-endpoints/we_1/roll-secret" and method == "POST":
            return send(200, {**ENDPOINT, "secret": "whsec_two"})

        if path == "/v1/events":
            return send(200, page(EVENTS, call.query))
        if path == "/v1/events/evt_1":
            return send(200, EVENTS[0])
        if path == "/v1/webhook-secret":
            return send(200, {"object": "webhook_secret", "secret": "whsec_account", "signatureHeader": "Framera-Signature"})

        return err(404, "not_found", f"No route for {method} {path}")


def page(items: List[Dict[str, Any]], query: Dict[str, str]) -> Dict[str, Any]:
    limit = int(query.get("limit", 20))
    after = query.get("starting_after")
    start = next(i for i, x in enumerate(items) if x["id"] == after) + 1 if after else 0
    return {"object": "list", "data": items[start : start + limit], "hasMore": start + limit < len(items)}


@pytest.fixture
def fake() -> FakeAPI:
    return FakeAPI()


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> List[float]:
    """Records every backoff / poll sleep instead of waiting."""
    recorded: List[float] = []

    def fake_sleep(seconds: float) -> None:
        recorded.append(seconds)

    async def fake_asleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(_base_client, "_sleep", fake_sleep)
    monkeypatch.setattr(_base_client, "_asleep", fake_asleep)
    return recorded


@pytest.fixture
def client(fake: FakeAPI, sleeps: List[float]) -> framera.Framera:
    return framera.Framera(api_key=KEY, base_url=BASE, http_client=httpx.Client(transport=httpx.MockTransport(fake)))


@pytest.fixture
def make_client(fake: FakeAPI, sleeps: List[float]):
    def build(**kwargs: Any) -> framera.Framera:
        kwargs.setdefault("api_key", KEY)
        return framera.Framera(base_url=BASE, http_client=httpx.Client(transport=httpx.MockTransport(fake)), **kwargs)

    return build


@pytest.fixture
def make_async_client(fake: FakeAPI, sleeps: List[float]):
    def build(**kwargs: Any) -> framera.AsyncFramera:
        kwargs.setdefault("api_key", KEY)
        return framera.AsyncFramera(base_url=BASE, http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake)), **kwargs)

    return build
