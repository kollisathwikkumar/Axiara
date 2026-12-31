"""HKDF domain-separated HMAC-signed immutable evidence manifests with key rotation (`kid`)."""

from __future__ import annotations

import hashlib
import hmac
from typing import TYPE_CHECKING, Any

from axiara.core.canonical import canonical_json_bytes
from axiara.core.crypto import derive_subkey

if TYPE_CHECKING:
    from axiara.config import Settings

_MANIFEST_PURPOSE = b"axiara-manifest-v1"


def sign_manifest(secret: str, manifest_body: dict[str, Any]) -> str:
    """Sign canonical manifest body with HKDF-derived HMAC-SHA256.

    NOTE: A signature proves byte consistency and signer identity — NOT that a real-world
    observation is true.
    """
    payload = canonical_json_bytes(manifest_body)
    key = derive_subkey(secret, _MANIFEST_PURPOSE)
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def verify_manifest(secret: str, manifest_body: dict[str, Any], signature: str) -> bool:
    expected = sign_manifest(secret, manifest_body)
    return hmac.compare_digest(expected, signature)


def sign_manifest_with_key(settings: Settings, manifest_body: dict[str, Any]) -> tuple[str | None, str | None]:
    """Sign with the active key in `settings.parse_signing_keyring()`, returning `(signature, key_id)`."""
    if not settings.enable_manifest_signing:
        return None, None
    ring = settings.parse_signing_keyring()
    kid = settings.signing_active_kid or next(iter(ring))
    if kid not in ring:
        kid = next(iter(ring))
    return sign_manifest(ring[kid], manifest_body), kid


def verify_manifest_with_keyring(
    keyring: dict[str, str],
    manifest_body: dict[str, Any],
    signature: str,
    *,
    key_id: str | None = None,
) -> bool:
    """Verify signature against `key_id` when present, or any active/retired key in `keyring`."""
    if not keyring or not signature:
        return False
    if key_id is not None:
        secret = keyring.get(key_id)
        if secret is None:
            return False
        return verify_manifest(secret, manifest_body, signature)
    return any(verify_manifest(secret, manifest_body, signature) for secret in keyring.values())
