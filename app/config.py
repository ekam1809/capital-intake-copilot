"""Application settings loaded from environment variables.

Everything defaults to a fully offline configuration so the demo, tests and
evaluations run with no keys or network access.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


class Settings(BaseModel):
    """Runtime configuration. Field names map to ``CIC_*`` environment variables."""

    environment: Literal["local", "dev", "test", "prod"] = "local"
    llm_provider: Literal["offline", "azure_openai", "ollama"] = "offline"
    retriever: Literal["local", "azure_search"] = "local"
    database_url: str = Field(default_factory=lambda: f"sqlite:///{PROJECT_ROOT / 'var' / 'cic.db'}")

    corpus_dir: Path = DATA_DIR / "corpus"
    extra_corpus_dir: Path = DATA_DIR / "cer"  # real CER documents converted by `cli load-cer`
    synthetic_dir: Path = DATA_DIR / "synthetic"
    config_dir: Path = CONFIG_DIR
    export_dir: Path = PROJECT_ROOT / "var" / "exports"

    # Azure OpenAI
    azure_openai_endpoint: str | None = None
    azure_openai_api_key: str | None = None
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_chat_deployment: str = "gpt-4o-mini"
    azure_openai_embedding_deployment: str = "text-embedding-3-small"

    # Ollama
    ollama_host: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"

    # Azure AI Search
    azure_search_endpoint: str | None = None
    azure_search_api_key: str | None = None
    azure_search_index: str = "capital-evidence"

    # API security: when set, requests must carry X-Gateway-Key (sent by the .NET gateway / APIM)
    gateway_shared_secret: str | None = None

    # Retrieval / guardrails
    retrieval_top_k: int = 8
    groundedness_threshold: float = 0.5
    out_of_scope_min_score: float = 0.08
    # without domain vocabulary or a known entity, retrieval must be at least this strong to answer
    out_of_scope_strong_score: float = 0.6

    @classmethod
    def from_env(cls) -> Settings:
        """Build settings from ``CIC_*`` environment variables."""
        values: dict[str, object] = {}
        for name in cls.model_fields:
            raw = _env(f"CIC_{name.upper()}")
            if raw is not None:
                values[name] = raw
        return cls.model_validate(values)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide cached settings."""
    return Settings.from_env()
