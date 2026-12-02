from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_mode: Literal["local", "azure"] = "local"
    log_level: str = "INFO"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # Entra ID
    entra_api_client_id: str = ""
    entra_api_audience: str = ""
    entra_required_scope: str = "access_as_user"

    # Azure OpenAI
    azure_openai_endpoint: str = ""
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_chat_deployment: str = "gpt-4.1"
    azure_openai_grader_deployment: str = "gpt-4.1-mini"
    azure_openai_embedding_deployment: str = "text-embedding-3-large"

    # Azure AI Search
    azure_search_endpoint: str = ""
    azure_search_index: str = "fm-knowledge"
    azure_search_semantic_config: str = "default"
    # The Free tier has no semantic ranker. False = plain hybrid (BM25 + vector, RRF-fused) ranking.
    azure_search_semantic_ranker: bool = True

    # Data
    cosmos_endpoint: str = ""
    cosmos_database: str = "facility"
    storage_account_url: str = ""
    docintel_endpoint: str = ""
    servicebus_fqdn: str = ""
    servicebus_ingest_queue: str = "ingest"
    applicationinsights_connection_string: str = ""

    # CRAG tuning
    retrieve_top_k: int = 8
    min_relevant_docs: int = 2
    max_query_rewrites: int = 1
    upload_sas_minutes: int = 30
    max_upload_bytes: int = 500 * 1024 * 1024
    max_upload_batch: int = 100

    @property
    def is_local(self) -> bool:
        return self.app_mode == "local"


@lru_cache
def get_settings() -> Settings:
    return Settings()
