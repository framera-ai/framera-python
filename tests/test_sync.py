from __future__ import annotations

import io
import re

import httpx
import pytest

import framera
from framera import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    ConflictError,
    ContentRefusedError,
    Framera,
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
    SyncPage,
    WaitTimeoutError,
)
from framera._errors import make_error

from .conftest import BASE, ENDPOINT, EXPIRES_AT, KEY, LIVE_ID, OUTPUT_URLS

UUID = re.compile(r"^[0-9a-f-]{36}$")

# --------------------------------------------------------------------------- setup


def test_needs_a_key_and_reads_env(monkeypatch):
    monkeypatch.delenv("FRAMERA_API_KEY", raising=False)
    with pytest.raises(AuthenticationError) as info:
        Framera()
    assert info.value.code == "missing_api_key"
    assert isinstance(info.value, FrameraError)

    monkeypatch.setenv("FRAMERA_API_KEY", "fr_live_xyz")
    env = Framera()
    assert env.base_url == "https://api.framera.ai"
    assert not hasattr(Framera(api_key=KEY), "mode")  # the client has no key mode
    assert framera.__version__ == "1.0.1"


def test_models_list_returns_every_group_with_real_pricing(client, fake):
    models = client.models.list()
    assert list(models) == ["object", "video", "avatar", "ugc", "image", "tool", "audio", "swap"]
    assert models["video"][0]["id"] == "odyssey-1-ultra"
    assert models["video"][0]["pricing"]["perSecond"]["720p"] == 0.131
    assert models["avatar"][0]["pricing"]["minBilledSeconds"] == 10
    assert models["image"][0]["pricing"]["perImage"]["1k"] == 0.2
    assert [t["id"] for t in models["tool"]] == ["upscale", "remove-background", "inpaint"]
    assert [a["operation"] for a in models["audio"]] == ["speech", "voice-change", "translate"]
    assert models["audio"][0]["pricing"]["per1000Characters"] == 0.13
    assert models["swap"][0]["maxDurationSeconds"] == 14
    assert fake.last.headers["authorization"] == f"Bearer {KEY}"
    assert fake.last.headers["user-agent"] == "framera-python/1.0.1"
    assert fake.last.method == "GET"
    assert str(fake.last.url) == f"{BASE}/v1/models"


def test_context_manager_closes_own_http_client():
    with Framera(api_key=KEY) as c:
        http = c._transport._http
    assert http.is_closed


# --------------------------------------------------------------------------- quotes


def test_quotes_create_with_product_and_operation(client, fake):
    q = client.quotes.create("video", prompt="A lighthouse at dusk", duration_seconds=60, resolution="720p", aspectRatio="16:9")
    assert q == {"object": "quote", "product": "video", "model": "odyssey-1-ultra", "price": {"amount": 7.85, "currency": "usd"}}
    assert fake.last.path == "/v1/quotes"
    assert fake.last.body == {"product": "video", "body": {"prompt": "A lighthouse at dusk", "durationSeconds": 60, "resolution": "720p", "aspectRatio": "16:9"}}
    assert "operation" not in fake.last.body  # left out when absent

    tool = client.quotes.create("tool", "upscale", image="upload_1", factor=4, width=1024, height=1024)
    assert tool["operation"] == "upscale"
    assert fake.last.body == {"product": "tool", "operation": "upscale", "body": {"image": "upload_1", "factor": 4, "width": 1024, "height": 1024}}
    audio = client.quotes.create("audio", operation="voice-change", audio="upload_1", voice="Rachel", duration_seconds=30)
    assert audio["model"] == "voice-change"
    assert fake.last.body == {"product": "audio", "operation": "voice-change", "body": {"audio": "upload_1", "voice": "Rachel", "durationSeconds": 30}}
    with pytest.raises(InvalidRequestError):
        client.quotes.create("tool", image="upload_1")


def test_ugc_quote_and_body_form(client, fake):
    # A UGC create has its own ``product``, so it goes as ``body``.
    ugc_body = {"product": {"name": "Mug", "images": ["upload_1"]}, "avatar": "upload_2", "duration_seconds": 30}
    quote = client.quotes.create("ugc", body=ugc_body)
    assert quote["product"] == "ugc"
    assert fake.last.body == {"product": "ugc", "body": {"product": {"name": "Mug", "images": ["upload_1"]}, "avatar": "upload_2", "durationSeconds": 30}}
    # ``body`` works for every product; both forms at once is the API's 400.
    client.quotes.create("swap", body={"video": "upload_1", "image": "upload_2", "durationSeconds": 8})
    assert fake.last.body == {"product": "swap", "body": {"video": "upload_1", "image": "upload_2", "durationSeconds": 8}}
    with pytest.raises(InvalidRequestError):
        client.quotes.create("swap", body={"video": "upload_1", "image": "upload_2"}, duration_seconds=8)


