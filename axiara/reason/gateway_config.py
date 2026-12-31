"""Minimal dedicated settings for the standalone Axiara Provider Egress Gateway container.

Isolates DeepSeek credentials strictly to the egress-gateway service so it NEVER needs
API signing secrets, OIDC JWKS URLs, bridge assertion keys, checker secrets, CORS, or B2 config.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class GatewaySettings(BaseSettings):
    """Minimal validated configuration for `axiara.reason.gateway_service`."""

    model_config = SettingsConfigDict(
        env_prefix="AXIARA_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: Literal["development", "test", "staging", "production"] = "development"
    database_url: str = Field(default="")
    gateway_quota_backend: Literal["memory", "postgres"] = "memory"
    gateway_shared_secret: str = Field(default="dev-only-gateway-secret-change-in-production-32b")
    llm_rate_limit_per_minute: int = Field(default=20, ge=1, le=1000)
    llm_rate_limit_per_day: int = Field(default=200, ge=1, le=100_000)

    # Exclusive provider credentials (never passed to API or worker in production)
    deepseek_api_key: str = Field(default="")
    deepseek_base_url: str = Field(default="https://api.deepseek.com")
    deepseek_model: str = Field(default="deepseek-chat")
    deepseek_timeout_seconds: int = Field(default=60, ge=1, le=300)
    deepseek_max_output_tokens: int = Field(default=2048, ge=64, le=8192)
    deepseek_max_retries: int = Field(default=2, ge=0, le=5)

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
    def enforce_gateway_invariants(self) -> GatewaySettings:
        if self.gateway_quota_backend == "postgres" and not self.database_url.strip():
            raise ValueError("database_url is required when gateway_quota_backend='postgres'")
        if self.env in ("staging", "production"):
            if (
                "dev-only" in self.gateway_shared_secret
                or "replace-with-" in self.gateway_shared_secret
                or len(self.gateway_shared_secret) < 32
            ):
                raise ValueError(f"gateway_shared_secret must be a strong >=32-byte secret in {self.env}")
            if self.gateway_quota_backend != "postgres":
                raise ValueError(f"gateway_quota_backend must be 'postgres' in {self.env}")
            if not self.deepseek_base_url.startswith("https://"):
                raise ValueError(f"deepseek_base_url must use https in {self.env}")
            if self.env == "production" and any(
                host in self.database_url.lower() for host in ("@localhost", "/localhost", "@127.0.0.1", "@[::1]", "localhost:")
            ):
                raise ValueError("localhost/loopback database_url is forbidden in production")
        return self


@lru_cache(maxsize=1)
def get_gateway_settings() -> GatewaySettings:
    return GatewaySettings()


def reset_gateway_settings_cache() -> None:
    get_gateway_settings.cache_clear()
