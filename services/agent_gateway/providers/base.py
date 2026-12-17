from typing import Protocol

from ..core.models import AgentRequest, AgentResult


class AgentProvider(Protocol):
    async def execute(self, request: AgentRequest) -> AgentResult: ...
