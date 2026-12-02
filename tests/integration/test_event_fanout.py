from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from reportify.core.events import EventBroker, RedisFanout, RunEventView

REDIS_URL = os.getenv("REPORTIFY_TEST_REDIS_URL")

pytestmark = pytest.mark.skipif(
    not REDIS_URL,
    reason="REPORTIFY_TEST_REDIS_URL is not set",
)


async def test_event_published_in_one_process_reaches_another() -> None:
    import redis.asyncio as redis_async

    assert REDIS_URL is not None
    publisher_redis = redis_async.from_url(REDIS_URL, decode_responses=True)
    subscriber_redis = redis_async.from_url(REDIS_URL, decode_responses=True)
    publisher = EventBroker(fanout=RedisFanout(publisher_redis))
    subscriber = EventBroker(fanout=RedisFanout(subscriber_redis))
    run_id = uuid4()

    try:
        async with subscriber.subscribe(run_id) as queue:
            await asyncio.sleep(0.1)  # let the pubsub subscription attach
            await publisher.publish(
                RunEventView(
                    run_id=run_id,
                    sequence=1,
                    event_type="plan",
                    payload={"goal": "跨进程事件"},
                    created_at=datetime.now(UTC),
                )
            )
            event = await asyncio.wait_for(queue.get(), timeout=5)

        assert event is not None
        assert event.sequence == 1
        assert event.event_type == "plan"
        assert event.payload["goal"] == "跨进程事件"
    finally:
        await publisher_redis.aclose()
        await subscriber_redis.aclose()


async def test_terminal_event_closes_the_stream() -> None:
    import redis.asyncio as redis_async

    assert REDIS_URL is not None
    publisher_redis = redis_async.from_url(REDIS_URL, decode_responses=True)
    subscriber_redis = redis_async.from_url(REDIS_URL, decode_responses=True)
    publisher = EventBroker(fanout=RedisFanout(publisher_redis))
    subscriber = EventBroker(fanout=RedisFanout(subscriber_redis))
    run_id = uuid4()

    try:
        async with subscriber.subscribe(run_id) as queue:
            await asyncio.sleep(0.1)
            await publisher.publish(
                RunEventView(
                    run_id=run_id,
                    sequence=2,
                    event_type="run_completed",
                    payload={"status": "succeeded"},
                    created_at=datetime.now(UTC),
                )
            )
            event = await asyncio.wait_for(queue.get(), timeout=5)
            assert event is not None and event.sequence == 2
            assert await asyncio.wait_for(queue.get(), timeout=5) is None
    finally:
        await publisher_redis.aclose()
        await subscriber_redis.aclose()
