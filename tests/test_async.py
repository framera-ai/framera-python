from __future__ import annotations

import asyncio
import re

import pytest

from framera import (
    APIConnectionError,
    AsyncFramera,
    AsyncPage,
    ConflictError,
    ContentRefusedError,
    JobNotCancellableError,
    InsufficientBalanceError,
    NotFoundError,
    RateLimitError,
    ServerError,
    WaitTimeoutError,
)

from .conftest import LIVE_ID
from .test_sync import CREATES

UUID = re.compile(r"^[0-9a-f-]{36}$")


def run(coro):
    return asyncio.run(coro)


ASYNC_CREATES = [(name, path, type_, body) for name, _call, path, type_, body in CREATES]


def _call(client: AsyncFramera, name: str):
    """Calls the same create as the sync table, on the async client."""
    for n, call, *_ in CREATES:
        if n == name:
            return call(client)
    raise KeyError(name)


@pytest.mark.parametrize("name,path,type_,body", ASYNC_CREATES, ids=[c[0] for c in ASYNC_CREATES])
def test_every_create_async(make_async_client, fake, name, path, type_, body):
    async def main():
        async with make_async_client() as client:
            return await _call(client, name)

    job = run(main())
    assert job["type"] == type_
    assert job["price"]["amount"] == 7.85
    assert job["status"] == "queued"
    assert fake.last.path == path
    assert fake.last.body == body
    assert UUID.match(fake.last.headers["idempotency-key"])


def test_models_quotes_balance_async(make_async_client, fake):
    async def main():
        c = make_async_client()
        models = await c.models.list()
        quote = await c.quotes.create("avatar", image="upload_1", script="Hi", voice="voice_1")
        legacy = await c.quotes.video(model="odyssey-1-ultra", duration_seconds=5)
        image = await c.quotes.image(model="nano-banana-pro", count=2)
        tool = await c.quotes.create("tool", "remove-background", image="upload_1")
        balance = await c.balance.get()
        await c.aclose()
        return models, quote, legacy, image, balance, tool

    models, quote, legacy, image, balance, tool = run(main())
    assert models["video"][0]["id"] == "odyssey-1-ultra"
    assert quote["product"] == "avatar"
    assert fake.calls[1].body == {"product": "avatar", "body": {"image": "upload_1", "script": "Hi", "voice": "voice_1"}}
    assert legacy["price"]["amount"] == 0.55 and image["price"]["amount"] == 0.2
    assert tool["operation"] == "remove-background"
    assert fake.calls[4].body == {"product": "tool", "operation": "remove-background", "body": {"image": "upload_1"}}
    assert balance["held"] == 7.85
    assert fake.calls[0].headers["user-agent"] == "framera-python/1.0.2"


def test_retries_keep_the_idempotency_key_async(make_async_client, fake, sleeps):
    fake.failures["/v1/swap"] = 2

    async def main():
        return await make_async_client().swap.create(video="upload_1", image="upload_2", idempotency_key="k-1")

    assert run(main())["type"] == "swap"
    posts = [c for c in fake.calls if c.path == "/v1/swap"]
    assert [p.headers["idempotency-key"] for p in posts] == ["k-1", "k-1", "k-1"]
    assert len(sleeps) == 2


def test_retry_after_and_errors_async(make_async_client, fake, sleeps):
    fake.failures["/v1/balance"] = 1

    async def main():
        c = make_async_client()
        await c.balance.get()
        with pytest.raises(InsufficientBalanceError):
            await c.videos.create(prompt="broke", duration_seconds=5)
        with pytest.raises(ContentRefusedError):
            await c.videos.create(prompt="refuse", duration_seconds=5)
        with pytest.raises(NotFoundError):
            await c.jobs.get("job_missing")
        fake.failures["/v1/balance"] = 5
        with pytest.raises(RateLimitError) as info:
            await make_async_client(max_retries=1).balance.get()
        assert info.value.retry_after == 2.0
        fake.network_failures["/v1/models"] = 5
        with pytest.raises(APIConnectionError):
            await c.models.list()
        fake.failures["/v1/webhook-endpoints/we_1/roll-secret"] = 1
        with pytest.raises(ServerError):
            await c.webhook_endpoints.roll_secret("we_1")

    run(main())
    assert sleeps[0] == 2.0


