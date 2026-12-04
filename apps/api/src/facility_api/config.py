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
    azure_openai_image_deployment: str = "gpt-image-1"
    azure_openai_image_api_version: str = "2025-04-01-preview"

    # Azure AI Speech (custom-subdomain endpoint, required for Entra ID auth)
    speech_endpoint: str = ""  # https://<name>.cognitiveservices.azure.com
    speech_stt_api_version: str = "2025-10-15"
    max_audio_bytes: int = 10 * 1024 * 1024
    max_audio_seconds: int = 60

    # Azure AI Content Safety
    content_safety_endpoint: str = ""
    content_safety_api_version: str = "2024-09-01"
    content_safety_block_severity: int = 4  # 0-7 scale: block "medium" and above
    # If Content Safety is down: False = refuse the request (default), True = continue and log.
    content_safety_fail_open: bool = False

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

    # Conversations and chat images
    history_turns: int = 6  # turns sent to the condense step
    conversation_ttl_days: int = 30
    chat_upload_sas_minutes: int = 10
    read_sas_minutes: int = 10
    max_chat_image_bytes: int = 5 * 1024 * 1024
    render_max_pages: int = 300
    render_dpi: int = 110

    # Per-user request budget (in-process; APIM rate-limit-by-key per tenant in production)
    rate_limit_per_minute: int = 30

    @property
    def is_local(self) -> bool:
        return self.app_mode == "local"


@lru_cache
def get_settings() -> Settings:
    return Settings()
