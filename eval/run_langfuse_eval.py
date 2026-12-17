"""Run the public academic corpus as an actual Langfuse dataset experiment."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.langfuse_dataset import main


if __name__ == "__main__":
    raise SystemExit(main())
