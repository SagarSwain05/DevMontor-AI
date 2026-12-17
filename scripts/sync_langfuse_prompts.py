"""Publish the canonical academic prompt to Langfuse Prompt Management."""
from dotenv import load_dotenv
load_dotenv(".env", override=False)

import os
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.prompts import PROMPT_NAME, PROMPT_VERSION, RAG_SYSTEM_PROMPT


def main() -> int:
    if not os.getenv("LANGFUSE_ENABLED", "false").lower() == "true":
        print("SKIP: set LANGFUSE_ENABLED=true to sync the academic prompt.")
        return 0
    if not os.getenv("LANGFUSE_PUBLIC_KEY") or not os.getenv("LANGFUSE_SECRET_KEY"):
        print("SKIP: Langfuse credentials are not configured.")
        return 0
    try:
        from langfuse import get_client
        client = get_client()
        try:
            current = client.get_prompt(PROMPT_NAME, label="production", type="text")
        except Exception:
            current = None
        if current is not None and getattr(current, "prompt", None) == RAG_SYSTEM_PROMPT:
            print(f"Prompt already synchronized: {PROMPT_NAME} ({PROMPT_VERSION}).")
            return 0
        client.create_prompt(
            name=PROMPT_NAME,
            prompt=RAG_SYSTEM_PROMPT,
            labels=["production"],
            tags=["devmentor-ai", "rag", "academic", PROMPT_VERSION],
            type="text",
            commit_message=f"Sync canonical prompt {PROMPT_VERSION}",
        )
        client.flush()
        print(f"Synchronized prompt: {PROMPT_NAME} ({PROMPT_VERSION}).")
        return 0
    except Exception as exc:
        print(f"Langfuse prompt sync failed ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
