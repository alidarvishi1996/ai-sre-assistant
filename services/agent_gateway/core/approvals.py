"""One-shot continuation for a live, single-worker Telegram request."""

import asyncio
from contextvars import ContextVar
from uuid import UUID, uuid4

from pydantic import BaseModel, StrictBool

from .models import AskResponse


class Decision(BaseModel):
    request_id: UUID
    approval_id: UUID
    approve: StrictBool


class Challenge(BaseModel):
    request_id: UUID
    approval_id: UUID
    tool: str
    targets: list[str]
    seconds: int


class Flow:
    def __init__(self, request_id: UUID, timeout: float):
        self.request_id = request_id
        self.deadline = asyncio.get_running_loop().time() + timeout
        self.next: asyncio.Future[Challenge] = asyncio.get_running_loop().create_future()
        self.decision: asyncio.Future[bool] | None = None
        self.task: asyncio.Task[AskResponse]
        self.expires = 0.0

    async def confirm(self, tool: str, targets: list[str]) -> bool:
        loop = asyncio.get_running_loop()
        seconds = min(60, int(self.deadline - loop.time()) - 2)
        if seconds < 1:
            return False
        self.expires = loop.time() + seconds
        self.decision = loop.create_future()
        self.next.set_result(
            Challenge(
                request_id=self.request_id,
                approval_id=uuid4(),
                tool=tool,
                targets=targets,
                seconds=seconds,
            )
        )
        try:
            async with asyncio.timeout_at(self.expires):
                return await self.decision
        except TimeoutError:
            return False

    async def wait(self, pending: dict[UUID, "Flow"]) -> AskResponse | Challenge:
        futures: list[asyncio.Future] = [self.task, self.next]
        done, _ = await asyncio.wait(futures, return_when=asyncio.FIRST_COMPLETED)
        if self.task in done:
            return self.task.result()
        challenge = self.next.result()
        pending[challenge.approval_id] = self

        def cleanup(task: asyncio.Task[AskResponse]) -> None:
            pending.pop(challenge.approval_id, None)
            if not task.cancelled():
                task.exception()

        self.task.add_done_callback(cleanup)
        return challenge

    def decide(self, decision: Decision) -> bool:
        loop = asyncio.get_running_loop()
        if (
            self.request_id != decision.request_id
            or self.task.done()
            or self.decision is None
            or self.decision.done()
            or loop.time() >= self.expires
            or not self.next.done()
            or self.next.result().approval_id != decision.approval_id
        ):
            return False
        self.next = loop.create_future()
        self.decision.set_result(decision.approve)
        return True


current: ContextVar[Flow | None] = ContextVar("approval_flow", default=None)
