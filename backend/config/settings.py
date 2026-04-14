"""Application settings loaded from environment variables.

Uses pydantic-settings so every field maps 1-to-1 with the env vars
documented in .env.example. A single Settings instance is created at
import time via get_settings(), cached with lru_cache.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator


class Settings(BaseSettings):
    """Runtime configuration for the KOBy backend.

    pydantic-settings resolves values in order: explicit kwargs → env vars →
    .env file → field defaults.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # External API keys
    llm_api_key: str = ""
    pinecone_api_key: str
    tavily_api_key: str

    # LLM provider
    llm_provider: str = "groq"  # groq | cerebras | openai | anthropic

    # Pinecone
    pinecone_index_name: str = "k8s-knowledge-base"
    pinecone_namespace: str = "default"

    # Filesystem paths
    cluster_scenarios_path: str = "/app/cluster_simulation/scenarios"
    knowledge_base_path: str = "/app/knowledge_base"
    todo_storage_path: str = "/tmp/todos"

    # Embeddings
    local_embeddings: bool = False  # set LOCAL_EMBEDDINGS=true for offline dev

    # Observability
    log_level: str = "INFO"

    # CORS
    cors_origins: list[str] = ["http://localhost:3000"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        """Accept either a comma-separated string or a pre-parsed list."""
        if isinstance(value, str):
            return [o.strip() for o in value.split(",") if o.strip()]
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def normalise_log_level(cls, value: str) -> str:
        return value.upper()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached Settings singleton.

    Call get_settings.cache_clear() in tests before injecting overrides.
    """
    return Settings()