def test_legacy_quote_helpers(client, fake):
    legacy = client.quotes.video(duration_seconds=5)
    assert legacy["price"]["amount"] == 0.55 and legacy["credits"] == 50
    assert fake.last.path == "/v1/quotes/video"
    assert fake.last.body == {"durationSeconds": 5}
    assert client.quotes.image(model="nano-banana-pro", size="1k")["price"]["amount"] == 0.2
    assert fake.last.path == "/v1/quotes/image"


# --------------------------------------------------------------------------- every create

CREATES = [
    (
        "videos.create",
        lambda c: c.videos.create(
            prompt="p", duration_seconds=5, image="upload_1", end_image="https://x/end.png",
        ),
        "/v1/videos",
        "video",
        {"prompt": "p", "durationSeconds": 5, "image": "upload_1", "endImage": "https://x/end.png"},
    ),
    (
        "avatars.create",
        lambda c: c.avatars.create(image="upload_1", script="Hello", voice="English_expressive_narrator", resolution="720p", music=True, aspect_ratio="9:16"),
        "/v1/avatars",
        "avatar",
        {"image": "upload_1", "script": "Hello", "voice": "English_expressive_narrator", "resolution": "720p", "music": True, "aspectRatio": "9:16"},
    ),
    (
        "ugc.create",
        lambda c: c.ugc.create(
            product={"name": "Mug", "description": "Hot all morning", "images": ["upload_1"]}, brief="Cosy", avatar="upload_2",
            voice="v", duration_seconds=30, resolution="1080p", aspect_ratio="9:16",
        ),
        "/v1/ugc",
        "ugc",
        {
            "product": {"name": "Mug", "description": "Hot all morning", "images": ["upload_1"]}, "brief": "Cosy", "avatar": "upload_2",
            "voice": "v", "durationSeconds": 30, "resolution": "1080p", "aspectRatio": "9:16",
        },
    ),
    (
        "images.create",
        lambda c: c.images.create(model="nano-banana-pro", prompt="p", size="2k", aspect_ratio="3:2", count=2, references=["upload_1"]),
        "/v1/images",
        "image",
        {"model": "nano-banana-pro", "prompt": "p", "size": "2k", "aspectRatio": "3:2", "count": 2, "references": ["upload_1"]},
    ),
    ("tools.upscale", lambda c: c.tools.upscale(image="upload_1", factor=4), "/v1/tools/upscale", "tool", {"image": "upload_1", "factor": 4}),
    ("tools.remove_background", lambda c: c.tools.remove_background(image="upload_1"), "/v1/tools/remove-background", "tool", {"image": "upload_1"}),
    (
        "tools.inpaint",
        lambda c: c.tools.inpaint(image="upload_1", mask="upload_2", prompt="a hat", count=2),
        "/v1/tools/inpaint",
        "tool",
        {"image": "upload_1", "mask": "upload_2", "prompt": "a hat", "count": 2},
    ),
    (
        "audio.speech",
        lambda c: c.audio.speech(text="Hi", voice="English_expressive_narrator", language="en", emotion="happy", speed=1.1),
        "/v1/audio/speech",
        "audio",
        {"text": "Hi", "voice": "English_expressive_narrator", "language": "en", "emotion": "happy", "speed": 1.1},
    ),
    ("audio.voice_change", lambda c: c.audio.voice_change(audio="upload_1", voice="Rachel"), "/v1/audio/voice-change", "audio", {"audio": "upload_1", "voice": "Rachel"}),
    (
        "audio.translate",
        lambda c: c.audio.translate(video="upload_1", target_language="es", voice="v"),
        "/v1/audio/translate",
        "audio",
        {"video": "upload_1", "targetLanguage": "es", "voice": "v"},
    ),
    ("swap.create", lambda c: c.swap.create(video="upload_1", image="upload_2"), "/v1/swap", "swap", {"video": "upload_1", "image": "upload_2"}),
]


