import asyncio
import logging
from dataclasses import dataclass

from facility_api.imaging.images import render_pdf_pages
from facility_api.llm.base import Embedder
from facility_api.retrieval.base import Chunk, KnowledgeStore
from facility_api.schemas import KnowledgeDocument, Tenant
from facility_api.storage.blobs import BlobGateway, page_image_path
from facility_api.storage.documents import DocumentRepository

from .chunker import chunk_document
from .parsers import Parser, UnsupportedFile, ext_of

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
    render_dpi: int = 110
    render_max_pages: int = 300

    async def render_pages(self, tenant_id: str, doc: KnowledgeDocument, data: bytes) -> list[str]:
        """Renders each PDF page to pages/{docId}/{n}.png so answers can show the source page next
        to each citation. Best effort: a rendering failure never fails ingestion."""
        if ext_of(doc.file_name) != "pdf":
            return []
        try:
            pages = await asyncio.to_thread(render_pdf_pages, data, self.render_dpi, self.render_max_pages)
            for n, png in pages:
                await self.blobs.write(tenant_id, page_image_path(doc.id, n), png, "image/png")
            return []
        except Exception:
            log.exception("Page rendering failed for %s", doc.id, extra={"tenant_id": tenant_id})
            return ["page images could not be rendered"]

    async def ingest(self, tenant: Tenant, doc: KnowledgeDocument) -> int:
        tid = tenant.id
        try:
            await self.documents.set_status(tid, doc.id, "parsing")
            data = await self.blobs.read(tid, doc.blob_path)
            parsed = await self.parser.parse(doc.file_name, data)
            parsed.warnings.extend(await self.render_pages(tid, doc, data))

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
