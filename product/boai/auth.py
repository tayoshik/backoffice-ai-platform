"""Ephemeral HMAC tokens strictly for loopback-only synthetic development.

DO NOT use these local actor tokens for Entra, production or a public network.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from .core import AppError, strict_json

ISSUER = "boai-local-synthetic-only"
AUDIENCE = "boai-local-api"


def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(s):
    if not isinstance(s, str) or len(s) > 2048 or not all(c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_' for c in s):
        raise ValueError("bad base64url")
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def _check_key(key):
    if not isinstance(key, str) or len(key.encode('utf-8')) < 32:
        raise ValueError("BOAI_DEV_SECRET must be at least 32 UTF-8 bytes")
    return key.encode("utf-8")


def mint(actor_id, key, *, now=None, ttl=1800):
    now = int(time.time() if now is None else now)
    payload = {"iss": ISSUER, "aud": AUDIENCE, "sub": actor_id,
               "iat": now, "exp": now + ttl, "nonce": secrets.token_hex(12),
               "identity_provenance": "SYNTHETIC_LOCAL_ONLY"}
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    mac = _b64(hmac.new(_check_key(key), body.encode("ascii"), hashlib.sha256).digest())
    return body + "." + mac


def verify(token, key, *, now=None):
    try:
        body, mac = token.split(".")
        signature = hmac.new(_check_key(key), body.encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(signature, _unb64(mac)):
            raise ValueError("bad MAC")
        p = strict_json(_unb64(body))
        now = int(time.time() if now is None else now)
        if (set(p) != {"iss", "aud", "sub", "iat", "exp", "nonce", "identity_provenance"}
                or p["iss"] != ISSUER or p["aud"] != AUDIENCE
                or p["identity_provenance"] != "SYNTHETIC_LOCAL_ONLY"
                or not isinstance(p["sub"], str)
                or type(p["iat"]) is not int or type(p["exp"]) is not int
                or p["iat"] > now + 30 or p["exp"] <= now
                or p["exp"] - p["iat"] > 3600 or not isinstance(p["nonce"], str)):
            raise ValueError("bad claims")
        return p["sub"]
    except (ValueError, TypeError, KeyError, UnicodeError, AttributeError):
        raise AppError(401, "UNAUTHORIZED") from None


def csrf_for(token, key):
    return _b64(hmac.new(_check_key(key), ("csrf:" + token).encode("utf-8"), hashlib.sha256).digest())
