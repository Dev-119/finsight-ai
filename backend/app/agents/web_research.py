from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import urlparse, urlunsplit

from openai import AsyncOpenAI
from pydantic import BaseModel, Field

from app.agents.schemas import AgentFinding, EvidenceClaim, EvidenceSource, Specialty
from app.core.config import settings


class WebClaim(BaseModel):
    statement: str
    source_urls: list[str] = Field(min_length=1)


class WebResearchResult(BaseModel):
    claims: list[WebClaim] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


SPECIALIST_GUIDANCE = {
    Specialty.FINANCIAL: (
        "Prioritize company investor relations, audited filings, and regulator filings. "
        "Use supplied deterministic metrics verbatim; never calculate financial ratios yourself."
    ),
    Specialty.MARKET: (
        "Distinguish historical, delayed, and current quotes. Include the date or period for every "
        "price or return and never imply that a search result is real time."
    ),
    Specialty.NEWS: "Focus on dated, recent company announcements and credible reporting.",
    Specialty.COMPETITORS: (
        "Identify relevant peers using comparable businesses and geography; cite the source for "
        "each comparison."
    ),
    Specialty.RISK: (
        "Prioritize disclosed risk factors, regulatory filings, and credible reporting. "
        "Distinguish "
        "documented risks from your interpretation."
    ),
}


def canonical_url(url: str) -> str:
    parsed = urlparse(url)
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            parsed.path.rstrip("/") or "/",
            parsed.query,
            "",
        )
    )


async def research_with_web_search(
    specialty: Specialty,
    company: str,
    prompt: str,
    computed_metrics: list[dict[str, object]],
) -> AgentFinding:
    if settings.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is not configured.")

    client = AsyncOpenAI(api_key=settings.openai_api_key.get_secret_value())
    try:
        response = await client.responses.parse(
            model=settings.openai_model,
            instructions=(
                f"You are the {specialty.value} specialist on a financial research team. "
                "Use web search for all factual research. Prefer primary sources, use only "
                "retrieved material, and return factual statements only as claims with exact "
                "source URLs from the search results. Never invent a number, source, publication "
                "date, or quote. If a fact cannot be supported, leave it out and explain the "
                f"limitation. {SPECIALIST_GUIDANCE[specialty]}"
            ),
            input=(
                f"Company: {company}\nResearch request: {prompt}\n"
                f"Deterministically calculated financial metrics: {computed_metrics}\n"
                "Research only the assigned specialty. Every claim must include one or more exact "
                "URLs returned by web search. Do not present an uncited summary."
            ),
            tools=[{"type": "web_search", "search_context_size": "low"}],
            tool_choice="required",
            max_tool_calls=1,
            include=["web_search_call.action.sources"],
            text_format=WebResearchResult,
            max_output_tokens=2500,
        )
    finally:
        await client.close()

    parsed: WebResearchResult = response.output_parsed
    raw_sources = []
    for output in response.output:
        if getattr(output, "type", None) != "web_search_call":
            continue
        action = getattr(output, "action", None)
        raw_sources.extend(getattr(action, "sources", None) or [])

    sources: dict[str, EvidenceSource] = {}
    for raw_source in raw_sources:
        url = getattr(raw_source, "url", None)
        if not url:
            continue
        title = getattr(raw_source, "title", None) or str(url)
        host = urlparse(str(url)).hostname or "Unknown publisher"
        normalized_url = canonical_url(str(url))
        source_id = sha256(normalized_url.encode()).hexdigest()[:16]
        sources[normalized_url] = EvidenceSource(
            id=source_id,
            title=title,
            url=url,
            publisher=host,
            retrieved_at=datetime.now(UTC),
        )

    claims: list[EvidenceClaim] = []
    for claim in parsed.claims:
        citation_ids = []
        for url in claim.source_urls:
            normalized_url = canonical_url(url)
            match = next(
                (
                    source
                    for source_url, source in sources.items()
                    if canonical_url(source_url) == normalized_url
                ),
                None,
            )
            if match is not None:
                citation_ids.append(match.id)
        if citation_ids:
            claims.append(
                EvidenceClaim(statement=claim.statement, citation_ids=citation_ids)
            )

    limitations = list(parsed.limitations)
    if raw_sources and not sources:
        limitations.append("The search returned no usable source metadata.")
    if parsed.claims and not claims:
        limitations.append("Claims without a matching returned source URL were omitted.")
    raw_usage = response.usage
    usage = {
        "provider": "openai",
        "model": settings.openai_model,
        "prompt_tokens": int(raw_usage.input_tokens) if raw_usage else 0,
        "completion_tokens": int(raw_usage.output_tokens) if raw_usage else 0,
        "total_tokens": int(raw_usage.total_tokens) if raw_usage else 0,
    }
    return AgentFinding(
        specialty=specialty,
        status="complete" if sources else "unavailable",
        summary=(
            f"Reviewed {len(sources)} source record(s); only claims tied to returned source URLs "
            "are included."
        ),
        claims=claims,
        sources=list(sources.values()),
        usage=usage,
        limitations=limitations,
    )
