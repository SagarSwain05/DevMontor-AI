"""Low-memory Reflex Cloud RAG backend.

The academic/local pipeline remains Ollama + Nomic + Chroma. This hosted
variant uses a small SQLite corpus, Gemini's hosted embedding endpoint, a
pure-Python cosine scorer, BM25, and the same RRF constant/prompt. The separate
database prevents comparing vectors from different embedding models.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from threading import RLock
from typing import Iterable

from codementor.deployment import external_ai_allowed
from src.prompts import build_rag_prompt, PROMPT_NAME, PROMPT_VERSION

logger = logging.getLogger(__name__)
SHARED_OWNER = "__shared__"
EMBEDDING_MODEL = "gemini-embedding-2"
EMBEDDING_DIMENSIONS = 768
CHUNK_SIZE = 850
CHUNK_OVERLAP = 120
MAX_WORKSPACE_CHUNKS = 256
MAX_SHARED_CHUNKS = 256
MAX_CHARS_PER_DOCUMENT = 200_000
MAX_GENERATION_TOKENS = 512
_DB_LOCK = RLock()
_TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)
_REFUSAL = "I don't have enough information in the indexed sources to answer that."


class CloudRAGError(RuntimeError):
    """A provider, quota, or hosted-index error that is safe to show to a user."""


def _db_path() -> Path:
    configured = os.getenv("DEVMENTOR_CLOUD_RAG_DB", "/tmp/devmentor-cloud/rag.sqlite3")
    path = Path(configured).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        logger.debug("Could not restrict hosted RAG directory permissions", exc_info=True)
    return path


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("""CREATE TABLE IF NOT EXISTS rag_chunks (
        id TEXT PRIMARY KEY,
        owner_id TEXT NOT NULL,
        source TEXT NOT NULL,
        filename TEXT NOT NULL,
        language TEXT NOT NULL,
        document_type TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        start_index INTEGER NOT NULL,
        content TEXT NOT NULL,
        embedding_model TEXT NOT NULL,
        embedding_json TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_owner_source ON rag_chunks(owner_id, source)")
    return conn


def _require_consent(consent: bool) -> None:
    if not external_ai_allowed(consent):
        raise CloudRAGError("Allow external AI processing in the workspace notice before using cloud AI or indexing documents.")


def _request_json(url: str, body: dict, *, headers: dict[str, str], timeout: float) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(body, separators=(",", ":")).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Provider response bodies can include request details; don't echo them.
        if exc.code == 401 or exc.code == 403:
            raise CloudRAGError("The configured cloud provider rejected its server-side API key.") from None
        if exc.code == 429:
            raise CloudRAGError("The cloud provider quota or rate limit was reached. Retry after its limit resets.") from None
        if exc.code in {408, 504}:
            raise CloudRAGError("The cloud provider timed out. Retry shortly.") from None
        raise CloudRAGError(f"Cloud provider request failed (HTTP {exc.code}).") from None
    except (TimeoutError, urllib.error.URLError) as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, TimeoutError) or isinstance(exc, TimeoutError):
            raise CloudRAGError("The cloud provider timed out. Retry shortly.") from None
        raise CloudRAGError("The cloud provider is unavailable. Retry later.") from None
    except (ValueError, json.JSONDecodeError) as exc:
        raise CloudRAGError("The cloud provider returned an invalid response.") from exc