def test_uploads_async(make_async_client, fake, tmp_path):
    f = tmp_path / "face.png"
    f.write_bytes(b"\x89PNG")

    async def main():
        c = make_async_client()
        a = await c.uploads.create(content_type="audio/mpeg", size=10)
        b = await c.uploads.upload(f)
        return a, b

    a, b = run(main())
    assert a["id"] == b["id"] == "upload_1"
    assert fake.calls[1].body == {"filename": "face.png", "contentType": "image/png", "size": 4}
    put = fake.calls[2]
    assert fake.calls[0].body == {"contentType": "audio/mpeg", "size": 10}
    assert put.method == "PUT" and put.raw == b"\x89PNG" and "authorization" not in put.headers
    assert put.headers["content-type"] == "image/png" and put.headers["content-length"] == "4"


def test_jobs_list_await_and_async_for(make_async_client, fake):
    async def main():
        c = make_async_client()
        page = await c.jobs.list(limit=2, status="succeeded")
        all_ids = [j["id"] async for j in c.jobs.list(limit=2)]
        from_page = [j["id"] async for j in page]
        nxt = await page.next_page()
        return page, all_ids, from_page, nxt

    page, all_ids, from_page, nxt = run(main())
    assert isinstance(page, AsyncPage)
    assert [j["id"] for j in page.data] == ["job_1", "job_2"] and page.has_more and page["hasMore"]
    assert all_ids == from_page == [f"job_{i}" for i in range(1, 6)]
    assert [j["id"] for j in nxt.data] == ["job_3", "job_4"]
    assert fake.calls[2].query.get("starting_after") == "job_2"
    assert fake.calls[0].query == {"limit": "2", "status": "succeeded"}


def test_jobs_cancel_and_wait_async(make_async_client, fake, sleeps):
    seen = []

    async def on_update(job):
        seen.append(job["status"])

    async def main():
        c = make_async_client()
        cancelled = await c.jobs.cancel("job_queued")
        with pytest.raises(JobNotCancellableError) as info:
            await c.jobs.cancel("job_running")
        assert isinstance(info.value, ConflictError) and info.value.code == "job_not_cancellable"
        done = await c.jobs.wait(LIVE_ID, interval=3, on_update=on_update)
        with pytest.raises(WaitTimeoutError):
            await c.jobs.wait("job_slow", timeout=0)
        return cancelled, done

    cancelled, done = run(main())
    assert cancelled["status"] == "cancelled"
    assert done["status"] == "succeeded"
    assert seen == ["running", "running", "succeeded"]
    assert sleeps == [3, 3]


def test_endpoints_events_webhooks_async(make_async_client, fake):
    async def main():
        c = make_async_client()
        created = await c.webhook_endpoints.create(url="https://app.example/hook")
        listed = await c.webhook_endpoints.list()
        every = [e["id"] async for e in c.webhook_endpoints.list()]
        got = await c.webhook_endpoints.get("we_1")
        updated = await c.webhook_endpoints.update("we_1", disabled=True)
        deleted = await c.webhook_endpoints.delete("we_1")
        rolled = await c.webhook_endpoints.roll_secret("we_1")
        events = [e["id"] async for e in c.events.list(limit=2)]
        first = await c.events.list(limit=1)
        event = await c.events.get("evt_1")
        secret = await c.webhooks.secret()
        return created, listed, every, got, updated, deleted, rolled, events, first, event, secret

    created, listed, every, got, updated, deleted, rolled, events, first, event, secret = run(main())
    assert created["events"] == ["*"] and created["secret"] == "whsec_one" and "idempotency-key" not in fake.calls[0].headers
    assert listed["data"][0]["id"] == got["id"] == "we_1" and every == ["we_1"]
    assert updated["disabled"] is True
    assert deleted["deleted"] is True
    assert rolled["secret"] == "whsec_two"
    assert events == ["evt_1", "evt_2", "evt_3"]
    assert len(first.data) == 1 and first.has_more
    assert event["id"] == "evt_1"
    assert secret == "whsec_account"
