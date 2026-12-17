from ..config import Settings
from .base import AgentProvider
from .codex import CodexProvider


def create_provider(settings: Settings) -> AgentProvider:
    if settings.agent_provider == "codex":
        return CodexProvider(settings)
    raise ValueError("Unsupported agent provider")
