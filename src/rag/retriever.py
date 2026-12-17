"""Academic query entry point; delegates to the existing hybrid pipeline."""
import argparse
import json
from codementor.rag_lab.pipeline import answer, retrieve, REFUSAL


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the DevMentor hybrid RAG corpus")
    parser.add_argument("question")
    parser.add_argument("--k", type=int, default=4)
    parser.add_argument("--filter", dest="metadata_filter", help="JSON Chroma metadata filter")
    args = parser.parse_args()
    filters = json.loads(args.metadata_filter) if args.metadata_filter else None
    result = answer(args.question, k=args.k, filters=filters)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("answer") != REFUSAL or result.get("citations") == [] else 1


if __name__ == "__main__":
    raise SystemExit(main())
