from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict, TomlConfigSettingsSource

from services.shared.auth import GatewayKey

Name = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", toml_file="config.toml", extra="forbid", hide_input_in_errors=True
    )
    agent_gateway_api_key: GatewayKey
    app_env: Literal["development", "production"] = "development"
    log_level: Literal["INFO", "WARNING", "ERROR"] = "INFO"
    agent_provider: Name = "codex"
    agent_timeout_seconds: float = Field(180, gt=0, le=900)
    agent_max_concurrent_requests: int = Field(3, ge=1, le=16)
    agent_max_input_chars: int = Field(8000, ge=1, le=16000)
    session_ttl_seconds: int = Field(1800, gt=0)
    session_max_count: int = Field(500, ge=1, le=5000)
    rate_limit_requests: int = Field(10, ge=1, le=10000)
    rate_limit_window_seconds: int = Field(60, gt=0)
    default_language: Literal["fa", "en"] = "fa"
    codex_home: Path = Path.home() / ".codex"

    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
    ):
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            TomlConfigSettingsSource(settings_cls),
            file_secret_settings,
        )
