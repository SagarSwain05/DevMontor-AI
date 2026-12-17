"""Academic ingestion entry point; delegates to the existing RAG pipeline."""
from pathlib import Path
from codementor.rag_lab.pipeline import ingest_documents

SAMPLE_DATA = Path(__file__).resolve().parents[2] / "codementor" / "rag_lab" / "data"


def main() -> int:
    paths = sorted(
        p for p in SAMPLE_DATA.iterdir()
        if p.is_file() and p.suffix.lower() in {".txt", ".md", ".markdown", ".py"}
    )
    chunks = ingest_documents(paths)
    print(f"Ingested {len(paths)} approved sample files as {chunks} chunks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
