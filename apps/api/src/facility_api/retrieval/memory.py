"""In-memory knowledge store for local dev and tests (keyword scoring, tenant-partitioned)."""

import json
import math
import re
from collections import Counter
from pathlib import Path

from facility_api.schemas import Tenant

from .base import Chunk, Passage, SearchScope

_WORD = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    "a an the is are was be to of and or in on at for with not but it its this that by from as "
    "my our your i we you how what why when do does did can should".split()
)


def tokens(text: str) -> list[str]:
    return [t for t in _WORD.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


class InMemoryKnowledgeStore:
    def __init__(self) -> None:
        self._by_tenant: dict[str, dict[str, Chunk]] = {}

    async def search(self, tenant: Tenant, query: str, scope: SearchScope, top_k: int) -> list[Passage]:
        chunks = self._by_tenant.get(tenant.id, {}).values()  # tenant partition: never crosses tenants
        q = Counter(tokens(query))
        if not q:
            return []
        n = max(1, len(chunks))
        df: Counter[str] = Counter()
        for c in chunks:
            df.update(set(tokens(c.title + " " + c.content)))
        scored: list[tuple[float, Chunk]] = []
        for c in chunks:
            if scope.site_id and c.site_ids and scope.site_id not in c.site_ids:
                continue
            if scope.asset_type and c.asset_types and scope.asset_type not in c.asset_types:
                continue
            tf = Counter(tokens(c.title + " " + c.content))
            score = sum(tf[t] * math.log(1 + n / df[t]) for t in q if tf[t])
            if score > 0:
                scored.append((score, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            Passage(
                id=c.id,
                title=c.title,
                content=c.content,
                source="tenant_kb",
                score=s,
                page=c.page,
                url=c.source_uri,
                document_id=c.document_id,
            )
            for s, c in scored[:top_k]
        ]

    async def upsert(self, tenant: Tenant, chunks: list[Chunk]) -> None:
        part = self._by_tenant.setdefault(tenant.id, {})
        for c in chunks:
            if c.tenant_id != tenant.id:
                raise ValueError("Chunk tenant does not match target tenant")
            part[c.id] = c

    async def delete_document(self, tenant: Tenant, document_id: str) -> None:
        part = self._by_tenant.get(tenant.id, {})
        for cid in [cid for cid, c in part.items() if c.document_id == document_id]:
            del part[cid]

    def load_seed(self, path: Path) -> None:
        for raw in json.loads(path.read_text(encoding="utf-8")):
            chunk = Chunk(**raw)
            self._by_tenant.setdefault(chunk.tenant_id, {})[chunk.id] = chunk


class NoExternalSearch:
    async def search(self, query: str, top_k: int) -> list[Passage]:
        return []


class FakeExternalSearch:
    """Local stand-in for an external source (e.g. Grounding with Bing / OEM library)."""

    async def search(self, query: str, top_k: int) -> list[Passage]:
        return [
            Passage(
                id="ext-generic-1",
                title="Generic facilities troubleshooting guide (external)",
                content=(
                    "Record the symptom, alarm or fault code and asset tag. Check upstream supply such as "
                    "power, water or gas, and any tripped protection devices. Consult the OEM manual "
                    "troubleshooting table for the recorded fault code before component-level diagnosis."
                ),
                source="external",
                url="https://example.com/generic-guide",
                score=1.0,
            )
        ][:top_k]
