from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from services.shared.images import MAX_ENCODED


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=16000)
    conversation_id: str = Field(pattern=r"^[a-zA-Z0-9:_.-]{1,160}$")
    language: Literal["fa", "en"] | None = None
    request_id: UUID = Field(default_factory=uuid4)
    return_image: bool = False


class ImageRequest(AskRequest):
    image_base64: str = Field(min_length=4, max_length=MAX_ENCODED, repr=False)


@dataclass(frozen=True)
class AgentRequest:
    instructions: str
    prompt: str
    image_url: str | None = None
    return_image: bool = False


class ToolCall(BaseModel):
    name: str
    success: bool


class AgentResult(BaseModel):
    image_base64: str | None = Field(default=None, max_length=MAX_ENCODED, repr=False)
    answer: str = Field(min_length=1, max_length=100000)
    calls: list[ToolCall] = []
    input_tokens: int | None = None
    output_tokens: int | None = None


class Metadata(BaseModel):
    tool_calls_count: int
    tools_used: list[str]
    failed_tool_calls: int
    input_tokens: int | None
    output_tokens: int | None


class AskResponse(BaseModel):
    request_id: UUID
    status: Literal["success"] = "success"
    provider: str
    answer: str
    duration_seconds: float
    metadata: Metadata
    image_base64: str | None = Field(default=None, repr=False)
