"""Webhook signatures.

Every delivery carries ``Framera-Signature: t=<unix seconds>,v1=<hex>`` where
``v1 = hex(HMAC_SHA256(secret, f"{t}.{raw_body}"))``. Verify against the raw body, exactly as
received, before you trust it::

    import framera

    event = framera.webhooks.verify(request.body, request.headers["Framera-Signature"], secret)

``verify`` is the server's own check (``verifySignature`` in the API's developer/webhooks.ts),
step for step: the header is split on commas into ``key=value`` parts (the last ``t`` and the last
``v1`` count), ``t`` is read as a number, a timestamp more than ``tolerance`` seconds from now is
refused, and the HMAC of ``"{t}.{body}"`` must equal ``v1``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import time
from typing import Dict, Optional, Union, cast

from ._errors import WebhookVerificationError
from .types import Event

__all__ = ["verify", "sign", "WebhookVerificationError", "SIGNATURE_HEADER"]

SIGNATURE_HEADER = "Framera-Signature"

_DECIMAL = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_RADIX = {"0x": 16, "0o": 8, "0b": 2}
_HEX = set("0123456789abcdefABCDEF")


def _js_number(raw: Optional[str]) -> float:
    """``Number(raw)`` as JavaScript reads it (NaN when it is not a number)."""
    if raw is None:
        return math.nan
    text = raw.strip()
    if text == "":
        return 0.0
    if _DECIMAL.match(text):
        return float(text)
    prefix = text[:2].lower()
    if prefix in _RADIX:
        try:
            return float(int(text[2:], _RADIX[prefix])) if text[2:].isalnum() else math.nan
        except ValueError:
            return math.nan
    if text in ("Infinity", "+Infinity"):
        return math.inf
    if text == "-Infinity":
        return -math.inf
    return math.nan


def _js_number_text(value: float) -> str:
    """``String(value)`` for the timestamps a signature can carry."""
    if value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    return repr(value)


def _hex_bytes(text: str) -> bytes:
    """``Buffer.from(text, "hex")``: whole byte pairs, up to the first one that is not hex."""
    out = bytearray()
    for i in range(0, len(text) - 1, 2):
        pair = text[i : i + 2]
        if pair[0] not in _HEX or pair[1] not in _HEX:
            break
        out.append(int(pair, 16))
    return bytes(out)


def _digest(secret: str, timestamp: str, body: bytes) -> bytes:
    return hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode("utf-8") + body, hashlib.sha256).digest()


def sign(body: Union[str, bytes], secret: str, timestamp: Optional[int] = None) -> str:
    """Builds a Framera-Signature header value, e.g. to test your own webhook handler."""
    raw = body.encode("utf-8") if isinstance(body, str) else body
    ts = int(time.time()) if timestamp is None else int(timestamp)
    return f"t={ts},v1={_digest(secret, str(ts), raw).hex()}"


def verify(
    body: Union[str, bytes, bytearray],
    header: Optional[str],
    secret: str,
    tolerance: int = 300,
) -> Event:
    """Checks the signature and returns the event.

    Raises :class:`WebhookVerificationError` when the header is missing or malformed, the
    timestamp is more than ``tolerance`` seconds away, or the ``v1`` signature does not match.
    """
    if not header:
        raise WebhookVerificationError("Missing Framera-Signature header")
    raw = body.encode("utf-8") if isinstance(body, str) else bytes(body)

    parts: Dict[str, Optional[str]] = {}
    for part in header.split(","):
        pieces = part.strip().split("=")
        parts[pieces[0]] = pieces[1] if len(pieces) > 1 else None
    t = _js_number(parts.get("t"))
    given = parts.get("v1")
    if not math.isfinite(t) or not given:
        raise WebhookVerificationError("Malformed Framera-Signature header")
    if abs(time.time() - t) > tolerance:
        raise WebhookVerificationError("Webhook timestamp is too old")

    expected = _digest(secret, _js_number_text(t), raw)
    if not hmac.compare_digest(expected, _hex_bytes(given)):
        raise WebhookVerificationError("Webhook signature does not match")
    try:
        return cast(Event, json.loads(raw.decode("utf-8")))
    except (ValueError, UnicodeDecodeError) as exc:
        raise WebhookVerificationError("Webhook body is not JSON") from exc
