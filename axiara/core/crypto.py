"""Domain-separated HKDF key derivation for Axiara HMAC signing purposes."""

from __future__ import annotations

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def derive_subkey(master_secret: str, purpose: bytes) -> bytes:
    """Derive a 32-byte purpose-specific subkey via HKDF-SHA256."""
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"axiara-hkdf-v1",
        info=purpose,
    ).derive(master_secret.encode("utf-8"))