@pytest.mark.parametrize("name,call,path,type_,body", CREATES, ids=[c[0] for c in CREATES])
def test_every_create(client, fake, name, call, path, type_, body):
    job = call(client)
    assert job["type"] == type_
    assert job["status"] == "queued"
    assert job["id"] == "job_new"
    assert job["price"] == {"amount": 7.85, "currency": "usd"}
    assert job["outputs"] == []
    assert fake.last.method == "POST"
    assert fake.last.path == path
    assert fake.last.body == body
    assert UUID.match(fake.last.headers["idempotency-key"])
    assert fake.last.headers["content-type"] == "application/json"
    operation = path.rsplit("/", 1)[-1] if path.startswith(("/v1/tools/", "/v1/audio/")) else None
    assert job.get("operation") == operation


def test_video_references_webhook_url_metadata_and_extra_body(client, fake):
    refs = {"images": ["https://x/a.png", {"image": "upload_3", "kind": "person", "name": "Mia"}], "clips": ["upload_4"], "voices": [{"audio": "upload_5", "name": "Mia"}]}
    job = client.videos.create(
        model="odyssey-1-ultra", prompt="p", duration_seconds=30, references=refs, webhook_url="https://app.example/hook",
        metadata={"orderId": "42"}, extra_body={"seed": 7},
    )
    assert fake.last.body == {
        "model": "odyssey-1-ultra", "prompt": "p", "durationSeconds": 30, "references": refs,
        "webhookUrl": "https://app.example/hook", "metadata": {"orderId": "42"}, "seed": 7,
    }
    assert job["metadata"] == {"orderId": "42"}
    assert "webhookUrl" not in job


def test_ugc_script_and_translate_fields(client):
    assert client.ugc.create(product={"name": "Mug", "images": ["upload_1"]})["script"] == "Hi, try this."
    t = client.audio.translate(audio="upload_1", target_language="es")
    assert (t["transcript"], t["translation"], t["sourceLanguage"], t["durationSeconds"]) == ("Hello and welcome to the show.", "Hola.", "English", 12)
    assert t["operation"] == "translate"


def test_quote_only_sizes_are_sent(client, fake):
    client.avatars.create(image="upload_1", audio="upload_2", duration_seconds=30)
    assert fake.last.body == {"image": "upload_1", "audio": "upload_2", "durationSeconds": 30}
    client.tools.inpaint(image="upload_1", mask="upload_2", prompt="x", width=800, height=600)
    assert fake.last.body == {"image": "upload_1", "mask": "upload_2", "prompt": "x", "width": 800, "height": 600}
    client.swap.create(video="upload_1", image="upload_2", duration_seconds=8)
    assert fake.last.body["durationSeconds"] == 8


def test_fresh_idempotency_key_per_create_and_your_own_key(client, fake):
    client.images.create(model="m", prompt="p")
    client.images.create(model="m", prompt="p")
    assert fake.calls[0].headers["idempotency-key"] != fake.calls[1].headers["idempotency-key"]
    client.videos.create(prompt="p", duration_seconds=5, idempotency_key="order-42")
    assert fake.last.headers["idempotency-key"] == "order-42"


# --------------------------------------------------------------------------- retries


def test_5xx_create_retried_with_the_same_idempotency_key(client, fake, sleeps):
    fake.failures["/v1/videos"] = 2
    job = client.videos.create(prompt="p", duration_seconds=5)
    assert job["status"] == "queued"
    posts = [c for c in fake.calls if c.path == "/v1/videos"]
    assert len(posts) == 3
    assert len({p.headers["idempotency-key"] for p in posts}) == 1
    assert len(sleeps) == 2
    assert 0.375 <= sleeps[0] <= 0.625 and 0.75 <= sleeps[1] <= 1.25  # exponential backoff with jitter


def test_429_honours_retry_after(client, fake, sleeps):
    fake.failures["/v1/balance"] = 1
    assert client.balance.get()["available"] == 42.5
    assert sleeps == [2.0]


def test_429_is_retried_even_on_calls_not_safe_to_repeat_after_a_5xx(client, fake, sleeps):
    fake.failures["/v1/webhook-endpoints"] = 1
    assert client.webhook_endpoints.create(url="https://app.example/hook")["secret"] == "whsec_one"
    assert len([c for c in fake.calls if c.path == "/v1/webhook-endpoints"]) == 2
    assert sleeps == [2.0]


def test_gives_up_after_max_retries(make_client, fake, sleeps):
    fake.failures["/v1/models"] = 5
    with pytest.raises(ServerError) as info:
        make_client(max_retries=1).models.list()
    assert info.value.status == 503
    assert len(fake.calls) == 2


