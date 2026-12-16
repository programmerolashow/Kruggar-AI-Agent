import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    display_name: str | None = Field(None, max_length=120)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class StepUpIn(BaseModel):
    password: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class StepUpOut(BaseModel):
    step_up_token: str
    expires_in: int


class UserOut(ORM):
    id: uuid.UUID
    email: str
    display_name: str | None
    created_at: datetime


class SettingsOut(ORM):
    timezone: str
    llm_model: str
    auto_approved_tools: list[str]
    memory_enabled: bool


class SettingsPatch(BaseModel):
    timezone: str | None = Field(None, max_length=64)
    llm_model: str | None = Field(None, max_length=100)
    auto_approved_tools: list[str] | None = None
    memory_enabled: bool | None = None


class ConversationOut(ORM):
    id: uuid.UUID
    title: str | None
    created_at: datetime
    updated_at: datetime


class MessageOut(ORM):
    id: uuid.UUID
    seq: int
    role: str
    content: str | None
    tool_calls: list | None
    tool_call_id: str | None
    task_id: uuid.UUID | None
    created_at: datetime


class SendMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    # "voice": the text is a speech transcript and the reply will be read aloud.
    channel: Literal["text", "voice"] = "text"


class StepOut(ORM):
    id: uuid.UUID
    seq: int
    tool_name: str
    arguments: dict
    risk_level: int
    status: str
    result: dict | None
    verified: bool | None
    verification_detail: str | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ConfirmationOut(ORM):
    id: uuid.UUID
    task_id: uuid.UUID
    step_id: uuid.UUID
    summary: str
    status: str
    requires_step_up: bool
    expires_at: datetime
    decided_at: datetime | None


class TaskOut(ORM):
    id: uuid.UUID
    conversation_id: uuid.UUID
    instruction: str
    channel: str
    status: str
    summary: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class TaskDetailOut(TaskOut):
    steps: list[StepOut]


class TurnOut(BaseModel):
    task: TaskOut
    reply: str | None
    pending_confirmations: list[ConfirmationOut]


class DecisionIn(BaseModel):
    approve: bool
    step_up_token: str | None = None


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    kind: Literal["preference", "fact", "routine", "contact", "project"] = "fact"


class MemoryOut(BaseModel):
    id: uuid.UUID
    kind: str
    content: str
    source: str
    created_at: datetime
    updated_at: datetime


class AuditOut(ORM):
    id: uuid.UUID
    actor: str
    action: str
    target_type: str | None
    target_id: str | None
    detail: dict
    created_at: datetime
