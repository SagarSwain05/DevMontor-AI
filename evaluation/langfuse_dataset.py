"""Upload and execute the public academic set as a real Langfuse dataset run."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import uuid

from dotenv import load_dotenv
load_dotenv(".env", override=False)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from codementor.rag_lab.config import settings
from codementor.rag_lab.pipeline import answer, ingest_documents
from codementor.rag_lab.config import check_ollama_models
from evaluation.run_eval import norm

DATASET_NAME = "devmentor-ai-academic-rag-15"
DATASET_FILE = ROOT / "evaluation" / "dataset.json"
OUTPUT_FILE = ROOT / "eval" / "langfuse_results.json"
TRACE_EXPORT = ROOT / "docs" / "langfuse_traces" / "academic_dataset_run.json"


def _value(item, key, default=None):
    return getattr(item, key, default) if not isinstance(item, dict) else item.get(key, default)


def _tokens(text: str) -> set[str]:
    return norm(text or "")


def _prepare_dataset(client, cases):
    try:
        dataset = client.get_dataset(DATASET_NAME)
    except Exception:
        client.create_dataset(
            name=DATASET_NAME,
            description="15 public, project-authored ground-truth cases for DevMentor-AI hybrid RAG.",
            metadata={"track": "RAG", "model": settings.llm_model, "public_sample_only": True},
        )
        dataset = client.get_dataset(DATASET_NAME)
    existing = {
        (getattr(item, "metadata", None) or {}).get("case_id")
        for item in getattr(dataset, "items", [])
    }
    for case in cases:
        if case["id"] in existing:
            continue
        client.create_dataset_item(
            dataset_name=DATASET_NAME,
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"devmentor-ai:{DATASET_NAME}:{case['id']}")),
            input={"question": case["question"]},
            expected_output={
                "answer": case["expected_answer"],
                "source": case.get("expected_source"),
                "sources": case.get("expected_sources", []),
                "behavior": case["expected_behavior"],
            },
            metadata={"case_id": case["id"], "category": case["category"],
                      "filters": case.get("filters"), "public_sample_only": True},
        )
    return client.get_dataset(DATASET_NAME)


def main() -> int:
    if os.getenv("LANGFUSE_ENABLED", "false").lower() != "true":
        print("BLOCKED: set LANGFUSE_ENABLED=true for a real Langfuse dataset run.")
        return 2
    if not os.getenv("LANGFUSE_PUBLIC_KEY") or not os.getenv("LANGFUSE_SECRET_KEY"):
        print("BLOCKED: Langfuse public and secret keys are required in the local environment.")
        return 2
    if not os.getenv("OLLAMA_BASE_URL") and not settings.ollama_base_url:
        print("BLOCKED: configure the local Ollama endpoint before running the experiment.")
        return 2
    model_status = check_ollama_models()
    if not model_status.get("available") or not model_status.get("llm") or not model_status.get("embedding"):
        print("BLOCKED: configured Ollama chat and embedding models must both be reachable.")
        return 2

    try:
        from langfuse import get_client
        client = get_client()
        cases = json.loads(DATASET_FILE.read_text(encoding="utf-8"))
        sample_root = ROOT / "codementor" / "rag_lab" / "data"
        sample_files = sorted(p for p in sample_root.iterdir()
                              if p.is_file() and p.suffix.lower() in {".txt", ".md", ".markdown", ".py"})
        ingest_documents(sample_files)
        dataset = _prepare_dataset(client, cases)

        def task(*, item, **_kwargs):
            input_data = _value(item, "input", {}) or {}
            metadata = _value(item, "metadata", {}) or {}
            expected = _value(item, "expected_output", {}) or {}
            case_id = metadata.get("case_id", "academic")
            result = answer(
                input_data["question"],
                session_id=f"academic-eval-{case_id}",
                filters=metadata.get("filters"),
                k=4,
                public_evaluation=True,
            )
            return {
                "answer": result["answer"],
                "citations": [Path(source).name for source in result.get("citations", [])],
                "retrieved_sources": [Path(row.get("source", "")).name for row in result.get("retrieved", [])],
                "usage": result.get("usage"),
                "latency_ms": result["latency_ms"],
                "trace_id": result.get("trace_id"),
                "expected": expected,
            }

        def evaluator(name, compute):
            def score(*, output, **kwargs):
                expected = kwargs.get("expected_output") or output.get("expected") or {}
                return {"name": name, "value": compute(output, expected),
                        "comment": "Deterministic score from ground-truth labels."}
            return score

        def recall(out, exp):
            wanted = set(exp.get("sources") or ([exp["source"]] if exp.get("source") else []))
            found = set(out.get("retrieved_sources", []))
            return float(not wanted or bool(wanted & found))

        def mrr(out, exp):
            wanted = set(exp.get("sources") or ([exp["source"]] if exp.get("source") else []))
            return next((1.0 / rank for rank, source in enumerate(out.get("retrieved_sources", []), 1)
                         if source in wanted), 1.0 if not wanted else 0.0)

        def citation(out, exp):
            wanted = set(exp.get("sources") or ([exp["source"]] if exp.get("source") else []))
            cited = set(out.get("citations", []))
            return float(wanted <= cited if wanted else not cited)

        def refusal(out, exp):
            refused = "don't have enough information" in out.get("answer", "").lower()
            return float(refused == (exp.get("behavior") == "refuse"))

        def relevance(out, exp):
            if exp.get("behavior") == "refuse":
                return refusal(out, exp)
            expected = _tokens(exp.get("answer", ""))
            return len(_tokens(out.get("answer", "")) & expected) / max(len(expected), 1)

        def overall(out, exp):
            expected = exp.get("behavior") == "refuse"
            behavior_ok = bool(refusal(out, exp))
            retrieval_ok = bool(recall(out, exp))
            cite_ok = bool(citation(out, exp))
            relevance_ok = relevance(out, exp) >= 0.5
            return float(behavior_ok and retrieval_ok and cite_ok and relevance_ok)

        result = dataset.run_experiment(
            name="DevMentor-AI Hybrid RAG Evaluation",
            run_name="qwen3-4b-nomic-embed-text-canonical-scorer-v2",
            description="Deterministic 15-case RAG track evaluation; answer relevance is token-overlap, not an LLM judge.",
            task=task,
            evaluators=[
                evaluator("retrieval_recall_at_4", recall),
                evaluator("mrr", mrr),
                evaluator("citation_correctness", citation),
                evaluator("answer_relevance_token_overlap", relevance),
                evaluator("refusal_accuracy", refusal),
                evaluator("overall_pass", overall),
                lambda *, output, **_: {"name": "latency_ms", "value": float(output["latency_ms"]),
                                        "comment": "Observed end-to-end local pipeline latency in milliseconds."},
            ],
            max_concurrency=1,
            metadata={"track": "RAG", "model": settings.llm_model,
                      "embedding_model": settings.embedding_model, "num_ctx": str(settings.num_ctx)},
        )
        client.flush()
        rows = []
        trace_evidence = []
        for item_result in result.item_results:
            evaluations = {e.name: e.value for e in item_result.evaluations}
            output = item_result.output or {}
            case_id = (_value(item_result.item, "metadata", {}) or {}).get("case_id")
            trace_id = output.get("trace_id") or item_result.trace_id
            rows.append({"case_id": case_id,
                         "trace_id": trace_id, "scores": evaluations,
                         "latency_ms": output.get("latency_ms")})
            if trace_id:
                observations = client.api.observations.get_many(
                    trace_id=trace_id, limit=100,
                    fields="core,basic,model,usage,metrics,trace_context",
                ).data
                trace_evidence.append({
                    "case_id": case_id,
                    "trace_id": trace_id,
                    "observations": [{
                        "id": obs.id,
                        "parent_observation_id": obs.parent_observation_id,
                        "name": obs.name,
                        "type": obs.type,
                        "start_time": obs.start_time.isoformat() if obs.start_time else None,
                        "end_time": obs.end_time.isoformat() if obs.end_time else None,
                        "latency_ms": obs.latency,
                        "model": obs.model,
                        "session_id": obs.session_id,
                        "tags": obs.tags,
                        "usage_details": obs.usage_details,
                    } for obs in observations],
                    "content_exported": False,
                })
        payload = {"dataset": DATASET_NAME, "experiment_id": result.experiment_id,
                   "case_count": len(rows), "items": rows}
        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT_FILE.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        TRACE_EXPORT.parent.mkdir(parents=True, exist_ok=True)
        TRACE_EXPORT.write_text(json.dumps({"dataset": DATASET_NAME,
            "experiment_id": result.experiment_id, "content_exported": False,
            "traces": trace_evidence}, indent=2) + "\n", encoding="utf-8")
        client.flush()
        print(json.dumps({"dataset": DATASET_NAME, "experiment_id": result.experiment_id,
                          "case_count": len(rows)}, indent=2))
        return 0
    except Exception as exc:
        print(f"Langfuse dataset run failed ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
