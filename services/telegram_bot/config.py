from ipaddress import ip_address
from typing import Annotated

from pydantic import Field, HttpUrl, SecretStr, StrictInt, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from services.shared.auth import GatewayKey


class BotSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.telegram"), extra="ignore", hide_input_in_errors=True
    )
    telegram_bot_token: SecretStr = Field(min_length=1)
    telegram_allowed_user_ids: set[Annotated[StrictInt, Field(gt=0)]] = set()
    telegram_allowed_chat_ids: set[StrictInt] = set()
    agent_gateway_api_key: GatewayKey
    agent_gateway_url: HttpUrl = HttpUrl("http://127.0.0.1:8000")
    telegram_timeout_seconds: int = Field(200, gt=0, le=960)
    telegram_max_concurrent_requests: int = Field(3, gt=0, le=16)
    telegram_rate_limit: int = Field(6, gt=0, le=1000)
    telegram_max_input_chars: int = Field(8000, gt=0, le=16000)

    @field_validator("agent_gateway_url")
    @classmethod
    def validate_url(cls, url: HttpUrl) -> HttpUrl:
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("Invalid gateway URL")
        if (
            url.scheme == "http"
            and url.host != "localhost"
            and (not url.host or not ip_address(url.host.strip("[]")).is_loopback)
        ):
            raise ValueError("Remote gateways require HTTPS")
        return url
