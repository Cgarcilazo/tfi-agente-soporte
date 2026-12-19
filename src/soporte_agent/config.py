"""Application settings loaded from environment variables or `.env`."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration. Every value has a safe default for the offline demo."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM
    planner: Literal["auto", "gemini", "scripted"] = "auto"
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.1-flash-lite"
    llm_max_retries: int = Field(default=4, ge=0, le=8)

    # Backend that answers the support tools
    backend: Literal["mock", "mcp", "sysbrazo"] = "mock"
    mcp_url: str = "http://127.0.0.1:8765/mcp"

    # Optional real sysbrazo API
    sysbrazo_base_url: str = "http://localhost:8000"
    sysbrazo_bot_user: str | None = None
    sysbrazo_bot_password: SecretStr | None = None
    sysbrazo_portal_token: SecretStr | None = None
    sysbrazo_allow_writes: bool = False
    # Internal route for the ONU status (must contain {client_id}). Not published in the repo.
    sysbrazo_onu_status_path: str | None = None
    sysbrazo_timeout_seconds: float = Field(default=15.0, gt=0)

    # Agent
    max_steps: int = Field(default=10, ge=3, le=30)
    data_dir: Path = PROJECT_ROOT / "data" / "runtime"
    skill_dir: Path = PROJECT_ROOT / "skills" / "diagnostico-conectividad"
    mock_data_path: Path = PROJECT_ROOT / "data" / "mock" / "sysbrazo_mock.json"

    @field_validator("gemini_api_key", "sysbrazo_bot_user", "sysbrazo_bot_password", "sysbrazo_portal_token",
                     "sysbrazo_onu_status_path", mode="before")
    @classmethod
    def _empty_is_none(cls, value):
        """`GEMINI_API_KEY=` copied from .env.example means "not configured"."""
        return None if isinstance(value, str) and not value.strip() else value

    def resolved_planner(self) -> Literal["gemini", "scripted"]:
        """`auto` uses Gemini only when an API key is configured."""
        if self.planner == "auto":
            return "gemini" if self.gemini_api_key else "scripted"
        return self.planner


@lru_cache
def get_settings() -> Settings:
    return Settings()
