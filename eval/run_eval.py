"""Academic evaluation command delegating to the canonical evaluation runner."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.run_eval import main as _canonical_main


def main() -> int:
    result = _canonical_main(output_dir=Path(__file__).resolve().parent)
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    raise SystemExit(main())
