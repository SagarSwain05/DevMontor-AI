"""Academic app entry point that launches the existing Reflex application."""
from pathlib import Path
import subprocess
import sys


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    return subprocess.call(
        [sys.executable, "scripts/run_dev.py"], cwd=root
    )


if __name__ == "__main__":
    raise SystemExit(main())
