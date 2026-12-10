import logging
import math
import operator
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict
from uuid import UUID

from langgraph.constants import END, START, Send
from langgraph.graph import StateGraph
from pydantic import ValidationError

from app.agents.analysis import analyze_evidence
from app.agents.financial_calculations import calculate_financial_metrics
from app.agents.market_calculations import calculate_market_metrics
from app.agents.schemas import AgentFinding, EvidenceClaim, Specialty
from app.agents.sources import collect_evidence, register_default_providers
from app.agents.verification import independently_verify_claims
from app.agents.web_research import research_with_web_search
from app.core.config import settings
from app.core.retry import retry_transient
from app.core.usage import begin_embedding_usage, end_embedding_usage, get_embedding_usage
from app.db.session import SessionFactory
from app.evaluation.scoring import evaluate_evidence_quality
from app.models.agent_execution import AgentExecution

SPECIALTIES = tuple(Specialty)
logger = logging.getLogger(__name__)
SPECIALIST_LABELS = {
    Specialty.FINANCIAL: "Financial analysis",
    Specialty.MARKET: "Market research",
    Specialty.NEWS: "News research",
    Specialty.COMPETITORS: "Competitor research",
    Specialty.RISK: "Risk analysis",
}
MARKET_METRIC_LABELS = {
    "latest_close": "Latest daily close (raw provider currency)",
    "latest_price_date": "Latest market date",
    "return_1d_pct": "1-day price return (%)",
    "return_1w_pct": "1-week price return (%)",
    "return_1m_pct": "1-month price return (%)",
    "return_3m_pct": "3-month price return (%)",
    "annualized_volatility_20d_pct": "Annualized volatility (20 trading days, %)",
    "max_drawdown_pct": "Maximum drawdown (100 observations, %)",
    "observations": "Daily observations",
}


class ResearchState(TypedDict, total=False):
    job_id: str
    company: str
    prompt: str
    plan: list[str]
    execution_ids: dict[str, str]
    findings: Annotated[list[dict[str, Any]], operator.add]
    verified_findings: list[dict[str, Any]]
    evaluation: dict[str, int | float | None]
    token_usage: dict[str, int | str]
    report: dict[str, Any]


class SpecialistInput(TypedDict):
    job_id: str
    company: str
    prompt: str
    specialty: str
    execution_id: str


def plan_research(_: ResearchState) -> dict[str, list[str]]:
    # Independent domains are dispatched together by LangGraph's Send fan-out.
    return {"plan": [specialty.value for specialty in SPECIALTIES]}


def dispatch_specialists(state: ResearchState) -> list[Send]:
    return [
        Send(
            "specialist",
            {
                "job_id": state["job_id"],
                "company": state["company"],
                "prompt": state["prompt"],
                "specialty": specialty,
                "execution_id": state["execution_ids"][specialty],
            },
        )
        for specialty in state["plan"]
    ]


async def set_execution_state(
    execution_id: str,
    status: str,
    *,
    output_data: dict[str, Any] | None = None,
    error_message: str | None = None,
    started: bool = False,
) -> None:
    async with SessionFactory() as session:
        execution = await session.get(AgentExecution, UUID(execution_id))
        if execution is None:
            return
        now = datetime.now(UTC)
        if started:
            execution.started_at = now
        if status in {"succeeded", "failed", "skipped"}:
            execution.finished_at = now
        execution.status = status
        execution.output_data = output_data
        execution.error_message = error_message
        await session.commit()


