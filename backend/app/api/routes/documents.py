import logging
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from openai import OpenAIError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only
from starlette.responses import Response

from app.db.session import get_db_session
from app.models.source_document import DocumentChunk, SourceDocument
from app.rag.embeddings import embed_texts
from app.rag.ingestion import (
    MAX_PDF_BYTES,
    chunk_pdf_pages,
    extract_pdf_pages,
)
from app.schemas.document import SourceDocumentRead

router = APIRouter()
DatabaseSession = Depends(get_db_session)
logger = logging.getLogger(__name__)


@router.post("", response_model=SourceDocumentRead, status_code=status.HTTP_201_CREATED)
async def upload_document(
    company: Annotated[str, Form(min_length=1, max_length=200)],
    file: Annotated[UploadFile, File()],
    session: AsyncSession = DatabaseSession,
) -> SourceDocument:
    normalized_company = company.strip()
    filename = (file.filename or "").replace("\\", "/").split("/")[-1][:255]
    if not normalized_company:
        raise HTTPException(status_code=422, detail="Company cannot be blank.")
    if not filename.casefold().endswith(".pdf"):
        raise HTTPException(status_code=415, detail="Upload a PDF file.")

    content = await file.read(MAX_PDF_BYTES + 1)
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF uploads are limited to 10 MB.")
    try:
        pages = extract_pdf_pages(content)
        chunks = chunk_pdf_pages(pages)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail="The PDF could not be parsed.") from exc

    try:
        embedding_result = await embed_texts([chunk[2] for chunk in chunks])
    except OpenAIError as exc:
        logger.exception("Document embedding request failed")
        raise HTTPException(
            status_code=502,
            detail="The embedding provider failed. Check OPENAI_API_KEY and try again.",
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    document = SourceDocument(
        company=normalized_company,
        filename=filename,
        content=content,
        page_count=len(pages),
        chunk_count=len(chunks),
        embedding_tokens=embedding_result.prompt_tokens,
    )
    session.add(document)
    await session.flush()
    session.add_all(
        [
            DocumentChunk(
                document_id=document.id,
                chunk_index=chunk_index,
                page_number=page_number,
                content=chunk_text,
                embedding=embedding,
            )
            for (chunk_index, page_number, chunk_text), embedding in zip(
                chunks, embedding_result.vectors, strict=True
            )
        ]
    )
    await session.commit()
    await session.refresh(document)
    return document


@router.get("", response_model=list[SourceDocumentRead])
async def list_documents(
    session: AsyncSession = DatabaseSession,
    company: str | None = Query(default=None, min_length=1, max_length=200),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[SourceDocument]:
    statement = (
        select(SourceDocument)
        .options(
            load_only(
                SourceDocument.id,
                SourceDocument.company,
                SourceDocument.filename,
                SourceDocument.page_count,
                SourceDocument.chunk_count,
                SourceDocument.embedding_tokens,
                SourceDocument.created_at,
            )
        )
        .order_by(SourceDocument.created_at.desc())
        .limit(limit)
    )
    if company is not None:
        statement = statement.where(
            func.lower(SourceDocument.company) == company.strip().casefold()
        )
    result = await session.scalars(statement)
    return list(result.all())


@router.get("/{document_id}/file")
async def get_document_file(
    document_id: UUID,
    session: AsyncSession = DatabaseSession,
) -> Response:
    document = await session.get(SourceDocument, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Source document not found.")
    filename = quote(document.filename)
    return Response(
        content=document.content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{filename}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: UUID,
    session: AsyncSession = DatabaseSession,
) -> None:
    document = await session.get(SourceDocument, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Source document not found.")
    await session.delete(document)
    await session.commit()
