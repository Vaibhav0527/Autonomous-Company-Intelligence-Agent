"""Persistent SSE EventBus supporting multiple subscribers and Last-Event-ID replay."""

import asyncio
from collections import defaultdict
from contextlib import suppress
from typing import Any

from backend.app.database.models import AgentEventRecord
from backend.app.database.repository import ResearchRepository


def format_sse_event(record: AgentEventRecord) -> dict[str, Any]:
    """Convert an AgentEventRecord into a serializable SSE payload dict."""
    return {
        "event_id": record.id,
        "job_id": record.job_id,
        "attempt_number": record.attempt_number,
        "domain": record.domain,
        "stage": record.stage,
        "message": record.message,
        "pages_visited": record.pages_visited,
        "completed_domains": record.completed_domains,
        "total_domains": record.total_domains,
        "timestamp": record.timestamp.isoformat(),
    }


class EventBus:
    """In-process pub/sub event bus backed by SQLite persistence for replay."""

    def __init__(self, repository: ResearchRepository) -> None:
        self._repo = repository
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def publish(
        self,
        *,
        job_id: str,
        stage: str,
        message: str,
        attempt_number: int = 1,
        domain: str | None = None,
        pages_visited: int = 0,
        completed_domains: int = 0,
        total_domains: int = 0,
    ) -> dict[str, Any]:
        """Persist event to SQLite first, then fan out to active subscribers."""
        record = self._repo.append_event(
            job_id=job_id,
            attempt_number=attempt_number,
            stage=stage,
            message=message,
            domain=domain,
            pages_visited=pages_visited,
            completed_domains=completed_domains,
            total_domains=total_domains,
        )
        payload = format_sse_event(record)
        for queue in list(self._subscribers.get(job_id, ())):
            with suppress(asyncio.QueueFull):
                queue.put_nowait(payload)
        return payload

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]]:
        """Register a new subscriber queue for the given job."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers[job_id].add(queue)
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove a subscriber queue cleanly on disconnect."""
        subs = self._subscribers.get(job_id)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(job_id, None)

    def replay_since(self, job_id: str, after_event_id: int = 0) -> list[dict[str, Any]]:
        """Load persisted events after `after_event_id` for SSE reconnection."""
        records = self._repo.get_events_since(job_id, after_event_id=after_event_id)
        return [format_sse_event(r) for r in records]
