"""DevMentor-AI hosted workspace, built from the existing application services."""
from __future__ import annotations

import json
import hashlib
import hmac
from html import escape
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from threading import Lock

import gradio as gr
from PIL import Image

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = next(
    (candidate for candidate in (PACKAGE_DIR, *PACKAGE_DIR.parents)
     if (candidate / "src" / "prompts.py").is_file()),
    None,
)
if REPO_ROOT is None:
    raise RuntimeError("DevMentor-AI deployment is missing shared source modules")
os.environ.setdefault("DEVMENTOR_SPACE_DATA", "/tmp/devmentor-space-data")
os.environ.setdefault("DEVMENTOR_AUDIT_DB", str(Path(os.environ["DEVMENTOR_SPACE_DATA"]) / "audit.sqlite3"))
os.environ.setdefault("MPLCONFIGDIR", str(Path(os.environ["DEVMENTOR_SPACE_DATA"]) / "matplotlib"))
import sys
sys.path.insert(0, str(REPO_ROOT))

from cloud_backend import (  # noqa: E402
    control_flow, delete_history_item, get_history, import_public_github_repo,
    issues_markdown, json_summary, model_error_message, model_error_metrics,
    open_history_item, quality_markdown,
    run_static_analysis, update_history_summary,
)
from cloud_rag import (  # noqa: E402
    REFUSAL, assemble_context, delete_workspace_documents, document_type_filter, ingest_bundled_samples,
    ingest_files, retrieve, validated_citations,
)
from cloud_workspace import (  # noqa: E402
    initialize_workspace, verify_workspace_token,
)
from codementor.services.analysis_service import apply_optimization_code  # noqa: E402
from src.prompts import PROMPT_NAME, PROMPT_VERSION  # noqa: E402

logger = logging.getLogger("devmentor.cloud")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

from cloud_models import (  # noqa: E402
    CONTEXT_LIMIT, MODEL_LOAD_SECONDS, QWEN_MODEL_ID, QWEN_REVISION,
    generate_chat_answer, generate_optimized_source, generate_rag_answer,
    generate_recommendations, tokenizer,
)

_BROWSER_STATE_SECRET = os.getenv("DEVMENTOR_BROWSER_STATE_SECRET") or secrets.token_urlsafe(48)
_EVALUATION_KEY = os.getenv("DEVMENTOR_EVALUATION_KEY", "")
_EVALUATION_ENABLED = len(_EVALUATION_KEY.encode("utf-8")) >= 32
LANGUAGES = ["python", "javascript", "typescript", "java", "c", "cpp", "go", "rust"]
DEFAULT_CODE = """def greet(name: str) -> str:
    return f"Hello, {name}!"


if __name__ == "__main__":
    print(greet("DevMentor-AI"))
"""
MAX_UPLOAD_BYTES = 2_000_000
MAX_UPLOAD_FILES = 20
_RATE_LOCK = Lock()
_GPU_ACTIVE: set[str] = set()
_GPU_REQUESTS: dict[tuple[str, str], deque[float]] = defaultdict(deque)


@contextmanager
def _gpu_request(owner_id: str, action: str, *, limit: int = 6):
    """Bound repeated model requests and reject duplicate in-flight workspace calls."""
    now = time.monotonic()
    key = (owner_id, action)
    with _RATE_LOCK:
        recent = _GPU_REQUESTS[key]
        while recent and now - recent[0] >= 60:
            recent.popleft()
        if owner_id in _GPU_ACTIVE:
            raise gr.Error("A model request for this workspace is already running.")
        if len(recent) >= limit:
            raise gr.Error("This workspace has reached its short-term model request limit. Wait a minute and retry.")
        recent.append(now)
        _GPU_ACTIVE.add(owner_id)
    try:
        yield
    finally:
        with _RATE_LOCK:
            _GPU_ACTIVE.discard(owner_id)


def _owner(token: str | None) -> str:
    owner_id = verify_workspace_token(token)
    if owner_id is None:
        raise gr.Error("Private workspace identity is missing or expired. Reload the page to create a new workspace.")
    return owner_id


def _report_findings(report: dict) -> list[dict]:
    return (
        list(report.get("errors") or [])
        + list((report.get("style") or {}).get("issues") or [])
        + list(report.get("security") or [])
        + list(report.get("complexity") or [])
    )


def _recommendations_markdown(data: dict) -> str:
    result = data.get("structured") or {}
    lines = ["### Review summary", str(result.get("summary", "")), "", "### Complexity", str(result.get("complexity_analysis", ""))]
    for heading, key in (("Actionable suggestions", "optimizations"), ("Best practices", "best_practices"), ("What is working well", "positive_aspects")):
        lines.extend(["", f"### {heading}"])
        values = result.get(key) or []
        if key == "optimizations":
            for item in values:
                lines.append(f"- **{item.get('title','Suggestion')}** ({item.get('impact','maintainability')}): {item.get('description','')}")
                if item.get("before") or item.get("after"):
                    lines.append(f"  - Before: `{item.get('before','')}` → After: `{item.get('after','')}`")
        else:
            lines.extend(f"- {item}" for item in values)
    return "\n".join(lines)


def initialize_page(token: str | None):
    token, message = initialize_workspace(token)
    try:
        chunks = ingest_bundled_samples(PACKAGE_DIR / "codementor" / "rag_lab" / "data")
        message += f" Public sample knowledge ready ({chunks} chunks)."
    except Exception as exc:
        logger.exception("Bundled public sample ingestion failed")
        message += f" Sample knowledge ingestion is unavailable ({type(exc).__name__})."
    return token, message


def analyze_action(source: str, language: str, filename: str, token: str):
    owner_id = _owner(token)
    try:
        result = run_static_analysis(source, language, filename, owner_id)
    except Exception as exc:
        logger.exception("Static analysis failed")
        raise gr.Error(f"Static analysis failed: {type(exc).__name__}. Retry or check the Space runtime logs.") from exc
    report = result["report"]
    score = result["quality"]
    issue_count = len(result["issues"])
    status = f"Analysis finished in {result['elapsed_ms']:.1f} ms · {issue_count} findings · Audit {result['audit_id'][:8]}"
    return (
        status,
        issues_markdown(result),
        quality_markdown(score, elapsed_ms=result["elapsed_ms"], finding_count=issue_count),
        json_summary(result),
        {"report": report, "audit_id": result["audit_id"]},
    )


