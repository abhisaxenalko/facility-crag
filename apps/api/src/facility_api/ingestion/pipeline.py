import logging
from dataclasses import dataclass

from facility_api.llm.base import Embedder
from facility_api.retrieval.base import Chunk, KnowledgeStore
from facility_api.schemas import KnowledgeDocument, Tenant
from facility_api.storage.blobs import BlobGateway
from facility_api.storage.documents import DocumentRepository

from .chunker import chunk_document
from .parsers import Parser, UnsupportedFile

log = logging.getLogger(__name__)


@dataclass(slots=True)
class IngestionPipeline:
    """parse → chunk → embed → index. Idempotent per document: chunk ids are deterministic
    and old chunks are removed first, so retries and re-uploads are safe."""

    blobs: BlobGateway
    parser: Parser
    embedder: Embedder
    store: KnowledgeStore
    documents: DocumentRepository

    async def ingest(self, tenant: Tenant, doc: KnowledgeDocument) -> int:
        tid = tenant.id
        try:
            await self.documents.set_status(tid, doc.id, "parsing")
            data = await self.blobs.read(tid, doc.blob_path)
            parsed = await self.parser.parse(doc.file_name, data)

            await self.documents.set_status(tid, doc.id, "indexing")
            title = doc.file_name.rsplit("/", 1)[-1]
            pieces = chunk_document(parsed, title)
            vectors = (
                await self.embedder.embed([f"{p.heading}\n\n{p.text}" for p in pieces]) if pieces else []
            )
            chunks = [
                Chunk(
                    id=f"{doc.id}-{i:05d}",
                    tenant_id=tid,
                    document_id=doc.id,
                    title=title,
                    content=f"{p.heading}\n\n{p.text}",
                    page=p.page,
                    source_uri=doc.blob_path,
                    site_ids=doc.site_ids,
                    asset_types=doc.asset_types,
                    vector=v,
                )
                for i, (p, v) in enumerate(zip(pieces, vectors, strict=True))
            ]
            await self.store.delete_document(tenant, doc.id)
            await self.store.upsert(tenant, chunks)
            await self.documents.set_status(
                tid, doc.id, "ready", chunk_count=len(chunks), error="; ".join(parsed.warnings) or None
            )
            log.info("Ingested %s (%d chunks)", doc.id, len(chunks), extra={"tenant_id": tid})
            return len(chunks)
        except UnsupportedFile as e:
            await self.documents.set_status(tid, doc.id, "failed", error=f"Unsupported file: {e}")
            return 0
        except Exception:
            log.exception("Ingestion failed for %s", doc.id, extra={"tenant_id": tid})
            await self.documents.set_status(
                tid, doc.id, "failed", error="Processing failed; it will be retried"
            )
            raise
