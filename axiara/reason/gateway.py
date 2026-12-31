"""Dedicated Provider Egress Gateway for Axiara Reason.

The gateway is the ONLY component allowed to send requests to DeepSeek.
It reconstructs the outbound payload strictly from ApprovedEgressEnvelope,
re-runs Axiara Shield scanning, checks size limits, and rejects any non-conforming payload.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from collections import deque
from typing import Protocol, TypeVar
from uuid import uuid4

import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from axiara.config import Settings
from axiara.core.canonical import canonical_json_bytes, sha256_canonical
from axiara.core.crypto import derive_subkey
from axiara.core.errors import AuthorizationError, AxiaraError, PolicyDeniedError, RateLimitError
from axiara.db.session import session_scope
from axiara.reason.deepseek import ChatReplyResult, DeepSeekAdapter, ModelCallResult
from axiara.reason.gateway_config import GatewaySettings
from axiara.shield.classifier import scan_structure
from axiara.shield.projection import ApprovedEgressEnvelope, PublicChatEnvelope

logger = logging.getLogger("axiara.reason.gateway")

T = TypeVar("T", bound=BaseModel)

MAX_OUTBOUND_ENVELOPE_BYTES = 16_384
_CLEARANCE_PURPOSE = b"axiara-shield-clearance-v1"


def issue_shield_clearance_token(
    *,
    secret: str,
    policy_version: int,
    classification: str,
    payload_sha256: str,
    ttl_seconds: int = 60,
) -> str:
    body = json.dumps(
        {
            "pv": policy_version,
            "cls": classification,
            "sha": payload_sha256,
            "exp": int(time.time()) + min(max(ttl_seconds, 1), 120),
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    key = derive_subkey(secret, _CLEARANCE_PURPOSE)
    sig = hmac.new(key, body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{sig}.{body}"


def verify_shield_clearance_token(
    *,
    secret: str,
    token: str,
    expected_policy_version: int,
    expected_payload_sha256: str,
) -> None:
    parts = token.split(".", 1)
    if len(parts) != 2:
        raise PolicyDeniedError("GATEWAY_CLEARANCE_INVALID", "Malformed Shield clearance token")
    sig, body = parts
    key = derive_subkey(secret, _CLEARANCE_PURPOSE)
    expected_sig = hmac.new(key, body.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig.encode("utf-8"), expected_sig.encode("utf-8")):
        raise PolicyDeniedError("GATEWAY_CLEARANCE_INVALID", "Invalid Shield clearance signature")
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise PolicyDeniedError("GATEWAY_CLEARANCE_INVALID", "Corrupted Shield clearance payload") from exc
    if int(parsed.get("exp", 0)) < int(time.time()):
        raise PolicyDeniedError("GATEWAY_CLEARANCE_EXPIRED", "Shield clearance token expired")
    if parsed.get("pv") != expected_policy_version or parsed.get("sha") != expected_payload_sha256:
        raise PolicyDeniedError("GATEWAY_CLEARANCE_MISMATCH", "Shield clearance does not match outbound payload")


class RateLimiterProtocol(Protocol):
    def check_and_record(self, key: str, *, now: float | None = None) -> None: ...


class GatewayRateLimiter:
    """Thread-safe sliding-window in-memory rate limiter (dev/unit tests ONLY)."""

    def __init__(self, per_minute: int = 20, per_day: int = 200) -> None:
        self.per_minute = max(1, per_minute)
        self.per_day = max(1, per_day)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_and_record(self, key: str, *, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and (ts - dq[0]) > 86_400.0:
                dq.popleft()
            recent_min = sum(1 for t in dq if (ts - t) <= 60.0)
            if recent_min >= self.per_minute or len(dq) >= self.per_day:
                raise RateLimitError("GATEWAY_RATE_LIMITED", "External provider request rate limit exceeded")
            dq.append(ts)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class PostgresGatewayRateLimiter:
    """Shared atomic PostgreSQL sliding-window egress quota store (fail-closed).

    Uses per-bucket `pg_advisory_xact_lock` so concurrent gateway replicas cannot
    race past quota caps. Stores only SHA-256 hashes of bucket keys (zero payloads).
    """

    def __init__(self, per_minute: int = 20, per_day: int = 200) -> None:
        self.per_minute = max(1, per_minute)
        self.per_day = max(1, per_day)

    def check_and_record(self, key: str, *, now: float | None = None) -> None:
        _ = now
        bucket_hash = hashlib.sha256(key.encode("utf-8")).hexdigest()
        try:
            with session_scope() as db:
                db.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:bk, 0))"),
                    {"bk": bucket_hash},
                )
                # Bounded cleanup of expired quota rows for this bucket only
                db.execute(
                    text(
                        "DELETE FROM egress_quota_events "
                        "WHERE id IN ("
                        "  SELECT id FROM egress_quota_events "
                        "  WHERE bucket_key_hash = :bk AND created_at < now() - interval '1 day' "
                        "  LIMIT 200"
                        ")"
                    ),
                    {"bk": bucket_hash},
                )
                counts = db.execute(
                    text(
                        "SELECT "
                        "  COUNT(*) FILTER (WHERE created_at >= now() - interval '1 minute') AS cnt_min, "
                        "  COUNT(*) FILTER (WHERE created_at >= now() - interval '1 day') AS cnt_day "
                        "FROM egress_quota_events "
                        "WHERE bucket_key_hash = :bk"
                    ),
                    {"bk": bucket_hash},
                ).one()
                if int(counts[0]) >= self.per_minute or int(counts[1]) >= self.per_day:
                    raise RateLimitError(
                        "GATEWAY_RATE_LIMITED",
                        "External provider request rate limit exceeded",
                    )
                db.execute(
                    text(
                        "INSERT INTO egress_quota_events (id, bucket_key_hash, created_at) "
                        "VALUES (:id, :bk, now())"
                    ),
                    {"id": uuid4(), "bk": bucket_hash},
                )
        except RateLimitError:
            raise
        except SQLAlchemyError as exc:
            logger.error("Shared egress quota store unavailable error_type=%s", type(exc).__name__)
            raise AxiaraError(
                "GATEWAY_QUOTA_UNAVAILABLE",
                "Shared egress quota store is unavailable; failing closed",
                status_code=503,
            ) from exc


_DEFAULT_GATEWAY_LIMITER = GatewayRateLimiter()


class ProviderEgressGateway:
    """Hard outbound boundary wrapping DeepSeekAdapter (or delegating to standalone egress service).

    In staging/production API & worker processes, `provider_gateway_url` is mandatory and
    direct fallback to DeepSeek is strictly forbidden.
    """

    def __init__(
        self,
        settings: Settings | GatewaySettings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        rate_limiter: RateLimiterProtocol | None = None,
        use_remote: bool = True,
    ) -> None:
        self.settings = settings
        self._transport = transport
        remote_url = getattr(settings, "provider_gateway_url", "").strip()
        if (
            use_remote
            and transport is None
            and not isinstance(settings, GatewaySettings)
            and settings.env in ("staging", "production")
            and not remote_url
        ):
            raise PolicyDeniedError(
                "GATEWAY_REMOTE_REQUIRED",
                "Staging and production requests must route through the dedicated remote egress gateway",
            )
        self.use_remote = bool(use_remote and transport is None and remote_url)
        self.adapter = DeepSeekAdapter(settings, transport=transport)
        if rate_limiter is not None:
            self.rate_limiter: RateLimiterProtocol = rate_limiter
        elif settings.gateway_quota_backend == "postgres" or settings.env in ("staging", "production"):
            self.rate_limiter = PostgresGatewayRateLimiter(
                per_minute=settings.llm_rate_limit_per_minute,
                per_day=settings.llm_rate_limit_per_day,
            )
        else:
            _DEFAULT_GATEWAY_LIMITER.per_minute = max(1, settings.llm_rate_limit_per_minute)
            _DEFAULT_GATEWAY_LIMITER.per_day = max(1, settings.llm_rate_limit_per_day)
            self.rate_limiter = _DEFAULT_GATEWAY_LIMITER

    async def forward_chat(
        self,
        *,
        raw_envelope: dict[str, object],
        shared_secret: str,
        clearance_token: str,
        rate_key: str | None = None,
    ) -> ChatReplyResult:
        if self.use_remote:
            target = getattr(self.settings, "provider_gateway_url", "").rstrip("/") + "/v1/forward-chat"
            try:
                async with httpx.AsyncClient(
                    timeout=self.settings.deepseek_timeout_seconds + 10.0,
                    trust_env=False,
                    follow_redirects=False,
                ) as client:
                    resp = await client.post(
                        target,
                        json={
                            "envelope": raw_envelope,
                            "clearance_token": clearance_token,
                            "rate_key": rate_key or "global",
                        },
                        headers={"X-Axiara-Gateway-Secret": shared_secret},
                    )
            except httpx.HTTPError as exc:
                raise AxiaraError("GATEWAY_UNAVAILABLE", "Egress gateway unreachable", status_code=503) from exc
            if resp.status_code != 200:
                try:
                    err = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                except ValueError:
                    err = {}
                if not isinstance(err, dict):
                    err = {}
                raise AxiaraError(
                    str(err.get("reason_code", "GATEWAY_ERROR")),
                    str(err.get("message", "Egress gateway rejected request")),
                    status_code=resp.status_code,
                )
            try:
                data = resp.json()
            except ValueError as exc:
                raise AxiaraError("GATEWAY_INVALID_RESPONSE", "Egress gateway returned invalid JSON", status_code=502) from exc
            if not isinstance(data, dict) or "content" not in data or "model" not in data:
                raise AxiaraError("GATEWAY_INVALID_RESPONSE", "Egress gateway returned malformed payload", status_code=502)
            return ChatReplyResult(
                content=str(data["content"]),
                model=str(data["model"]),
                tokens_used=int(data.get("tokens_used", 0)),
            )
        if not hmac.compare_digest(shared_secret.encode(), self.settings.gateway_shared_secret.encode()):
            raise AuthorizationError("GATEWAY_AUTH_FAILED", "Unauthorized provider gateway caller")
        try:
            envelope = PublicChatEnvelope.model_validate(raw_envelope)
        except ValidationError as exc:
            raise PolicyDeniedError("GATEWAY_SCHEMA_REJECTED", "Invalid public chat envelope") from exc
        data = envelope.model_dump(mode="json")
        if len(canonical_json_bytes(data)) > MAX_OUTBOUND_ENVELOPE_BYTES:
            raise PolicyDeniedError("GATEWAY_SIZE_LIMIT", "Outbound envelope exceeds maximum byte size")
        if not scan_structure(data).is_clean_for_egress:
            raise PolicyDeniedError("GATEWAY_SCAN_REJECTED", "Outbound chat failed privacy inspection")
        if not clearance_token or not clearance_token.strip():
            raise PolicyDeniedError(
                "GATEWAY_CLEARANCE_REQUIRED",
                "Shield clearance token is required for all outbound chat requests",
            )
        verify_shield_clearance_token(
            secret=self.settings.gateway_shared_secret,
            token=clearance_token,
            expected_policy_version=envelope.policy_version,
            expected_payload_sha256=sha256_canonical(data),
        )
        self.rate_limiter.check_and_record(rate_key or f"pv:{envelope.policy_version}")
        return await self.adapter.chat_reply(envelope=envelope)

    async def forward(
        self,
        *,
        raw_envelope: dict[str, object],
        shared_secret: str,
        response_model: type[T],
        response_schema_hint: str,
        clearance_token: str | None = None,
        rate_key: str | None = None,
    ) -> tuple[ModelCallResult, str]:
        if self.use_remote:
            target = getattr(self.settings, "provider_gateway_url", "").rstrip("/") + "/v1/forward"
            model_key = str(raw_envelope.get("task_kind") or "")
            if model_key not in {"algebra_interpret", "algebra_repair", "sql_repair", "critic"}:
                raise PolicyDeniedError("GATEWAY_SCHEMA_REJECTED", "Unknown task_kind for remote egress gateway")
            try:
                async with httpx.AsyncClient(
                    timeout=self.settings.deepseek_timeout_seconds + 10.0,
                    trust_env=False,
                    follow_redirects=False,
                ) as client:
                    resp = await client.post(
                        target,
                        json={
                            "envelope": raw_envelope,
                            "response_model": model_key,
                            "response_schema_hint": response_schema_hint,
                            "clearance_token": clearance_token,
                            "rate_key": rate_key or "global",
                        },
                        headers={"X-Axiara-Gateway-Secret": shared_secret},
                    )
            except httpx.HTTPError as exc:
                raise AxiaraError("GATEWAY_UNAVAILABLE", "Egress gateway unreachable", status_code=503) from exc
            if resp.status_code != 200:
                try:
                    err = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
                except ValueError:
                    err = {}
                if not isinstance(err, dict):
                    err = {}
                raise AxiaraError(
                    str(err.get("reason_code", "GATEWAY_ERROR")),
                    str(err.get("message", "Egress gateway rejected request")),
                    status_code=resp.status_code,
                )
            try:
                data = resp.json()
            except ValueError as exc:
                raise AxiaraError("GATEWAY_INVALID_RESPONSE", "Egress gateway returned invalid JSON", status_code=502) from exc
            if not isinstance(data, dict) or data.get("parsed") is None:
                raise AxiaraError("PROVIDER_MALFORMED_OUTPUT", "Egress gateway returned empty parsed payload", status_code=502)
            parsed = response_model.model_validate(data["parsed"])
            return (
                ModelCallResult(
                    parsed=parsed,
                    model=str(data["model"]),
                    tokens_used=int(data.get("tokens_used", 0)),
                    attempts=int(data.get("attempts", 1)),
                ),
                str(data["payload_sha256"]),
            )
        if not hmac.compare_digest(
            shared_secret.encode("utf-8"),
            self.settings.gateway_shared_secret.encode("utf-8"),
        ):
            raise AuthorizationError("GATEWAY_AUTH_FAILED", "Unauthorized provider gateway caller")

        try:
            envelope = ApprovedEgressEnvelope.model_validate(raw_envelope)
        except ValidationError as exc:
            logger.warning("Gateway rejected invalid envelope schema (%d errors)", len(exc.errors()))
            raise PolicyDeniedError(
                "GATEWAY_SCHEMA_REJECTED",
                "Outbound envelope failed strict gateway schema validation",
            ) from exc

        encoded = canonical_json_bytes(envelope.model_dump(mode="json"))
        if len(encoded) > MAX_OUTBOUND_ENVELOPE_BYTES:
            raise PolicyDeniedError(
                "GATEWAY_SIZE_LIMIT",
                "Outbound envelope exceeds maximum allowed byte size",
            )

        scan = scan_structure(envelope.model_dump(mode="json"))
        if not scan.is_clean_for_egress:
            raise PolicyDeniedError(
                "GATEWAY_SCAN_REJECTED",
                "Outbound envelope failed gateway privacy inspection",
                details={"hits": list(scan.hits)},
            )

        payload_sha = sha256_canonical(envelope.model_dump(mode="json"))
        if not clearance_token or not clearance_token.strip():
            raise PolicyDeniedError(
                "GATEWAY_CLEARANCE_REQUIRED",
                "Shield clearance token is required for every outbound provider request",
            )
        verify_shield_clearance_token(
            secret=self.settings.gateway_shared_secret,
            token=clearance_token,
            expected_policy_version=envelope.policy_version,
            expected_payload_sha256=payload_sha,
        )

        self.rate_limiter.check_and_record(rate_key or f"pv:{envelope.policy_version}")
        result = await self.adapter.propose(
            envelope=envelope,
            response_model=response_model,
            response_schema_hint=response_schema_hint,
        )
        return result, payload_sha
