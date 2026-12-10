import asyncio
from collections.abc import Awaitable, Callable

import httpx
from openai import APIConnectionError, APITimeoutError, InternalServerError, RateLimitError


def _is_transient(error: Exception) -> bool:
    if isinstance(
        error,
        (
            httpx.TimeoutException,
            httpx.NetworkError,
            APIConnectionError,
            APITimeoutError,
            RateLimitError,
            InternalServerError,
        ),
    ):
        return True
    return isinstance(error, httpx.HTTPStatusError) and (
        error.response.status_code == 429 or error.response.status_code >= 500
    )


async def retry_transient[T](
    operation: Callable[[], Awaitable[T]], *, attempts: int = 3
) -> T:
    """Retry transient provider failures with short exponential backoff."""
    for attempt in range(attempts):
        try:
            return await operation()
        except Exception as exc:
            if attempt + 1 >= attempts or not _is_transient(exc):
                raise
            await asyncio.sleep(0.4 * (2**attempt))
    raise RuntimeError("Retry operation ended without a result.")
