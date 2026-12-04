from facility_api.config import Settings
from facility_api.retrieval.azure_search import build_filter, ranking_options
from facility_api.retrieval.base import SearchScope
from facility_api.schemas import Tenant


def _settings(*, semantic: bool = True) -> Settings:
    return Settings(app_mode="azure", azure_search_semantic_ranker=semantic, _env_file=None)


def test_semantic_ranker_on_by_default() -> None:
    assert ranking_options(_settings()) == {
        "query_type": "semantic",
        "semantic_configuration_name": "default",
    }


def test_semantic_ranker_can_be_disabled_for_free_tier() -> None:
    assert ranking_options(_settings(semantic=False)) == {}


def test_filter_always_scopes_to_tenant_and_escapes_values() -> None:
    tenant = Tenant(id="o'neil", name="O'Neil", entra_tenant_ids=["x"])
    flt = build_filter(tenant, SearchScope(site_id="hq", asset_type=None))
    assert flt.startswith("tenantId eq 'o''neil'")
    assert "siteIds/any(s: s eq 'hq')" in flt
    assert "assetTypes" not in flt
