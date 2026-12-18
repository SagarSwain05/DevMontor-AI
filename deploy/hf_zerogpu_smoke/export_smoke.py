"""Export the reviewed Gradio application and allowlisted shared services.

The exporter never traverses the project. It copies only this explicit source
allowlist into a new or empty destination; it does not authenticate or upload.
"""
from __future__ import annotations

from pathlib import Path
import shutil


PACKAGE_DIR = Path(__file__).resolve().parent
ALLOWLIST = {
    "README.md": PACKAGE_DIR / "README.md",
    "FEATURE_INVENTORY.md": PACKAGE_DIR / "FEATURE_INVENTORY.md",
    "app.py": PACKAGE_DIR / "app.py",
    "cloud_backend.py": PACKAGE_DIR / "cloud_backend.py",
    "cloud_rag.py": PACKAGE_DIR / "cloud_rag.py",
    "cloud_workspace.py": PACKAGE_DIR / "cloud_workspace.py",
    "cloud_models.py": PACKAGE_DIR / "cloud_models.py",
    "requirements.txt": PACKAGE_DIR / "requirements.txt",
    "parity_manifest.json": PACKAGE_DIR / "parity_manifest.json",
    "evaluation/dataset.json": PACKAGE_DIR / "evaluation/dataset.json",
    "evaluation/__init__.py": PACKAGE_DIR / "evaluation/__init__.py",
    "evaluation/run_eval.py": PACKAGE_DIR / "evaluation/run_eval.py",
    "codementor/__init__.py": PACKAGE_DIR / "codementor/__init__.py",
    "codementor/services/__init__.py": PACKAGE_DIR / "codementor/services/__init__.py",
    "codementor/services/analysis_service.py": PACKAGE_DIR / "codementor/services/analysis_service.py",
    "codementor/services/ast_analyzer.py": PACKAGE_DIR / "codementor/services/ast_analyzer.py",
    "codementor/services/audit_store.py": PACKAGE_DIR / "codementor/services/audit_store.py",
    "codementor/services/cfg_service.py": PACKAGE_DIR / "codementor/services/cfg_service.py",
    "codementor/services/gemini_service.py": PACKAGE_DIR / "codementor/services/gemini_service.py",
    "codementor/services/github_service.py": PACKAGE_DIR / "codementor/services/github_service.py",
    "codementor/services/linter_service.py": PACKAGE_DIR / "codementor/services/linter_service.py",
    "codementor/services/quality_scoring.py": PACKAGE_DIR / "codementor/services/quality_scoring.py",
    "codementor/rag_lab/data/chroma_persistence.txt": PACKAGE_DIR / "codementor/rag_lab/data/chroma_persistence.txt",
    "codementor/rag_lab/data/python_async.md": PACKAGE_DIR / "codementor/rag_lab/data/python_async.md",
    "codementor/rag_lab/data/rag_hybrid.md": PACKAGE_DIR / "codementor/rag_lab/data/rag_hybrid.md",
    "codementor/rag_lab/data/security.txt": PACKAGE_DIR / "codementor/rag_lab/data/security.txt",
    "codementor/rag_lab/data/testing.py": PACKAGE_DIR / "codementor/rag_lab/data/testing.py",
    "src/__init__.py": PACKAGE_DIR / "src/__init__.py",
    "src/prompts.py": PACKAGE_DIR / "src/prompts.py",
}


def export_package(destination: Path) -> list[str]:
    destination = Path(destination).expanduser().resolve()
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError("Refusing to export over a non-empty directory")
    destination.mkdir(parents=True, exist_ok=True)

    exported: list[str] = []
    for relative, source in ALLOWLIST.items():
        source = source.resolve(strict=True)
        if not source.is_file():
            raise FileNotFoundError(f"Allowlisted source is not a file: {relative}")
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        exported.append(relative)

    return sorted(exported)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new/empty temporary export directory")
    args = parser.parse_args()
    for item in export_package(args.destination):
        print(item)
