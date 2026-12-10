"""Annual and quarterly normalized financial statements from Alpha Vantage."""

import asyncio
import math
from datetime import UTC, date, datetime
from hashlib import sha256
from typing import Any

import httpx

from app.agents.market_data import API_URL, resolve_alpha_symbol
from app.agents.schemas import EvidenceSource, Specialty
from app.core.config import settings

STATEMENT_FUNCTIONS = {
    "income": "INCOME_STATEMENT",
    "balance": "BALANCE_SHEET",
    "cash": "CASH_FLOW",
}
SOURCE_URL = "https://www.alphavantage.co/documentation/#fundamentals"
ANNUAL_SOURCE_LIMIT = 4
QUARTERLY_SOURCE_LIMIT = 8
ANNUAL_VISIBLE_LIMIT = 3
QUARTERLY_VISIBLE_LIMIT = 4


def _number(record: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        value = record.get(key)
        if value in (None, "None", "-", ""):
            continue
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(parsed):
            return parsed
    return None


def _reports(payload: dict[str, Any], period: str) -> dict[str, dict[str, Any]]:
    rows = payload.get(f"{period}Reports", [])
    if not isinstance(rows, list):
        return {}
    return {
        str(row["fiscalDateEnding"]): row
        for row in rows
        if isinstance(row, dict) and row.get("fiscalDateEnding")
    }


def _period_record(
    income: dict[str, Any], balance: dict[str, Any], cash: dict[str, Any]
) -> dict[str, Any]:
    current_debt = _number(
        balance,
        ("shortTermDebt", "currentLongTermDebt", "shortTermBorrowings"),
    )
    noncurrent_debt = _number(
        balance,
        ("longTermDebtNoncurrent", "longTermDebt", "longTermBorrowings"),
    )
    direct_total_debt = _number(balance, ("shortLongTermDebtTotal", "totalDebt"))
    if direct_total_debt is None:
        parts = [amount for amount in (current_debt, noncurrent_debt) if amount is not None]
        direct_total_debt = sum(parts) if parts else None

    return {
        "revenue": _number(income, ("totalRevenue", "operatingRevenue", "revenue")),
        "net_income": _number(income, ("netIncome", "netIncomeFromContinuingOperations")),
        "gross_profit": _number(income, ("grossProfit",)),
        "operating_income": _number(income, ("operatingIncome", "incomeFromOperations")),
        "eps": _number(income, ("reportedEPS", "dilutedEPS", "basicEPS")),
        "interest_expense": _number(
            income, ("interestExpense", "interestAndDebtExpense", "interestExpenseNonOperating")
        ),
        "shareholders_equity": _number(
            balance, ("totalShareholderEquity", "totalStockholdersEquity", "shareholderEquity")
        ),
        "current_assets": _number(balance, ("totalCurrentAssets", "currentAssets")),
        "current_liabilities": _number(
            balance, ("totalCurrentLiabilities", "currentLiabilities")
        ),
        "total_assets": _number(balance, ("totalAssets",)),
        "current_debt": current_debt,
        "noncurrent_debt": noncurrent_debt,
        "total_debt": direct_total_debt,
        "operating_cash_flow": _number(cash, ("operatingCashflow", "operatingCashFlow")),
        "capital_expenditures": _number(
            cash, ("capitalExpenditures", "capitalExpenditure")
        ),
    }


def _prior_year_key(current_key: str, records: dict[str, dict[str, Any]]) -> str | None:
    try:
        current_date = date.fromisoformat(current_key)
    except ValueError:
        return None
    candidates: list[date] = []
    for key in records:
        try:
            candidate = date.fromisoformat(key)
        except ValueError:
            continue
        if candidate.year == current_date.year - 1 and candidate.month == current_date.month:
            candidates.append(candidate)
    if not candidates:
        return None
    closest = min(candidates, key=lambda candidate: abs(candidate.day - current_date.day))
    return closest.isoformat()


class AlphaVantageFinancialProvider:
    specialties = {Specialty.FINANCIAL}
    fallback = True

    async def collect(
        self, company: str, prompt: str, specialty: Specialty
    ) -> list[EvidenceSource]:
        del prompt
        if specialty != Specialty.FINANCIAL or settings.alpha_vantage_api_key is None:
            return []

        api_key = settings.alpha_vantage_api_key.get_secret_value()
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
            symbol_match = await resolve_alpha_symbol(client, company, api_key)
            if symbol_match is None:
                return []
            symbol = str(symbol_match.get("1. symbol") or "").strip()
            if not symbol:
                return []
            payloads = await asyncio.gather(
                *(
                    client.get(
                        API_URL,
                        params={"function": function, "symbol": symbol, "apikey": api_key},
                    )
                    for function in STATEMENT_FUNCTIONS.values()
                )
            )
            for response in payloads:
                response.raise_for_status()
            income_payload, balance_payload, cash_payload = [
                response.json() for response in payloads
            ]

        if any(
            "Error Message" in payload or "Information" in payload or "Note" in payload
            for payload in (income_payload, balance_payload, cash_payload)
        ):
            return []

        company_name = str(symbol_match.get("2. name") or company)
        currency = str(income_payload.get("reportedCurrency") or "provider currency unspecified")
        sources: list[EvidenceSource] = []
        for period_type, limit, visible_limit in (
            ("annual", ANNUAL_SOURCE_LIMIT, ANNUAL_VISIBLE_LIMIT),
            ("quarterly", QUARTERLY_SOURCE_LIMIT, QUARTERLY_VISIBLE_LIMIT),
        ):
            income_records = _reports(income_payload, period_type)
            balance_records = _reports(balance_payload, period_type)
            cash_records = _reports(cash_payload, period_type)
            ordered_dates = sorted(income_records)[-limit:]
            all_income = _reports(income_payload, period_type)
            for index, period_end in enumerate(ordered_dates):
                income = income_records[period_end]
                values = _period_record(
                    income,
                    balance_records.get(period_end, {}),
                    cash_records.get(period_end, {}),
                )
                if period_type == "annual":
                    prior_key = ordered_dates[index - 1] if index else None
                    prior_period = (
                        _period_record(
                            income_records[prior_key],
                            balance_records.get(prior_key, {}),
                            cash_records.get(prior_key, {}),
                        )
                        if prior_key
                        else {}
                    )
                    equity_period = prior_period
                else:
                    prior_year_key = _prior_year_key(period_end, all_income)
                    prior_income = all_income.get(prior_year_key or "", {})
                    prior_net_income = _number(
                        prior_income, ("netIncome", "netIncomeFromContinuingOperations")
                    )
                    prior_revenue = _number(
                        prior_income, ("totalRevenue", "operatingRevenue", "revenue")
                    )
                    previous_period = ordered_dates[index - 1] if index else None
                    equity_period = (
                        _period_record(
                            income_records[previous_period],
                            balance_records.get(previous_period, {}),
                            cash_records.get(previous_period, {}),
                        )
                        if previous_period
                        else {}
                    )
                    prior_period = {
                        "revenue": prior_revenue,
                        "net_income": prior_net_income,
                    }

                equity = values.get("shareholders_equity")
                prior_equity = equity_period.get("shareholders_equity")
                values.update(
                    {
                        "prior_revenue": prior_period.get("revenue"),
                        "prior_net_income": prior_period.get("net_income"),
                        "average_equity": (
                            (equity + prior_equity) / 2
                            if equity is not None and prior_equity is not None
                            else None
                        ),
                        "capital_employed": (
                            values["total_assets"] - values["current_liabilities"]
                            if values["total_assets"] is not None
                            and values["current_liabilities"] is not None
                            else None
                        ),
                        "ebit": values["operating_income"],
                        "period_type": period_type,
                        "period_label": f"{period_type.title()} period ending {period_end}",
                        "currency": currency,
                        "symbol": symbol,
                    }
                )
                if not any(values[key] is not None for key in ("revenue", "net_income")):
                    continue
                if index < len(ordered_dates) - visible_limit:
                    continue

                source_key = f"alpha-financials:{symbol}:{period_type}:{period_end}"
                source_id = sha256(source_key.encode()).hexdigest()[:16]
                reported_date = income.get("reportedDate") or period_end
                try:
                    published_at = datetime.fromisoformat(str(reported_date)).replace(tzinfo=UTC)
                except ValueError:
                    published_at = None
                sources.append(
                    EvidenceSource(
                        id=source_id,
                        title=(
                            f"{company_name} {period_type} financial statements "
                            f"ending {period_end}"
                        ),
                        url=SOURCE_URL,
                        publisher="Alpha Vantage",
                        published_at=published_at,
                        as_of_date=date.fromisoformat(period_end),
                        excerpt=(
                            f"Normalized annual and quarterly financial statement fields for "
                            f"{company_name} ({symbol}), period ended {period_end}. Values are "
                            f"reported in {currency}."
                        ),
                        data=values,
                    )
                )
        return sources
