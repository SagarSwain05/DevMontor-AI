"""Cloud embedding adapter for the local pipeline's chunking and RRF contract.

Nomic runs locally on the Space CPU. Chroma's free Space index is persistent
only for the lifetime of its ephemeral container; workspace metadata filters
are always applied to both retrieval channels.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from threading import RLock
from typing import Iterable

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.prompts import PROMPT_NAME, PROMPT_VERSION, build_rag_prompt

logger = logging.getLogger(__name__)
SHARED_OWNER = "__shared__"
REFUSAL = "I don't have enough information in the indexed sources to answer that."
CHUNK_SIZE = 850
CHUNK_OVERLAP = 120
RRF_K = 60
DEFAULT_K = 4
DATA_DIR = Path(os.environ.get("DEVMENTOR_SPACE_DATA", "/tmp/devmentor-space-data"))
CHROMA_DIR = DATA_DIR / "chroma"
COLLECTION = "devmentor_knowledge"
_LOCK = RLock()
_STORE = None
_EMBEDDER = None
_EMBEDDER_LOCK = RLock()
_EMBEDDING_MODEL = "nomic-ai/nomic-embed-text-v1.5"
_EMBEDDING_REVISION = "e9b6763023c676ca8431644204f50c2b100d9aab"
_NOMIC_CODE_REVISION = "7710840340a098cfb869c4f65e87cf2b1b70caca"


def _nomic_model():
    global _EMBEDDER
    if _EMBEDDER is None:
        with _EMBEDDER_LOCK:
            if _EMBEDDER is None:
                from sentence_transformers import SentenceTransformer
                model = SentenceTransformer(
                    _EMBEDDING_MODEL,
                    revision=_EMBEDDING_REVISION,
                    trust_remote_code=True,
                    device="cpu",
                    model_kwargs={"code_revision": _NOMIC_CODE_REVISION},
                    config_kwargs={"code_revision": _NOMIC_CODE_REVISION},
                )
                _install_nomic_mask_compat(model)
                _EMBEDDER = model
    return _EMBEDDER


def _install_nomic_mask_compat(embedder) -> bool:
    """Compatibility shim for the pinned Nomic remote code on Transformers 5."""
    import types
    import torch
    encoder = list(embedder._modules.values())[0].auto_model
    if hasattr(encoder, "get_extended_attention_mask"):
        return False

    def get_extended_attention_mask(self, attention_mask, input_shape):
        if attention_mask is None:
            return None
        if attention_mask.dim() == 2:
            extended = attention_mask[:, None, None, :]
        elif attention_mask.dim() == 3:
            extended = attention_mask[:, None, :, :]
        else:
            raise ValueError("Nomic attention masks must have two or three dimensions")
        dtype = next(self.parameters()).dtype
        extended = extended.to(device=attention_mask.device, dtype=dtype)
        return (1.0 - extended) * torch.finfo(dtype).min

    encoder.get_extended_attention_mask = types.MethodType(get_extended_attention_mask, encoder)
    return True


class NomicEmbeddings(Embeddings):
    """LangChain interface to the pinned, raw-text Nomic encoder."""
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        model = _nomic_model()
        vectors = model.encode(
            texts, convert_to_numpy=True, normalize_embeddings=True,
            show_progress_bar=False,
        )
        return vectors.tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def _store():
    global _STORE
    if _STORE is None:
        with _LOCK:
            if _STORE is None:
                from langchain_chroma import Chroma
                DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
                CHROMA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
                try:
                    os.chmod(DATA_DIR, 0o700)
                    os.chmod(CHROMA_DIR, 0o700)
                except OSError:
                    logger.debug("Could not restrict ephemeral RAG index permissions")
                _STORE = Chroma(
                    collection_name=COLLECTION,
                    embedding_function=NomicEmbeddings(),
                    persist_directory=str(CHROMA_DIR),
                )
    return _STORE


def safe_display_name(value: str) -> str:
    name = Path(str(value or "document.txt")).name
    name = re.sub(r"[^A-Za-z0-9_.+-]", "_", name)[:120]
    return name or "document.txt"


def _documents(paths: Iterable[str | Path], owner_id: str) -> list[Document]:
    docs = []
    for item in paths:
        path = Path(item)
        if path.suffix.lower() not in {".txt", ".md", ".markdown", ".py"}:
            continue
        try:
            body = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            logger.info("Skipping unreadable upload (%s)", type(exc).__name__)
            continue
        if not body.strip() or len(body) > 2_000_000:
            continue
        filename = safe_display_name(path.name)
        docs.append(Document(
            page_content=body,
            metadata={
                "source": f"workspace/{filename}",
                "filename": filename,
                "language": {".py": "python", ".md": "markdown", ".markdown": "markdown", ".txt": "text"}[path.suffix.lower()],
                "document_type": path.suffix.lower().lstrip("."),
                "owner_id": owner_id,
            },
        ))
    return docs


def _split(docs: list[Document]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        add_start_index=True,
        separators=["\n\n", "\n", " ", ""],
    )
    chunks = splitter.split_documents(docs)
    for index, chunk in enumerate(chunks):
        chunk.metadata["chunk_index"] = index
    return chunks


def ingest_files(paths: Iterable[str | Path], owner_id: str) -> dict:
    if not re.fullmatch(r"[a-f0-9]{32}", owner_id or ""):
        raise ValueError("The private workspace could not be verified.")
    docs = _documents(paths, owner_id)
    chunks = _split(docs)
    store = _store()
    sources = {doc.metadata["source"] for doc in docs}
    existing = store.get(where={"owner_id": owner_id}, include=["metadatas"])
    previous = [
        identifier for identifier, metadata in zip(existing.get("ids") or [], existing.get("metadatas") or [])
        if (metadata or {}).get("source") in sources
    ]
    if not chunks:
        if previous:
            store.delete(ids=previous)
        return {"documents": len(docs), "chunks": 0, "sources": []}
    ids = []
    for chunk in chunks:
        material = f"{owner_id}:{chunk.metadata['source']}:{chunk.metadata['start_index']}:{chunk.page_content}"
        ids.append(hashlib.sha256(material.encode("utf-8")).hexdigest())
    # Stable IDs make repeat ingestion an upsert; obsolete chunks for a changed
    # file are removed after the new chunks have been written.
    store.add_documents(chunks, ids=ids)
    stale = sorted(set(previous) - set(ids))
    if stale:
        store.delete(ids=stale)
    return {"documents": len(docs), "chunks": len(chunks), "sources": sorted(d.metadata["filename"] for d in docs)}


def ingest_bundled_samples(data_dir: str | Path) -> int:
    root = Path(data_dir)
    paths = sorted(
        path for path in root.iterdir()
        if path.is_file() and path.suffix.lower() in {".txt", ".md", ".markdown", ".py"}
    ) if root.is_dir() else []
    if not paths:
        return 0
    docs = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        docs.append(Document(
            page_content=text,
            metadata={
                "source": path.name,
                "filename": path.name,
                "language": {".py": "python", ".md": "markdown", ".markdown": "markdown", ".txt": "text"}[path.suffix.lower()],
                "document_type": path.suffix.lower().lstrip("."),
                "owner_id": SHARED_OWNER,
            },
        ))
    chunks = _split(docs)
    ids = [hashlib.sha256(f"shared:{c.metadata['source']}:{c.metadata['start_index']}:{c.page_content}".encode()).hexdigest() for c in chunks]
    if chunks:
        _store().add_documents(chunks, ids=ids)
    return len(chunks)


def workspace_filter(owner_id: str, filters: dict | None = None) -> dict:
    if not re.fullmatch(r"[a-f0-9]{32}", owner_id or ""):
        raise ValueError("The private workspace could not be verified.")
    where = {"$or": [{"owner_id": owner_id}, {"owner_id": SHARED_OWNER}]}
    if filters:
        return {"$and": [where, filters]}
    return where


def document_type_filter(filter_type: str | None) -> dict | None:
    """Translate the RAG dropdown's Markdown choice to stored file suffixes."""
    if not filter_type or filter_type == "all":
        return None
    if filter_type in {"md", "markdown"}:
        return {"$or": [{"document_type": "md"}, {"document_type": "markdown"}]}
    if filter_type in {"txt", "py"}:
        return {"document_type": filter_type}
    raise ValueError("Choose all, Markdown, TXT, or Python as the metadata filter.")


