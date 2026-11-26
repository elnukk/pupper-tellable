"""Consent tokens: proof that Grandma said yes to ONE action on ONE thing, just now.

A token is minted only by the consent listener (consent.py), from her own words
as transcribed after Pupper asked. It never passes through Gemini: the robot
keeps it and attaches it to the matching tool call itself. So Gemini claiming
"she agreed" has no effect at all.

    token = base64url(json payload) + "." + hex HMAC-SHA256(secret, that base64)
    payload = {scope, target, iat, exp, nonce, single_use}

verify() is pure (no I/O): it checks the signature, scope, target, expiry and
that the nonce hasn't been used. The caller records the nonce as used once the
action is allowed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass

TTL_S = 120.0


@dataclass(frozen=True)
class Token:
    scope: str
    target: str
    iat: float
    exp: float
    nonce: str
    single_use: bool = True


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def mint(secret: bytes, scope: str, target: str, now: float, ttl_s: float = TTL_S, nonce: str | None = None) -> str:
    payload = {"scope": scope, "target": target, "iat": now, "exp": now + ttl_s,
               "nonce": nonce or secrets.token_hex(12), "single_use": True}
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    sig = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify(secret: bytes, token: str, scope: str, target: str, now: float, used_nonces) -> tuple[str, Token | None]:
    """(reason_code, token). reason_code is "OK" or why the token doesn't count."""
    try:
        body, sig = token.rsplit(".", 1)
    except (AttributeError, ValueError):
        return "TOKEN_BAD_SIGNATURE", None
    good = hmac.new(secret, body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, sig):
        return "TOKEN_BAD_SIGNATURE", None
    try:
        t = Token(**json.loads(_unb64(body)))
    except (ValueError, TypeError):
        return "TOKEN_BAD_SIGNATURE", None
    if t.scope != scope:
        return "TOKEN_WRONG_SCOPE", t
    if t.target != target:
        return "TOKEN_WRONG_TARGET", t
    if not (t.iat - 5 <= now <= t.exp):  # small allowance for clock jitter before iat
        return "TOKEN_EXPIRED", t
    if t.single_use and t.nonce in used_nonces:
        return "TOKEN_REUSED", t
    return "OK", t
