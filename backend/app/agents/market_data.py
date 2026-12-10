"""Alpha Vantage symbol lookup and historical daily-price provider."""

from copy import deepcopy
from datetime import date
from hashlib import sha256
from math import isfinite
from time import time
from typing import Any

import httpx

from app.agents.market_calculations import calculate_market_metrics
from app.agents.schemas import EvidenceSource, Specialty
from app.core.config import settings

API_URL = "https://www.alphavantage.co/query"
DOCS_URL = "https://www.alphavantage.co/documentation/#daily"
CACHE_TTL_SECONDS = 3600
_cache: dict[str, tuple[float, list[EvidenceSource]]] = {}
_symbol_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _clean_symbol_match(query: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    matches = payload.get("bestMatches", [])
    if not isinstance(matches, list):
        return None
    normalized_query = " ".join(query.casefold().split())
    normalized_ticker = query.strip().upper()
    candidates = [match for match in matches if isinstance(match, dict)]
    for match in candidates:
        if str(match.get("1. symbol", "")).strip().upper() == normalized_ticker:
            return match
    for match in candidates:
        if " ".join(str(match.get("2. name", "")).casefold().split()) == normalized_query:
            return match
    partial_matches = [
        match
        for match in candidates
        if normalized_query
        in " ".join(str(match.get("2. name", "")).casefold().split())
        or " ".join(str(match.get("2. name", "")).casefold().split()) in normalized_query
    ]
    if len(partial_matches) == 1:
        return partial_matches[0]
    return next(
        (
            match
            for match in candidates
            if _parse_score(match.get("9. matchScore")) >= 0.85
        ),
        None,
    )


async def resolve_alpha_symbol(
    client: httpx.AsyncClient, query: str, api_key: str
) -> dict[str, Any] | None:
    """Resolve a company query once and cache its Alpha Vantage symbol metadata."""
    cleaned = query.strip()
    if (
        cleaned
        and cleaned == cleaned.upper()
        and len(cleaned) <= 24
        and not any(character.isspace() for character in cleaned)
        and all(character.isalnum() or character in ".-_" for character in cleaned)
    ):
        return {
            "1. symbol": cleaned,
            "2. name": cleaned,
            "4. region": "region not specified",
            "8. currency": "provider currency not specified",
        }

    cache_key = cleaned.casefold()
    cached = _symbol_cache.get(cache_key)
    if cached is not None and time() - cached[0] < CACHE_TTL_SECONDS:
        return deepcopy(cached[1])
    response = await client.get(
        API_URL,
        params={"function": "SYMBOL_SEARCH", "keywords": cleaned, "apikey": api_key},
    )
    response.raise_for_status()
    match = _clean_symbol_match(cleaned, response.json())
    _symbol_cache[cache_key] = (time(), match)
    return deepcopy(match)


def _parse_score(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _parse_daily_series(payload: dict[str, Any]) -> list[dict[str, float | str]]:
    series_key = next(
        (key for key in payload if key.startswith("Time Series (Daily)")), None
    )
    raw_series = payload.get(series_key, {}) if series_key else {}
    if not isinstance(raw_series, dict):
        return []
    prices: list[dict[str, float | str]] = []
    for day, values in raw_series.items():
        if not isinstance(values, dict):
            continue
        try:
            open_price = float(values["1. open"])
            high_price = float(values["2. high"])
            low_price = float(values["3. low"])
            close_price = float(values["4. close"])
            volume = float(values["5. volume"])
            if not all(
                isfinite(value)
                for value in (open_price, high_price, low_price, close_price, volume)
            ):
                continue
            prices.append(
                {
                    "date": date.fromisoformat(day).isoformat(),
                    "open": open_price,
                    "high": high_price,
                    "low": low_price,
                    "close": close_price,
                    "volume": volume,
                }
            )
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(prices, key=lambda point: str(point["date"]))


class AlphaVantageMarketProvider:
    specialties = {Specialty.MARKET}

    async def collect(
        self, company: str, prompt: str, specialty: Specialty
    ) -> list[EvidenceSource]:
        del prompt
        if specialty != Specialty.MARKET or settings.alpha_vantage_api_key is None:
            return []

        cache_key = company.strip().casefold()
        cached = _cache.get(cache_key)
        if cached is not None and time() - cached[0] < CACHE_TTL_SECONDS:
            return deepcopy(cached[1])

        api_key = settings.alpha_vantage_api_key.get_secret_value()
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as client:
            symbol_match = await resolve_alpha_symbol(client, company, api_key)
            if symbol_match is None:
                return []

            symbol = str(symbol_match.get("1. symbol", "")).strip()
            if not symbol:
                return []
            prices_response = await client.get(
                API_URL,
                params={
                    "function": "TIME_SERIES_DAILY",
                    "symbol": symbol,
                    "outputsize": "compact",
                    "apikey": api_key,
                },
            )
            prices_response.raise_for_status()
            prices_payload = prices_response.json()

        prices = _parse_daily_series(prices_payload)
        if not prices:
            return []
        metrics = calculate_market_metrics(prices)
        latest_date = str(metrics["latest_price_date"])
        company_name = str(symbol_match.get("2. name") or symbol)
        region = str(symbol_match.get("4. region") or "region not specified")
        source_id = sha256(f"alpha-vantage:{symbol}:{latest_date}".encode()).hexdigest()[:16]
        source = EvidenceSource(
            id=source_id,
            title=f"{company_name} ({symbol}) historical daily prices through {latest_date}",
            url=DOCS_URL,
            publisher="Alpha Vantage",
            as_of_date=date.fromisoformat(latest_date),
            excerpt=(
                f"Daily historical OHLCV data for {symbol} ({region}); latest observation "
                f"{latest_date}. This is historical daily data, not a real-time quote. "
                "Close values are raw (as-traded), not adjusted for corporate actions."
            ),
            data={
                "symbol": symbol,
                "company_name": company_name,
                "region": region,
                "currency": str(
                    symbol_match.get("8. currency") or "provider currency not specified"
                ),
                "historical": True,
                "adjusted": False,
                "price_series": prices,
            },
        )
        _cache[cache_key] = (time(), [source])
        return [source]
