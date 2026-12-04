"""Conversation memory: one document per session, partitioned by tenant.

Cosmos container `conversations`, partition key /tenantId, id = sessionId, per-item `ttl` so
conversations expire automatically (the container must have TTL enabled, default -1). The owner
(`userId`) is stored on the document and checked by `owned_conversation` on every read: another
user in the same tenant who guesses a session id gets a 404, not someone else's history."""

from datetime import UTC, datetime
from typing import Any, Protocol

from facility_api.schemas import Conversation, ConversationTurn

MAX_STORED_TURNS = 50


class ConversationRepository(Protocol):
    async def get(self, tenant_id: str, session_id: str) -> Conversation | None: ...
    async def save(self, conversation: Conversation, ttl_days: int) -> None: ...


def new_conversation(tenant_id: str, user_id: str, session_id: str, first_question: str) -> Conversation:
    now = datetime.now(UTC)
    title = first_question if len(first_question) <= 80 else first_question[:77].rsplit(" ", 1)[0] + "..."
    return Conversation(
        id=session_id, tenant_id=tenant_id, user_id=user_id, title=title, created_at=now, updated_at=now
    )


def append_turn(conversation: Conversation, turn: ConversationTurn) -> None:
    conversation.turns = [*conversation.turns, turn][-MAX_STORED_TURNS:]
    conversation.updated_at = turn.at


def history_pairs(conversation: Conversation | None) -> list[tuple[str, str]]:
    """(question, answer summary) pairs for the condense step. Uses the standalone question
    when the earlier turn was itself a follow-up, so context does not get lost after two hops."""
    if conversation is None:
        return []
    return [(t.answer.standalone_question or t.question, t.answer.summary) for t in conversation.turns]


def _to_doc(c: Conversation, ttl_days: int) -> dict[str, Any]:
    return {
        **c.model_dump(mode="json", by_alias=True),
        "tenantId": c.tenant_id,
        "userId": c.user_id,
        "ttl": ttl_days * 86400,
    }


def _from_doc(doc: dict[str, Any]) -> Conversation:
    return Conversation.model_validate(doc)


class InMemoryConversationRepository:
    def __init__(self) -> None:
        self._docs: dict[tuple[str, str], dict[str, Any]] = {}

    async def get(self, tenant_id: str, session_id: str) -> Conversation | None:
        doc = self._docs.get((tenant_id, session_id))
        return _from_doc(doc) if doc else None

    async def save(self, conversation: Conversation, ttl_days: int) -> None:
        self._docs[(conversation.tenant_id, conversation.id)] = _to_doc(conversation, ttl_days)


class CosmosConversationRepository:
    def __init__(self, container: Any) -> None:
        self._c = container

    async def get(self, tenant_id: str, session_id: str) -> Conversation | None:
        from azure.cosmos.exceptions import CosmosResourceNotFoundError

        try:
            doc = await self._c.read_item(session_id, partition_key=tenant_id)
        except CosmosResourceNotFoundError:
            return None
        return _from_doc(doc)

    async def save(self, conversation: Conversation, ttl_days: int) -> None:
        # Last-writer-wins is acceptable: one user drives one session from one device. Use the
        # document etag with match_condition if concurrent writers to a session become possible.
        await self._c.upsert_item(_to_doc(conversation, ttl_days))
