"""Configuration for the local Ollama RAG pipeline."""
from dataclasses import dataclass
import os

try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=os.path.join(os.getcwd(), ".env"), override=False)
except ImportError:
    pass

@dataclass(frozen=True)
class Settings:
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    llm_model: str = os.getenv("OLLAMA_MODEL", "qwen3:4b")
    embedding_model: str = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    num_ctx: int = int(os.getenv("OLLAMA_NUM_CTX", "8192"))
    chroma_path: str = os.getenv("RAG_CHROMA_PATH", "data/chroma")
    collection: str = os.getenv("RAG_COLLECTION", "devmentor_knowledge")
    upload_path: str = os.getenv(
        "RAG_UPLOAD_PATH",
        "/tmp/devmentor-cloud/uploads"
        if os.getenv("DEVMENTOR_CLOUD_MODE", "false").lower() in {"1", "true", "yes"}
        else str(os.path.join(os.path.dirname(__file__), "uploads")),
    )
    langfuse_enabled: bool = os.getenv("LANGFUSE_ENABLED", "false").lower() == "true"

settings = Settings()

def check_ollama_models() -> dict:
    """Report Ollama connectivity and required model availability without raising."""
    import urllib.request, json
    try:
        with urllib.request.urlopen(settings.ollama_base_url.rstrip("/") + "/api/tags", timeout=3) as r:
            names = [m["name"] for m in json.load(r).get("models", [])]
        normalized = {name.split(":", 1)[0] for name in names}
        def installed(model: str) -> bool:
            return model in names or model.split(":", 1)[0] in normalized
        return {"available": True, "llm": installed(settings.llm_model),
                "embedding": installed(settings.embedding_model), "models": names}
    except Exception as exc:
        return {"available": False, "llm": False, "embedding": False, "error": str(exc)}