def recommendations_action(source: str, language: str, report: dict, token: str):
    owner_id = _owner(token)
    if not report:
        raise gr.Error("Run Analyze first. Static analysis is available independently of AI.")
    analysis_report = report.get("report", report)
    start = time.perf_counter()
    try:
        with _gpu_request(owner_id, "recommendations"):
            result = generate_recommendations(
                source, language, json.dumps(analysis_report, ensure_ascii=False),
                json.dumps(analysis_report.get("ast_info") or {}, ensure_ascii=False),
            )
    except Exception as exc:
        logger.exception("Qwen recommendations failed")
        category, message = model_error_message("AI recommendations", exc)
        return message, model_error_metrics(exc, category)
    result["client_elapsed_seconds"] = round(time.perf_counter() - start, 3)
    audit_id = report.get("audit_id")
    if audit_id:
        try:
            update_history_summary(audit_id, owner_id, ai_summary=result["structured"].get("summary", ""))
        except Exception:
            logger.exception("Could not attach AI recommendations to the audit record")
    return _recommendations_markdown(result), result


def optimize_action(source: str, language: str, filename: str, report: dict, token: str):
    owner_id = _owner(token)
    if not source.strip():
        raise gr.Error("Add source code before requesting an optimization.")
    start = time.perf_counter()
    try:
        with _gpu_request(owner_id, "optimization"):
            result = generate_optimized_source(
                source, language, filename,
                json.dumps({"issues": _report_findings((report or {}).get("report", report or {}))}, ensure_ascii=False),
            )
    except Exception as exc:
        logger.exception("Qwen optimization failed")
        category, message = model_error_message("Optimization", exc)
        return (
            message + " Your source code is unchanged.", "", {},
            model_error_metrics(exc, category), gr.update(interactive=False),
            gr.update(value=False),
        )
    if not result.get("validated") or not result.get("optimized_code"):
        return (
            "**Optimization unavailable:** the model result did not pass complete-source validation. Your source code is unchanged.",
            "", {}, {"status": "invalid_candidate"}, gr.update(interactive=False),
            gr.update(value=False),
        )
    next_state = {
        "original": source,
        "candidate": result["optimized_code"],
        "filename": filename,
        "language": language,
        "summary": result.get("summary", ""),
        "changes": result.get("changes", []),
        "applied": False,
        "audit_id": (report or {}).get("audit_id"),
    }
    result["client_elapsed_seconds"] = round(time.perf_counter() - start, 3)
    audit_id = (report or {}).get("audit_id")
    if audit_id:
        try:
            update_history_summary(audit_id, owner_id, optimization={
                "summary": next_state["summary"],
                "changes": next_state["changes"],
                "optimized_code": next_state["candidate"],
                "validated": bool(result.get("validated")),
                "applied": False,
            })
        except Exception:
            logger.exception("Could not attach optimization to the audit record")
    changes = "\n".join(f"- {item}" for item in next_state["changes"]) or "No separate change list was returned."
    return (
        f"**Preview only.** {next_state['summary']}\n\n{changes}\n\nReview the full replacement below. It is not applied yet.",
        next_state["candidate"],
        next_state,
        result,
        gr.update(interactive=True),
        gr.update(value=False),
    )


def apply_action(current: str, candidate: str, filename: str, language: str,
                 state: dict, confirmed: bool, token: str):
    owner_id = _owner(token)
    if not state or not state.get("candidate"):
        raise gr.Error("Generate and review an optimization before applying it.")
    ok, updated, reason = apply_optimization_code(
        current, state.get("original", ""), candidate,
        confirmed=bool(confirmed), current_filename=filename,
        original_filename=state.get("filename"), current_language=language,
        original_language=state.get("language"),
    )
    if not ok:
        return (
            current, f"**Optimization was not applied:** {escape(reason, quote=False)}",
            state, gr.update(interactive=False), gr.update(value=False),
        )
    next_state = {**state, "applied": True}
    if state.get("audit_id"):
        update_history_summary(state["audit_id"], owner_id, optimization={
            "summary": state.get("summary", ""),
            "changes": state.get("changes", []),
            "optimized_code": candidate,
            "validated": True,
            "applied": True,
        })
    return (
        updated, "Optimization applied after explicit confirmation. Use Revert to restore the original source.",
        next_state, gr.update(interactive=False), gr.update(value=False),
    )


def revert_action(state: dict, token: str):
    owner_id = _owner(token)
    if not state or not state.get("original"):
        raise gr.Error("There is no optimization preview to revert.")
    next_state = {**state, "applied": False}
    if state.get("audit_id"):
        update_history_summary(state["audit_id"], owner_id, optimization={
            "summary": state.get("summary", ""),
            "changes": state.get("changes", []),
            "optimized_code": state.get("candidate", ""),
            "validated": True,
            "applied": False,
        })
    return (
        state["original"], "Original source restored.", next_state,
        gr.update(interactive=bool(next_state.get("candidate"))), gr.update(value=False),
    )


def cfg_action(source: str, language: str, token: str):
    owner_id = _owner(token)
    try:
        result, image_bytes = control_flow(source, language, owner_id)
        image = Image.open(BytesIO(image_bytes)).copy() if image_bytes else None
    except Exception as exc:
        logger.exception("Control-flow generation failed")
        raise gr.Error(f"Control-flow graph unavailable: {type(exc).__name__}") from exc
    summary = result.get("summary") or {}
    counts = summary.get("counts") or {}
    status = result.get("error") or (
        f"Functions {counts.get('functions',0)} · Loops {counts.get('loops',0)} · "
        f"Branches {counts.get('branches',0)} · Returns/raises {counts.get('returns',0)}"
    )
    return image, status, summary


