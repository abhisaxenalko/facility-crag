from datetime import UTC, datetime
from typing import Any, Protocol

from facility_api.schemas import FeedbackRequest


class FeedbackRepository(Protocol):
    async def add(self, tenant_id: str, user_id: str, feedback: FeedbackRequest) -> None: ...


class InMemoryFeedbackRepository:
    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    async def add(self, tenant_id: str, user_id: str, feedback: FeedbackRequest) -> None:
        self.items.append(
            {
                "tenantId": tenant_id,
                "userId": user_id,
                "at": datetime.now(UTC).isoformat(),
                **feedback.model_dump(by_alias=True),
            }
        )


class CosmosFeedbackRepository:
    def __init__(self, container: Any) -> None:
        self._c = container

    async def add(self, tenant_id: str, user_id: str, feedback: FeedbackRequest) -> None:
        import uuid

        await self._c.create_item(
            {
                "id": str(uuid.uuid4()),
                "tenantId": tenant_id,
                "userId": user_id,
                "at": datetime.now(UTC).isoformat(),
                **feedback.model_dump(by_alias=True),
            }
        )
