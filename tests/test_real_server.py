"""End to end over a real socket: a tiny http.server in a thread plays the API."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterator, List

import pytest

from framera import AsyncFramera, Framera, InsufficientBalanceError

KEY = "fr_live_socket"


class State:
    requests: List[Dict[str, Any]] = []
    polls = 0
    flaky = 0


def make_handler(base: List[str]):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep test output quiet
            pass

        def _send(self, status: int, obj: Any = None, headers: Dict[str, str] = {}) -> None:
            data = json.dumps(obj).encode() if obj is not None else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _handle(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            State.requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "raw": raw})
            if self.command == "PUT" and self.path.startswith("/storage/"):
                return self._send(200)
            if self.headers.get("Authorization") != f"Bearer {KEY}":
                return self._send(401, {"error": {"code": "unauthorized", "message": "Bad key", "details": None}})
            job = {"id": "3f6c2a8e-1b7d-4c9e-9a2f-5d4e8b7c6a10", "object": "job", "type": "video", "model": "odyssey-1-ultra", "price": {"amount": 7.85, "currency": "usd"}, "outputs": [], "error": None, "metadata": {}, "createdAt": "x", "completedAt": None}
            if self.path == "/v1/videos":
                if State.flaky > 0:
                    State.flaky -= 1
                    return self._send(429, {"error": {"code": "rate_limited", "message": "slow", "details": None}}, {"Retry-After": "0"})
                body = json.loads(raw)
                if body["prompt"] == "broke":
                    return self._send(402, {"error": {"code": "insufficient_balance", "message": "Top up", "details": {"required": 7.85, "available": 5, "currency": "usd"}}})
                return self._send(201, {**job, "status": "queued"})
            if self.path == f"/v1/jobs/{job['id']}":
                State.polls += 1
                return self._send(200, {**job, "status": "succeeded" if State.polls >= 2 else "running"})
            if self.path == "/v1/uploads":
                body = json.loads(raw)
                return self._send(201, {"id": "upload_s", "object": "upload", "uploadUrl": f"{base[0]}/storage/upload_s?sig=1", "expiresAt": "soon", "contentType": body["contentType"], "size": body["size"]})
            return self._send(404, {"error": {"code": "not_found", "message": "nope", "details": None}})

        do_GET = do_POST = do_PUT = do_DELETE = _handle

    return Handler


@pytest.fixture
def server() -> Iterator[str]:
    base: List[str] = []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(base))
    base.append(f"http://127.0.0.1:{httpd.server_address[1]}")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    State.requests, State.polls, State.flaky = [], 0, 0
    yield base[0]
    httpd.shutdown()
    httpd.server_close()


def test_sync_client_over_a_real_socket(server, sleeps):
    State.flaky = 1
    with Framera(api_key=KEY, base_url=server) as client:
        job = client.videos.create(prompt="p", duration_seconds=5)
        done = client.jobs.wait(job["id"], interval=1)
        up = client.uploads.upload(b"bytes", filename="a.png")
        with pytest.raises(InsufficientBalanceError):
            client.videos.create(prompt="broke", duration_seconds=5)
    assert done["status"] == "succeeded"
    assert up["id"] == "upload_s"
    posts = [r for r in State.requests if r["path"] == "/v1/videos"]
    assert posts[0]["headers"]["Idempotency-Key"] == posts[1]["headers"]["Idempotency-Key"]
    put = next(r for r in State.requests if r["method"] == "PUT")
    assert put["raw"] == b"bytes" and "Authorization" not in put["headers"]
    assert put["headers"]["Content-Type"] == "image/png" and put["headers"]["Content-Length"] == "5"


def test_async_client_over_a_real_socket(server, sleeps):
    async def main():
        async with AsyncFramera(api_key=KEY, base_url=server) as client:
            job = await client.videos.create(prompt="p", duration_seconds=5)
            return await client.jobs.wait(job["id"], interval=1)

    assert asyncio.run(main())["status"] == "succeeded"
