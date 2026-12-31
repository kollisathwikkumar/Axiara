"""Strict configuration for Axiara backend services."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed environment settings with fail-closed production checks."""

    model_config = SettingsConfigDict(
        env_prefix="AXIARA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: Literal["development", "test", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Database
    database_url: str = Field(
        default="postgresql+psycopg://axiara_app:axiara_app_dev@localhost:5432/axiara_dev",
        description="RLS-enforced non-owner app database URL.",
    )
    migration_database_url: str = Field(
        default="",
        description="Separate migration role URL (only used by Alembic/migrations).",
    )
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)

    # Storage & signing
    object_store_dir: Path = Field(default=Path("./.axiara_storage"))
    object_store_backend: Literal["local", "b2"] = "local"
    b2_bucket: str = ""
    b2_endpoint_url: str = ""
    b2_key_id: SecretStr = SecretStr("")
    b2_application_key: SecretStr = SecretStr("")
    signing_secret: str = Field(default="dev-only-signing-secret-change-in-production-32bytes!")
    signing_keys: str = Field(
        default="",
        description='Optional JSON object {"kid": "secret"} for manifest key rotation.',
    )
    signing_active_kid: str = Field(default="v1")
    enable_manifest_signing: bool = Field(default=True)

    # Auth / OIDC & Worker->API signed service assertions
    auth_mode: Literal["auto", "oidc", "bridge", "hybrid", "dev"] = "auto"
    oidc_issuer: str = Field(default="https://auth.axiara.local")
    oidc_audience: str = Field(default="axiara-api")
    oidc_jwks_url: str = Field(default="")
    bridge_issuer: str = Field(default="https://axiara-api.sathwikkumar271.workers.dev")
    bridge_audience: str = Field(default="axiara-python-api")
    bridge_assertion_keys: str = Field(
        default="",
        description='Optional JSON object {"kid": "secret"} for signed Worker->API assertions.',
    )
    bridge_active_kid: str = Field(default="")
    bridge_require_request_binding: bool = Field(default=True)
    reauth_max_age_seconds: int = Field(default=300, ge=30, le=3600)
    dev_jwt_secret: str = Field(default="dev-only-jwt-secret-change-in-production-32bytes!!")
    enable_dev_auth: bool = Field(default=False)

    # Egress gateway rate limits & shared quota backend
    gateway_quota_backend: Literal["memory", "postgres"] = "memory"
    llm_rate_limit_per_minute: int = Field(default=20, ge=1, le=1000)
    llm_rate_limit_per_day: int = Field(default=200, ge=1, le=100_000)

    # Sandbox isolation backend
    sandbox_backend: Literal["subprocess_dev", "remote_runner"] = "subprocess_dev"
    checker_runner_url: str = Field(default="")
    checker_runner_secret: str = Field(default="")
    checker_runner_timeout_seconds: int = Field(default=30, ge=1, le=180)

    # Axiara Reason — DeepSeek
    deepseek_api_key: str = Field(default="")
    deepseek_base_url: str = Field(default="https://api.deepseek.com")
    deepseek_model: str = Field(default="deepseek-chat")
    deepseek_timeout_seconds: int = Field(default=60, ge=1, le=300)
    deepseek_max_output_tokens: int = Field(default=2048, ge=64, le=8192)
    deepseek_max_retries: int = Field(default=2, ge=0, le=5)

    # Provider egress gateway
    provider_gateway_url: str = Field(default="")
    gateway_shared_secret: str = Field(default="dev-only-gateway-secret-change-in-production-32b")

    # Execution & reliability limits
    solver_timeout_seconds: int = Field(default=30, ge=1, le=120)
    sql_timeout_seconds: int = Field(default=30, ge=1, le=120)
    worker_memory_mb: int = Field(default=512, ge=64, le=4096)
    max_repair_cycles: int = Field(default=2, ge=0, le=5)
    tenant_concurrency_cap: int = Field(default=4, ge=1, le=64)
    tenant_max_queued_runs: int = Field(default=50, ge=1, le=10_000)
    lease_duration_seconds: int = Field(default=60, ge=5, le=600)
    max_ingestion_bytes: int = Field(default=52_428_800, ge=1024, le=524_288_000)
    max_request_bytes: int = Field(default=12_582_880, ge=65_536, le=67_108_864)
    api_rate_limit_per_minute: int = Field(default=240, ge=10, le=10_000)
    api_auth_rate_limit_per_minute: int = Field(default=30, ge=5, le=1_000)
    api_rate_limit_enabled: bool = Field(default=True)

    # Readiness checks
    require_active_worker: bool | None = Field(default=None)
    readiness_cache_seconds: int = Field(default=30, ge=1, le=300)
    storage_probe_cache_seconds: int = Field(default=60, ge=1, le=600)
    worker_heartbeat_max_age_seconds: int = Field(default=90, ge=10, le=600)
    max_queue_age_seconds: int = Field(default=300, ge=10, le=3600)

    # Ingestion egress allowlist
    allowed_ingestion_hosts: str = Field(default="www.ncei.noaa.gov,data.noaa.gov")

    # CORS
    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")

    # Production artifact guard
    reject_test_origin_artifacts: bool = Field(default=False)

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def effective_auth_mode(self) -> Literal["oidc", "bridge", "hybrid", "dev"]:
        if self.auth_mode != "auto":
            return self.auth_mode
        has_bridge = bool(self.bridge_assertion_keys.strip())
        has_oidc = bool(self.oidc_jwks_url.strip())
        if self.env in ("staging", "production"):
            if has_bridge and has_oidc:
                return "hybrid"
            if has_bridge:
                return "bridge"
            return "oidc"
        if has_bridge and has_oidc:
            return "hybrid"
        if self.enable_dev_auth:
            return "dev"
        if has_bridge:
            return "bridge"
        return "oidc"

    @property
    def effective_require_active_worker(self) -> bool:
        if self.require_active_worker is not None:
            return self.require_active_worker
        return self.env in ("staging", "production")

    @property
    def allowed_hosts_list(self) -> list[str]:
        return [h.strip().lower() for h in self.allowed_ingestion_hosts.split(",") if h.strip()]

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def deepseek_configured(self) -> bool:
        return bool(self.deepseek_api_key.strip() or self.provider_gateway_url.strip())

    def parse_bridge_keyring(self) -> dict[str, str]:
        import json

        raw = self.bridge_assertion_keys.strip()
        if not raw:
            return {}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or not all(
            isinstance(k, str) and k and isinstance(v, str) and len(v) >= 32 for k, v in parsed.items()
        ):
            raise ValueError("bridge_assertion_keys must be a JSON object mapping kid -> >=32-char secret")
        return {str(k): str(v) for k, v in parsed.items()}

    def parse_signing_keyring(self) -> dict[str, str]:
        import json

        raw = self.signing_keys.strip()
        if not raw:
            return {self.signing_active_kid or "v1": self.signing_secret}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict) or not parsed or not all(
            isinstance(k, str) and k and isinstance(v, str) and len(v) >= 32 for k, v in parsed.items()
        ):
            raise ValueError("signing_keys must be a non-empty JSON object mapping kid -> >=32-char secret")
        ring = {str(k): str(v) for k, v in parsed.items()}
        if self.signing_active_kid and self.signing_active_kid not in ring:
            raise ValueError("signing_active_kid must exist in signing_keys")
        return ring

    @field_validator("deepseek_base_url")
    @classmethod
    def validate_deepseek_base_url(cls, value: str) -> str:
        stripped = value.strip().rstrip("/")
        if not stripped.startswith(("https://", "http://")):
            raise ValueError("deepseek_base_url must use http or https")
        return stripped

    @model_validator(mode="after")
    def enforce_production_invariants(self) -> Settings:
        if self.object_store_backend == "b2":
            import re

            if not re.fullmatch(r"https://s3\.[a-z0-9-]+\.backblazeb2\.com", self.b2_endpoint_url):
                raise ValueError("b2_endpoint_url must be an HTTPS Backblaze S3 endpoint")
            if not self.b2_bucket or not self.b2_key_id.get_secret_value() or not self.b2_application_key.get_secret_value():
                raise ValueError("B2 storage requires bucket, key ID and application key")
        if self.sandbox_backend == "remote_runner":
            if not self.checker_runner_url.startswith(("https://", "http://")):
                raise ValueError("checker_runner_url must be an http/https URL when sandbox_backend=remote_runner")
            if "dev-only" in self.checker_runner_secret or len(self.checker_runner_secret) < 32:
                raise ValueError("checker_runner_secret must be >=32 chars when sandbox_backend=remote_runner")
        if self.env in ("staging", "production"):
            if self.enable_dev_auth or self.auth_mode == "dev":
                raise ValueError(f"enable_dev_auth and auth_mode=dev are forbidden in {self.env}")
            for name, secret in (
                ("signing_secret", self.signing_secret),
                ("gateway_shared_secret", self.gateway_shared_secret),
            ):
                if "dev-only" in secret or "replace-with-" in secret or len(secret) < 32:
                    raise ValueError(f"{name} must be a strong >=32-byte secret in {self.env}")
            if self.signing_secret == self.gateway_shared_secret:
                raise ValueError("signing_secret and gateway_shared_secret must be distinct")

            eff_auth = self.effective_auth_mode
            if eff_auth in ("oidc", "hybrid"):
                if not self.oidc_jwks_url or not self.oidc_jwks_url.startswith("https://"):
                    raise ValueError(f"https:// oidc_jwks_url is required in {self.env} for auth_mode={eff_auth}")
                if not self.oidc_issuer.startswith("https://"):
                    raise ValueError(f"https:// oidc_issuer is required in {self.env} for auth_mode={eff_auth}")
            if eff_auth in ("bridge", "hybrid"):
                b_ring = self.parse_bridge_keyring()
                if not b_ring:
                    raise ValueError(f"bridge_assertion_keys is required in {self.env} for auth_mode={eff_auth}")
                if not self.bridge_active_kid or self.bridge_active_kid not in b_ring:
                    raise ValueError("bridge_active_kid must be set and exist in bridge_assertion_keys")
                if not self.bridge_issuer.startswith("https://"):
                    raise ValueError("bridge_issuer must use https in staging/production")
                if not self.bridge_audience.strip():
                    raise ValueError("bridge_audience is required in staging/production")
            if self.bridge_assertion_keys.strip():
                b_ring = self.parse_bridge_keyring()
                if self.bridge_active_kid and self.bridge_active_kid not in b_ring:
                    raise ValueError("bridge_active_kid must exist in bridge_assertion_keys")
                if not self.bridge_issuer.startswith("https://"):
                    raise ValueError("bridge_issuer must use https in staging/production")

            if self.gateway_quota_backend != "postgres":
                raise ValueError(f"gateway_quota_backend must be 'postgres' in {self.env} (shared fail-closed quota)")
            if self.env == "production":
                if self.sandbox_backend != "remote_runner":
                    raise ValueError("sandbox_backend='remote_runner' is required in production")
                if not self.provider_gateway_url.strip().startswith(("https://", "http://")):
                    raise ValueError("provider_gateway_url is required in production (no direct provider egress from API/worker)")
                if self.deepseek_api_key.strip():
                    raise ValueError("deepseek_api_key must reside exclusively in the egress-gateway container in production")
            if not self.deepseek_base_url.startswith("https://"):
                raise ValueError(f"deepseek_base_url must use https in {self.env}")
            if not self.cors_origins_list:
                raise ValueError(f"at least one CORS origin is required in {self.env}")
            if "*" in self.cors_origins_list:
                raise ValueError(f"wildcard CORS origins are forbidden in {self.env}")
            if self.enable_manifest_signing:
                s_ring = self.parse_signing_keyring()
                if self.signing_active_kid and self.signing_active_kid not in s_ring:
                    raise ValueError("signing_active_kid must exist in signing_keys")
            elif self.signing_keys.strip():
                self.parse_signing_keyring()
            if self.env == "production" and any(
                host in self.database_url.lower() for host in ("@localhost", "/localhost", "@127.0.0.1", "@[::1]", "localhost:")
            ):
                raise ValueError("localhost/loopback database_url is forbidden in production")
            if self.env == "production":
                object.__setattr__(self, "reject_test_origin_artifacts", True)
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
