"""Bounded asynchronous retry helper for known transient failures."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class LLMTimeoutError(TimeoutError):
    """Raised by an LLM adapter when a request times out."""


class PageLoadError(TimeoutError):
    """Raised by a browser adapter when a page fails to load transiently."""


async def retry_async(
    operation: Callable[[], Awaitable[T]],
    *,
    retry_on: tuple[type[Exception], ...],
    max_attempts: int,
    initial_delay_seconds: float,
    max_delay_seconds: float,
    multiplier: float,
) -> T:
    """Retry only explicitly classified transient exceptions with capped backoff."""
    delay = initial_delay_seconds
    for attempt in range(max_attempts):
        try:
            return await operation()
        except retry_on:
            if attempt + 1 == max_attempts:
                raise
            await asyncio.sleep(min(delay, max_delay_seconds))
            delay = min(delay * multiplier, max_delay_seconds)

    raise RuntimeError("retry_async exhausted without executing an attempt")
