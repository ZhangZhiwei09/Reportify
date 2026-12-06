"""Run event persistence and fan-out.

Every event is written to ``run_event`` *before* it is pushed to subscribers, so
the SSE endpoint can always rebuild the stream from PostgreSQL (02 §11). When runs
execute in another process (M13), a Redis fan-out carries live events to the API
process; the database stays the single source of truth.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reportify.core.jsonable import jsonable
from reportify.db.models import RunEvent

logger = logging.getLogger(__name__)

CHANNEL_PREFIX = "reportify:run:"



EventType = Literal[
    "run_started",
    "plan",
    "model_request",
    "tool_call",
    "tool_result",
    "usage",
    "approval_required",
    "report_generated",
    "run_completed",
    "error",
]

TERMINAL_EVENTS: frozenset[str] = frozenset({"run_completed", "error"})

_MAX_SEQUENCE_ATTEMPTS = 3


@dataclass(frozen=True)
class RunEventView:
    """Detached event row; safe to hand to SSE writers."""

    run_id: UUID
    sequence: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": str(self.run_id),
            "sequence": self.sequence,
            "event_type": self.event_type,
            "payload": self.payload,
            "created_at": self.created_at.isoformat(),
        }


class EventFanout(Protocol):
    """Cross-process fan-out; the database remains the source of truth."""

    async def publish(self, event: RunEventView) -> None: ...

    def listen(self, run_id: UUID) -> AsyncIterator[RunEventView]: ...


class RedisFanout:
    """Redis Pub/Sub fan-out for the ARQ worker topology (M13)."""

    def __init__(self, redis: Any) -> None:
        self._redis = redis

    async def publish(self, event: RunEventView) -> None:
        try:
            await self._redis.publish(
                CHANNEL_PREFIX + str(event.run_id),
                json.dumps(event.to_dict(), ensure_ascii=False, default=str),
            )
        except Exception:  # noqa: BLE001 - live push is best-effort
            logger.warning(
                "run event fan-out failed",
                extra={"run_id": str(event.run_id), "sequence": event.sequence},
                exc_info=True,
            )

    async def listen(self, run_id: UUID) -> AsyncIterator[RunEventView]:
        channel = CHANNEL_PREFIX + str(run_id)
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(channel)
        try:
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                data = json.loads(message["data"])
                yield RunEventView(
                    run_id=UUID(data["run_id"]),
                    sequence=int(data["sequence"]),
                    event_type=data["event_type"],
                    payload=data["payload"],
                    created_at=datetime.fromisoformat(data["created_at"]),
                )
        finally:
            with contextlib.suppress(Exception):
                await pubsub.unsubscribe(channel)
            with contextlib.suppress(Exception):
                await pubsub.aclose()


class EventBroker:
    """Per-run fan-out to in-process subscribers, optionally bridged via Redis."""

    def __init__(self, fanout: EventFanout | None = None) -> None:
        self._subscribers: dict[UUID, set[asyncio.Queue[RunEventView | None]]] = {}
        self._fanout = fanout

    @property
    def fanout(self) -> EventFanout | None:
        return self._fanout

    @contextlib.asynccontextmanager
    async def subscribe(
        self,
        run_id: UUID,
    ) -> AsyncIterator[asyncio.Queue[RunEventView | None]]:
        queue: asyncio.Queue[RunEventView | None] = asyncio.Queue()
        self._subscribers.setdefault(run_id, set()).add(queue)
        relay: asyncio.Task[None] | None = None
        if self._fanout is not None:
            relay = asyncio.create_task(
                self._relay(run_id, queue),
                name=f"fanout-{run_id}",
            )
        try:
            yield queue
        finally:
            subscribers = self._subscribers.get(run_id)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(run_id, None)
            if relay is not None:
                relay.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await relay

    async def publish(self, event: RunEventView) -> None:
        self._publish_local(event)
        if self._fanout is not None:
            await self._fanout.publish(event)

    def _publish_local(self, event: RunEventView) -> None:
        for queue in self._subscribers.get(event.run_id, ()):
            queue.put_nowait(event)

    def close(self, run_id: UUID) -> None:
        """Signal end-of-stream to every current subscriber."""
        for queue in self._subscribers.get(run_id, ()):
            queue.put_nowait(None)

    async def _relay(
        self,
        run_id: UUID,
        queue: asyncio.Queue[RunEventView | None],
    ) -> None:
        fanout = self._fanout
        if fanout is None:
            return
        try:
            async for event in fanout.listen(run_id):
                queue.put_nowait(event)
                if event.event_type in TERMINAL_EVENTS:
                    queue.put_nowait(None)
                    return
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - SSE falls back to replay + heartbeat
            logger.warning(
                "run event relay failed",
                extra={"run_id": str(run_id)},
                exc_info=True,
            )


class EventPublisher:
    """Writes run events with a monotonic per-run sequence."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        broker: EventBroker,
    ) -> None:
        self._session_factory = session_factory
        self._broker = broker

    @property
    def broker(self) -> EventBroker:
        return self._broker

    async def publish(
        self,
        run_id: UUID,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
    ) -> RunEventView:
        body = jsonable(payload or {})
        last_error: IntegrityError | None = None
        for _ in range(_MAX_SEQUENCE_ATTEMPTS):
            async with self._session_factory() as session:
                sequence = await self._next_sequence(session, run_id)
                row = RunEvent(
                    run_id=run_id,
                    sequence=sequence,
                    event_type=event_type,
                    payload=body,
                )
                session.add(row)
                try:
                    await session.commit()
                except IntegrityError as exc:  # concurrent writer took the sequence
                    await session.rollback()
                    last_error = exc
                    continue

                event = RunEventView(
                    run_id=run_id,
                    sequence=sequence,
                    event_type=event_type,
                    payload=body,
                    created_at=row.created_at,
                )
                break
        else:  # pragma: no cover - only reachable under sustained contention
            raise RuntimeError(f"could not allocate run_event sequence: {last_error}")

        await self._broker.publish(event)
        if event_type in TERMINAL_EVENTS:
            self._broker.close(run_id)
        return event

    async def replay(self, run_id: UUID, after_sequence: int = 0) -> list[RunEventView]:
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(RunEvent)
                    .where(RunEvent.run_id == run_id, RunEvent.sequence > after_sequence)
                    .order_by(RunEvent.sequence)
                )
            ).scalars()
            return [
                RunEventView(
                    run_id=row.run_id,
                    sequence=row.sequence,
                    event_type=row.event_type,
                    payload=row.payload,
                    created_at=row.created_at,
                )
                for row in rows
            ]

    @staticmethod
    async def _next_sequence(session: AsyncSession, run_id: UUID) -> int:
        current = await session.scalar(
            select(func.coalesce(func.max(RunEvent.sequence), 0)).where(RunEvent.run_id == run_id)
        )
        return int(current or 0) + 1