def upload_editor_files(files, state: list[dict], token: str):
    _owner(token)
    if not files:
        raise gr.Error("Choose one or more source files to upload.")
    if len(files) > MAX_UPLOAD_FILES:
        raise gr.Error(f"Upload at most {MAX_UPLOAD_FILES} source files at once.")
    items = list(state or [])
    opened = None
    for value in files:
        path = Path(value)
        if path.stat().st_size > MAX_UPLOAD_BYTES:
            continue
        language = {
            ".py": "python", ".js": "javascript", ".ts": "typescript",
            ".java": "java", ".c": "c", ".cpp": "cpp", ".go": "go", ".rs": "rust",
            ".md": "markdown", ".txt": "text",
        }.get(path.suffix.lower())
        if language is None:
            continue
        try:
            code = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        name = path.name[:120]
        item = {"name": name, "language": language, "code": code}
        items = [old for old in items if old.get("name") != name] + [item]
        opened = item
    if opened is None:
        raise gr.Error("No supported UTF-8 source files were imported. Allowed: Python, JavaScript, TypeScript, Java, C/C++, Go, Rust, TXT, Markdown.")
    return gr.update(choices=[item["name"] for item in items], value=opened["name"]), opened["code"], opened["name"], opened["language"], items, f"Loaded {opened['name']} into the editor."


def select_editor_file(filename: str, files: list[dict], token: str):
    _owner(token)
    item = next((row for row in (files or []) if row.get("name") == filename), None)
    if item is None:
        raise gr.Error("That file is not part of this browser workspace.")
    return item["code"], item["name"], item["language"], f"Opened {item['name']}."


def save_editor_file(source: str, filename: str, language: str, files: list[dict], token: str):
    _owner(token)
    if not source.strip():
        raise gr.Error("The file is empty; nothing was saved.")
    name = Path(filename or "untitled.py").name[:120]
    items = [item for item in (files or []) if item.get("name") != name]
    items.append({"name": name, "language": language, "code": source})
    return gr.update(choices=[item["name"] for item in items], value=name), items, f"Saved {name} to this browser workspace."


def delete_editor_file(filename: str, files: list[dict], token: str):
    _owner(token)
    items = [item for item in (files or []) if item.get("name") != filename]
    if not items:
        items = [{"name": "untitled.py", "language": "python", "code": ""}]
    active = items[-1]
    return gr.update(choices=[item["name"] for item in items], value=active["name"]), active["code"], active["name"], active["language"], items, f"Removed {filename} from the current workspace."


def ingest_action(files, token: str):
    owner_id = _owner(token)
    if not files:
        raise gr.Error("Choose TXT, Markdown, or Python documents first.")
    if len(files) > MAX_UPLOAD_FILES:
        raise gr.Error(f"Upload at most {MAX_UPLOAD_FILES} documents at once.")
    paths = []
    total = 0
    for item in files:
        path = Path(item)
        size = path.stat().st_size
        total += size
        if path.suffix.lower() not in {".txt", ".md", ".markdown", ".py"}:
            raise gr.Error(f"Unsupported document type: {path.suffix or 'no extension'}")
        if size > MAX_UPLOAD_BYTES or total > 10_000_000:
            raise gr.Error("Each file must be at most 2 MB and the batch at most 10 MB.")
        paths.append(path)
    try:
        result = ingest_files(paths, owner_id)
    except Exception as exc:
        logger.exception("RAG document ingestion failed")
        raise gr.Error(f"Ingestion failed: {type(exc).__name__}") from exc
    return f"Indexed {result['documents']} documents into {result['chunks']} chunks. Re-ingestion uses stable IDs; workspace filters are active.", result


def ask_rag_action(question: str, filter_type: str, token: str):
    owner_id = _owner(token)
    if not question or not question.strip():
        raise gr.Error("Enter a question for the knowledge assistant.")
    filters = document_type_filter(filter_type)
    start = time.perf_counter()
    docs, evidence_score = retrieve(question.strip(), owner_id, k=4, filters=filters)
    retrieved = [{
        "source": doc.metadata.get("filename"),
        "document_type": doc.metadata.get("document_type"),
        "language": doc.metadata.get("language"),
        "chunk_index": doc.metadata.get("chunk_index"),
        "start_index": doc.metadata.get("start_index"),
        "text": doc.page_content,
    } for doc in docs]
    if not docs or evidence_score < 0.30:
        return REFUSAL, [], retrieved, f"Refused without sufficient evidence · vector evidence {evidence_score:.3f} · {(time.perf_counter()-start)*1000:.1f} ms", {"evidence_score": evidence_score, "model_called": False}
    # Keep the deployed RAG budget aligned with the local pipeline's
    # num_predict=512 setting; Qwen's reasoning tokens count toward this cap.
    context, used, prompt_tokens = assemble_context(docs, question.strip(), tokenizer, output_tokens=512, context_tokens=CONTEXT_LIMIT)
    try:
        with _gpu_request(owner_id, "rag", limit=8):
            generated = generate_rag_answer(question.strip(), context, 512)
    except Exception as exc:
        logger.exception("Grounded Qwen generation failed")
        category, message = model_error_message("Grounded answer generation", exc)
        return (
            message, [], retrieved,
            "Generation failed; retrieved evidence is shown for inspection. This is not an evidence-based refusal.",
            {"status": "generation_unavailable", "failure_category": category,
             "model_request_attempted": True, "evidence_score": evidence_score},
        )
    citations = validated_citations(generated["text"], used)
    if not citations:
        result = REFUSAL
        status = "Refused because the model did not provide a citation matching retrieved evidence."
    else:
        result = generated["text"]
        status = f"Grounded answer · {len(citations)} verified source(s) · {(time.perf_counter()-start)*1000:.1f} ms"
    metrics = {
        "evidence_score": round(evidence_score, 4),
        "prompt_tokens_before_chat_template": prompt_tokens,
        "citations": citations,
        "generation": {key: generated.get(key) for key in ("input_tokens", "output_tokens", "generation_seconds", "tokens_per_second", "peak_gpu_memory_mb", "model")},
        "total_latency_ms": round((time.perf_counter()-start)*1000, 2),
    }
    return result, citations, retrieved, status, metrics