def _doc_key(doc: Document) -> tuple:
    return doc.metadata.get("source"), doc.metadata.get("start_index"), doc.page_content


def retrieve(query: str, owner_id: str, k: int = DEFAULT_K, filters: dict | None = None) -> tuple[list[Document], float]:
    if not query or len(query) > 4000:
        raise ValueError("Enter a question of at most 4,000 characters.")
    from langchain_community.retrievers import BM25Retriever
    store = _store()
    where = workspace_filter(owner_id, filters)
    raw = store.get(where=where, include=["documents", "metadatas"])
    corpus = [
        Document(page_content=text, metadata=metadata or {})
        for text, metadata in zip(raw.get("documents") or [], raw.get("metadatas") or [])
    ]
    if not corpus:
        return [], 0.0
    amount = min(max(k * 3, k), len(corpus))
    vector = store.as_retriever(search_kwargs={"k": amount, "filter": where}).invoke(query)
    bm25 = BM25Retriever.from_documents(corpus)
    bm25.k = amount
    lexical = bm25.invoke(query)
    ranks: dict[tuple, float] = {}
    docs: dict[tuple, Document] = {}
    for result in (vector, lexical):
        seen = set()
        for rank, doc in enumerate(result, start=1):
            key = _doc_key(doc)
            if key in seen:
                continue
            seen.add(key)
            ranks[key] = ranks.get(key, 0.0) + 1.0 / (RRF_K + rank)
            docs[key] = doc
    results = [docs[key] for key, _ in sorted(ranks.items(), key=lambda item: (-item[1], str(item[0])))[:k]]
    evidence = store.similarity_search_with_relevance_scores(query, k=1, filter=where)
    best_score = float(evidence[0][1]) if evidence else 0.0
    for doc in results:
        doc.metadata.pop("owner_id", None)
    return results, best_score


