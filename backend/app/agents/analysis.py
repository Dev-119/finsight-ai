import json

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.agents.schemas import AnalysisResult, EvidenceSource, Specialty
from app.core.config import settings

SPECIALIST_INSTRUCTIONS = """You are the {specialty} research specialist for FinSight AI.
Use only the supplied source records. Do not add facts from memory, infer missing financial
figures, or present delayed or historical data as current. Do not recalculate supplied deterministic
financial or market metrics. Every factual claim must cite one or
more supplied source IDs. If the sources do not support a conclusion, state the limitation and
leave the claims list empty. Put factual findings only in the claims list; the summary must only
describe the analysis scope. Return only the requested structured result."""


async def analyze_evidence(
    specialty: Specialty,
    company: str,
    prompt: str,
    sources: list[EvidenceSource],
    computed_metrics: list[dict[str, object]],
) -> AnalysisResult:
    if not sources:
        raise ValueError("Analysis requires at least one retrieved source.")
    if settings.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is required to analyze retrieved evidence.")

    model = ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key.get_secret_value(),
        temperature=0,
    ).with_structured_output(AnalysisResult)
    response = await model.ainvoke(
        [
            SystemMessage(content=SPECIALIST_INSTRUCTIONS.format(specialty=specialty.value)),
            HumanMessage(
                content=json.dumps(
                    {
                        "company": company,
                        "request": prompt,
                        "sources": [
                            source.model_dump(
                                mode="json",
                                exclude={"data"} if specialty == Specialty.MARKET else None,
                            )
                            for source in sources
                        ],
                        "deterministic_metrics": computed_metrics,
                    },
                    ensure_ascii=False,
                )
            ),
        ]
    )
    if not isinstance(response, AnalysisResult):
        return AnalysisResult.model_validate(response)
    return response