async def run_specialist(state: SpecialistInput) -> dict[str, list[dict[str, Any]]]:
    specialty = Specialty(state["specialty"])
    usage_token = begin_embedding_usage()

    try:
        await set_execution_state(state["execution_id"], "running", started=True)
        sources = await collect_evidence(specialty, state["company"], state["prompt"])
        embedding_usage_tokens = get_embedding_usage()
        computed_metrics: list[dict[str, Any]] = []
        if specialty == Specialty.FINANCIAL:
            for source in sources:
                if source.data is None or not any(
                    metric in source.data
                    for metric in ("revenue", "net_income", "operating_income")
                ):
                    continue
                calculated = calculate_financial_metrics(source.data)
                computed_metrics.append(
                    {
                        "source_id": source.id,
                        "values": {
                            name: str(value) if value is not None else None
                            for name, value in calculated.items()
                        },
                    }
                )
        elif specialty == Specialty.MARKET:
            for source in sources:
                if source.data is None:
                    continue
                price_series = source.data.get("price_series")
                if not isinstance(price_series, list):
                    continue
                calculated = calculate_market_metrics(price_series)
                if calculated:
                    computed_metrics.append(
                        {
                            "source_id": source.id,
                            "values": {
                                name: str(value) if value is not None else None
                                for name, value in calculated.items()
                            },
                        }
                    )
        if not sources and settings.openai_api_key is not None:
            finding = await retry_transient(
                lambda: research_with_web_search(
                    specialty, state["company"], state["prompt"], computed_metrics
                )
            )
            execution_status = "succeeded" if finding.sources else "skipped"
        elif not sources:
            limitation = (
                "No SEC filing data was retrieved. Set SEC_USER_AGENT and confirm the company "
                "has SEC filings, or configure an OpenAI key/other regional source."
                if specialty == Specialty.FINANCIAL
                else (
                    "No historical market data was retrieved. Set ALPHA_VANTAGE_API_KEY and "
                    "provide an identifiable listed-company name or ticker."
                    if specialty == Specialty.MARKET
                    else "No evidence source was retrieved; no factual claims were made."
                )
            )
            finding = AgentFinding(
                specialty=specialty,
                status="unavailable",
                summary=(
                    f"{SPECIALIST_LABELS[specialty]} could not produce findings because no "
                    "source returned usable evidence."
                ),
                limitations=[limitation],
            )
            execution_status = "skipped"
        else:
            if settings.openai_api_key is not None:
                analysis, usage = await retry_transient(
                    lambda: analyze_evidence(
                        specialty,
                        state["company"],
                        state["prompt"],
                        sources,
                        computed_metrics,
                    )
                )
                claims = analysis.claims
                limitations = analysis.limitations
            else:
                claims = []
                usage = {}
                limitations = [
                    "No model is configured; only retrieved data and deterministic metrics "
                    "are shown."
                ]
                usage = {}
            finding = AgentFinding(
                specialty=specialty,
                status="complete",
                summary=(
                    f"Retrieved {len(sources)} source record(s); see source-linked data and "
                    "deterministic calculations below."
                ),
                claims=claims,
                sources=sources,
                metrics=computed_metrics,
                usage={**usage, "embedding_tokens": embedding_usage_tokens},
                limitations=limitations,
            )
            execution_status = "succeeded"
        finding.usage["embedding_tokens"] = embedding_usage_tokens
        await set_execution_state(
            state["execution_id"], execution_status, output_data=finding.as_json()
        )
    except Exception as exc:
        finding = AgentFinding(
            specialty=specialty,
            status="failed",
            summary=f"{SPECIALIST_LABELS[specialty]} did not complete.",
            limitations=["The specialist encountered an error; no factual claims were included."],
            usage={"embedding_tokens": get_embedding_usage()},
        )
        await set_execution_state(
            state["execution_id"],
            "failed",
            output_data=finding.as_json(),
            error_message=type(exc).__name__,
        )
    finally:
        end_embedding_usage(usage_token)
    return {"findings": [finding.as_json()]}


def _values_match(expected: Any, actual: Any) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    try:
        return math.isclose(float(expected), float(actual), rel_tol=1e-9, abs_tol=1e-9)
    except (TypeError, ValueError):
        return str(expected) == str(actual)


