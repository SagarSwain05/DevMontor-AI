"""Run the unchanged 15-case evaluation with resumable, quota-bounded batches.

Run inside the ZeroGPU Space environment. Each answerable case may request one
GPU allocation. Use --max-cases to bound a batch and --resume to continue from
an existing results file after a free quota reset. No paid hardware is enabled.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATASET = ROOT / "evaluation" / "dataset.json"
DEFAULT_RESULTS = ROOT / "evaluation" / "results.json"


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_]+", (text or "").lower()))


def answer_relevance(expected: str, actual: str) -> float:
    """Deterministic token F1 for expected-answer coverage (not an LLM judge)."""
    wanted, returned = _tokens(expected), _tokens(actual)
    if not wanted or not returned:
        return 0.0
    overlap = len(wanted & returned)
    precision = overlap / len(returned)
    recall = overlap / len(wanted)
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def score_case(case: dict, sources: list[str], answer: str, citations: list[str],
               latency_ms: float, error: str | None = None) -> dict:
    expected_source = case.get("expected_source")
    expected_refusal = case.get("expected_behavior") == "refuse"
    refused = (answer or "").strip() == "I don't have enough information in the indexed sources to answer that."
    return {
        "id": case["id"],
        "category": case["category"],
        "expected_behavior": case["expected_behavior"],
        "retrieved_sources": sources,
        "verified_citations": citations,
        "answer": answer,
        "latency_ms": round(latency_ms, 2),
        "error": error,
        "retrieval_recall_at_4": bool(expected_source and expected_source in sources),
        "reciprocal_rank": (1 / (sources.index(expected_source) + 1)) if expected_source in sources else 0.0,
        "citation_correct": bool(expected_source and expected_source in citations),
        "answer_relevance": round(answer_relevance(case.get("expected_answer", ""), answer), 4) if not expected_refusal else None,
        "refusal_correct": (refused == expected_refusal),
        "passed": bool(
            not error
            and ((expected_refusal and refused)
                 or (not expected_refusal and expected_source in sources
                     and expected_source in citations
                     and answer_relevance(case.get("expected_answer", ""), answer) >= 0.25))
        ),
    }


def summarize(rows: list[dict], total_cases: int) -> dict:
    complete = [row for row in rows if not row.get("error")]
    answerable = [row for row in complete if row["expected_behavior"] != "refuse"]
    refusal = [row for row in complete if row["expected_behavior"] == "refuse"]
    return {
        "completed_cases": len(complete),
        "total_cases": total_cases,
        "pending_cases": total_cases - len(complete),
        "retrieval_recall_at_4": round(sum(row["retrieval_recall_at_4"] for row in answerable) / len(answerable), 4) if answerable else None,
        "mrr": round(sum(row["reciprocal_rank"] for row in answerable) / len(answerable), 4) if answerable else None,
        "citation_correctness": round(sum(row["citation_correct"] for row in answerable) / len(answerable), 4) if answerable else None,
        "answer_relevance_mean_token_f1": round(sum(row["answer_relevance"] for row in answerable) / len(answerable), 4) if answerable else None,
        "refusal_accuracy": round(sum(row["refusal_correct"] for row in refusal) / len(refusal), 4) if refusal else None,
        "overall_pass_rate": round(sum(row["passed"] for row in complete) / len(complete), 4) if complete else None,
        "mean_latency_ms": round(sum(row["latency_ms"] for row in rows) / len(rows), 2) if rows else None,
    }


def run(dataset_path: Path = DATASET, results_path: Path = DEFAULT_RESULTS,
        *, max_cases: int = 3, resume: bool = False, generate_fn=None) -> dict:
    if max_cases < 1 or max_cases > 3:
        raise ValueError("max_cases must be between 1 and 3; continue later with --resume")
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    result = json.loads(results_path.read_text(encoding="utf-8")) if resume and results_path.exists() else {
        "schema_version": 1, "dataset": str(dataset_path.name), "started_at": datetime.now(timezone.utc).isoformat(), "cases": []
    }
    complete_ids = {row["id"] for row in result["cases"] if not row.get("error")}

    # Runtime imports are delayed so scoring functions can be unit tested
    # without loading any model or requesting a ZeroGPU allocation.
    from cloud_rag import REFUSAL, assemble_context, ingest_bundled_samples, retrieve, validated_citations
    from cloud_models import CONTEXT_LIMIT, generate_rag_answer, tokenizer

    ingest_bundled_samples(ROOT / "codementor" / "rag_lab" / "data")
    owner_id = uuid.uuid4().hex  # retrieves shared curated samples only
    batch = 0
    for case in dataset:
        if case["id"] in complete_ids:
            continue
        if batch >= max_cases:
            break
        started = time.perf_counter()
        try:
            filter_value = None
            if case["category"] == "metadata_filter" and case.get("expected_source"):
                suffix = Path(case["expected_source"]).suffix.lower().lstrip(".")
                filter_value = {"document_type": suffix}
            docs, evidence = retrieve(case["question"], owner_id, k=4, filters=filter_value)
            sources = list(dict.fromkeys(doc.metadata.get("filename") for doc in docs if doc.metadata.get("filename")))
            citations = []
            answer = REFUSAL
            if not docs or evidence < 0.30:
                pass
            else:
                context, used, _prompt_tokens = assemble_context(
                    docs, case["question"], tokenizer, output_tokens=512, context_tokens=CONTEXT_LIMIT,
                )
                generator = generate_fn or generate_rag_answer
                generated = generator(case["question"], context, 512)
                answer = generated["text"]
                citations = validated_citations(answer, used)
                if not citations:
                    answer = REFUSAL
            elapsed = (time.perf_counter() - started) * 1000
            row = score_case(case, sources, answer, citations, elapsed)
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000
            row = score_case(case, [], "", [], elapsed, error=type(exc).__name__)
        result["cases"] = [item for item in result["cases"] if item["id"] != case["id"]] + [row]
        result["cases"].sort(key=lambda item: next((index for index, entry in enumerate(dataset) if entry["id"] == item["id"]), 10_000))
        result["updated_at"] = datetime.now(timezone.utc).isoformat()
        result["metrics"] = summarize(result["cases"], len(dataset))
        _atomic_json(results_path, result)
        batch += 1
    result["metrics"] = summarize(result["cases"], len(dataset))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-cases", type=int, default=3, help="maximum new cases in this run (1–3; default 3)")
    parser.add_argument("--resume", action="store_true", help="resume from an existing results file")
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    args = parser.parse_args()
    result = run(results_path=args.results, max_cases=args.max_cases, resume=args.resume)
    print(json.dumps(result["metrics"], indent=2))


if __name__ == "__main__":
    main()
