"""Fabriques des modèles open source (embeddings texte, LLM)."""
from __future__ import annotations

from functools import lru_cache

from .config import settings


@lru_cache(maxsize=1)
def get_embed_model():
    """Modèle d'embeddings texte LlamaIndex (BGE-M3 par défaut, multilingue FR/EN)."""
    if settings.embed_backend == "ollama":
        from llama_index.embeddings.ollama import OllamaEmbedding

        return OllamaEmbedding(model_name=settings.embed_model, base_url=settings.ollama_base_url)
    from llama_index.embeddings.huggingface import HuggingFaceEmbedding

    return HuggingFaceEmbedding(model_name=settings.embed_model)


@lru_cache(maxsize=1)
def get_chat_llm():
    """LLM de génération (Qwen 2.5 via Ollama) pour LangChain."""
    from langchain_ollama import ChatOllama

    return ChatOllama(model=settings.llm_model, base_url=settings.ollama_base_url,
                      temperature=settings.llm_temperature)