def history_refresh(token: str):
    owner_id = _owner(token)
    rows = get_history(owner_id)
    choices = []
    for row in rows:
        quality = row.get("quality") or {}
        overall = quality.get("overall_score")
        score_label = (
            f"Quality {int(round(overall))}/100 · Style {row['style_score']}/100"
            if overall is not None else f"Style {row['style_score']}/100"
        )
        choices.append((f"{row['date_display']} · {row['filename']} · {score_label}", row["audit_id"]))
    return gr.update(choices=choices, value=choices[0][1] if choices else None), rows, f"{len(rows)} private audit(s) in this hosted workspace. Free Space storage is ephemeral."


def history_open(audit_id: str, token: str):
    owner_id = _owner(token)
    if not audit_id:
        raise gr.Error("Choose an audit first.")
    item = open_history_item(audit_id, owner_id)
    if item is None:
        raise gr.Error("Audit was not found in this workspace.")
    details = {key: item.get(key) for key in ("audit_id", "created_at", "filename", "language", "issues", "severity_breakdown", "style_score", "quality", "analysis_duration_ms", "ai_summary", "optimization")}
    return item.get("code_snapshot", ""), item.get("filename", "untitled.py"), item.get("language", "python"), json.dumps(details, indent=2, ensure_ascii=False)


def history_delete(audit_id: str, confirmed: bool, token: str):
    owner_id = _owner(token)
    if not audit_id:
        raise gr.Error("Choose an audit to delete.")
    try:
        deleted = delete_history_item(audit_id, owner_id, confirmed)
    except ValueError as exc:
        raise gr.Error(str(exc)) from exc
    if not deleted:
        raise gr.Error("Audit was not found or could not be deleted.")
    return history_refresh(token)


def clear_workspace_documents(confirmed: bool, token: str):
    owner_id = _owner(token)
    if not confirmed:
        raise gr.Error("Confirm removal before clearing your uploaded knowledge documents.")
    try:
        count = delete_workspace_documents(owner_id)
    except Exception as exc:
        logger.exception("Workspace documents could not be cleared")
        raise gr.Error(f"Could not clear workspace documents: {type(exc).__name__}") from exc
    return f"Removed {count} document chunk(s). Shared public sample documents remain available."


def evaluation_batch_action(secret: str, resume_file, token: str):
    owner_id = _owner(token)
    if not _EVALUATION_ENABLED or not hmac.compare_digest(str(secret or ""), _EVALUATION_KEY):
        raise gr.Error("Evaluation access is unavailable or the key is invalid.")
    from evaluation.run_eval import DATASET, run
    output_dir = Path(os.environ["DEVMENTOR_SPACE_DATA"]) / "evaluation"
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(output_dir, 0o700)
    except OSError:
        logger.debug("Could not restrict evaluation output directory permissions")
    result_path = output_dir / f"{hashlib.sha256(owner_id.encode()).hexdigest()[:16]}-results.json"
    if resume_file:
        uploaded = Path(resume_file)
        if uploaded.stat().st_size > 1_000_000:
            raise gr.Error("Evaluation checkpoint must be smaller than 1 MB.")
        try:
            checkpoint = json.loads(uploaded.read_text(encoding="utf-8"))
            known_ids = {case["id"] for case in json.loads(DATASET.read_text(encoding="utf-8"))}
            rows = checkpoint.get("cases") if isinstance(checkpoint, dict) else None
            if not isinstance(rows, list) or any(
                not isinstance(row, dict) or row.get("id") not in known_ids
                or not isinstance(row.get("passed"), bool)
                for row in rows
            ):
                raise ValueError("invalid evaluation case list")
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise gr.Error("The uploaded checkpoint is not a valid evaluation results file.") from exc
        result_path.write_text(json.dumps(checkpoint, ensure_ascii=False), encoding="utf-8")

    def generate_bounded(question: str, context: str, output_tokens: int):
        with _gpu_request(owner_id, "evaluation", limit=3):
            return generate_rag_answer(question, context, output_tokens)

    try:
        result = run(results_path=result_path, max_cases=3,
                     resume=result_path.exists(), generate_fn=generate_bounded)
    except Exception as exc:
        logger.exception("Bounded evaluation batch failed")
        raise gr.Error(f"Evaluation batch failed: {type(exc).__name__}. No secrets or private prompts are shown.") from exc
    metrics = result.get("metrics", {})
    errors = sum(bool(row.get("error")) for row in result.get("cases", []))
    status = (
        f"Saved batch · {metrics.get('completed_cases',0)}/{metrics.get('total_cases',15)} complete · "
        f"{metrics.get('pending_cases',0)} pending · {errors} case error(s). "
        "Download the checkpoint and upload it with Resume after the next free-quota window."
    )
    return status, metrics, result, str(result_path), ""


def github_import_action(url: str, github_token: str, workspace_token: str):
    _owner(workspace_token)
    try:
        result = import_public_github_repo(url, github_token=github_token)
    except Exception as exc:
        logger.exception("Public GitHub import failed")
        raise gr.Error(f"Repository import failed: {type(exc).__name__}. Check the URL, token permissions, or GitHub rate limit.") from exc
    if not result["files"]:
        raise gr.Error("No eligible public source files were found.")
    labels = [f"{row['path']} · {row['issue_count']} findings" for row in result["files"]]
    summary = f"Imported public {result['owner']}/{result['repo']} · {result['files_scanned']} source files · {result['files_flagged']} with findings" + (" · repository listing truncated" if result["truncated"] else "")
    return gr.update(choices=labels, value=labels[0]), result["files"][0]["code"], result["files"][0]["filename"], result["files"][0]["language"], result["files"], summary, ""


def github_select_file(label: str, files: list[dict], token: str):
    _owner(token)
    row = next((item for item in (files or []) if f"{item['path']} · {item['issue_count']} findings" == label), None)
    if row is None:
        raise gr.Error("That file is not part of this imported public repository.")
    findings = _report_findings(row["analysis"])
    return (
        row["code"], row["filename"], row["language"],
        issues_markdown({"issues": findings}),
        quality_markdown(row["analysis"].get("quality") or {}, finding_count=len(findings)),
        row["analysis"],
    )


