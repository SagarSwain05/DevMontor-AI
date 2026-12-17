"""Thin academic facades for the established codementor.rag_lab pipeline."""
from codementor.rag_lab.pipeline import answer, retrieve, ingest_documents, REFUSAL

__all__ = ["answer", "retrieve", "ingest_documents", "REFUSAL"]
