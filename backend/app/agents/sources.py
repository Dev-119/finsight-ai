from typing import Protocol

from app.agents.schemas import EvidenceSource, Specialty


class EvidenceProvider(Protocol):
    async def collect(
        self, company: str, prompt: str, specialty: Specialty
    ) -> list[EvidenceSource]: ...


_providers: dict[Specialty, EvidenceProvider] = {}


def register_provider(specialty: Specialty, provider: EvidenceProvider) -> None:
    """Register a source adapter for a specialist; adapters must return source metadata."""
    _providers[specialty] = provider


def register_default_providers() -> None:
    from app.agents.market_data import AlphaVantageMarketProvider
    from app.agents.sec_financials import SECCompanyFactsProvider

    register_provider(Specialty.FINANCIAL, SECCompanyFactsProvider())
    register_provider(Specialty.MARKET, AlphaVantageMarketProvider())


async def collect_evidence(
    specialty: Specialty, company: str, prompt: str
) -> list[EvidenceSource]:
    provider = _providers.get(specialty)
    if provider is None:
        return []
    return await provider.collect(company=company, prompt=prompt, specialty=specialty)
