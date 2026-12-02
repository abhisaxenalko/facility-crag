import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol

log = logging.getLogger(__name__)


class IngestQueue(Protocol):
    async def enqueue(self, tenant_id: str, document_id: str) -> None: ...


class InProcessIngestQueue:
    """Local dev: runs ingestion as a background task in the API process."""

    def __init__(self, handler: Callable[[str, str], Awaitable[None]]) -> None:
        self._handler = handler
        self._tasks: set[asyncio.Task[None]] = set()

    async def enqueue(self, tenant_id: str, document_id: str) -> None:
        task = asyncio.create_task(self._run(tenant_id, document_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, tenant_id: str, document_id: str) -> None:
        try:
            await self._handler(tenant_id, document_id)
        except Exception:
            log.exception("Local ingestion failed for %s", document_id)

    async def drain(self) -> None:
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)


class ServiceBusIngestQueue:
    def __init__(self, fqdn: str, queue: str, credential: object) -> None:
        from azure.servicebus.aio import ServiceBusClient

        self._client = ServiceBusClient(fqdn, credential)  # type: ignore[arg-type]
        self._queue = queue

    async def enqueue(self, tenant_id: str, document_id: str) -> None:
        from azure.servicebus import ServiceBusMessage

        msg = ServiceBusMessage(
            json.dumps({"tenantId": tenant_id, "documentId": document_id}),
            message_id=f"{tenant_id}:{document_id}",  # duplicate detection
            content_type="application/json",
        )
        async with self._client.get_queue_sender(self._queue) as sender:
            await sender.send_messages(msg)
