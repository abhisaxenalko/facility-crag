"""Ingestion worker: consumes the Service Bus queue and runs the pipeline.

Deployed as a long-running Azure Container App (no ingress), scaled by a KEDA Service Bus rule on queue length.
Message locks are renewed automatically, so a large file can take longer than the queue lock duration.
Run locally with: uv run facility-worker"""

import asyncio
import json
import logging

from facility_api.config import get_settings
from facility_api.deps import build_container

log = logging.getLogger(__name__)
MAX_DELIVERIES = 5
MAX_LOCK_RENEWAL_SECONDS = 30 * 60


async def _main() -> None:
    from azure.servicebus.aio import AutoLockRenewer, ServiceBusClient

    settings = get_settings()
    if settings.is_local:
        raise SystemExit(
            "In local mode, ingestion runs in-process in the API. The worker is for APP_MODE=azure."
        )
    c = build_container(settings)
    renewer = AutoLockRenewer(max_lock_renewal_duration=MAX_LOCK_RENEWAL_SECONDS)
    async with ServiceBusClient(settings.servicebus_fqdn, c.credential) as sb, renewer:
        async with sb.get_queue_receiver(
            settings.servicebus_ingest_queue, max_wait_time=30, auto_lock_renewer=renewer
        ) as receiver:
            while True:
                batch = await receiver.receive_messages(max_message_count=10, max_wait_time=30)
                if not batch:
                    continue
                for msg in batch:
                    body = json.loads(b"".join(msg.body))
                    try:
                        await c.ingest_document(body["tenantId"], body["documentId"])
                        await receiver.complete_message(msg)
                    except Exception:
                        if msg.delivery_count and msg.delivery_count >= MAX_DELIVERIES:
                            await receiver.dead_letter_message(msg, reason="max deliveries")
                        else:
                            await receiver.abandon_message(msg)


def run() -> None:
    logging.basicConfig(level=get_settings().log_level)
    asyncio.run(_main())
