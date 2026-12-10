from dataclasses import dataclass

from openai import AsyncOpenAI

from app.core.config import settings

EMBEDDING_BATCH_SIZE = 64
EMBEDDING_DIMENSIONS = 1536
EMBEDDING_MODEL = "text-embedding-3-small"


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: list[list[float]]
    prompt_tokens: int


async def embed_texts(texts: list[str]) -> EmbeddingResult:
    if settings.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is required for document embedding and retrieval.")
    if not texts:
        return EmbeddingResult(vectors=[], prompt_tokens=0)

    client = AsyncOpenAI(api_key=settings.openai_api_key.get_secret_value())
    try:
        embeddings: list[list[float]] = []
        prompt_tokens = 0
        for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
            batch = texts[start : start + EMBEDDING_BATCH_SIZE]
            response = await client.embeddings.create(
                model=EMBEDDING_MODEL,
                input=batch,
                dimensions=EMBEDDING_DIMENSIONS,
            )
            embeddings.extend(
                item.embedding for item in sorted(response.data, key=lambda result: result.index)
            )
            prompt_tokens += response.usage.prompt_tokens if response.usage else 0
        return EmbeddingResult(vectors=embeddings, prompt_tokens=prompt_tokens)
    finally:
        await client.close()