def test_rate_limit_error_has_retry_after(make_client, fake):
    fake.failures["/v1/balance"] = 5
    with pytest.raises(RateLimitError) as info:
        make_client(max_retries=0).balance.get()
    assert info.value.code == "rate_limited"
    assert info.value.retry_after == 2.0


def test_client_errors_are_not_retried(client, fake, sleeps):
    with pytest.raises(InvalidRequestError):
        client.images.create(model="x", prompt="bad")
    with pytest.raises(JobNotCancellableError):
        client.jobs.cancel("job_running")
    assert len(fake.calls) == 2
    assert sleeps == []


def test_network_errors_retried_then_api_connection_error(client, fake, sleeps):
    fake.network_failures["/v1/jobs/job_1"] = 1
    assert client.jobs.get("job_1")["id"] == "job_1"
    assert len(sleeps) == 1

    fake.network_failures["/v1/balance"] = 10
    with pytest.raises(APIConnectionError) as info:
        client.balance.get()
    assert info.value.code == "network_error" and info.value.status == 0


def test_timeouts_become_api_timeout_error(make_client, fake):
    fake.timeouts["/v1/balance"] = 10
    with pytest.raises(APITimeoutError) as info:
        make_client(max_retries=0).balance.get()
    assert info.value.code == "timeout"
    assert isinstance(info.value, APIConnectionError)


def test_roll_secret_and_endpoint_create_are_not_retried_on_5xx(client, fake):
    fake.failures["/v1/webhook-endpoints/we_1/roll-secret"] = 1
    with pytest.raises(ServerError):
        client.webhook_endpoints.roll_secret("we_1")
    assert len(fake.calls) == 1
    with pytest.raises(ServerError):
        client.webhook_endpoints.create(url="https://down.example/h")
    assert len(fake.calls) == 2


# --------------------------------------------------------------------------- errors


def test_every_api_error_code_maps_to_its_class(client, make_client):
    base = dict(duration_seconds=5)
    with pytest.raises(InvalidRequestError) as e400:
        client.videos.create(prompt="bad", **base)
    assert (e400.value.status, e400.value.code) == (400, "invalid_request")
    assert e400.value.details["issues"][0]["path"] == "durationSeconds"

    with pytest.raises(AuthenticationError) as e401:
        make_client(api_key="fr_live_wrong").balance.get()
    assert (e401.value.status, e401.value.code, e401.value.details) == (401, "unauthorized", None)

    with pytest.raises(InsufficientBalanceError) as e402:
        client.videos.create(prompt="broke", **base)
    assert e402.value.status == 402 and e402.value.details == {"required": 7.85, "available": 5, "currency": "usd"}

    with pytest.raises(PermissionDeniedError) as e403:
        client.videos.create(prompt="nope", **base)
    assert e403.value.code == "permission_denied" and e403.value.reason == "key_permission"
    with pytest.raises(PermissionDeniedError) as limit:
        client.videos.create(prompt="limit", **base)
    assert limit.value.reason == "monthly_limit"

    with pytest.raises(NotFoundError) as e404:
        client.jobs.get("job_missing")
    assert (e404.value.status, e404.value.code) == (404, "not_found")

    with pytest.raises(IdempotencyConflictError) as e409:
        client.videos.create(prompt="dup", **base)
    assert isinstance(e409.value, ConflictError) and e409.value.status == 409

    with pytest.raises(JobNotCancellableError) as cancel:
        client.jobs.cancel("job_running")
    assert isinstance(cancel.value, ConflictError) and not isinstance(cancel.value, IdempotencyConflictError)
    assert (cancel.value.status, cancel.value.code, cancel.value.details) == (409, "job_not_cancellable", {"status": "running"})

    with pytest.raises(ContentRefusedError) as e422:
        client.videos.create(prompt="refuse", **base)
    assert (e422.value.status, e422.value.code) == (422, "content_refused")

    with pytest.raises(ModelPausedError) as e503:
        make_client(max_retries=0).videos.create(prompt="paused", **base)
    assert (e503.value.status, e503.value.code) == (503, "model_paused")

    with pytest.raises(ServerError) as e500:
        make_client(max_retries=0).jobs.get("job_boom")
    assert (e500.value.status, e500.value.code) == (500, "server_error")

    assert isinstance(make_error(409, "job_not_cancellable", "x"), JobNotCancellableError)
    assert type(make_error(409, None, "x")) is ConflictError
    assert isinstance(make_error(503, None, "x"), ServerError)
    assert PermissionDeniedError("x").reason is None