def _embed_texts(texts: list[str], *, task: str, consent: bool,
                 titles: list[str] | None = None) -> list[list[float]]:
    _require_consent(consent)
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise CloudRAGError("Hosted vector search is not configured. Add GEMINI_API_KEY in the Reflex app Secrets page.")
    if not texts:
        return []
    embeddings: list[list[float]] = []
    # Small batches bound request bodies and memory on the 1 GiB machine.
    for offset in range(0, len(texts), 32):
        batch = texts[offset:offset + 32]
        requests = []
        for index, text in enumerate(batch, start=offset):
            if task == "document":
                title = titles[index] if titles and index < len(titles) else "none"
                content = f"title: {title} | text: {text}"
            else:
                content = f"task: search result | query: {text}"
            requests.append({
                "model": f"models/{EMBEDDING_MODEL}",
                "content": {"parts": [{"text": content}]},
                "output_dimensionality": EMBEDDING_DIMENSIONS,
            })
        payload = _request_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{EMBEDDING_MODEL}:batchEmbedContents",
            {"requests": requests},
            headers={"x-goog-api-key": key},
            timeout=float(os.getenv("DEVMENTOR_EMBED_TIMEOUT", "25")),
        )
        values = payload.get("embeddings")
        if not isinstance(values, list) or len(values) != len(batch):
            raise CloudRAGError("The embedding provider returned an incomplete result.")
        for item in values:
            vector = item.get("values") if isinstance(item, dict) else None
            if not isinstance(vector, list) or len(vector) != EMBEDDING_DIMENSIONS:
                raise CloudRAGError("The embedding provider returned an incompatible vector; no index was changed.")
            embeddings.append([float(value) for value in vector])
    return embeddings


def _split(text: str) -> list[tuple[int, str]]:
    if len(text) > MAX_CHARS_PER_DOCUMENT:
        raise CloudRAGError(f"Hosted indexing is limited to {MAX_CHARS_PER_DOCUMENT:,} characters per document on the Free machine.")
    chunks: list[tuple[int, str]] = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            boundary = max(text.rfind("\n\n", start, end), text.rfind("\n", start, end), text.rfind(" ", start, end))
            if boundary > start + int(CHUNK_SIZE * 0.6):
                end = boundary
        content = text[start:end].strip()
        if content:
            chunks.append((start, content))
        if end >= len(text):
            break
        start = max(start + 1, end - CHUNK_OVERLAP)
    return chunks


