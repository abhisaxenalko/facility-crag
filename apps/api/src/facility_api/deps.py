"""Composition root: builds either the local (offline) or the Azure implementation of every port."""

import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from facility_api.auth.entra import TokenValidator
from facility_api.config import Settings
from facility_api.crag.graph import CragPipeline
from facility_api.ingestion.pipeline import IngestionPipeline
from facility_api.ingestion.queue import IngestQueue, InProcessIngestQueue
from facility_api.llm.base import LLM, Embedder, ImageGenerator
from facility_api.ratelimit import RateLimiter
from facility_api.retrieval.base import ExternalSearch, KnowledgeStore
from facility_api.safety.content_safety import ContentSafety
from facility_api.speech.base import SpeechService
from facility_api.storage.blobs import BlobGateway
from facility_api.storage.conversations import ConversationRepository
from facility_api.storage.documents import DocumentRepository
from facility_api.storage.feedback import FeedbackRepository
from facility_api.tenancy.repository import TenantRepository

log = logging.getLogger(__name__)
SEED = Path(__file__).resolve().parents[2] / "seed" / "knowledge.json"


@dataclass
class Container:
    settings: Settings
    credential: Any
    tokens: TokenValidator
    tenants: TenantRepository
    llm: LLM
    embedder: Embedder
    store: KnowledgeStore
    external: ExternalSearch
    documents: DocumentRepository
    feedback: FeedbackRepository
    blobs: BlobGateway
    crag: CragPipeline
    ingestion: IngestionPipeline
    queue: IngestQueue
    conversations: ConversationRepository
    safety: ContentSafety
    speech: SpeechService
    images: ImageGenerator
    limiter: RateLimiter

    async def ingest_document(self, tenant_id: str, document_id: str) -> None:
        tenant = await self.tenants.get(tenant_id)
        doc = await self.documents.get(tenant_id, document_id)
        if tenant is None or doc is None:
            log.warning("Skipping ingestion for unknown tenant/document %s/%s", tenant_id, document_id)
            return
        await self.ingestion.ingest(tenant, doc)


def _pipeline(settings: Settings, **kw: Any) -> IngestionPipeline:
    return IngestionPipeline(**kw, render_dpi=settings.render_dpi, render_max_pages=settings.render_max_pages)


def build_container(settings: Settings) -> Container:
    return _build_local(settings) if settings.is_local else _build_azure(settings)


def _build_local(settings: Settings) -> Container:
    from facility_api.ingestion.parsers import LocalParser
    from facility_api.llm.fake import FakeEmbedder, FakeImageGenerator, FakeLLM
    from facility_api.retrieval.memory import FakeExternalSearch, InMemoryKnowledgeStore
    from facility_api.safety.content_safety import FakeContentSafety
    from facility_api.speech.fake import FakeSpeechService
    from facility_api.storage.blobs import LocalBlobGateway
    from facility_api.storage.conversations import InMemoryConversationRepository
    from facility_api.storage.documents import InMemoryDocumentRepository
    from facility_api.storage.feedback import InMemoryFeedbackRepository
    from facility_api.tenancy.repository import InMemoryTenantRepository

    store = InMemoryKnowledgeStore()
    if SEED.exists():
        store.load_seed(SEED)
    llm, embedder = FakeLLM(), FakeEmbedder()
    documents = InMemoryDocumentRepository()
    blobs = LocalBlobGateway(Path(tempfile.gettempdir()) / "facility-api-blobs")
    ingestion = _pipeline(
        settings, blobs=blobs, parser=LocalParser(), embedder=embedder, store=store, documents=documents
    )
    c = Container(
        settings=settings,
        credential=None,
        tokens=TokenValidator(settings),
        tenants=InMemoryTenantRepository(),
        llm=llm,
        embedder=embedder,
        store=store,
        external=FakeExternalSearch(),
        documents=documents,
        feedback=InMemoryFeedbackRepository(),
        blobs=blobs,
        crag=CragPipeline(settings, llm, store, FakeExternalSearch()),
        ingestion=ingestion,
        queue=InProcessIngestQueue(lambda t, d: c.ingest_document(t, d)),
        conversations=InMemoryConversationRepository(),
        safety=FakeContentSafety(),
        speech=FakeSpeechService(),
        images=FakeImageGenerator(),
        limiter=RateLimiter(settings.rate_limit_per_minute),
    )
    return c


def _build_azure(settings: Settings) -> Container:
    from azure.cosmos.aio import CosmosClient
    from azure.identity.aio import DefaultAzureCredential

    from facility_api.ingestion.parsers import DocumentIntelligenceParser
    from facility_api.ingestion.queue import ServiceBusIngestQueue
    from facility_api.llm.azure_openai import AzureOpenAIEmbedder, AzureOpenAIImageGenerator, AzureOpenAILLM
    from facility_api.retrieval.azure_search import AzureSearchKnowledgeStore
    from facility_api.retrieval.memory import NoExternalSearch
    from facility_api.safety.content_safety import AzureContentSafety
    from facility_api.speech.azure_speech import AzureSpeechService
    from facility_api.storage.blobs import AzureBlobGateway
    from facility_api.storage.conversations import CosmosConversationRepository
    from facility_api.storage.documents import CosmosDocumentRepository
    from facility_api.storage.feedback import CosmosFeedbackRepository
    from facility_api.tenancy.repository import CosmosTenantRepository

    cred = DefaultAzureCredential()
    db = CosmosClient(settings.cosmos_endpoint, credential=cred).get_database_client(settings.cosmos_database)
    llm, embedder = AzureOpenAILLM(settings, cred), AzureOpenAIEmbedder(settings, cred)
    store = AzureSearchKnowledgeStore(settings, cred, embedder)
    # TODO(Phase 2): Grounding with Bing via AI Foundry Agent Service, or a curated OEM library.
    external = NoExternalSearch()
    documents = CosmosDocumentRepository(db.get_container_client("documents"))
    blobs = AzureBlobGateway(settings.storage_account_url, cred)
    return Container(
        settings=settings,
        credential=cred,
        tokens=TokenValidator(settings),
        tenants=CosmosTenantRepository(db.get_container_client("tenants")),
        llm=llm,
        embedder=embedder,
        store=store,
        external=external,
        documents=documents,
        feedback=CosmosFeedbackRepository(db.get_container_client("feedback")),
        blobs=blobs,
        crag=CragPipeline(settings, llm, store, external),
        ingestion=_pipeline(
            settings,
            blobs=blobs,
            parser=DocumentIntelligenceParser(settings.docintel_endpoint, cred),
            embedder=embedder,
            store=store,
            documents=documents,
        ),
        queue=ServiceBusIngestQueue(settings.servicebus_fqdn, settings.servicebus_ingest_queue, cred),
        conversations=CosmosConversationRepository(db.get_container_client("conversations")),
        safety=AzureContentSafety(settings, cred),
        speech=AzureSpeechService(settings, cred),
        images=AzureOpenAIImageGenerator(settings, cred),
        limiter=RateLimiter(settings.rate_limit_per_minute),
    )