# --------------------------------------------------------------------------- uploads


def test_uploads_create(client, fake):
    up = client.uploads.create(filename="a.png", content_type="image/png", size=3)
    assert up == {"id": "upload_1", "object": "upload", "uploadUrl": f"{BASE}/storage/upload_1?sig=abc", "expiresAt": "2026-11-29T22:15:00.000Z", "contentType": "image/png", "size": 3}
    assert fake.last.body == {"filename": "a.png", "contentType": "image/png", "size": 3}
    client.uploads.create(content_type="audio/mpeg", size=10)
    assert fake.last.body == {"contentType": "audio/mpeg", "size": 10}


def test_upload_bytes_does_create_then_signed_put_with_type_and_length(client, fake):
    up = client.uploads.upload(b"hello", filename="face.jpg")
    assert up["id"] == "upload_1"
    create, put = fake.calls
    assert create.body == {"filename": "face.jpg", "contentType": "image/jpeg", "size": 5}
    assert put.method == "PUT"
    assert str(put.url) == f"{BASE}/storage/upload_1?sig=abc"
    assert put.headers["content-type"] == "image/jpeg"
    assert put.headers["content-length"] == "5"
    assert "authorization" not in put.headers  # the signed URL never gets the API key
    assert put.raw == b"hello"


def test_upload_path_and_file_object_with_put_retry(client, fake, tmp_path, sleeps):
    file = tmp_path / "clip.mov"
    file.write_bytes(b"video-bytes")
    fake.failures["/storage/upload_1"] = 1
    client.uploads.upload(file)
    assert fake.calls[0].body == {"filename": "clip.mov", "contentType": "video/quicktime", "size": 11}
    puts = [c for c in fake.calls if c.method == "PUT"]
    assert len(puts) == 2 and puts[1].raw == b"video-bytes" and puts[1].headers["content-length"] == "11"
    assert len(sleeps) == 1

    fake.calls.clear()
    client.uploads.upload(io.BytesIO(b"abc"), filename="v.wav", content_type="audio/x-wav")
    assert fake.calls[0].body == {"filename": "v.wav", "contentType": "audio/x-wav", "size": 3}
    assert fake.calls[1].headers["content-type"] == "audio/x-wav"

    fake.calls.clear()
    client.uploads.upload(str(file))
    assert fake.calls[0].body["filename"] == "clip.mov"


# --------------------------------------------------------------------------- jobs


def test_jobs_get(client, fake):
    job = client.jobs.get("job_1")
    assert job["id"] == "job_1" and job["price"]["amount"] == 7.85
    assert fake.last.path == "/v1/jobs/job_1"


def test_jobs_list_first_page_and_filters(client, fake):
    page = client.jobs.list(limit=2, type="video", status="succeeded")
    assert isinstance(page, SyncPage)
    assert [j["id"] for j in page.data] == ["job_1", "job_2"]
    assert page.has_more is True
    assert page["hasMore"] is True and page["object"] == "list" and page["data"] is page.data
    assert fake.last.query == {"limit": "2", "type": "video", "status": "succeeded"}


def test_jobs_list_pages_with_the_last_id_and_stops_on_has_more_false(client, fake):
    ids = [j["id"] for j in client.jobs.list(limit=2, type="video")]
    assert ids == [f"job_{i}" for i in range(1, 6)]
    assert [c.query.get("starting_after") for c in fake.calls] == [None, "job_2", "job_4"]
    assert all(c.query["type"] == "video" for c in fake.calls)
    fake.calls.clear()
    assert len(list(client.jobs.list(limit=5))) == 5
    assert len(fake.calls) == 1  # hasMore false: no second request
    assert [j["id"] for j in client.jobs.list(limit=2, starting_after="job_3")] == ["job_4", "job_5"]
    pages = list(client.jobs.list(limit=2).iter_pages())
    assert [len(p.data) for p in pages] == [2, 2, 1]


def test_jobs_cancel_and_not_cancellable(client, fake):
    cancelled = client.jobs.cancel("job_queued")
    assert cancelled["status"] == "cancelled"
    assert cancelled["error"]["code"] == "cancelled"
    assert (fake.last.method, fake.last.path) == ("POST", "/v1/jobs/job_queued/cancel")
    with pytest.raises(JobNotCancellableError) as info:
        client.jobs.cancel("job_running")
    assert info.value.code == "job_not_cancellable"


