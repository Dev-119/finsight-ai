from decimal import Decimal, InvalidOperation

type FinancialValue = Decimal | int | float | str | None


def _decimal(value: FinancialValue) -> Decimal | None:
    if value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def safe_divide(
    numerator: FinancialValue, denominator: FinancialValue, *, multiplier: FinancialValue = 1
) -> Decimal | None:
    """Return a deterministic ratio, or None when inputs are missing or the denominator is zero."""
    top = _decimal(numerator)
    bottom = _decimal(denominator)
    factor = _decimal(multiplier)
    if top is None or bottom is None or factor is None or bottom == 0:
        return None
    return top / bottom * factor


def growth_percent(current: FinancialValue, previous: FinancialValue) -> Decimal | None:
    """Growth is undefined when the prior period is missing, zero, or negative."""
    current_value = _decimal(current)
    previous_value = _decimal(previous)
    if current_value is None or previous_value is None or previous_value <= 0:
        return None
    return (current_value - previous_value) / previous_value * Decimal("100")


def calculate_financial_metrics(values: dict[str, FinancialValue]) -> dict[str, Decimal | None]:
    """Calculate common ratios from source values; capex is treated as a positive outflow."""
    operating_cash_flow = _decimal(values.get("operating_cash_flow"))
    capital_expenditures = _decimal(values.get("capital_expenditures"))
    free_cash_flow = (
        operating_cash_flow - abs(capital_expenditures)
        if operating_cash_flow is not None and capital_expenditures is not None
        else None
    )

    return {
        "revenue_growth_pct": growth_percent(
            values.get("revenue"), values.get("prior_revenue")
        ),
        "net_profit_growth_pct": growth_percent(
            values.get("net_income"), values.get("prior_net_income")
        ),
        "gross_profit_margin_pct": safe_divide(
            values.get("gross_profit"), values.get("revenue"), multiplier=100
        ),
        "operating_profit_margin_pct": safe_divide(
            values.get("operating_income"), values.get("revenue"), multiplier=100
        ),
        "net_profit_margin_pct": safe_divide(
            values.get("net_income"), values.get("revenue"), multiplier=100
        ),
        "eps": _decimal(values.get("eps")),
        "roe_pct": safe_divide(
            values.get("net_income"), values.get("average_equity"), multiplier=100
        ),
        "roce_pct": safe_divide(
            values.get("ebit"), values.get("capital_employed"), multiplier=100
        ),
        "debt_to_equity": safe_divide(
            values.get("total_debt"), values.get("shareholders_equity")
        ),
        "current_ratio": safe_divide(
            values.get("current_assets"), values.get("current_liabilities")
        ),
        "interest_coverage": safe_divide(values.get("ebit"), values.get("interest_expense")),
        "operating_cash_flow": operating_cash_flow,
        "free_cash_flow": free_cash_flow,
    }
