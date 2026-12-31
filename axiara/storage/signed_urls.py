"""Short-lived HMAC signed download tokens bound to tenant, artifact, hash, and optional principal."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from uuid import UUID

from axiara.core.crypto import derive_subkey
from axiara.core.errors import AuthorizationError

_TOKEN_PURPOSE = b"axiara-download-token-v1"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_signed_download_token(
    *,
    secret: str,
    tenant_id: UUID,
    artifact_id: UUID,
    content_hash: str,
    subject_user_id: str | None = None,
    ttl_seconds: int = 300,
    key_id: str = "v1",
) -> tuple[str, int]:
    """Create a short-lived HKDF-derived HMAC-SHA256 download token."""
    expires_at = int(time.time()) + min(max(ttl_seconds, 1), 900)
    payload: dict[str, object] = {
        "kid": key_id,
        "tid": str(tenant_id),
        "aid": str(artifact_id),
        "sha": content_hash,
        "exp": expires_at,
    }
    if subject_user_id is not None:
        payload["sub"] = subject_user_id
    encoded_payload = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    key = derive_subkey(secret, _TOKEN_PURPOSE)
    sig = hmac.new(key, encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded_payload}.{_b64url_encode(sig)}", expires_at


def verify_signed_download_token(
    *,
    secret: str,
    token: str,
    expected_tenant_id: UUID,
    expected_artifact_id: UUID,
    expected_user_id: str | None = None,
    keyring: dict[str, str] | None = None,
) -> str:
    """Verify signature (with optional keyring rotation), expiration, tenant, artifact, and optional subject binding."""
    parts = token.split(".")
    if len(parts) != 2:
        raise AuthorizationError("INVALID_DOWNLOAD_TOKEN", "Malformed download token")
    encoded_payload, encoded_sig = parts
    try:
        payload = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
    except Exception as exc:
        raise AuthorizationError("INVALID_DOWNLOAD_TOKEN", "Corrupted download token payload") from exc
    if not isinstance(payload, dict):
        raise AuthorizationError("INVALID_DOWNLOAD_TOKEN", "Corrupted download token payload")

    tok_kid = payload.get("kid")
    verify_secret = secret
    if keyring is not None:
        if isinstance(tok_kid, str) and tok_kid in keyring:
            verify_secret = keyring[tok_kid]
        elif tok_kid is not None:
            raise AuthorizationError("INVALID_DOWNLOAD_TOKEN", "Unknown download token key ID")

    key = derive_subkey(verify_secret, _TOKEN_PURPOSE)
    expected_sig = _b64url_encode(
        hmac.new(key, encoded_payload.encode("ascii"), hashlib.sha256).digest()
    )
    if not hmac.compare_digest(encoded_sig, expected_sig):
        raise AuthorizationError("INVALID_DOWNLOAD_TOKEN", "Invalid download token signature")

    if int(payload.get("exp", 0)) < int(time.time()):
        raise AuthorizationError("DOWNLOAD_TOKEN_EXPIRED", "Download token expired")
    if payload.get("tid") != str(expected_tenant_id):
        raise AuthorizationError("DOWNLOAD_TOKEN_SCOPE_MISMATCH", "Download token tenant mismatch")
    if payload.get("aid") != str(expected_artifact_id):
        raise AuthorizationError("DOWNLOAD_TOKEN_SCOPE_MISMATCH", "Download token artifact mismatch")
    tok_sub = payload.get("sub")
    if tok_sub is not None and expected_user_id is not None and tok_sub != expected_user_id:
        raise AuthorizationError("DOWNLOAD_TOKEN_SCOPE_MISMATCH", "Download token subject mismatch")
    sha = payload.get("sha")
    if not isinstance(sha, str) or len(sha) != 64:
        raise AuthorizationError("INVALID_DOWNLOAD_TOKEN", "Invalid download token hash binding")
    return sha
