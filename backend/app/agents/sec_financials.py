"""SEC EDGAR XBRL source adapter for annual financial statements."""

from datetime import UTC, date, datetime
from hashlib import sha256
from typing import Any
from urllib.parse import quote

import httpx

from app.agents.schemas import EvidenceSource, Specialty
from app.core.config import settings

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"
ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"}
QUARTERLY_FORMS = {"10-Q", "10-Q/A"}
ANNUAL_MIN_DAYS = 330
ANNUAL_MAX_DAYS = 400
QUARTER_MIN_DAYS = 70
QUARTER_MAX_DAYS = 110
ANNUAL_ANCHORS = 4
QUARTER_ANCHORS = 8

FINANCIAL_TAGS: dict[str, tuple[str, ...]] = {
    "revenue": (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "SalesRevenueNet",
        "Revenues",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueServicesNet",
    ),
    "net_income": ("NetIncomeLoss", "ProfitLoss"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",),
    "eps": ("EarningsPerShareBasic", "EarningsPerShareDiluted"),
    "shareholders_equity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "current_assets": ("AssetsCurrent",),
    "current_liabilities": ("LiabilitiesCurrent",),
    "total_assets": ("Assets",),
    "current_debt": (
        "LongTermDebtCurrent",
        "LongTermDebtAndFinanceLeaseObligationsCurrent",
    ),
    "noncurrent_debt": (
        "LongTermDebtNoncurrent",
        "LongTermDebtAndFinanceLeaseObligationsNoncurrent",
    ),
    "interest_expense": (
        "InterestExpenseNonOperating",
        "InterestAndDebtExpense",
        "InterestExpenseNonOperatingNet",
    ),
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",),
    "capital_expenditures": ("PaymentsToAcquirePropertyPlantAndEquipment",),
}

_ticker_cache: list[dict[str, Any]] = []
_ticker_cache_at = 0.0


def _rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    data = payload.get("data")
    fields = payload.get("fields")
    if isinstance(data, list) and isinstance(fields, list):
        return [dict(zip(fields, row, strict=False)) for row in data if isinstance(row, list)]
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    return []


def _normalized(value: str) -> str:
    return " ".join(value.casefold().replace(".", " ").replace(",", " ").split())


def _resolve_company(rows: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    normalized = _normalized(query)
    ticker_match = next(
        (row for row in rows if str(row.get("ticker", "")).casefold() == query.casefold()),
        None,
    )
    if ticker_match is not None:
        return ticker_match

    exact = [row for row in rows if _normalized(str(row.get("name", ""))) == normalized]
    if len(exact) == 1:
        return exact[0]
    partial = [
        row
        for row in rows
        if normalized in _normalized(str(row.get("name", "")))
        or _normalized(str(row.get("name", ""))) in normalized
    ]
    return partial[0] if len(partial) == 1 else None


def _iter_fact_entries(
    facts: dict[str, Any], tag_names: tuple[str, ...], expected_unit: str
) -> list[dict[str, Any]]:
    for taxonomy in ("us-gaap", "ifrs-full"):
        concepts = facts.get(taxonomy, {})
        for tag in tag_names:
            concept = concepts.get(tag)
            if not isinstance(concept, dict):
                continue
            units = concept.get("units", {})
            entries = units.get(expected_unit, [])
            if isinstance(entries, list) and entries:
                return entries
    return []


def _duration_matches(
    entry: dict[str, Any], anchor: dict[str, Any], allowed_forms: set[str]
) -> bool:
    if entry.get("end") != anchor.get("end"):
        return False
    if entry.get("start") != anchor.get("start"):
        return False
    if entry.get("accn") == anchor.get("accn"):
        return True
    return (
        entry.get("form") in allowed_forms
        and entry.get("fy") == anchor.get("fy")
    )


def _instant_matches(
    entry: dict[str, Any], anchor: dict[str, Any], allowed_forms: set[str]
) -> bool:
    if entry.get("end") != anchor.get("end") or entry.get("start"):
        return False
    if entry.get("accn") == anchor.get("accn"):
        return True
    return entry.get("form") in allowed_forms and entry.get("fy") == anchor.get("fy")


def _period_value(
    facts: dict[str, Any],
    logical_name: str,
    anchor: dict[str, Any],
    *,
    unit: str = "USD",
    instant: bool = False,
    allowed_forms: set[str] = ANNUAL_FORMS,
) -> float | None:
    for entry in _iter_fact_entries(facts, FINANCIAL_TAGS[logical_name], unit):
        matches = (
            _instant_matches(entry, anchor, allowed_forms)
            if instant
            else _duration_matches(entry, anchor, allowed_forms)
        )
        if matches and isinstance(entry.get("val"), (int, float)):
            return float(entry["val"])
    return None


def _revenue_anchors(
    facts: dict[str, Any],
    allowed_forms: set[str],
    min_days: int,
    max_days: int,
    limit: int,
) -> list[dict[str, Any]]:
    entries = _iter_fact_entries(facts, FINANCIAL_TAGS["revenue"], "USD")
    by_end: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if (
            entry.get("form") not in allowed_forms
            or not entry.get("start")
            or not entry.get("end")
        ):
            continue
        try:
            duration = (date.fromisoformat(entry["end"]) - date.fromisoformat(entry["start"])).days
        except ValueError:
            continue
        if not min_days <= duration <= max_days:
            continue
        current = by_end.get(entry["end"])
        if current is None or entry.get("filed", "") > current.get("filed", ""):
            by_end[entry["end"]] = entry
    return sorted(by_end.values(), key=lambda item: item["end"])[-limit:]


def _filing_documents(submissions: dict[str, Any]) -> dict[str, dict[str, str]]:
    recent = submissions.get("filings", {}).get("recent", {})
    accessions = recent.get("accessionNumber", [])
    documents = recent.get("primaryDocument", [])
    forms = recent.get("form", [])
    filed_dates = recent.get("filingDate", [])
    return {
        accession: {"document": document, "form": form, "filed": filed}
        for accession, document, form, filed in zip(
            accessions, documents, forms, filed_dates, strict=False
        )
        if accession and document
    }


class SECCompanyFactsProvider:
    specialties = {Specialty.FINANCIAL}

    async def collect(
        self, company: str, prompt: str, specialty: Specialty
    ) -> list[EvidenceSource]:
        del prompt
        user_agent = settings.sec_user_agent or ""
        if (
            specialty != Specialty.FINANCIAL
            or not user_agent.strip()
            or "your-email@example.com" in user_agent.casefold()
        ):
            return []

        global _ticker_cache, _ticker_cache_at
        headers = {
            "User-Agent": user_agent,
            "Accept": "application/json",
        }
        async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(20.0)) as client:
            now = datetime.now(UTC).timestamp()
            if not _ticker_cache or now - _ticker_cache_at > 86_400:
                response = await client.get(SEC_TICKERS_URL)
                response.raise_for_status()
                _ticker_cache = _rows(response.json())
                _ticker_cache_at = now

            entity = _resolve_company(_ticker_cache, company)
            if entity is None:
                return []
            cik = int(entity["cik"])
            cik_padded = f"{cik:010d}"
            submissions_response = await client.get(
                SEC_SUBMISSIONS_URL.format(cik=cik_padded)
            )
            submissions_response.raise_for_status()
            submissions = submissions_response.json()

            facts_response = await client.get(SEC_COMPANYFACTS_URL.format(cik=cik_padded))
            facts_response.raise_for_status()
            facts_payload = facts_response.json()

        facts = facts_payload.get("facts", {})
        period_specs = [
            (
                "annual",
                ANNUAL_FORMS,
                _revenue_anchors(
                    facts,
                    ANNUAL_FORMS,
                    ANNUAL_MIN_DAYS,
                    ANNUAL_MAX_DAYS,
                    ANNUAL_ANCHORS,
                ),
            ),
            (
                "quarterly",
                QUARTERLY_FORMS,
                _revenue_anchors(
                    facts,
                    QUARTERLY_FORMS,
                    QUARTER_MIN_DAYS,
                    QUARTER_MAX_DAYS,
                    QUARTER_ANCHORS,
                ),
            ),
        ]
        if not any(anchors for _, _, anchors in period_specs):
            return []

        documents = _filing_documents(submissions)
        periods: list[dict[str, Any]] = []
        for period_type, forms, anchors in period_specs:
            for anchor in anchors:
                duration_values = {
                    name: _period_value(facts, name, anchor, allowed_forms=forms)
                    for name in (
                        "revenue",
                        "net_income",
                        "gross_profit",
                        "operating_income",
                        "interest_expense",
                        "operating_cash_flow",
                        "capital_expenditures",
                    )
                }
                duration_values["eps"] = _period_value(
                    facts, "eps", anchor, unit="USD/shares", allowed_forms=forms
                )
                instant_values = {
                    name: _period_value(facts, name, anchor, instant=True, allowed_forms=forms)
                    for name in (
                        "shareholders_equity",
                        "current_assets",
                        "current_liabilities",
                        "total_assets",
                        "current_debt",
                        "noncurrent_debt",
                    )
                }
                current_debt = instant_values.pop("current_debt")
                noncurrent_debt = instant_values.pop("noncurrent_debt")
                total_debt = (
                    current_debt + noncurrent_debt
                    if current_debt is not None and noncurrent_debt is not None
                    else None
                )
                accession = anchor.get("accn", "")
                filing = documents.get(accession, {})
                doc_url = (
                    SEC_ARCHIVES_URL.format(
                        cik=cik,
                        accession=quote(accession.replace("-", "")),
                        document=quote(filing["document"], safe="/._-"),
                    )
                    if accession and filing.get("document")
                    else SEC_COMPANYFACTS_URL.format(cik=cik_padded)
                )
                periods.append(
                    {
                        "anchor": anchor,
                        "filing": filing,
                        "url": doc_url,
                        "period_type": period_type,
                        "values": {
                            **duration_values,
                            **instant_values,
                            "total_debt": total_debt,
                            "period_type": period_type,
                            "period_label": (
                                f"FY{anchor.get('fy', anchor['end'][:4])} "
                                f"{anchor.get('fp', period_type)}"
                            ),
                        },
                    }
                )

        sources: list[EvidenceSource] = []
        for period_type in ("annual", "quarterly"):
            group = [period for period in periods if period["period_type"] == period_type]
            for index, period in enumerate(group):
                values = dict(period["values"])
                anchor = period["anchor"]
                if period_type == "annual":
                    prior = group[index - 1]["values"] if index else {}
                    equity_period = prior
                else:
                    prior = next(
                        (
                            candidate["values"]
                            for candidate in group
                            if candidate["anchor"].get("fy") == anchor.get("fy", 0) - 1
                            and candidate["anchor"].get("fp") == anchor.get("fp")
                        ),
                        {},
                    )
                    equity_period = group[index - 1]["values"] if index else {}
                values["prior_revenue"] = prior.get("revenue")
                values["prior_net_income"] = prior.get("net_income")
                equity = values.get("shareholders_equity")
                prior_equity = equity_period.get("shareholders_equity")
                values["average_equity"] = (
                    (equity + prior_equity) / 2
                    if equity is not None and prior_equity is not None
                    else None
                )
                assets = values.get("total_assets")
                current_liabilities = values.get("current_liabilities")
                values["capital_employed"] = (
                    assets - current_liabilities
                    if assets is not None and current_liabilities is not None
                    else None
                )
                values["ebit"] = values.get("operating_income")

                filing = period["filing"]
                filing_date = filing.get("filed") or anchor.get("filed")
                accession = anchor.get("accn", "")
                source_id = sha256(period["url"].encode()).hexdigest()[:16]
                form = filing.get("form") or anchor.get("form", "SEC filing")
                company_name = entity.get("name", company)
                sources.append(
                    EvidenceSource(
                        id=source_id,
                        title=(
                            f"{company_name} {form} {period_type} period ending {anchor['end']}"
                        ),
                        url=period["url"],
                        publisher="U.S. SEC EDGAR",
                        published_at=(
                            datetime.fromisoformat(filing_date).replace(tzinfo=UTC)
                            if filing_date
                            else None
                        ),
                        as_of_date=date.fromisoformat(anchor["end"]),
                        excerpt=(
                            f"SEC XBRL company facts for {form}; {period_type} period ended "
                            f"{anchor['end']}; accession {accession or 'not available'}. "
                            "Monetary values are USD."
                        ),
                        data=values,
                    )
                )
        annual_sources = [source for source in sources if " annual period ending " in source.title]
        quarterly_sources = [
            source for source in sources if " quarterly period ending " in source.title
        ][-4:]
        return annual_sources[-3:] + quarterly_sources
