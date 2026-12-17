"""Ingest the checked-in sample knowledge base into persistent Chroma."""
from pathlib import Path
from .pipeline import ingest_documents
DATA=Path(__file__).parent/'data'
if __name__=='__main__':
    paths=sorted(p for p in DATA.iterdir() if p.suffix.lower() in {'.txt','.md','.py'})
    count=ingest_documents(paths)
    print(f"Processed {len(paths)} sample documents ({', '.join(p.name for p in paths)}); indexed {count} chunks into persistent Chroma.")