def _chat_action(question: str, history: list[dict], code: str, language: str,
                 beginner: bool, token: str):
    owner_id = _owner(token)
    if not question or not question.strip():
        raise gr.Error("Type a message first.")
    try:
        with _gpu_request(owner_id, "chat"):
            result = generate_chat_answer(history or [], question.strip(), code or "", language, beginner)
    except Exception as exc:
        logger.exception("Qwen assistant request failed")
        category, message = model_error_message("AI Mentor", exc)
        return list(history or []), question, message, model_error_metrics(exc, category)
    messages = list(history or [])
    messages.extend([
        {"role": "user", "content": question.strip()},
        {"role": "assistant", "content": result["text"]},
    ])
    status = f"{result['generation_seconds']} s · {result['output_tokens']} generated tokens · {result['tokens_per_second']} tok/s"
    metrics = {key: result.get(key) for key in ("input_tokens", "output_tokens", "generation_seconds", "tokens_per_second", "peak_gpu_memory_mb", "model")}
    return messages, "", status, metrics


APP_THEME = gr.themes.Base(
    primary_hue="blue", secondary_hue="purple", neutral_hue="slate",
).set(
    body_background_fill="#0b1020",
    body_background_fill_dark="#0b1020",
    body_text_color="#e6edf3",
    body_text_color_dark="#e6edf3",
    body_text_color_subdued="#9fb0c4",
    body_text_color_subdued_dark="#9fb0c4",
    background_fill_primary="#0b1020",
    background_fill_primary_dark="#0b1020",
    background_fill_secondary="#111827",
    background_fill_secondary_dark="#111827",
    block_background_fill="#111827",
    block_background_fill_dark="#111827",
    block_border_color="#273449",
    block_border_color_dark="#273449",
    block_label_text_color="#c7d2e0",
    block_label_text_color_dark="#c7d2e0",
    block_title_text_color="#e6edf3",
    block_title_text_color_dark="#e6edf3",
    input_background_fill="#0b1020",
    input_background_fill_dark="#0b1020",
    input_border_color="#303d52",
    input_border_color_dark="#303d52",
    button_primary_background_fill="#2563eb",
    button_primary_background_fill_hover="#1d4ed8",
    button_primary_text_color="#ffffff",
    button_secondary_background_fill="#1b2434",
    button_secondary_background_fill_hover="#273449",
    button_secondary_text_color="#e6edf3",
    button_cancel_background_fill="#7f1d1d",
    button_cancel_text_color="#fff1f2",
    link_text_color="#7db7ff",
)

CUSTOM_CSS = r""":root { color-scheme:dark; --dm-bg:#0b1020; --dm-panel:#111827; --dm-panel-raised:#151e2e; --dm-border:#273449; --dm-text:#e6edf3; --dm-muted:#9fb0c4; --dm-blue:#58a6ff; --dm-purple:#bc8cff; }
html, body, gradio-app, .gradio-container { background:#0b1020!important; color:#e6edf3!important; color-scheme:dark!important; }
.gradio-container { --body-background-fill:#0b1020; --body-text-color:#e6edf3; --body-text-color-subdued:#9fb0c4; --background-fill-primary:#0b1020; --background-fill-secondary:#111827; --block-background-fill:#111827; --block-border-color:#273449; --input-background-fill:#0b1020; --input-border-color:#303d52; max-width:1680px!important; margin:0 auto!important; padding:18px clamp(12px,2vw,28px)!important; font-family:Inter,"Segoe UI",system-ui,sans-serif!important; }
.gradio-container :is(h1,h2,h3,h4,label,.block-title,.tab-nav button) { color:#e6edf3!important; }
.gradio-container :is(p,small,.description,.secondary,.prose) { color:#c0ccda; }
.gradio-container .tabs { border-color:#273449!important; }
.gradio-container .tab-nav button { background:#111827!important; border-color:#273449!important; color:#b8c6d8!important; transition:background .15s,border-color .15s,color .15s; }
.gradio-container .tab-nav button:hover { background:#182235!important; color:#fff!important; }
.gradio-container .tab-nav button.selected { color:#8bc2ff!important; border-color:#58a6ff!important; box-shadow:inset 0 -2px #58a6ff; }
.gradio-container :is(input,textarea,select,[role="combobox"],[data-testid="textbox"],[data-testid="dropdown"]):not([disabled]) { background:#0b1020!important; color:#e6edf3!important; border-color:#303d52!important; }
.gradio-container :is(input,textarea)::placeholder { color:#7f8ea3!important; opacity:1!important; }
.gradio-container :is(button,.wrap) { border-color:#303d52!important; }
.gradio-container button { transition:filter .15s,transform .15s,border-color .15s!important; }
.gradio-container button:hover:not(:disabled) { filter:brightness(1.13); border-color:#58a6ff!important; }
.gradio-container button:disabled { opacity:.55!important; color:#9aa7b8!important; }
.gradio-container button.primary { background:linear-gradient(105deg,#2563eb,#6d3bd1)!important; color:white!important; border:0!important; }
.gradio-container .options, .gradio-container [role="listbox"], .gradio-container [role="option"] { background:#111827!important; color:#e6edf3!important; }
.gradio-container [role="option"]:hover, .gradio-container [role="option"][aria-selected="true"] { background:#202d42!important; color:#fff!important; }
.gradio-container .wrap, .gradio-container .block, .gradio-container .form { border-color:#273449!important; }
#dm-brand { padding:16px clamp(16px,2vw,26px); border:1px solid #273449; border-radius:14px; background:linear-gradient(110deg,#111827 0%,#15112b 100%); margin:0 auto 12px; box-shadow:0 12px 34px rgba(0,0,0,.16); }
#dm-brand h1 { margin:0; letter-spacing:-.035em; font-size:clamp(22px,2vw,28px); color:#f0f6fc!important; }
#dm-brand p { margin:4px 0 0; color:#aebdd0!important; }
.workspace-card { border:1px solid #273449!important; border-radius:12px!important; background:#111827!important; padding:12px!important; }
#workspace-row { display:grid!important; grid-template-columns:minmax(190px,18%) minmax(360px,1fr) minmax(300px,28%); gap:10px!important; align-items:stretch!important; }
.workspace-pane { min-width:0!important; min-height:420px; resize:horizontal; overflow:auto; }
#code-editor textarea, #code-editor .cm-content, #code-editor .cm-gutters { font-family:ui-monospace,SFMono-Regular,Menlo,monospace!important; text-align:left!important; }
#code-editor .cm-editor, #code-editor .cm-gutters { background:#0b1020!important; color:#e6edf3!important; }
#code-editor .cm-activeLine, #code-editor .cm-activeLineGutter { background:#151e2e!important; }
.dm-note { color:#aebdd0!important; font-size:13px; line-height:1.55; }
.dm-card { border:1px solid #273449; border-radius:12px; background:#111827; padding:16px; height:100%; }
@media(max-width:1050px) { #workspace-row { grid-template-columns:minmax(155px,23%) minmax(0,1fr)!important; } .assistant-pane { grid-column:1/-1; min-height:320px; } }
@media(max-width:700px) { .gradio-container { padding:8px!important; } #dm-brand { padding:14px; } #workspace-row { display:flex!important; flex-direction:column!important; } .workspace-pane { width:100%!important; min-height:unset; resize:none; } #code-editor textarea { min-height:300px!important; } .gradio-container .tab-nav { overflow-x:auto!important; flex-wrap:nowrap!important; } .gradio-container .tab-nav button { white-space:nowrap!important; } }
"""


