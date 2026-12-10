from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SourceDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company: str
    filename: str
    page_count: int
    chunk_count: int
    embedding_tokens: int
    created_at: datetime