def _language(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    return ({".py": "python", ".md": "markdown", ".markdown": "markdown", ".txt": "text"}.get(suffix, "text"), suffix.lstrip("."))


def ingest_documents(paths: Iterable[str | Path], *, owner_id: str = SHARED_OWNER,
                     reset: bool = False, external_consent: bool = False) -> int:
    """Ingest approved text/Markdown/Python documents, upserting stable chunk IDs."""
    _require_consent(external_consent)
    if owner_id == SHARED_OWNER and reset:
        raise ValueError("Bundled public sample documents cannot be reset from the hosted interface")
    documents = []
    for item in paths:
        path = Path(item).expanduser()
        if not path.is_file() or path.suffix.lower() not in {".txt", ".md", ".markdown", ".py"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            logger.warning("Skipping hosted RAG document %s (%s)", path.name, type(exc).__name__)
            continue
        chunks = _split(text)
        language, document_type = _language(path)
        source = str(path.resolve()) if owner_id == SHARED_OWNER else f"workspace/{path.name}"
        for index, (start, content) in enumerate(chunks):
            stable = hashlib.sha256(f"{owner_id}:{source}:{start}:{content}".encode()).hexdigest()
            documents.append({
                "id": stable, "owner_id": owner_id, "source": source,
                "filename": path.name, "language": language,
                "document_type": document_type, "chunk_index": index,
                "start_index": start, "content": content,
            })
    if not documents:
        return 0

    db = _connect()
    try:
        existing = {row["id"] for row in db.execute(
            "SELECT id FROM rag_chunks WHERE owner_id=? AND id IN (%s)" % ",".join("?" for _ in documents),
            (owner_id, *(document["id"] for document in documents)),
        )} if documents else set()
        if reset:
            with _DB_LOCK:
                db.execute("DELETE FROM rag_chunks WHERE owner_id=?", (owner_id,))
            new_documents = documents
        else:
            new_documents = [item for item in documents if item["id"] not in existing]
        if new_documents:
            workspace_count = db.execute(
                "SELECT COUNT(*) FROM rag_chunks WHERE owner_id IN (?, ?)", (owner_id, SHARED_OWNER)
            ).fetchone()[0]
            limit = MAX_SHARED_CHUNKS if owner_id == SHARED_OWNER else MAX_WORKSPACE_CHUNKS
            if workspace_count + len(new_documents) > limit:
                raise CloudRAGError(f"Hosted indexing is limited to {limit} chunks per workspace on the Free machine.")
            vectors = _embed_texts(
                [item["content"] for item in new_documents], task="document",
                titles=[item["filename"] for item in new_documents],
                consent=external_consent,
            )
            if len(vectors) != len(new_documents):
                raise CloudRAGError("Embedding count did not match document chunks; no index was changed.")
            with _DB_LOCK:
                db.execute("BEGIN IMMEDIATE")
                for item, vector in zip(new_documents, vectors):
                    db.execute("""INSERT OR REPLACE INTO rag_chunks
                        (id, owner_id, source, filename, language, document_type,
                         chunk_index, start_index, content, embedding_model, embedding_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (item["id"], item["owner_id"], item["source"], item["filename"],
                         item["language"], item["document_type"], item["chunk_index"],
                         item["start_index"], item["content"], EMBEDDING_MODEL,
                         json.dumps(vector, separators=(",", ":"))))
                # Replace changed content for the same source without duplicate stale chunks.
                for source in {item["source"] for item in documents}:
                    keep = [item["id"] for item in documents if item["source"] == source]
                    placeholders = ",".join("?" for _ in keep)
                    db.execute(f"DELETE FROM rag_chunks WHERE owner_id=? AND source=? AND id NOT IN ({placeholders})",
                               (owner_id, source, *keep))
                db.commit()
        return len(documents)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _matches(metadata: dict, filters: dict | None) -> bool:
    if not filters:
        return True
    for key, expected in filters.items():
        if key == "$and":
            if not all(_matches(metadata, item) for item in expected):
                return False
        elif key == "$or":
            if not any(_matches(metadata, item) for item in expected):
                return False
        elif isinstance(expected, dict):
            actual = metadata.get(key)
            if "$in" in expected and actual not in expected["$in"]:
                return False
            if "$eq" in expected and actual != expected["$eq"]:
                return False
            if "$ne" in expected and actual == expected["$ne"]:
                return False
        elif metadata.get(key) != expected:
            return False
    return True


def _tokens(text: str) -> list[str]:
    return [term.lower() for term in _TOKEN_RE.findall(text)]


def _bm25(query: str, rows: list[sqlite3.Row]) -> list[int]:
    tokens = [_tokens(row["content"]) for row in rows]
    query_tokens = set(_tokens(query))
    total = len(rows)
    if not total or not query_tokens:
        return []
    lengths = [len(item) for item in tokens]
    avg_length = sum(lengths) / total or 1
    scores = [0.0] * total
    for term in query_tokens:
        doc_freq = sum(term in doc for doc in tokens)
        if not doc_freq:
            continue
        inverse = math.log(1 + (total - doc_freq + 0.5) / (doc_freq + 0.5))
        for index, doc in enumerate(tokens):
            frequency = doc.count(term)
            if not frequency:
                continue
            denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * lengths[index] / avg_length)
            scores[index] += inverse * frequency * 2.5 / denominator
    return sorted(range(total), key=lambda index: (-scores[index], index))


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def _retrieve(query: str, *, owner_id: str, k: int, filters: dict | None,
              external_consent: bool) -> tuple[list[dict], float]:
    _require_consent(external_consent)
    db = _connect()
    try:
        raw = db.execute("SELECT * FROM rag_chunks WHERE owner_id IN (?, ?) ORDER BY created_at, id",
                         (owner_id, SHARED_OWNER)).fetchall()
    finally:
        db.close()
    rows = []
    for row in raw:
        if row["embedding_model"] != EMBEDDING_MODEL:
            raise CloudRAGError("Hosted index uses a different embedding model. Reingest the hosted sample and workspace documents before retrieval.")
        metadata = {key: row[key] for key in ("source", "filename", "language", "document_type", "chunk_index", "start_index")}
        if _matches(metadata, filters):
            rows.append(row)
    rows = rows[:MAX_WORKSPACE_CHUNKS + MAX_SHARED_CHUNKS]
    if not rows:
        return [], 0.0
    query_vector = _embed_texts([query], task="query", consent=external_consent)[0]
    vectors = [json.loads(row["embedding_json"]) for row in rows]
    vector_order = sorted(range(len(rows)), key=lambda index: _cosine(query_vector, vectors[index]), reverse=True)
    lexical_order = _bm25(query, rows)
    fused: dict[int, float] = {}
    for order in (vector_order, lexical_order):
        for rank, index in enumerate(order[:k * 3], start=1):
            fused[index] = fused.get(index, 0.0) + 1 / (60 + rank)
    selected = sorted(fused, key=lambda index: fused[index], reverse=True)[:k]
    evidence_score = max((_cosine(query_vector, vectors[index]) for index in selected), default=0.0)
    documents = []
    for index in selected:
        row = rows[index]
        documents.append({
            "page_content": row["content"],
            "metadata": {key: row[key] for key in ("source", "filename", "language", "document_type", "chunk_index", "start_index")},
        })
    return documents, evidence_score


def _ensure_public_samples(*, external_consent: bool) -> None:
    db = _connect()
    try:
        exists = db.execute("SELECT 1 FROM rag_chunks WHERE owner_id=? LIMIT 1", (SHARED_OWNER,)).fetchone()
    finally:
        db.close()
    if exists:
        return
    sample_root = Path(__file__).parent / "data"
    samples = [path for path in sample_root.iterdir()
               if path.is_file() and path.suffix.lower() in {".txt", ".md", ".markdown", ".py"}]
    if samples:
        ingest_documents(samples, owner_id=SHARED_OWNER, external_consent=external_consent)


def retrieve(query: str, *, owner_id: str = SHARED_OWNER, k: int = 4,
             filters: dict | None = None, external_consent: bool = False) -> list[dict]:
    return _retrieve(query, owner_id=owner_id, k=k, filters=filters,
                     external_consent=external_consent)[0]


def answer(query: str, *, owner_id: str = SHARED_OWNER, session_id: str | None = None,
           user_id: str | None = None, filters: dict | None = None, k: int = 4,
           public_evaluation: bool = False, external_consent: bool = False) -> dict:
    """Run the hosted hybrid RAG flow and return grounded answer/citations."""
    if public_evaluation:
        if owner_id != SHARED_OWNER:
            raise ValueError("Academic evaluations may only use the shared public samples")
        sample_root = Path(__file__).parent / "data"
        allowed = {str(path.resolve()) for path in sample_root.iterdir() if path.is_file()}
        sample_filter = {"source": {"$in": sorted(allowed)}}
        filters = {"$and": [sample_filter, filters]} if filters else sample_filter
    _require_consent(external_consent)
    started = time.perf_counter()
    sid = session_id or str(uuid.uuid4())
    if owner_id == SHARED_OWNER:
        _ensure_public_samples(external_consent=external_consent)
    from codementor.services.gemini_service import _get_client
    client, backend, model_name = _get_client()
    if not client or backend == "none":
        raise CloudRAGError("Hosted answer generation is not configured. Add GROQ_API_KEY in the Reflex app Secrets page.")
    if backend != "groq":
        raise CloudRAGError("The hosted RAG model provider is unavailable. Check the configured Groq service.")

    trace_id = uuid.uuid4().hex
    handler = None
    if os.getenv("LANGFUSE_ENABLED", "false").lower() == "true" and os.getenv("LANGFUSE_PRIVATE_DATA_OPT_IN", "false").lower() == "true":
        try:
            from codementor.rag_lab.pipeline import _langfuse_handler, _flush_trace
            handler = _langfuse_handler(trace_id, allow_private=True)
        except Exception as exc:
            logger.warning("Hosted trace initialization failed (%s)", type(exc).__name__)
    trace_metadata = {
        "session_id": sid, "langfuse_session_id": sid,
        "tags": ["devmentor-rag", "hybrid", "reflex-cloud", "gemini-embedding-2"],
        "langfuse_tags": ["devmentor-rag", "hybrid", "reflex-cloud", "gemini-embedding-2"],
        "model_name": model_name, "prompt_name": PROMPT_NAME, "prompt_version": PROMPT_VERSION,
    }
    if user_id:
        trace_metadata.update({"user_id": user_id, "langfuse_user_id": user_id})
    callbacks = [handler] if handler else []

    def run_query(question: str, config: dict | None = None):
        config = config or {}
        from langchain_core.runnables import RunnableLambda
        retriever = RunnableLambda(lambda text: _retrieve(
            text, owner_id=owner_id, k=k, filters=filters,
            external_consent=external_consent,
        )).with_config(run_name="cloud_hybrid_retriever", tags=["retriever", "bm25", "vector", "rrf"])
        documents, score = retriever.invoke(question, config=config)
        retrieved = [{"source": item["metadata"]["source"], "metadata": item["metadata"],
                      "text": item["page_content"]} for item in documents]
        if not documents or score < float(os.getenv("DEVMENTOR_RAG_EVIDENCE_THRESHOLD", "0.30")):
            return {"answer": _REFUSAL, "citations": [], "retrieved": retrieved, "usage": None}
        context = "\n\n".join(
            f"[SOURCE: {item['metadata']['filename']} | CHUNK: {item['metadata']['chunk_index']} | START: {item['metadata']['start_index']}]\n{item['page_content']}"
            for item in documents
        )
        prompt = build_rag_prompt(context, question)
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise CloudRAGError("Cloud RAG model integration is missing; rebuild the Reflex deployment with requirements.txt.") from exc
        llm = ChatOpenAI(
            model=model_name,
            base_url="https://api.groq.com/openai/v1",
            api_key=os.getenv("GROQ_API_KEY", ""),
            temperature=0,
            max_completion_tokens=MAX_GENERATION_TOKENS,
            reasoning_effort="none",
            extra_body={"reasoning_format": "hidden"},
            timeout=float(os.getenv("DEVMENTOR_GENERATION_TIMEOUT", "45")),
            max_retries=0,
        )
        metadata = {**trace_metadata, "retrieved_sources": [item["source"] for item in retrieved],
                    "retrieved_chunks": retrieved}
        response = llm.invoke(prompt, config={**config, "tags": ["devmentor-rag", "hybrid", "generation"],
                                              "metadata": metadata})
        text = str(response.content).strip()
        usage = getattr(response, "usage_metadata", None)
        if not text:
            raise CloudRAGError("The model returned an empty answer. Retry shortly.")
        if any(term in text.lower() for term in ("i don't have enough information", "not enough information in the context", "context does not contain")):
            return {"answer": _REFUSAL, "citations": [], "retrieved": retrieved, "usage": usage}
        citations = list(dict.fromkeys(item["metadata"]["source"] for item in documents))
        if not any(Path(source).name in text or source in text for source in citations):
            text += "\n\nSources:\n" + "\n".join(f"- {Path(source).name}" for source in citations)
        return {"answer": text, "citations": citations, "retrieved": retrieved, "usage": usage}

    if handler:
        try:
            from langchain_core.runnables import RunnableLambda
            result = RunnableLambda(run_query).with_config(run_name="devmentor_cloud_rag_query").invoke(
                query, config={"callbacks": callbacks, "metadata": trace_metadata,
                               "tags": ["devmentor-rag", "hybrid", "reflex-cloud"]})
        except Exception:
            try:
                from codementor.rag_lab.pipeline import _flush_trace
                _flush_trace(handler)
            finally:
                raise
        from codementor.rag_lab.pipeline import _flush_trace
        result["trace_id"] = _flush_trace(handler)
    else:
        result = run_query(query)
        result["trace_id"] = None
    result.update({"latency_ms": round((time.perf_counter() - started) * 1000, 2), "session_id": sid})
    return result


def clear_owner_documents(owner_id: str) -> int:
    """Delete only this browser workspace's hosted chunks and uploaded files."""
    if len(owner_id) != 32 or any(character not in "0123456789abcdef" for character in owner_id):
        raise ValueError("Invalid workspace owner scope")
    db = _connect()
    try:
        with _DB_LOCK:
            count = db.execute("SELECT COUNT(*) FROM rag_chunks WHERE owner_id=?", (owner_id,)).fetchone()[0]
            db.execute("DELETE FROM rag_chunks WHERE owner_id=?", (owner_id,))
            db.commit()
    finally:
        db.close()
    from codementor.rag_lab.pipeline import workspace_upload_dir
    import shutil
    upload_dir = workspace_upload_dir(owner_id)
    if upload_dir.exists():
        shutil.rmtree(upload_dir)
    return int(count)