async def verify_findings(
    state: ResearchState,
) -> dict[str, list[dict[str, Any]] | dict[str, int | float | None]]:
    verified: list[dict[str, Any]] = []
    source_map: dict[str, Any] = {}
    claim_candidates: list[dict[str, Any]] = []
    candidate_locations: dict[str, tuple[int, EvidenceClaim]] = {}
    claims_received = 0
    citation_valid_claims = 0
    metric_sets_checked = 0
    metric_sets_passed = 0
    for raw_finding in state.get("findings", []):
        try:
            finding = AgentFinding.model_validate(raw_finding)
        except ValidationError:
            continue
        source_ids = {source.id for source in finding.sources}
        finding_sources = {source.id: source for source in finding.sources}
        source_map.update(finding_sources)
        validated_metrics: list[dict[str, Any]] = []
        for metric_set in finding.metrics:
            metric_sets_checked += 1
            source = finding_sources.get(metric_set.get("source_id"))
            if source is None or source.data is None:
                continue
            if finding.specialty == Specialty.FINANCIAL and any(
                key in source.data for key in ("revenue", "net_income", "operating_income")
            ):
                expected_metrics = calculate_financial_metrics(source.data)
            elif finding.specialty == Specialty.MARKET and isinstance(
                source.data.get("price_series"), list
            ):
                expected_metrics = calculate_market_metrics(source.data["price_series"])
            else:
                continue
            actual_metrics = metric_set.get("values", {})
            metrics_match = (
                isinstance(actual_metrics, dict)
                and set(actual_metrics) == set(expected_metrics)
                and all(
                    _values_match(value, actual_metrics.get(name))
                    for name, value in expected_metrics.items()
                )
            )
            if metrics_match:
                validated_metrics.append(metric_set)
                metric_sets_passed += 1
        if len(validated_metrics) != len(finding.metrics):
            finding.limitations.append(
                "Metric sets that failed deterministic source-data validation were omitted."
            )
        finding.metrics = validated_metrics

        finding_index = len(verified)
        invalid_claims = False
        for claim_index, claim in enumerate(finding.claims):
            claims_received += 1
            if not claim.citation_ids or not set(claim.citation_ids).issubset(source_ids):
                invalid_claims = True
                continue
            citation_valid_claims += 1
            claim_id = f"{finding_index}:{claim_index}"
            claim_candidates.append(
                {
                    "claim_id": claim_id,
                    "statement": claim.statement,
                    "citation_ids": claim.citation_ids,
                }
            )
            candidate_locations[claim_id] = (finding_index, claim)
        if invalid_claims:
            finding.limitations.append("Claims without matching source citations were omitted.")
        finding.claims = []
        verified.append(finding.as_json())

    check_results: dict[str, Any] = {}
    verifier_usage: dict[str, int | str] = {}
    verification_failed = False
    if claim_candidates:
        try:
            check_results, verifier_usage = await retry_transient(
                lambda: independently_verify_claims(claim_candidates, source_map)
            )
        except Exception:
            logger.exception("Independent claim verification failed")
            verification_failed = True

    supported_claims = 0
    findings_by_index = [AgentFinding.model_validate(item) for item in verified]
    for claim_id, (finding_index, claim) in candidate_locations.items():
        check = check_results.get(claim_id)
        if (
            check is not None
            and check.supported
            and set(check.citation_ids) == set(claim.citation_ids)
        ):
            findings_by_index[finding_index].claims.append(claim)
            supported_claims += 1
        else:
            limitations = findings_by_index[finding_index].limitations
            message = (
                "Independent claim verification failed; narrative claims were omitted."
                if verification_failed
                else "Unsupported or unverified narrative claims were omitted."
            )
            if message not in limitations:
                limitations.append(message)

    for index, finding in enumerate(findings_by_index):
        verified[index] = finding.as_json()

    evaluation = evaluate_evidence_quality(
        claims_received=claims_received,
        citation_valid_claims=citation_valid_claims,
        claims_supported=supported_claims,
        metric_sets_checked=metric_sets_checked,
        metric_sets_passed=metric_sets_passed,
    )
    provider_usage = {
        key: sum(
            int(finding.usage.get(key, 0))
            for finding in findings_by_index
            if isinstance(finding.usage.get(key, 0), (int, float))
        )
        + int(verifier_usage.get(key, 0))
        for key in (
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "embedding_tokens",
        )
    }
    provider_usage["provider"] = "openai"
    provider_usage["model"] = settings.openai_model
    if not provider_usage["total_tokens"]:
        provider_usage["total_tokens"] = (
            provider_usage["prompt_tokens"] + provider_usage["completion_tokens"]
        )
    return {
        "verified_findings": verified,
        "evaluation": evaluation,
        "token_usage": provider_usage,
    }


