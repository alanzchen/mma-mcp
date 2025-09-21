"""Configuration management for the Mathematica MCP server."""
from __future__ import annotations

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MathematicaSettings(BaseSettings):
    """Runtime configuration for communicating with the Wolfram web server."""

    base_url: AnyHttpUrl = Field(
        default="http://localhost:3000/api",
        description="Full URL to the Wolfram web server evaluation endpoint.",
    )
    request_timeout_seconds: float = Field(
        default=10.0,
        gt=0.0,
        description="Maximum seconds to wait for evaluation responses.",
    )
    health_timeout_seconds: float = Field(
        default=3.0,
        gt=0.0,
        description="Maximum seconds to wait during health checks.",
    )

    model_config = SettingsConfigDict(
        env_prefix="MATHEMATICA_MCP_",
        env_file=None,
        extra="ignore",
    )


settings = MathematicaSettings()
