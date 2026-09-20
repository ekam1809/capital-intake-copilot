"""Instantiate the configured LLM provider."""

from __future__ import annotations

from app.config import Settings
from app.llm.base import LLMProvider
from app.llm.offline import OfflineProvider


def create_llm(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "azure_openai":
        from app.llm.azure_openai import AzureOpenAIProvider

        return AzureOpenAIProvider(settings)
    if settings.llm_provider == "ollama":
        from app.llm.ollama import OllamaProvider

        return OllamaProvider(settings)
    return OfflineProvider()