def render_report(state: ResearchState) -> dict[str, dict[str, Any]]:
    findings = [AgentFinding.model_validate(item) for item in state.get("verified_findings", [])]
    sources_by_id = {source.id: source for finding in findings for source in finding.sources}
    claim_count = sum(len(finding.claims) for finding in findings)
    if claim_count:
        summary = (
            f"The research workflow produced {claim_count} claim(s) supported by "
            f"{len(sources_by_id)} source record(s). Each specialist's coverage and limitations "
            "are listed below."
        )
    elif sources_by_id:
        summary = (
            "Sources were retrieved. Deterministic calculations and source metadata are shown; "
            "specialist limitations explain any missing narrative analysis."
        )
    else:
        summary = (
            "The research workflow completed, but no source connectors returned evidence. "
            "No company-specific financial or market claims were generated."
        )

    sections: list[str] = [
        "# Research coverage",
        "Narrative claims were checked against their cited source records; calculations were "
        "recomputed from their retrieved inputs.",
    ]
    evaluation = state.get("evaluation", {})
    sections.extend(
        [
            "## Evidence validation",
            f"- Narrative claims: {evaluation.get('claims_supported', 0)} of "
            f"{evaluation.get('claims_received', 0)} passed citation and support checks.",
            f"- Deterministic metric sets: {evaluation.get('metric_sets_passed', 0)} of "
            f"{evaluation.get('metric_sets_checked', 0)} matched their source data.",
        ]
    )
    token_usage = state.get("token_usage", {})
    if token_usage.get("total_tokens", 0):
        sections.extend(
            [
                "## Model usage",
                f"- {token_usage.get('model', settings.openai_model)}: "
                f"{token_usage.get('prompt_tokens', 0)} input + "
                f"{token_usage.get('completion_tokens', 0)} output = "
                f"{token_usage.get('total_tokens', 0)} tokens.",
                "- Document retrieval embeddings: "
                f"{token_usage.get('embedding_tokens', 0)} tokens. "
                "Provider pricing is not inferred.",
            ]
        )
    for finding in findings:
        sections.extend(
            [
                f"## {SPECIALIST_LABELS[finding.specialty]}",
                f"Status: **{finding.status}**",
                finding.summary,
            ]
        )
        if finding.claims:
            sections.extend(
                f"- {claim.statement} "
                + " ".join(f"[{citation_id}]" for citation_id in claim.citation_ids)
                for claim in finding.claims
            )
        if finding.metrics:
            sections.extend(
                [
                    "### Deterministically calculated metrics",
                    "| Metric | Value | Source |",
                    "| --- | ---: | --- |",
                ]
            )
            for metric_set in finding.metrics:
                source_id = metric_set["source_id"]
                for name, value in metric_set["values"].items():
                    display_value = value if value is not None else "Unavailable"
                    label = MARKET_METRIC_LABELS.get(name, name)
                    if name.endswith("_pct") and value is not None:
                        try:
                            display_value = f"{float(value):.2f}"
                        except ValueError:
                            pass
                    elif name == "observations" and value is not None:
                        try:
                            display_value = str(int(float(value)))
                        except ValueError:
                            pass
                    sections.append(f"| {label} | {display_value} | [{source_id}] |")
        if finding.limitations:
            sections.append("Limitations: " + " ".join(finding.limitations))
    sections.append("## Sources")
    if sources_by_id:
        sections.extend(
            f"- [{source.id}] {source.title} — {source.publisher} ({source.url})"
            for source in sources_by_id.values()
        )
    else:
        sections.append("No sources were retrieved.")

    return {
        "report": {
            "title": f"Equity research: {state['company']}",
            "executive_summary": summary,
            "body_markdown": "\n\n".join(sections),
            "citations": [
                {
                    **source.model_dump(mode="json", exclude={"data"}),
                    **(
                        {"data": source.data}
                        if source.data and isinstance(source.data.get("price_series"), list)
                        else {}
                    ),
                }
                for source in sources_by_id.values()
            ],
        }
    }


def build_research_graph():
    register_default_providers()
    graph = StateGraph(ResearchState)
    graph.add_node("plan", plan_research)
    graph.add_node("specialist", run_specialist)
    graph.add_node("verify", verify_findings)
    graph.add_node("render", render_report)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", dispatch_specialists, ["specialist"])
    graph.add_edge("specialist", "verify")
    graph.add_edge("verify", "render")
    graph.add_edge("render", END)
    return graph.compile()
