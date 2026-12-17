"""Create a private Reflex signing key without printing or replacing credentials."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import sys


def ensure_key(path: Path = Path(".env")) -> str:
    if not path.is_file():
        raise FileNotFoundError(".env is missing; copy .env.example first")
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("REFLEX_SECRET_KEY="):
            current = stripped.split("=", 1)[1].strip().strip("\"'")
            if current:
                if len(current.encode()) < 32:
                    raise ValueError("REFLEX_SECRET_KEY exists but is shorter than 32 bytes; left unchanged")
                os.chmod(path, 0o600)
                return "existing"
            lines[index] = f"REFLEX_SECRET_KEY={secrets.token_hex(32)}\n"
            path.write_text("".join(lines), encoding="utf-8")
            os.chmod(path, 0o600)
            return "created"

    # Only add a key when no key setting exists; preserve all other settings.
    with path.open("a", encoding="utf-8") as output:
        if lines and not lines[-1].endswith(("\n", "\r")):
            output.write("\n")
        output.write(f"REFLEX_SECRET_KEY={secrets.token_hex(32)}\n")
    os.chmod(path, 0o600)
    return "created"


if __name__ == "__main__":
    try:
        target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".env")
        result = ensure_key(target)
    except (OSError, ValueError) as exc:
        print(f"Could not configure Reflex session key: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print("Persistent Reflex key already present; unchanged." if result == "existing"
          else "Persistent Reflex key added to .env; value was not displayed.")
