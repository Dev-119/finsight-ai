from hashlib import sha256

from sqlalchemy import func, select
from sqlalchemy.orm import load_only

from app.agents.schemas import EvidenceSource, Specialty
from app.core.config import settings
from app.core.usage import record_embedding_usage
from app.db.session import SessionFactory
from app.models.source_document import DocumentChunk, SourceDocument
from app.rag.embeddings import embed_texts

RETRIEVAL_LIMIT = 5
RETRIEVAL_CANDIDATES = 10
RRF_CONSTANT = 60


class DocumentEvidenceProvider:
    specialties = set(Specialty)

    async def collect(
        self, company: str, prompt: str, specialty: Specialty
    ) -> list[EvidenceSource]:
        normalized_company = company.strip().casefold()
        async with SessionFactory() as session:
            documents = await session.scalars(
                select(SourceDocument.id)
                .where(func.lower(SourceDocument.company) == normalized_company)
                .limit(1)
            )
            if documents.first() is None:
                return []

            query = (
                f"Company: {company}\nSpecialist area: {specialty.value}\n"
                f"Research question: {prompt}"
            )
            embedding_result = await embed_texts([query])
            record_embedding_usage(embedding_result.prompt_tokens)
            query_embedding = embedding_result.vectors[0]
            company_filter = func.lower(SourceDocument.company) == normalized_company
            distance = DocumentChunk.embedding.cosine_distance(query_embedding).label("distance")
            vector_result = await session.execute(
                select(DocumentChunk, SourceDocument, distance)
                .join(SourceDocument, DocumentChunk.document_id == SourceDocument.id)
                .options(
                    load_only(
                        DocumentChunk.id,
                        DocumentChunk.document_id,
                        DocumentChunk.chunk_index,
                        DocumentChunk.page_number,
                        DocumentChunk.content,
                    ),
                    load_only(
                        SourceDocument.id,
                        SourceDocument.company,
                        SourceDocument.filename,
                    ),
                )
                .where(company_filter, distance < 0.65)
                .order_by(distance)
                .limit(RETRIEVAL_CANDIDATES)
            )

            document_lexemes = func.to_tsvector("english", DocumentChunk.content)
            query_lexemes = func.plainto_tsquery("english", query)
            keyword_rank = func.ts_rank_cd(document_lexemes, query_lexemes).label("keyword_rank")
            keyword_result = await session.execute(
                select(DocumentChunk, SourceDocument, keyword_rank)
                .join(SourceDocument, DocumentChunk.document_id == SourceDocument.id)
                .options(
                    load_only(
                        DocumentChunk.id,
                        DocumentChunk.document_id,
                        DocumentChunk.chunk_index,
                        DocumentChunk.page_number,
                        DocumentChunk.content,
                    ),
                    load_only(
                        SourceDocument.id,
                        SourceDocument.company,
                        SourceDocument.filename,
                    ),
                )
                .where(company_filter, document_lexemes.op("@@")(query_lexemes))
                .order_by(keyword_rank.desc())
                .limit(RETRIEVAL_CANDIDATES)
            )

            fused: dict[str, tuple[DocumentChunk, SourceDocument, float]] = {}
            for rank, (chunk, document, _) in enumerate(vector_result.all(), start=1):
                fused[str(chunk.id)] = (chunk, document, 1 / (RRF_CONSTANT + rank))
            for rank, (chunk, document, _) in enumerate(keyword_result.all(), start=1):
                key = str(chunk.id)
                existing = fused.get(key)
                score = 1 / (RRF_CONSTANT + rank)
                fused[key] = (chunk, document, score + (existing[2] if existing else 0))
            matches = sorted(fused.values(), key=lambda match: match[2], reverse=True)[
                :RETRIEVAL_LIMIT
            ]

        sources: list[EvidenceSource] = []
        base_url = settings.public_api_base_url.rstrip("/")
        for chunk, document, hybrid_score in matches:
            source_id = sha256(f"{document.id}:{chunk.id}".encode()).hexdigest()[:16]
            file_url = f"{base_url}/documents/{document.id}/file#page={chunk.page_number}"
            sources.append(
                EvidenceSource(
                    id=source_id,
                    title=f"{document.filename}, page {chunk.page_number}",
                    url=file_url,
                    publisher="User-supplied PDF",
                    excerpt=chunk.content,
                    data={
                        "document_id": str(document.id),
                        "page_number": chunk.page_number,
                        "chunk_index": chunk.chunk_index,
                        "hybrid_retrieval_score": hybrid_score,
                    },
                )
            )
        return sources
