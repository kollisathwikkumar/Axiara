"""HKDF domain-separated HMAC-signed immutable evidence manifests for Axiara Trace."""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

from axiara.core.canonical import canonical_json_bytes
from axiara.core.crypto import derive_subkey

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
