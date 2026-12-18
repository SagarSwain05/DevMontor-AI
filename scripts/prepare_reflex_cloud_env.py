"""Prepare a private, persistent non-provider env file for Reflex Cloud deploy.

The generated file contains only the Reflex session signing key and non-secret
deployment settings. Groq/Gemini API keys must be entered in the hosted app's
Reflex Secrets page after its first deployment.
"""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import sys
from urllib.parse import urlsplit

TARGET = Path(".env.reflex-cloud")
PUBLIC_VALUES = {
    "DEVMENTOR_PUBLIC_DEPLOYMENT": "true",
    "DEVMENTOR_CLOUD_MODE": "true",
    "REFLEX_IS_REFLEX_CLOUD": "true",
    "DEVMENTOR_MAX_CONCURRENT_INFERENCE": "1",
    "GROQ_MODEL": "qwen/qwen3.8-27b",
    "OLLAMA_MODEL": "qwen3:4b",
    "OLLAMA_EMBED_MODEL": "nomic-embed-text",
    "OLLAMA_NUM_CTX": "8192",
    "DEVMENTOR_GENERATION_TIMEOUT": "45",
    "DEVMENTOR_OPTIMIZATION_TOTAL_TIMEOUT": "90",
    "DEVMENTOR_EMBED_TIMEOUT": "25",
    "DEVMENTOR_RAG_EVIDENCE_THRESHOLD": "0.30",
    "LANGFUSE_ENABLED": "false",
    "LANGFUSE_PRIVATE_DATA_OPT_IN": "false",
    "DATABASE_URL": "sqlite:////tmp/devmentor-cloud/reflex.sqlite3",
    "DEVMENTOR_AUDIT_DB": "/tmp/devmentor-cloud/audits.sqlite3",
    "DEVMENTOR_WORKSPACE_IDENTITY_DB": "/tmp/devmentor-cloud/workspaces.sqlite3",
    "DEVMENTOR_CLOUD_RAG_DB": "/tmp/devmentor-cloud/rag.sqlite3",
    "RAG_UPLOAD_PATH": "/tmp/devmentor-cloud/uploads",
    # Empty until the first Reflex Cloud deployment assigns its actual URL.
    "REFLEX_DEPLOY_URL": "",
    "REFLEX_API_URL": "",
    "REFLEX_CORS_ALLOWED_ORIGINS": "",
}
PROVIDER_KEYS = {"GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY"}


def prepare(path: Path = TARGET) -> str:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        name, value = stripped.split("=", 1)
        values[name.strip()] = value.strip().strip("\"'")
    if PROVIDER_KEYS.intersection(values):
        raise ValueError("Provider API keys must be removed from this file and configured in Reflex Cloud app Secrets.")
    unexpected = set(values) - (set(PUBLIC_VALUES) | {"REFLEX_SECRET_KEY"})
    if unexpected:
        raise ValueError("This deployment env file contains an unrecognized variable; review and remove it before deployment.")
    existing_secret = values.get("REFLEX_SECRET_KEY", "")
    if existing_secret and len(existing_secret.encode()) < 32:
        raise ValueError("Existing REFLEX_SECRET_KEY is too short; left unchanged.")
    if not existing_secret:
        values["REFLEX_SECRET_KEY"] = secrets.token_hex(32)
    configured_origins = {
        name: values.get(name, "")
        for name in ("REFLEX_DEPLOY_URL", "REFLEX_API_URL", "REFLEX_CORS_ALLOWED_ORIGINS")
    }
    values.update(PUBLIC_VALUES)
    for name, value in configured_origins.items():
        if value:
            values[name] = value
    output = "# Generated deployment configuration; ignored by Git.\n" + "".join(
        f"{key}={value}\n" for key, value in values.items()
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(output, encoding="utf-8")
    os.chmod(path, 0o600)
    return "existing" if existing_secret else "created"


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        path = Path(args[0]) if args and not args[0].startswith("https://") else TARGET
        origin = next((arg for arg in args if arg.startswith("https://")), None)
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme != "https" or not parsed.netloc or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                raise ValueError("Pass the exact HTTPS deployment origin without a path or query string.")
            lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
            current = {}
            for line in lines:
                if "=" in line and not line.lstrip().startswith("#"):
                    key, value = line.split("=", 1)
                    current[key.strip()] = value.strip().strip("\"'")
            current["REFLEX_DEPLOY_URL"] = origin.rstrip("/")
            current["REFLEX_CORS_ALLOWED_ORIGINS"] = origin.rstrip("/")
            api_origin = next((arg for arg in args if arg.startswith("--api-origin=")), None)
            if api_origin:
                api_value = api_origin.split("=", 1)[1]
                api_parsed = urlsplit(api_value)
                if api_parsed.scheme != "https" or not api_parsed.netloc or api_parsed.path not in {"", "/"}:
                    raise ValueError("The optional API origin must be an HTTPS origin without a path.")
                current["REFLEX_API_URL"] = api_value.rstrip("/")
            path.write_text("# Private Reflex Cloud deployment settings.\n" + "".join(f"{k}={v}\n" for k, v in current.items()), encoding="utf-8")
            os.chmod(path, 0o600)
        status = prepare(path)
    except (OSError, ValueError) as exc:
        print(f"Reflex Cloud configuration was not prepared: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print("Private Reflex Cloud environment prepared; signing key value was not displayed.")
