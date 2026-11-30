from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest

import framera
from framera import WebhookVerificationError, webhooks

SECRET = "whsec_abc"
BODY = json.dumps({"id": "evt_1", "object": "event", "type": "job.succeeded", "createdAt": "x", "data": {"id": "job_1", "price": {"amount": 7.85, "currency": "usd"}}})


def header(t: int, body: str = BODY, secret: str = SECRET) -> str:
    return f"t={t},v1={hmac.new(secret.encode(), f'{t}.{body}'.encode(), hashlib.sha256).hexdigest()}"


def now() -> int:
    return int(time.time())


def test_good_signature_returns_the_event():
    event = framera.webhooks.verify(BODY, header(now()), SECRET)
    assert event["type"] == "job.succeeded"
    assert event["data"]["price"]["amount"] == 7.85


def test_bytes_body_and_default_tolerance():
    assert webhooks.verify(BODY.encode(), header(now() - 299), SECRET)["id"] == "evt_1"
    assert webhooks.verify(bytearray(BODY.encode()), header(now()), SECRET)["id"] == "evt_1"


def test_matches_the_server_algorithm_exactly():
    t = 1_764_450_000
    expected = hmac.new(SECRET.encode(), f"{t}.{BODY}".encode(), hashlib.sha256).hexdigest()
    assert webhooks.sign(BODY, SECRET, timestamp=t) == f"t={t},v1={expected}"


def test_sign_then_verify_round_trip():
    assert webhooks.verify(BODY, webhooks.sign(BODY, SECRET), SECRET)["id"] == "evt_1"


def test_the_last_v1_counts_like_on_the_server():
    t = now()
    old = header(t, secret="whsec_old").split("v1=")[1]
    good = header(t).split("v1=")[1]
    assert webhooks.verify(BODY, f"t={t},v1={old},v1={good}", SECRET)["id"] == "evt_1"
    with pytest.raises(WebhookVerificationError, match="does not match"):
        webhooks.verify(BODY, f"t={t},v1={good},v1={old}", SECRET)


def test_spaces_around_parts_are_ignored():
    t = now()
    good = header(t).split("v1=")[1]
    assert webhooks.verify(BODY, f" t={t} , v1={good} ", SECRET)["id"] == "evt_1"


def test_tampered_body_is_refused():
    with pytest.raises(WebhookVerificationError, match="does not match"):
        webhooks.verify(BODY + " ", header(now()), SECRET)


def test_wrong_secret_is_refused():
    with pytest.raises(WebhookVerificationError, match="does not match"):
        webhooks.verify(BODY, header(now()), "whsec_other")


def test_old_timestamp_is_refused_unless_tolerance_allows():
    old = header(now() - 1000)
    with pytest.raises(WebhookVerificationError, match="too old"):
        webhooks.verify(BODY, old, SECRET)
    assert webhooks.verify(BODY, old, SECRET, tolerance=2000)["id"] == "evt_1"
    with pytest.raises(WebhookVerificationError, match="too old"):
        webhooks.verify(BODY, header(now() + 1000), SECRET)


@pytest.mark.parametrize(
    "bad,match",
    [
        (None, "Missing"),
        ("", "Missing"),
        ("t=abc,v1=" + "a" * 64, "Malformed"),
        ("v1=" + "a" * 64, "Malformed"),
        ("t=1", "Malformed"),
        ("t=1,v1=", "Malformed"),
        ("t=1,v1=" + "a" * 64, "too old"),
    ],
)
def test_missing_or_malformed_headers(bad, match):
    with pytest.raises(WebhookVerificationError, match=match):
        webhooks.verify(BODY, bad, SECRET)


def test_bad_hex_never_matches():
    with pytest.raises(WebhookVerificationError, match="does not match"):
        webhooks.verify(BODY, f"t={now()},v1=zz", SECRET)
    good = header(now()).split("v1=")[1]
    with pytest.raises(WebhookVerificationError, match="does not match"):
        webhooks.verify(BODY, f"t={now()},v1={good[:-2]}", SECRET)


def test_timestamp_is_read_like_javascript_number():
    t = now()
    # A decimal timestamp is signed the way the server writes it ("{t}." with JS number text).
    ts = f"{t}.5"
    digest = hmac.new(SECRET.encode(), f"{ts}.{BODY}".encode(), hashlib.sha256).hexdigest()
    assert webhooks.verify(BODY, f"t={ts},v1={digest}", SECRET)["id"] == "evt_1"
    # "0001…" reads as the same number, so the signature is over the plain number.
    padded = header(t).replace(f"t={t}", f"t=000{t}")
    assert webhooks.verify(BODY, padded, SECRET)["id"] == "evt_1"


def test_signed_non_json_body_is_refused():
    with pytest.raises(WebhookVerificationError, match="not JSON"):
        webhooks.verify("not json", webhooks.sign("not json", SECRET), SECRET)


def test_error_is_a_value_error():
    assert issubclass(WebhookVerificationError, ValueError)
    assert framera.WebhookVerificationError is webhooks.WebhookVerificationError
