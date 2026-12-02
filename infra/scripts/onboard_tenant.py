"""Create or update a customer tenant record in Cosmos DB (`tenants` container).

The file is validated against the API's own `Tenant` model before anything is written,
so a typo in a field name fails here instead of at sign-in.

Run from apps/api so the API's dependencies are available:

    uv run python ../../infra/scripts/onboard_tenant.py \
        --cosmos-endpoint https://<account>.documents.azure.com:443/ \
        ../../infra/tenants/contoso.json

Authentication uses DefaultAzureCredential (your `az login`). Your user needs the
"Cosmos DB Built-in Data Contributor" data-plane role on the account.
"""

import argparse
import json
import re
from pathlib import Path

from facility_api.schemas import Tenant
from facility_api.storage.blobs import container_for

GUID = re.compile(r"^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def load(path: Path) -> Tenant:
    tenant = Tenant.model_validate(json.loads(path.read_text(encoding="utf-8")))
    bad = [t for t in tenant.entra_tenant_ids if not GUID.match(t)]
    if bad or not tenant.entra_tenant_ids:
        raise SystemExit(f"entraTenantIds must contain customer tenant GUIDs, got {tenant.entra_tenant_ids}")
    if tenant.isolation == "siloed" and not tenant.search_index:
        raise SystemExit("A siloed tenant needs searchIndex")
    return tenant


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tenant_file", type=Path, help="JSON file shaped like infra/tenants/contoso.example.json")
    parser.add_argument("--cosmos-endpoint", required=True)
    parser.add_argument("--database", default="facility")
    parser.add_argument("--dry-run", action="store_true", help="Validate and print, write nothing")
    args = parser.parse_args()

    tenant = load(args.tenant_file)
    item = tenant.model_dump(mode="json")
    print(json.dumps(item, indent=2))
    print(f"\nBlob container this tenant needs: {container_for(tenant.id)}")
    if args.dry_run:
        print("Dry run: nothing written.")
        return

    from azure.cosmos import CosmosClient
    from azure.identity import DefaultAzureCredential

    client = CosmosClient(args.cosmos_endpoint, credential=DefaultAzureCredential())
    container = client.get_database_client(args.database).get_container_client("tenants")
    container.upsert_item(item)
    print(f"Tenant '{tenant.id}' saved. The API caches tenants per replica: restart it to pick up changes.")


if __name__ == "__main__":
    main()
