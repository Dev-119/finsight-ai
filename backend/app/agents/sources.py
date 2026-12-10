import logging
from functools import partial
from typing import Protocol

from app.agents.schemas import EvidenceSource, Specialty
from app.core.retry import retry_transient


class EvidenceProvider(Protocol):
    async def collect(
        self, company: str, prompt: str, specialty: Specialty
    ) -> list[EvidenceSource]: ...


logger = logging.getLogger(__name__)
_providers: dict[Specialty, list[EvidenceProvider]] = {}


def register_provider(specialty: Specialty, provider: EvidenceProvider) -> None:
    """Register a source adapter for a specialist; adapters must return source metadata."""
    _providers[specialty] = [provider]


def register_additional_provider(specialty: Specialty, provider: EvidenceProvider) -> None:
    """Add a source adapter while keeping registration idempotent by adapter type."""
    providers = _providers.setdefault(specialty, [])
    for index, current in enumerate(providers):
        if type(current) is type(provider):
            providers[index] = provider
            break
    else:
        providers.append(provider)


def register_default_providers() -> None:
    from app.agents.alpha_financials import AlphaVantageFinancialProvider
    from app.agents.market_data import AlphaVantageMarketProvider
    from app.agents.sec_financials import SECCompanyFactsProvider
    from app.rag.provider import DocumentEvidenceProvider

    register_provider(Specialty.FINANCIAL, SECCompanyFactsProvider())
    register_provider(Specialty.MARKET, AlphaVantageMarketProvider())
    register_additional_provider(
        Specialty.FINANCIAL, AlphaVantageFinancialProvider()
    )
    document_provider = DocumentEvidenceProvider()
    for specialty in Specialty:
        register_additional_provider(specialty, document_provider)


async def collect_evidence(
    specialty: Specialty, company: str, prompt: str
) -> list[EvidenceSource]:
    sources = []
    for provider in _providers.get(specialty, []):
        if getattr(provider, "fallback", False) and any(
            source.publisher == "U.S. SEC EDGAR" for source in sources
        ):
            continue
        try:
            collect = partial(
                provider.collect,
                company=company,
                prompt=prompt,
                specialty=specialty,
            )
            sources.extend(await retry_transient(collect))
        except Exception:
            logger.exception(
                "Evidence provider failed",
                extra={"specialty": specialty.value, "provider": type(provider).__name__},
            )
    return sources
