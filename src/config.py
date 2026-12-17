"""Canonical academic config facade over the existing RAG settings."""
from codementor.rag_lab.config import Settings, settings, check_ollama_models

RAG_MODEL = settings.llm_model
EMBEDDING_MODEL = settings.embedding_model
NUM_CTX = settings.num_ctx
OLLAMA_BASE_URL = settings.ollama_base_url

__all__ = [
    "Settings", "settings", "check_ollama_models", "RAG_MODEL",
    "EMBEDDING_MODEL", "NUM_CTX", "OLLAMA_BASE_URL",
]
