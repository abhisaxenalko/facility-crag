from typing import Protocol

from facility_api.schemas import Site, Tenant


class TenantRepository(Protocol):
    async def get_by_entra_tenant(self, entra_tenant_id: str) -> Tenant | None: ...
    async def get(self, tenant_id: str) -> Tenant | None: ...


class InMemoryTenantRepository:
    """Local/dev tenants. Two tenants so isolation can be exercised in tests."""

    def __init__(self, tenants: list[Tenant] | None = None) -> None:
        self._tenants = tenants if tenants is not None else default_dev_tenants()

    async def get_by_entra_tenant(self, entra_tenant_id: str) -> Tenant | None:
        return next((t for t in self._tenants if entra_tenant_id in t.entra_tenant_ids), None)

    async def get(self, tenant_id: str) -> Tenant | None:
        return next((t for t in self._tenants if t.id == tenant_id), None)


class CosmosTenantRepository:
    """Tenants container, partition key /id. Small and hot, so results are cached in-process."""

    def __init__(self, container: object) -> None:
        self._container = container
        self._cache: dict[str, Tenant | None] = {}

    async def get_by_entra_tenant(self, entra_tenant_id: str) -> Tenant | None:
        if entra_tenant_id in self._cache:
            return self._cache[entra_tenant_id]
        query = "SELECT * FROM t WHERE ARRAY_CONTAINS(t.entraTenantIds, @tid)"
        items = self._container.query_items(  # type: ignore[attr-defined]
            query, parameters=[{"name": "@tid", "value": entra_tenant_id}]
        )
        tenant = None
        async for item in items:
            tenant = Tenant.model_validate(item)
            break
        self._cache[entra_tenant_id] = tenant
        return tenant

    async def get(self, tenant_id: str) -> Tenant | None:
        try:
            item = await self._container.read_item(tenant_id, partition_key=tenant_id)  # type: ignore[attr-defined]
        except Exception:  # CosmosResourceNotFoundError
            return None
        return Tenant.model_validate(item)


def default_dev_tenants() -> list[Tenant]:
    return [
        Tenant(
            id="contoso",
            name="Contoso Facilities",
            plan="premium",
            external_fallback_enabled=True,
            safety_notice="Follow Contoso EHS-01 lockout/tagout policy for all electrical work.",
            image_generation_enabled=True,
            speech_locale="en-IN",
            speech_voice="en-IN-NeerjaNeural",
            speech_phrases=["Northwind", "NC-SP24", "E4", "E6", "FTKF50"],
            entra_tenant_ids=["00000000-0000-0000-0000-00000000c0de"],
            sites=[
                Site(id="hq", name="HQ Tower, Mumbai"),
                Site(id="b2", name="Building B, Pune"),
                Site(id="dc1", name="Data Centre 1"),
            ],
        ),
        Tenant(
            id="fabrikam",
            name="Fabrikam Properties",
            entra_tenant_ids=["11111111-1111-1111-1111-111111111111"],
            sites=[Site(id="mall1", name="Fabrikam Mall")],
        ),
    ]
