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
import time
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from axiara.config import Settings
from axiara.core.canonical import canonical_json_bytes, sha256_canonical
from axiara.core.crypto import derive_subkey
from axiara.core.errors import AuthorizationError, PolicyDeniedError
from axiara.reason.deepseek import DeepSeekAdapter, ModelCallResult
from axiara.shield.classifier import scan_structure
from axiara.shield.projection import ApprovedEgressEnvelope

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


class ProviderEgressGateway:
    """Hard outbound boundary wrapping DeepSeekAdapter."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.adapter = DeepSeekAdapter(settings, transport=transport)

    async def forward(
        self,
        *,
        raw_envelope: dict[str, object],
        shared_secret: str,
        response_model: type[T],
        response_schema_hint: str,
        clearance_token: str | None = None,
    ) -> tuple[ModelCallResult, str]:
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
        if clearance_token is not None:
            verify_shield_clearance_token(
                secret=self.settings.gateway_shared_secret,
                token=clearance_token,
                expected_policy_version=envelope.policy_version,
                expected_payload_sha256=payload_sha,
            )

        result = await self.adapter.propose(
            envelope=envelope,
            response_model=response_model,
            response_schema_hint=response_schema_hint,
        )
        return result, payload_sha
