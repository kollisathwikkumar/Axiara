"""Strict configuration for Axiara backend services."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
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
    signing_secret: str = Field(default="dev-only-signing-secret-change-in-production-32bytes!")

    # Auth / OIDC
    oidc_issuer: str = Field(default="https://auth.axiara.local")
    oidc_audience: str = Field(default="axiara-api")
    oidc_jwks_url: str = Field(default="")
    dev_jwt_secret: str = Field(default="dev-only-jwt-secret-change-in-production-32bytes!!")
    enable_dev_auth: bool = Field(default=False)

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
    lease_duration_seconds: int = Field(default=60, ge=5, le=600)
    max_ingestion_bytes: int = Field(default=52_428_800, ge=1024, le=524_288_000)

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
    def allowed_hosts_list(self) -> list[str]:
        return [h.strip().lower() for h in self.allowed_ingestion_hosts.split(",") if h.strip()]

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def deepseek_configured(self) -> bool:
        return bool(self.deepseek_api_key.strip())

    @field_validator("deepseek_base_url")
    @classmethod
    def validate_deepseek_base_url(cls, value: str) -> str:
        stripped = value.strip().rstrip("/")
        if not stripped.startswith(("https://", "http://")):
            raise ValueError("deepseek_base_url must use http or https")
        return stripped

    @model_validator(mode="after")
    def enforce_production_invariants(self) -> Settings:
        if self.env in ("staging", "production"):
            if self.enable_dev_auth:
                raise ValueError(f"enable_dev_auth must be False in {self.env}")
            for name, secret in (
                ("signing_secret", self.signing_secret),
                ("gateway_shared_secret", self.gateway_shared_secret),
            ):
                if "dev-only" in secret or "replace-with-" in secret or len(secret) < 32:
                    raise ValueError(f"{name} must be a strong >=32-byte secret in {self.env}")
            if self.signing_secret == self.gateway_shared_secret:
                raise ValueError("signing_secret and gateway_shared_secret must be distinct")
            if not self.oidc_jwks_url or not self.oidc_jwks_url.startswith("https://"):
                raise ValueError(f"https:// oidc_jwks_url is required in {self.env}")
            if not self.oidc_issuer.startswith("https://"):
                raise ValueError(f"https:// oidc_issuer is required in {self.env}")
            if not self.deepseek_base_url.startswith("https://"):
                raise ValueError(f"deepseek_base_url must use https in {self.env}")
            if "*" in self.cors_origins_list:
                raise ValueError(f"wildcard CORS origins are forbidden in {self.env}")
            if "localhost" in self.database_url and self.env == "production":
                raise ValueError("localhost database_url is forbidden in production")
            if self.env == "production":
                object.__setattr__(self, "reject_test_origin_artifacts", True)
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