def test_jobs_wait_polls_a_live_job_until_done(client, fake, sleeps):
    seen = []
    done = client.jobs.wait(LIVE_ID, interval=2, on_update=lambda j: seen.append(j["status"]))
    assert done["status"] == "succeeded"
    assert done["outputs"][0] == {"type": "video", "url": OUTPUT_URLS["video"], "expiresAt": EXPIRES_AT}
    assert seen == ["running", "running", "succeeded"]
    assert sleeps == [2, 2]


def test_jobs_wait_returns_a_finished_job_at_once(client, fake, sleeps):
    assert client.jobs.wait("job_1")["status"] == "succeeded"
    assert len(fake.calls) == 1 and sleeps == []


def test_jobs_wait_clamps_interval_and_times_out(client, sleeps):
    with pytest.raises(WaitTimeoutError) as info:
        client.jobs.wait("job_slow", interval=0.01, timeout=0.5)
    assert info.value.code == "wait_timeout"
    assert info.value.job["status"] == "running"
    assert sleeps == []  # 1 s minimum interval would pass the deadline, so it gave up at once


# --------------------------------------------------------------------------- balance, endpoints, events


def test_balance(client, fake):
    balance = client.balance.get()
    assert balance == {"object": "balance", "available": 42.5, "held": 7.85, "currency": "usd", "autoRecharge": {"enabled": True, "threshold": 10, "amount": 50}}
    assert fake.last.path == "/v1/balance"


def test_webhook_endpoints_crud(client, fake):
    created = client.webhook_endpoints.create(url="https://app.example/hook", events=["job.succeeded", "balance.low"], description="prod")
    assert created["secret"] == "whsec_one"
    assert fake.last.body == {"url": "https://app.example/hook", "events": ["job.succeeded", "balance.low"], "description": "prod"}
    assert "idempotency-key" not in fake.last.headers  # endpoint creates are not idempotent on the server

    listed = client.webhook_endpoints.list()
    assert isinstance(listed, SyncPage)
    assert listed["data"][0]["id"] == "we_1" and listed.has_more is False
    assert "secret" not in listed.data[0]
    assert [e["id"] for e in client.webhook_endpoints.list()] == ["we_1"]

    assert client.webhook_endpoints.get("we_1")["url"] == "https://app.example/hook"
    updated = client.webhook_endpoints.update("we_1", disabled=True, events=["*"], description=None)
    assert fake.last.body == {"disabled": True, "events": ["*"], "description": None}
    assert (fake.last.method, fake.last.path) == ("POST", "/v1/webhook-endpoints/we_1")
    assert updated["disabled"] is True
    client.webhook_endpoints.update("we_1", url="https://app.example/new")
    assert fake.last.body == {"url": "https://app.example/new"}  # description left as it is

    assert client.webhook_endpoints.delete("we_1") == {"id": "we_1", "object": "webhook_endpoint", "deleted": True}
    assert fake.last.method == "DELETE"
    assert client.webhook_endpoints.roll_secret("we_1")["secret"] == "whsec_two"
    assert fake.last.path == "/v1/webhook-endpoints/we_1/roll-secret"
    assert ENDPOINT["description"] is None


def test_events(client, fake):
    page = client.events.list(limit=2, type="job.succeeded")
    assert len(page.data) == 2 and page.data[0]["data"]["id"] == "job_1"
    assert fake.last.query == {"limit": "2", "type": "job.succeeded"}
    fake.calls.clear()
    assert [e["id"] for e in client.events.list(limit=2)] == ["evt_1", "evt_2", "evt_3"]
    assert [c.query.get("starting_after") for c in fake.calls] == [None, "evt_2"]
    event = client.events.get("evt_1")
    assert list(event) == ["id", "object", "type", "createdAt", "data"]
    assert event["data"]["id"] == "job_1"


def test_account_webhook_secret_and_verify_on_client(client):
    assert client.webhooks.secret() == "whsec_account"
    body = '{"id":"evt_1","object":"event","type":"job.succeeded","createdAt":"x","data":{}}'
    assert client.webhooks.verify(body, client.webhooks.sign(body, "whsec_x"), "whsec_x")["id"] == "evt_1"


def test_own_http_client_is_left_open(fake):
    http = httpx.Client(transport=httpx.MockTransport(fake))
    with Framera(api_key=KEY, base_url=BASE, http_client=http) as c:
        c.balance.get()
    assert not http.is_closed
