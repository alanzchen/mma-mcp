"""Configuration management for the WLJS MCP server."""
from __future__ import annotations

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MathematicaSettings(BaseSettings):
    """Runtime configuration for communicating with the WLJS API."""

    base_url: AnyHttpUrl = Field(
        default="http://127.0.0.1:20560",
        description="Base URL for the WLJS API root.",
    )
    request_timeout_seconds: float = Field(
        default=10.0,
        gt=0.0,
        description="Maximum seconds to wait for WLJS API responses.",
    )
    health_timeout_seconds: float = Field(
        default=3.0,
        gt=0.0,
        description="Maximum seconds to wait during readiness checks.",
    )

    model_config = SettingsConfigDict(
        env_prefix="MATHEMATICA_MCP_",
        env_file=None,
        extra="ignore",
    )


settings = MathematicaSettings()
