from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class Specialty(StrEnum):
    FINANCIAL = "financial"
    MARKET = "market"
    NEWS = "news"
    COMPETITORS = "competitors"
    RISK = "risk"


class EvidenceSource(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(default_factory=lambda: str(uuid4()))
    title: str
    url: HttpUrl
    publisher: str
    published_at: datetime | None = None
    as_of_date: date | None = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    excerpt: str | None = None
    data: dict[str, int | float | str | None] | None = None


class EvidenceClaim(BaseModel):
    statement: str
    citation_ids: list[str] = Field(min_length=1)


class AnalysisResult(BaseModel):
    summary: str
    claims: list[EvidenceClaim] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class AgentFinding(BaseModel):
    specialty: Specialty
    status: str
    summary: str
    claims: list[EvidenceClaim] = Field(default_factory=list)
    sources: list[EvidenceSource] = Field(default_factory=list)
    metrics: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)

    def as_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
