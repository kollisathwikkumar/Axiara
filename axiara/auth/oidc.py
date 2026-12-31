"""OIDC / JWT verification with strict issuer, audience, algorithm, and expiration checks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import jwt
from jwt import PyJWKClient

from axiara.config import Settings
from axiara.core.errors import AuthenticationError
from axiara.core.types import Principal

_ALLOWED_OIDC_ALGS = ("RS256", "RS384", "ES256", "ES384")


@lru_cache(maxsize=8)
def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=300, timeout=10)


def mint_dev_token(
    *,
    settings: Settings,
    user_id: str,
    email: str | None = None,
    display_name: str | None = None,
    ttl_minutes: int = 60,
    auth_time: int | None = None,
) -> str:
    """Mint an HS256 token strictly for non-production development and tests."""
    if settings.env in ("staging", "production") or not settings.enable_dev_auth or settings.oidc_jwks_url:
        raise AuthenticationError("DEV_AUTH_DISABLED", "Dev token minting is disabled")
    bounded_ttl = min(max(ttl_minutes, 1), 480)
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": user_id,
        "iss": settings.oidc_issuer,
        "aud": settings.oidc_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=bounded_ttl)).timestamp()),
        "auth_time": int(now.timestamp()) if auth_time is None else int(auth_time),
    }
    if email:
        payload["email"] = email
    if display_name:
        payload["name"] = display_name
    return jwt.encode(payload, settings.dev_jwt_secret, algorithm="HS256")


def verify_bearer_token(token: str, settings: Settings) -> Principal:
    """Verify JWT via OIDC JWKS (asymmetric) or dev HS256 (only when OIDC JWKS is unset and dev auth enabled)."""
    if not token or len(token) > 8192:
        raise AuthenticationError("INVALID_TOKEN", "Invalid bearer token")

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise AuthenticationError("INVALID_TOKEN", "Malformed JWT header") from exc

    alg = header.get("alg")
    if alg == "none" or not isinstance(alg, str):
        raise AuthenticationError("INVALID_TOKEN_ALG", "Disallowed token algorithm")

    if settings.oidc_jwks_url:
        if alg not in _ALLOWED_OIDC_ALGS:
            raise AuthenticationError("INVALID_TOKEN_ALG", "Unsupported or disallowed token algorithm")
        try:
            signing_key = _get_jwks_client(settings.oidc_jwks_url).get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=list(_ALLOWED_OIDC_ALGS),
                audience=settings.oidc_audience,
                issuer=settings.oidc_issuer,
                options={"require": ["sub", "exp", "iat", "iss", "aud"]},
            )
            auth_method = "oidc_jwks"
        except jwt.PyJWTError as exc:
            raise AuthenticationError("TOKEN_VERIFICATION_FAILED", "OIDC token verification failed") from exc
    elif settings.env not in ("staging", "production") and settings.enable_dev_auth and alg == "HS256":
        try:
            claims = jwt.decode(
                token,
                settings.dev_jwt_secret,
                algorithms=["HS256"],
                audience=settings.oidc_audience,
                issuer=settings.oidc_issuer,
                options={"require": ["sub", "exp", "iat", "iss", "aud"]},
            )
            auth_method = "dev_jwt"
        except jwt.PyJWTError as exc:
            raise AuthenticationError("TOKEN_VERIFICATION_FAILED", "Token verification failed") from exc
    else:
        raise AuthenticationError("INVALID_TOKEN_ALG", "Unsupported or disallowed token algorithm")

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise AuthenticationError("INVALID_TOKEN_SUB", "Token subject is missing")

    iat_val = claims.get("iat")
    issued_at = datetime.fromtimestamp(int(iat_val), tz=UTC) if isinstance(iat_val, (int, float)) and not isinstance(iat_val, bool) else None
    raw_auth_time = claims.get("auth_time")
    auth_time_dt: datetime | None = None
    if isinstance(raw_auth_time, (int, float)) and not isinstance(raw_auth_time, bool):
        at_ts = int(raw_auth_time)
        if at_ts <= 0 or at_ts > int(datetime.now(UTC).timestamp()) + 5:
            raise AuthenticationError("INVALID_AUTH_TIME", "Token auth_time claim is invalid")
        auth_time_dt = datetime.fromtimestamp(at_ts, tz=UTC)
    return Principal(
        user_id=sub.strip(),
        email=claims.get("email") if isinstance(claims.get("email"), str) else None,
        display_name=claims.get("name") if isinstance(claims.get("name"), str) else None,
        auth_method=auth_method,  # type: ignore[arg-type]
        issued_at=issued_at,
        auth_time=auth_time_dt,
    )
