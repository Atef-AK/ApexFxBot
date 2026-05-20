"""
Async retry decorator with exponential backoff + jitter.
"""
from __future__ import annotations

import asyncio
import functools
import random
from typing import Callable, Tuple, Type

from apex_fx_bot.utils.logging_config import get_logger

log = get_logger(__name__)


def async_retry(
    exceptions: Tuple[Type[BaseException], ...] = (Exception,),
    *,
    attempts: int = 5,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    jitter: float = 0.3,
):
    def decorator(func: Callable):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            attempt = 0
            while True:
                try:
                    return await func(*args, **kwargs)
                except exceptions as exc:
                    attempt += 1
                    if attempt >= attempts:
                        log.error(
                            "async_retry: max attempts exceeded for %s: %s",
                            func.__name__, exc,
                        )
                        raise
                    delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                    delay = delay * (1 + random.uniform(-jitter, jitter))
                    log.warning(
                        "async_retry: %s failed (%s/%s) -> retry in %.2fs: %s",
                        func.__name__, attempt, attempts, delay, exc,
                    )
                    await asyncio.sleep(delay)
        return wrapper
    return decorator
