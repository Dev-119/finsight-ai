from collections.abc import Sequence
from math import isfinite, sqrt
from statistics import stdev
from typing import Any


def _return_percent(newer: float | None, older: float | None) -> float | None:
    if newer is None or older is None or older == 0:
        return None
    return (newer / older - 1) * 100


def calculate_market_metrics(
    prices: Sequence[dict[str, Any]],
) -> dict[str, float | str | None]:
    """Calculate historical close-to-close returns, annualized volatility, and drawdown."""
    valid = [
        (str(point["date"]), float(point["close"]))
        for point in prices
        if point.get("date")
        and isinstance(point.get("close"), (int, float))
        and isfinite(float(point["close"]))
    ]
    valid.sort(key=lambda point: point[0])
    if not valid:
        return {}

    closes = [close for _, close in valid]
    latest_date, latest_close = valid[-1]
    daily_returns = [
        later / earlier - 1
        for earlier, later in zip(closes, closes[1:], strict=False)
        if earlier != 0
    ]
    vol_window = daily_returns[-20:]
    annualized_volatility = (
        stdev(vol_window) * sqrt(252) * 100 if len(vol_window) >= 2 else None
    )
    peak = closes[0]
    worst_drawdown = 0.0
    for close in closes:
        peak = max(peak, close)
        if peak != 0:
            worst_drawdown = min(worst_drawdown, (close / peak - 1) * 100)

    return {
        "latest_close": latest_close,
        "latest_price_date": latest_date,
        "return_1d_pct": _return_percent(closes[-1], closes[-2]) if len(closes) >= 2 else None,
        "return_1w_pct": _return_percent(closes[-1], closes[-6]) if len(closes) >= 6 else None,
        "return_1m_pct": _return_percent(closes[-1], closes[-22]) if len(closes) >= 22 else None,
        "return_3m_pct": _return_percent(closes[-1], closes[-64]) if len(closes) >= 64 else None,
        "annualized_volatility_20d_pct": annualized_volatility,
        "max_drawdown_pct": worst_drawdown,
        "observations": float(len(valid)),
    }
