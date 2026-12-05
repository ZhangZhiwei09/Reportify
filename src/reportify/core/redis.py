"""Redis connectivity probe for readiness (M18).

Redis is optional: it only matters when the queue/fan-out is enabled. Kept here
rather than in ``core/db.py`` so the database probe stays dependency-free.
"""

from __future__ import annotations

import logging

import redis.asyncio as redis_async

logger = logging.getLogger(__name__)


async def check_redis(redis_url: str, *, wait_seconds: float = 2.0) -> bool:
    """Return True when a PING succeeds within ``wait_seconds``."""
    client = redis_async.from_url(
        redis_url,
        socket_connect_timeout=wait_seconds,
        socket_timeout=wait_seconds,
    )
    try:
        return bool(await client.ping())
    except Exception:  # noqa: BLE001 - readiness must answer, not raise
        logger.warning("redis readiness check failed", exc_info=True)
        return False
    finally:
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