with gr.Blocks(title="DevMentor-AI — Your AI-powered coding mentor") as demo:
    workspace_identity = gr.BrowserState(
        default_value="",
        storage_key="devmentor_workspace_identity_v1",
        secret=_BROWSER_STATE_SECRET,
    )
    session_files = gr.State([])
    imported_files = gr.State([])
    latest_analysis = gr.State({})
    optimization_state = gr.State({})
    audit_rows_state = gr.State([])

    gr.HTML(
        "<section id='dm-brand'><h1>DevMentor-AI</h1>"
        "<p>Your AI-powered coding mentor · Understand. Debug. Improve. Grow.</p></section>"
    )
    workspace_status = gr.Markdown("Preparing a private browser workspace…", elem_classes=["dm-note"])

    with gr.Tabs():
        with gr.Tab("Workspace", id="workspace"):
            with gr.Row(elem_id="workspace-row"):
                with gr.Column(scale=2, min_width=190, elem_classes=["workspace-card", "workspace-pane"]):
                    gr.Markdown("### Explorer")
                    file_upload = gr.File(label="Upload source files", file_count="multiple", type="filepath", file_types=[".py", ".js", ".ts", ".java", ".c", ".cpp", ".go", ".rs", ".md", ".txt"])
                    upload_files_button = gr.Button("Add files", size="sm")
                    file_select = gr.Dropdown(label="Open file", choices=[], interactive=True)
                    with gr.Row():
                        save_file_button = gr.Button("Save file", size="sm")
                        delete_file_button = gr.Button("Remove", size="sm", variant="secondary")
                    file_status = gr.Markdown("Workspace files are held in the current browser session.", elem_classes=["dm-note"])
                    repo_url = gr.Textbox(label="GitHub repository", placeholder="https://github.com/owner/repository")
                    github_token_input = gr.Textbox(label="Optional GitHub token", type="password", placeholder="Fine-grained token with Contents: Read-only; used for this request only")
                    github_import_button = gr.Button("Import repository", variant="secondary")
                    repo_files = gr.Dropdown(label="Imported repository files", choices=[], interactive=True)
                    repo_status = gr.Markdown("No repository imported.", elem_classes=["dm-note"])

                with gr.Column(scale=7, min_width=360, elem_classes=["workspace-card", "workspace-pane"]):
                    gr.Markdown("### Code workspace")
                    with gr.Row():
                        language_select = gr.Dropdown(LANGUAGES, value="python", label="Language", scale=1)
                        filename_input = gr.Textbox(label="Filename", value="main.py", scale=2)
                    code_editor = gr.Code(value=DEFAULT_CODE, language="python", lines=24, label="Source code", elem_id="code-editor")
                    with gr.Row():
                        analyze_button = gr.Button("Analyze", variant="primary")
                        recommendations_button = gr.Button("AI recommendations")
                        optimization_button = gr.Button("Optimize")
                        cfg_button = gr.Button("Control flow")
                        run_button = gr.Button("Run code", interactive=False)
                    action_status = gr.Markdown("Static analysis runs locally within the Space process and does not require GPU inference.", elem_classes=["dm-note"])
                    with gr.Tabs():
                        with gr.Tab("Errors & Style"):
                            quality_output = gr.Markdown("Run Analyze to calculate the deterministic quality score.")
                            findings_output = gr.Markdown("No analysis has been run yet.")
                            with gr.Accordion("Advanced analysis details (JSON)", open=False):
                                analysis_json = gr.JSON(label="Analysis detail")
                        with gr.Tab("AI recommendations"):
                            recommendations_output = gr.Markdown("Recommendations are generated only when requested and require ZeroGPU.")
                            with gr.Accordion("Model timing and token usage", open=False):
                                recommendation_metrics = gr.JSON(label="Recommendation diagnostics")
                        with gr.Tab("Optimization preview"):
                            optimization_summary = gr.Markdown("No optimization preview yet.")
                            optimized_editor = gr.Code(label="Candidate source (preview only)", language="python", lines=16)
                            apply_confirm = gr.Checkbox(label="I reviewed this complete source and confirm Apply")
                            with gr.Row():
                                apply_button = gr.Button("Apply optimization", variant="primary", interactive=False)
                                revert_button = gr.Button("Revert to original")
                            optimization_status = gr.Markdown("The editor is never overwritten without explicit confirmation.")
                            with gr.Accordion("Optimization timing and validation", open=False):
                                optimization_metrics = gr.JSON(label="Optimization diagnostics")
                        with gr.Tab("Control flow"):
                            cfg_status = gr.Markdown("Python AST graph is generated after clicking Control flow.")
                            cfg_image = gr.Image(label="AST-derived control-flow graph", type="pil")
                            with gr.Accordion("AST control-flow summary", open=False):
                                cfg_json = gr.JSON(label="Control-flow diagnostics")
                    gr.Markdown("**Run Code is disabled in public mode.** Use a trusted local installation to execute arbitrary code.", elem_classes=["dm-note"])

                with gr.Column(scale=3, min_width=300, elem_classes=["workspace-card", "workspace-pane", "assistant-pane"]):
                    gr.Markdown("### AI Mentor")
                    beginner_toggle = gr.Checkbox(label="Beginner explanations", value=False)
                    # Gradio 6 uses message dictionaries by default and no
                    # longer accepts the pre-6 `type="messages"` argument.
                    chatbot = gr.Chatbot(height=420, label="Conversation")
                    chat_input = gr.Textbox(label="Ask the mentor", placeholder="Explain this function or help me find a bug…", lines=2)
                    with gr.Row():
                        chat_send_button = gr.Button("Ask AI", variant="primary")
                        chat_clear_button = gr.ClearButton([chatbot, chat_input], value="Clear chat")
                    chat_status = gr.Markdown("Qwen3 4B runs on hosted ZeroGPU only when you submit a model request.", elem_classes=["dm-note"])
                    chat_metrics = gr.JSON(label="Last model usage")

        with gr.Tab("Knowledge assistant", id="rag"):
            gr.Markdown("## Project knowledge · Hybrid RAG\nUpload public or personally approved TXT, Markdown, or Python sources. The model receives only retrieved evidence; unsupported questions are refused.")
            with gr.Row():
                with gr.Column(scale=1, elem_classes=["workspace-card"]):
                    rag_upload = gr.File(label="Knowledge documents", file_count="multiple", type="filepath", file_types=[".txt", ".md", ".markdown", ".py"])
                    rag_ingest_button = gr.Button("Index documents", variant="primary")
                    rag_ingest_status = gr.Markdown("Bundled public sample sources are indexed when the app starts.")
                    rag_ingest_detail = gr.JSON(label="Ingestion result")
                    rag_filter = gr.Dropdown(["all", "md", "markdown", "txt", "py"], value="all", label="Metadata filter")
                    rag_question = gr.Textbox(label="Question", placeholder="How does the hybrid retriever handle exact identifiers?", lines=3)
                    rag_ask_button = gr.Button("Ask with sources", variant="primary")
                    rag_answer = gr.Markdown("A cited answer or explicit evidence-based refusal will appear here.")
                    rag_citations = gr.JSON(label="Verified citations")
                    rag_status = gr.Markdown("No question submitted.")
                    rag_metrics = gr.JSON(label="Retrieval, latency and token metrics")
                with gr.Column(scale=1, elem_classes=["workspace-card"]):
                    retrieved_chunks = gr.JSON(label="Retrieved chunks and metadata")
                    gr.Markdown("### Retrieval policy")
                    gr.Markdown("**Nomic embeddings + persistent Chroma vectors + BM25 + Reciprocal Rank Fusion (k=60).** Metadata filters apply to both retrieval sources. The shared examples are public. Uploaded content is owner-filtered and stored only on the hosted Space filesystem, which is ephemeral on free hardware.", elem_classes=["dm-note"])

        with gr.Tab("History", id="history"):
            gr.Markdown("## Audit history")
            with gr.Row():
                refresh_history_button = gr.Button("Refresh history")
                audit_select = gr.Dropdown(label="Private audits", choices=[], interactive=True, scale=3)
            history_status = gr.Markdown("Audits are scoped to the signed browser workspace. Free Space storage may be lost on restart.")
            with gr.Row():
                audit_open_button = gr.Button("Open audit")
                confirm_delete_audit = gr.Checkbox(label="Confirm deletion of selected audit")
                audit_delete_button = gr.Button("Delete selected audit", variant="stop")
            with gr.Row():
                with gr.Column():
                    audit_code = gr.Code(label="Saved source snapshot", language="python", lines=18)
                with gr.Column():
                    audit_detail = gr.JSON(label="Saved audit, score and findings")

        with gr.Tab("Settings", id="settings"):
            gr.Markdown("## Hosted settings")
            gr.Markdown(
                f"**Pinned model:** `{QWEN_MODEL_ID}` at revision `{QWEN_REVISION}`  \n"
                f"**Context:** {CONTEXT_LIMIT:,} tokens  \n"
                f"**Prompt:** `{PROMPT_NAME}` / `{PROMPT_VERSION}`  \n"
                f"**Model startup observed by this process:** {MODEL_LOAD_SECONDS:.2f} seconds",
            )
            gr.Markdown("Inference and embedding happen on the hosted server, not on your device. Do not upload secrets or data you are not authorized to share. Anonymous browser workspaces are not user accounts. Uploaded files, audits, and the Chroma index use the Space's ephemeral filesystem; persistence across runtime replacement is not guaranteed. Langfuse tracing is not implemented in this hosted adaptation; the local Reflex app retains its optional tracing integration.", elem_classes=["dm-note"])
            clear_documents_confirm = gr.Checkbox(label="Confirm removal of this workspace's uploaded knowledge")
            clear_documents_button = gr.Button("Clear my knowledge documents", variant="stop")
            clear_documents_status = gr.Markdown("Shared sample documents are never deleted by this action.")
            gr.Markdown("**Public mode safety:** arbitrary code execution and scanning arbitrary server directories are disabled. GitHub import reads bounded files from public repositories; a fine-grained read-only token can be supplied for private repositories and is used only for the request.")
            if _EVALUATION_ENABLED:
                gr.Markdown("### Curated RAG evaluation (operator only)")
                gr.Markdown("Runs at most three new evaluation cases per batch. It calls Qwen only for answerable cases with sufficient retrieved evidence. Save/download the checkpoint and resume in later free-quota windows.")
                evaluation_key_input = gr.Textbox(label="Evaluation access key", type="password")
                evaluation_resume_file = gr.File(label="Optional prior evaluation checkpoint", type="filepath", file_types=[".json"])
                evaluation_run_button = gr.Button("Run next evaluation batch (maximum 3)", variant="secondary")
                evaluation_status = gr.Markdown("No cloud evaluation batch has run.")
                evaluation_metrics_output = gr.JSON(label="Deterministic evaluation metrics")
                evaluation_case_output = gr.JSON(label="Evaluation cases")
                evaluation_download = gr.File(label="Download checkpoint")
                evaluation_run_button.click(
                    evaluation_batch_action,
                    inputs=[evaluation_key_input, evaluation_resume_file, workspace_identity],
                    outputs=[evaluation_status, evaluation_metrics_output, evaluation_case_output, evaluation_download, evaluation_key_input],
                    concurrency_id="qwen-zero-gpu", concurrency_limit=1,
                )

        with gr.Tab("About", id="about"):
            gr.Markdown("## DevMentor-AI\nYour AI-powered coding mentor.")
            gr.Markdown("This hosted adaptation reuses the local Reflex application's static analysis, deterministic code-quality scoring, optimization validation, AST control-flow builder, GitHub fetch service, audit store, RAG chunker, BM25 retrieval and RRF contract. The UI is implemented with Gradio Blocks because Hugging Face ZeroGPU supports Gradio Spaces. It is not pixel-identical to the Reflex interface.")
            gr.Markdown("### Available workflows\n- Static code analysis and deterministic quality scoring (no GPU required)\n- Qwen3 4B recommendations, assistant, grounded RAG answers, and validated optimization preview\n- AST control-flow diagram\n- Bounded public GitHub import and real file analysis\n- TXT/Markdown/Python document ingestion, metadata-filtered Chroma + BM25 retrieval, citations and refusal\n- Signed browser-scoped audit history")
            gr.Markdown("### Deliberately unavailable in public mode\n- Running arbitrary code\n- Scanning arbitrary server paths or private local directories\n- Persistent storage guarantees on free Space hardware\n- Local Ollama access to a visitor's device")

    demo.load(initialize_page, inputs=[workspace_identity], outputs=[workspace_identity, workspace_status], concurrency_limit=1)

    upload_files_button.click(
        upload_editor_files,
        inputs=[file_upload, session_files, workspace_identity],
        outputs=[file_select, code_editor, filename_input, language_select, session_files, file_status],
    )
    file_select.change(
        select_editor_file,
        inputs=[file_select, session_files, workspace_identity],
        outputs=[code_editor, filename_input, language_select, file_status],
    )
    save_file_button.click(
        save_editor_file,
        inputs=[code_editor, filename_input, language_select, session_files, workspace_identity],
        outputs=[file_select, session_files, file_status],
    )
    delete_file_button.click(
        delete_editor_file,
        inputs=[file_select, session_files, workspace_identity],
        outputs=[file_select, code_editor, filename_input, language_select, session_files, file_status],
    )
    analyze_button.click(
        analyze_action,
        inputs=[code_editor, language_select, filename_input, workspace_identity],
        outputs=[action_status, findings_output, quality_output, analysis_json, latest_analysis],
    )
    recommendations_button.click(
        recommendations_action,
        inputs=[code_editor, language_select, latest_analysis, workspace_identity],
        outputs=[recommendations_output, recommendation_metrics],
        concurrency_id="qwen-zero-gpu", concurrency_limit=1,
    )
    optimization_button.click(
        optimize_action,
        inputs=[code_editor, language_select, filename_input, latest_analysis, workspace_identity],
        outputs=[optimization_summary, optimized_editor, optimization_state, optimization_metrics, apply_button, apply_confirm],
        concurrency_id="qwen-zero-gpu", concurrency_limit=1,
    )
    apply_button.click(
        apply_action,
        inputs=[code_editor, optimized_editor, filename_input, language_select, optimization_state, apply_confirm, workspace_identity],
        outputs=[code_editor, optimization_status, optimization_state, apply_button, apply_confirm],
    )
    revert_button.click(
        revert_action,
        inputs=[optimization_state, workspace_identity],
        outputs=[code_editor, optimization_status, optimization_state, apply_button, apply_confirm],
    )
    cfg_button.click(
        cfg_action,
        inputs=[code_editor, language_select, workspace_identity],
        outputs=[cfg_image, cfg_status, cfg_json],
    )
    github_import_button.click(
        github_import_action,
        inputs=[repo_url, github_token_input, workspace_identity],
        outputs=[repo_files, code_editor, filename_input, language_select, imported_files, repo_status, github_token_input],
    )
    repo_files.change(
        github_select_file,
        inputs=[repo_files, imported_files, workspace_identity],
        outputs=[code_editor, filename_input, language_select, findings_output, quality_output, latest_analysis],
    )
    chat_send_button.click(
        _chat_action,
        inputs=[chat_input, chatbot, code_editor, language_select, beginner_toggle, workspace_identity],
        outputs=[chatbot, chat_input, chat_status, chat_metrics],
        concurrency_id="qwen-zero-gpu", concurrency_limit=1,
    )
    chat_input.submit(
        _chat_action,
        inputs=[chat_input, chatbot, code_editor, language_select, beginner_toggle, workspace_identity],
        outputs=[chatbot, chat_input, chat_status, chat_metrics],
        concurrency_id="qwen-zero-gpu", concurrency_limit=1,
    )
    rag_ingest_button.click(
        ingest_action,
        inputs=[rag_upload, workspace_identity],
        outputs=[rag_ingest_status, rag_ingest_detail],
    )
    rag_ask_button.click(
        ask_rag_action,
        inputs=[rag_question, rag_filter, workspace_identity],
        outputs=[rag_answer, rag_citations, retrieved_chunks, rag_status, rag_metrics],
        concurrency_id="qwen-zero-gpu", concurrency_limit=1,
    )
    refresh_history_button.click(
        history_refresh,
        inputs=[workspace_identity],
        outputs=[audit_select, audit_rows_state, history_status],
    )
    audit_open_button.click(
        history_open,
        inputs=[audit_select, workspace_identity],
        outputs=[audit_code, filename_input, language_select, audit_detail],
    )
    audit_delete_button.click(
        history_delete,
        inputs=[audit_select, confirm_delete_audit, workspace_identity],
        outputs=[audit_select, audit_rows_state, history_status],
    )
    clear_documents_button.click(
        clear_workspace_documents,
        inputs=[clear_documents_confirm, workspace_identity],
        outputs=[clear_documents_status],
    )


demo.queue(max_size=24, default_concurrency_limit=1)
demo.launch(max_file_size="10mb", theme=APP_THEME, css=CUSTOM_CSS)
