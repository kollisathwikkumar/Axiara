"""Short-lived signed Worker -> FastAPI service assertions with key rotation, request binding, and replay protection.

Wire format: compact base64url `<header>.<payload>.<signature>`
- Header:  {"alg":"HS256","typ":"axiara+bridge","kid":"<key-id>"}
- Payload: {"iss","aud","sub","email"?,"name"?,"iat","exp","jti","m"?,"p"?,"w"?,"bh"?}
- Key:     HKDF-SHA256(secret, salt="axiara-hkdf-v1", info="axiara-service-assertion-v1")
- Max TTL: 120 seconds (5s clock skew tolerance)
- Replay:  PostgreSQL `bridge_nonces` table retained through `exp + skew + conservative margin`.
           Cleanup runs asynchronously in bounded batches via `purge_expired_nonces`.
           Fails closed in staging/production or when the shared DB store is unavailable.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import threading
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from axiara.config import Settings
from axiara.core.crypto import derive_subkey
from axiara.core.errors import AuthenticationError, AxiaraError
from axiara.core.types import Principal

logger = logging.getLogger("axiara.auth.bridge")

ASSERTION_PURPOSE = b"axiara-service-assertion-v1"
ASSERTION_TYP = "axiara+bridge"
MAX_ASSERTION_TTL_SECONDS = 120
MAX_CLOCK_SKEW_SECONDS = 5
NONCE_RETENTION_MARGIN_SECONDS = 30


def nonce_retention_deadline(exp_ts: int) -> int:
    """Retain nonce strictly past exp + allowed clock skew + conservative safety margin."""
    return int(exp_ts) + MAX_CLOCK_SKEW_SECONDS + NONCE_RETENTION_MARGIN_SECONDS


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


class ReplayCache:
    """Thread-safe bounded in-memory nonce replay cache (unit tests / dev ONLY).

    Never evicts live entries; fails closed if full. Retains entries through
    `exp + MAX_CLOCK_SKEW_SECONDS + NONCE_RETENTION_MARGIN_SECONDS`.
    """

    def __init__(self, max_entries: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._seen: dict[str, int] = {}
        self._max_entries = max(1, max_entries)

    def check_and_record(self, jti: str, expires_at: int, now: int) -> bool:
        """Return True if nonce is fresh and recorded; False if replayed or cache is full."""
        retain_until = nonce_retention_deadline(expires_at)
        with self._lock:
            expired = [k for k, deadline in self._seen.items() if deadline < now]
            for k in expired:
                self._seen.pop(k, None)
            if jti in self._seen:
                return False
            if len(self._seen) >= self._max_entries:
                # Fail closed: NEVER evict live nonce entries!
                return False
            self._seen[jti] = retain_until
            return True

    def clear(self) -> None:
        with self._lock:
            self._seen.clear()


_DEFAULT_REPLAY_CACHE = ReplayCache()


def record_nonce_db(db: Session, jti: str, expires_at: int) -> bool:
    """Atomically record nonce in PostgreSQL `bridge_nonces`; return False on replay.

    Stores `expires_at + MAX_CLOCK_SKEW_SECONDS + NONCE_RETENTION_MARGIN_SECONDS` so
    cleanup can never delete a nonce that could still be accepted within clock skew.
    Raises 503 AxiaraError (fail closed) if the durable store is unavailable.
    """
    retain_dt = datetime.fromtimestamp(nonce_retention_deadline(expires_at), tz=UTC)
    try:
        res = db.execute(
            text(
                "INSERT INTO bridge_nonces (jti, expires_at) VALUES (:jti, :exp) "
                "ON CONFLICT (jti) DO NOTHING"
            ),
            {"jti": jti, "exp": retain_dt},
        )
    except SQLAlchemyError as exc:
        logger.error("Nonce replay store failure error_type=%s", type(exc).__name__)
        raise AxiaraError(
            "ASSERTION_REPLAY_STORE_UNAVAILABLE",
            "Replay protection store is temporarily unavailable",
            status_code=503,
        ) from exc
    return (getattr(res, "rowcount", 0) or 0) == 1


def purge_expired_nonces(db: Session, *, batch_size: int = 500) -> int:
    """Delete at most `batch_size` nonces whose retention deadline has already passed."""
    bounded = max(1, min(int(batch_size), 5000))
    now_dt = datetime.now(UTC)
    res = db.execute(
        text(
            "DELETE FROM bridge_nonces "
            "WHERE ctid IN ("
            "  SELECT ctid FROM bridge_nonces WHERE expires_at < :now LIMIT :batch"
            ")"
        ),
        {"now": now_dt, "batch": bounded},
    )
    return int(getattr(res, "rowcount", 0) or 0)


def mint_service_assertion(
    *,
    secret: str,
    kid: str,
    issuer: str,
    audience: str,
    user_id: str,
    email: str | None = None,
    display_name: str | None = None,
    jti: str,
    ttl_seconds: int = 60,
    now_ts: int | None = None,
    method: str | None = None,
    path: str | None = None,
    workspace_id: str | None = None,
    body_sha256: str | None = None,
    auth_time: int | None = None,
) -> str:
    """Mint a signed compact Worker->API service assertion (used in tests and tooling).

    `auth_time` is the genuine user password/OAuth authentication timestamp and is
    NEVER defaulted to `iat` (assertion issuance time).
    """
    now = int(time.time()) if now_ts is None else now_ts
    bounded_ttl = min(max(int(ttl_seconds), 1), MAX_ASSERTION_TTL_SECONDS)
    header = {"alg": "HS256", "typ": ASSERTION_TYP, "kid": kid}
    payload: dict[str, Any] = {
        "iss": issuer,
        "aud": audience,
        "sub": user_id,
        "iat": now,
        "exp": now + bounded_ttl,
        "jti": jti,
    }
    if email:
        payload["email"] = email
    if display_name:
        payload["name"] = display_name
    if auth_time is not None:
        payload["auth_time"] = int(auth_time)
    if method is not None:
        payload["m"] = method.upper()
    if path is not None:
        payload["p"] = path
    if workspace_id is not None:
        payload["w"] = workspace_id.strip().lower()
    if body_sha256 is not None:
        payload["bh"] = body_sha256.lower()
    h_enc = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p_enc = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{h_enc}.{p_enc}".encode("ascii")
    subkey = derive_subkey(secret, ASSERTION_PURPOSE)
    sig = hmac.new(subkey, signing_input, hashlib.sha256).digest()
    return f"{h_enc}.{p_enc}.{_b64url_encode(sig)}"


def _verify_request_binding(
    claims: dict[str, Any],
    *,
    require_binding: bool,
    expected_method: str | None,
    expected_path: str | None,
    expected_workspace_id: str | None,
    expected_body_sha256: str | None,
) -> None:
    if require_binding:
        for field_name in ("m", "p", "w", "bh"):
            if field_name not in claims or not isinstance(claims[field_name], str):
                raise AuthenticationError(
                    "ASSERTION_BINDING_MISSING",
                    f"Service assertion missing required request-binding claim '{field_name}'",
                )
    if (
        expected_method is not None
        and "m" in claims
        and (not isinstance(claims["m"], str) or claims["m"].upper() != expected_method.upper())
    ):
        raise AuthenticationError("ASSERTION_METHOD_MISMATCH", "Service assertion HTTP method mismatch")
    if (
        expected_path is not None
        and "p" in claims
        and (not isinstance(claims["p"], str) or claims["p"] != expected_path)
    ):
        raise AuthenticationError("ASSERTION_PATH_MISMATCH", "Service assertion request path mismatch")
    if expected_workspace_id is not None and "w" in claims:
        exp_ws = expected_workspace_id.strip().lower()
        if not isinstance(claims["w"], str) or claims["w"].strip().lower() != exp_ws:
            raise AuthenticationError("ASSERTION_WORKSPACE_MISMATCH", "Service assertion workspace mismatch")
    if expected_body_sha256 is not None and "bh" in claims:
        claim_bh = claims["bh"]
        if not isinstance(claim_bh, str) or not hmac.compare_digest(
            claim_bh.lower().encode("ascii"),
            expected_body_sha256.lower().encode("ascii"),
        ):
            raise AuthenticationError("ASSERTION_BODY_DIGEST_MISMATCH", "Service assertion body digest mismatch")


def verify_service_assertion(
    token: str,
    settings: Settings,
    *,
    db: Session | None = None,
    replay_cache: ReplayCache | None = None,
    now_ts: int | None = None,
    expected_method: str | None = None,
    expected_path: str | None = None,
    expected_workspace_id: str | None = None,
    expected_body_sha256: str | None = None,
    require_request_binding: bool | None = None,
    allow_memory_replay: bool = True,
) -> Principal:
    """Verify signed service assertion, key rotation ring, TTL, binding, and nonce replay."""
    if not token or len(token) > 4096:
        raise AuthenticationError("ASSERTION_INVALID", "Malformed service assertion")
    keyring = settings.parse_bridge_keyring()
    if not keyring:
        raise AuthenticationError("BRIDGE_AUTH_DISABLED", "Service assertion authentication is not configured")

    parts = token.split(".")
    if len(parts) != 3:
        raise AuthenticationError("ASSERTION_INVALID", "Malformed service assertion format")
    h_enc, p_enc, s_enc = parts

    try:
        header = json.loads(_b64url_decode(h_enc).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("ASSERTION_INVALID", "Malformed service assertion header") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256" or header.get("typ") != ASSERTION_TYP:
        raise AuthenticationError("ASSERTION_INVALID_HEADER", "Unsupported service assertion header")
    kid = header.get("kid")
    if not isinstance(kid, str) or kid not in keyring:
        raise AuthenticationError("ASSERTION_UNKNOWN_KID", "Unknown service assertion signing key ID")

    signing_input = f"{h_enc}.{p_enc}".encode("ascii")
    subkey = derive_subkey(keyring[kid], ASSERTION_PURPOSE)
    expected_sig = _b64url_encode(hmac.new(subkey, signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(s_enc, expected_sig):
        raise AuthenticationError("ASSERTION_SIGNATURE_INVALID", "Invalid service assertion signature")

    try:
        claims = json.loads(_b64url_decode(p_enc).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("ASSERTION_INVALID", "Malformed service assertion payload") from exc

    if not isinstance(claims, dict):
        raise AuthenticationError("ASSERTION_INVALID", "Service assertion payload must be an object")

    now = int(time.time()) if now_ts is None else now_ts
    if claims.get("iss") != settings.bridge_issuer:
        raise AuthenticationError("ASSERTION_ISSUER_MISMATCH", "Service assertion issuer mismatch")
    if claims.get("aud") != settings.bridge_audience:
        raise AuthenticationError("ASSERTION_AUDIENCE_MISMATCH", "Service assertion audience mismatch")

    iat = claims.get("iat")
    exp = claims.get("exp")
    if not isinstance(iat, int) or not isinstance(exp, int):
        raise AuthenticationError("ASSERTION_TIME_INVALID", "Service assertion missing integer iat/exp")
    if exp < now - MAX_CLOCK_SKEW_SECONDS:
        raise AuthenticationError("ASSERTION_EXPIRED", "Service assertion expired")
    if iat > now + MAX_CLOCK_SKEW_SECONDS:
        raise AuthenticationError("ASSERTION_NOT_YET_VALID", "Service assertion issued in the future")
    if exp <= iat or (exp - iat) > MAX_ASSERTION_TTL_SECONDS:
        raise AuthenticationError("ASSERTION_TTL_INVALID", "Service assertion TTL exceeds maximum bound")

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip() or len(sub) > 256:
        raise AuthenticationError("ASSERTION_SUB_INVALID", "Service assertion subject is invalid")

    jti = claims.get("jti")
    if not isinstance(jti, str) or not (16 <= len(jti.strip()) <= 128):
        raise AuthenticationError("ASSERTION_NONCE_INVALID", "Service assertion nonce (jti) is invalid")
    clean_jti = jti.strip()

    enforce_binding = (
        require_request_binding
        if require_request_binding is not None
        else (settings.env in ("staging", "production") and settings.bridge_require_request_binding)
    )
    _verify_request_binding(
        claims,
        require_binding=enforce_binding,
        expected_method=expected_method,
        expected_path=expected_path,
        expected_workspace_id=expected_workspace_id,
        expected_body_sha256=expected_body_sha256,
    )

    if db is not None:
        fresh = record_nonce_db(db, clean_jti, exp)
    else:
        if settings.env in ("staging", "production") or not allow_memory_replay:
            raise AxiaraError(
                "ASSERTION_REPLAY_STORE_REQUIRED",
                "Shared durable replay store is required in this environment",
                status_code=503,
            )
        cache = replay_cache if replay_cache is not None else _DEFAULT_REPLAY_CACHE
        fresh = cache.check_and_record(clean_jti, exp, now)
    if not fresh:
        raise AuthenticationError("ASSERTION_REPLAYED", "Service assertion nonce was already used")

    # Genuine user authentication timestamp — NEVER fall back to assertion `iat`!
    auth_time_dt: datetime | None = None
    if "auth_time" in claims and claims["auth_time"] is not None:
        raw_at = claims["auth_time"]
        if isinstance(raw_at, bool) or not isinstance(raw_at, int) or raw_at <= 0 or raw_at > now + MAX_CLOCK_SKEW_SECONDS:
            raise AuthenticationError("ASSERTION_AUTH_TIME_INVALID", "Service assertion auth_time claim is invalid")
        auth_time_dt = datetime.fromtimestamp(raw_at, tz=UTC)

    return Principal(
        user_id=sub.strip(),
        email=claims.get("email") if isinstance(claims.get("email"), str) else None,
        display_name=claims.get("name") if isinstance(claims.get("name"), str) else None,
        auth_method="service_assertion",
        issued_at=datetime.fromtimestamp(iat, tz=UTC),
        auth_time=auth_time_dt,
    )
