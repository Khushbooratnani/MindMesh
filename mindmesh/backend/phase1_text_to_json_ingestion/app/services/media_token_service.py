"""Cryptographic HMAC-SHA256 signed media URL service.

Enables React Native <Image>, Web <img>, HTML5 <audio>, and expo-audio players
to fetch authorized media over HTTP Range requests without exposing public endpoints
or bypassing live PostgreSQL ACL verification.
"""
import base64
import hashlib
import hmac
import json
import time
from typing import Optional
from urllib.parse import quote

from app.config import settings


def _signing_secret() -> bytes:
    raw = f"{settings.auth_secret_key}:{settings.locker_encryption_key or 'mindmesh-media-v1'}"
    return hashlib.sha256(raw.encode("utf-8")).digest()


def create_media_token(
    storage_key: str,
    user_id: str,
    locker_authorized: bool = False,
    ttl_seconds: int = 86400,
) -> str:
    """Create a URL-safe HMAC-SHA256 token bound to (user_id, storage_key, exp)."""
    clean_key = storage_key.replace("\\", "/").strip("/")
    payload = {
        "u": str(user_id),
        "k": clean_key,
        "l": bool(locker_authorized),
        "e": int(time.time()) + int(ttl_seconds),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def build_signed_media_url(
    storage_key: str,
    user_id: str,
    locker_authorized: bool = False,
    ttl_seconds: int = 86400,
) -> str:
    """Return relative API path with signed media token query parameter."""
    clean_key = storage_key.replace("\\", "/").strip("/")
    token = create_media_token(
        storage_key=clean_key,
        user_id=user_id,
        locker_authorized=locker_authorized,
        ttl_seconds=ttl_seconds,
    )
    return f"/api/v1/media/{quote(clean_key, safe='/')}?mtoken={quote(token, safe='')}"


def verify_media_token(
    token: str,
    requested_storage_key: str,
) -> Optional[tuple[str, bool]]:
    """Verify HMAC signature, expiration, and storage_key binding.

    Returns (user_id, locker_authorized) if valid, else None.
    """
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(
            _signing_secret(), payload_b64.encode("ascii"), hashlib.sha256
        ).digest()
        padded_sig = sig_b64 + "=" * (-len(sig_b64) % 4)
        provided_sig = base64.urlsafe_b64decode(padded_sig.encode("ascii"))
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None

        padded_payload = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded_payload.encode("ascii")).decode("utf-8"))

        exp = int(payload.get("e", 0))
        if exp < int(time.time()):
            return None

        user_id = payload.get("u")
        token_key = str(payload.get("k", "")).replace("\\", "/").strip("/")
        req_clean = requested_storage_key.replace("\\", "/").strip("/")
        req_stem = req_clean.rsplit("/", 1)[-1].split(".", 1)[0]
        tok_stem = token_key.rsplit("/", 1)[-1].split(".", 1)[0]

        if not user_id or not token_key:
            return None
        if token_key != req_clean and tok_stem != req_stem:
            return None

        return str(user_id), bool(payload.get("l", False))
    except Exception:
        return None