def assemble_context(docs: list[Document], query: str, tokenizer, *, output_tokens: int = 1024, context_tokens: int = 8192) -> tuple[str, list[Document], int]:
    """Pack whole chunks only; return an error by raising if even the query cannot fit."""
    chosen = []
    context = ""
    for doc in docs:
        label = f"{doc.metadata.get('filename', 'source')}#chunk-{doc.metadata.get('chunk_index', 0)}"
        candidate = context + ("\n\n" if context else "") + f"[SOURCE: {label}]\n{doc.page_content}"
        prompt = build_rag_prompt(candidate, query)
        token_count = len(tokenizer(prompt, add_special_tokens=False)["input_ids"])
        if token_count + output_tokens > context_tokens:
            continue
        context = candidate
        chosen.append(doc)
    final_prompt = build_rag_prompt(context, query)
    prompt_tokens = len(tokenizer(final_prompt, add_special_tokens=False)["input_ids"])
    if prompt_tokens + output_tokens > context_tokens:
        raise ValueError("Question and evidence cannot fit the configured 8,192-token context without truncation.")
    return context, chosen, prompt_tokens


def validated_citations(answer: str, docs: list[Document]) -> list[str]:
    # Preserve both the source display names and exact chunk references. The
    # answer may cite either form; both must resolve to retrieved evidence.
    allowed_chunks = {
        f"{doc.metadata.get('filename', 'source')}#chunk-{doc.metadata.get('chunk_index', 0)}"
        for doc in docs
    }
    allowed_sources = {doc.metadata.get("filename", "source") for doc in docs}
    found = re.findall(r"\[SOURCE:\s*([^\]]+)\]", answer or "")
    verified = []
    for source in found:
        source = source.strip()
        canonical = re.sub(r"#chunk-\d+$", "", source)
        if canonical in allowed_sources and (source == canonical or source in allowed_chunks):
            verified.append(canonical)
    return list(dict.fromkeys(verified))


def delete_workspace_documents(owner_id: str) -> int:
    if not re.fullmatch(r"[a-f0-9]{32}", owner_id or ""):
        raise ValueError("The private workspace could not be verified.")
    store = _store()
    items = store.get(where={"owner_id": owner_id}, include=[])
    ids = items.get("ids") or []
    if ids:
        store.delete(ids=ids)
    return len(ids)
