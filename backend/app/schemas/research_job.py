from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ResearchJobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ResearchJobCreate(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=20_000)

    @field_validator("company", "prompt")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot be blank.")
        return normalized


class ResearchJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company: str
    prompt: str
    status: ResearchJobStatus
    error_message: str | None
    created_at: datetime
    updated_at: datetime
