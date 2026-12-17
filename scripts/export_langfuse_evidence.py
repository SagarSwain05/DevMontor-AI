"""Export safe trace structure/token/latency metadata, never prompts or outputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, default=ROOT / "eval" / "langfuse_results.json")
    parser.add_argument("--output", type=Path, default=ROOT / "docs/langfuse_traces/academic_dataset_run.json")
    args = parser.parse_args()
    try:
        from langfuse import get_client
        client = get_client()
        run = json.loads(args.run.read_text(encoding="utf-8"))
        traces = []
        for item in run.get("items", []):
            trace_id = item.get("trace_id")
            if not trace_id:
                raise RuntimeError(f"No trace ID was captured for case {item.get('case_id')}")
            observations = client.api.observations.get_many(
                trace_id=trace_id,
                limit=100,
                fields="core,basic,model,usage,metrics,trace_context",
            ).data
            traces.append({
                "case_id": item.get("case_id"),
                "trace_id": trace_id,
                "scores": item.get("scores", {}),
                "observations": [{
                    "id": obs.id,
                    "parent_observation_id": obs.parent_observation_id,
                    "name": obs.name,
                    "type": obs.type,
                    "start_time": obs.start_time.isoformat() if obs.start_time else None,
                    "end_time": obs.end_time.isoformat() if obs.end_time else None,
                    "latency_seconds": obs.latency,
                    "model": obs.model,
                    "session_id": obs.session_id,
                    "tags": obs.tags,
                    "usage_details": obs.usage_details,
                } for obs in observations],
                "content_exported": False,
            })
        evidence = {"dataset": run.get("dataset"),
                    "experiment_id": run.get("experiment_id"),
                    "case_count": len(traces), "content_exported": False, "traces": traces}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        client.flush()
        with_usage = sum(any(obs.get("usage_details") for obs in row["observations"]) for row in traces)
        print(f"Exported {len(traces)} trace trees; usage visible in {with_usage}; content omitted.")
        return 0
    except Exception as exc:
        print(f"Langfuse evidence export failed ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
