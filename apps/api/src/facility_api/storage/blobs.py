"""Upload URL signing and blob reads.

Each tenant has its own container (`t-<tenantId>`). Upload URLs are short-lived user-delegation
SAS tokens with create/write permission on exactly one blob, so the browser uploads directly to
storage and file bytes never pass through the API."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

from azure.core.credentials_async import AsyncTokenCredential
from azure.storage.blob import BlobSasPermissions, UserDelegationKey, generate_blob_sas
from azure.storage.blob.aio import BlobServiceClient

_SAFE = re.compile(r"[^A-Za-z0-9._\-/ ]+")


def container_for(tenant_id: str) -> str:
    return f"t-{re.sub(r'[^a-z0-9-]', '-', tenant_id.lower())}"[:63]


def blob_path(document_id: str, file_name: str) -> str:
    name = _SAFE.sub("_", file_name).strip("/").replace("..", "_")[-300:] or "file"
    return f"raw/{document_id}/{name}"


class BlobGateway(Protocol):
    async def upload_url(self, tenant_id: str, path: str, minutes: int) -> str: ...
    async def read(self, tenant_id: str, path: str) -> bytes: ...
    async def exists(self, tenant_id: str, path: str) -> bool: ...


class AzureBlobGateway:
    def __init__(self, account_url: str, credential: AsyncTokenCredential) -> None:
        self._svc = BlobServiceClient(account_url, credential=credential)
        self._key: UserDelegationKey | None = None
        self._key_expiry = datetime.min.replace(tzinfo=UTC)

    async def _delegation_key(self) -> UserDelegationKey:
        now = datetime.now(UTC)
        if self._key is None or self._key_expiry - now < timedelta(hours=1):
            self._key_expiry = now + timedelta(hours=6)
            self._key = await self._svc.get_user_delegation_key(now - timedelta(minutes=5), self._key_expiry)
        return self._key

    async def upload_url(self, tenant_id: str, path: str, minutes: int) -> str:
        container = container_for(tenant_id)
        sas = generate_blob_sas(
            account_name=self._svc.account_name or "",
            container_name=container,
            blob_name=path,
            user_delegation_key=await self._delegation_key(),
            permission=BlobSasPermissions(create=True, write=True),
            expiry=datetime.now(UTC) + timedelta(minutes=minutes),
            protocol="https",
        )
        return f"{self._svc.url.rstrip('/')}/{container}/{path}?{sas}"

    async def read(self, tenant_id: str, path: str) -> bytes:
        stream = await self._svc.get_blob_client(container_for(tenant_id), path).download_blob()
        return await stream.readall()

    async def exists(self, tenant_id: str, path: str) -> bool:
        return await self._svc.get_blob_client(container_for(tenant_id), path).exists()


class LocalBlobGateway:
    """Dev only: stores uploads on disk and serves a PUT endpoint at /api/_dev/blobs/..."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def file(self, tenant_id: str, path: str) -> Path:
        p = (self.root / container_for(tenant_id) / path).resolve()
        if not p.is_relative_to(self.root.resolve()):
            raise ValueError("Path escapes blob root")
        return p

    async def upload_url(self, tenant_id: str, path: str, minutes: int) -> str:
        return f"/api/_dev/blobs/{container_for(tenant_id)}/{path}"

    async def read(self, tenant_id: str, path: str) -> bytes:
        return self.file(tenant_id, path).read_bytes()

    async def exists(self, tenant_id: str, path: str) -> bool:
        return self.file(tenant_id, path).exists()
