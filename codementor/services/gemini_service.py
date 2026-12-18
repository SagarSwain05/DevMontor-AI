"""
AI service — 3-tier priority backend.

Priority (auto-detected, no config needed):
  1. Ollama  (127.0.0.1:11434)      — configured local model
  2. Groq    (api.groq.com)         — llama-3.1-8b-instant [cloud, FREE, fast]
  3. OpenAI  (api.openai.com)       — gpt-4o-mini       [cloud, paid fallback]

Groq is the cloud solution: free tier = 14,400 req/day, LLaMA 3.1 8B model.
"""

import os
import re
import json
import ast
import math
import logging
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

# ─── Config ───────────────────────────────────────────────────────────────────

OLLAMA_SERVER  = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_BASE    = f"{OLLAMA_SERVER}/v1"
OLLAMA_MODEL   = os.environ.get("OLLAMA_MODEL", "qwen3:4b")
OLLAMA_NUM_CTX = max(2048, int(os.environ.get("OLLAMA_NUM_CTX", "8192")))
MAX_OPTIMIZATION_OUTPUT_TOKENS = max(512, int(os.environ.get("OLLAMA_MAX_OUTPUT_TOKENS", "4096")))

GROQ_BASE      = "https://api.groq.com/openai/v1"
GROQ_MODEL     = "llama-3.1-8b-instant"   # Existing local-app fallback; unchanged outside Reflex Cloud.
REFLEX_CLOUD_GROQ_MODEL = "qwen/qwen3.8-27b"

OPENAI_MODEL   = "gpt-4o-mini"

# Cache Ollama health-check for 30 s
_ollama_ok: bool | None = None
_ollama_checked_at: float = 0.0
_OLLAMA_TTL = 30.0


def _load_openai_sdk():
    """Load the optional SDK only when a provider request is made."""
    try:
        from openai import OpenAI, RateLimitError, AuthenticationError
        return OpenAI, RateLimitError, AuthenticationError
    except Exception as exc:
        # Some SDK builds can fail while importing transitive response types.
        # This must never prevent Reflex or local Ollama functionality starting.
        logger.warning("OpenAI SDK is unavailable (%s)", type(exc).__name__)
        return None, None, None


def _use_efficient_cloud_qwen(kwargs: dict, backend: str) -> dict:
    """Use Qwen's supported non-thinking mode for bounded free-tier requests."""
    from codementor.deployment import reflex_cloud_mode
    if backend == "groq" and reflex_cloud_mode():
        kwargs.setdefault("reasoning_effort", "none")
        kwargs.setdefault("reasoning_format", "hidden")
    return kwargs


class _NativeOllamaCompletions:
    """Small OpenAI-compatible result adapter backed by Ollama's native API."""
    def create(self, **kwargs):
        extra = kwargs.get("extra_body") or {}
        body = {
            "model": kwargs["model"],
            "messages": kwargs["messages"],
            "stream": False,
            "keep_alive": kwargs.get("keep_alive", os.environ.get("OLLAMA_KEEP_ALIVE", "5m")),
            "options": {
                "temperature": kwargs.get("temperature", 0.2),
                "num_predict": kwargs.get("max_tokens", 1024),
                "num_ctx": OLLAMA_NUM_CTX,
            },
            "think": extra.get("think", False),
        }
        if kwargs.get("response_format"):
            body["format"] = extra.get("format", "json")
        request = urllib.request.Request(
            f"{OLLAMA_SERVER}/api/chat",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        request_started = time.perf_counter()
        with urllib.request.urlopen(request, timeout=kwargs.get("timeout", 150)) as response:
            result = json.load(response)
        timings = {"request_ms": round((time.perf_counter() - request_started) * 1000, 2)}
        for key, field in (("model_load_ms", "load_duration"),
                           ("prompt_eval_ms", "prompt_eval_duration"),
                           ("generation_ms", "eval_duration")):
            value = result.get(field)
            if isinstance(value, (int, float)):
                timings[key] = round(value / 1_000_000, 2)
        message = result.get("message") or {}
        usage = SimpleNamespace(
            prompt_tokens=result.get("prompt_eval_count"),
            completion_tokens=result.get("eval_count"),
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(
                message=SimpleNamespace(content=message.get("content", "")),
                finish_reason="length" if result.get("done_reason") == "length" else "stop",
            )],
            usage=usage,
            timings_ms=timings,
        )


class _NativeOllamaClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_NativeOllamaCompletions())


def _ollama_running() -> bool:
    global _ollama_ok, _ollama_checked_at
    now = time.monotonic()
    if _ollama_ok is not None and (now - _ollama_checked_at) < _OLLAMA_TTL:
        return _ollama_ok
    try:
        req = urllib.request.Request(
            f"{OLLAMA_SERVER}/api/tags",
            headers={"Accept": "application/json"},
        )
        urllib.request.urlopen(req, timeout=2)
        _ollama_ok = True
    except Exception:
        _ollama_ok = False
    _ollama_checked_at = now
    return _ollama_ok


def _get_client() -> tuple["OpenAI | None", str, str]:
    """Return (client, backend_name, model_id) in priority order."""

    # Reflex Cloud's 1 GiB Free machine cannot host Ollama. In this explicit
    # deployment mode only the configured Groq endpoint is allowed; never fall
    # through to a paid OpenAI account or probe 127.0.0.1.
    from codementor.deployment import reflex_cloud_mode
    if reflex_cloud_mode():
        OpenAI, _, _ = _load_openai_sdk()
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if key and OpenAI is not None:
            model = os.environ.get("GROQ_MODEL", REFLEX_CLOUD_GROQ_MODEL)
            timeout = float(os.environ.get("DEVMENTOR_GENERATION_TIMEOUT", "45"))
            return OpenAI(base_url=GROQ_BASE, api_key=key, timeout=timeout, max_retries=0), "groq", model
        return None, "none", ""

    # 1 — Ollama (local). Use its native API so local inference does not
    # depend on the optional OpenAI SDK or its compatibility-layer behavior.
    if _ollama_running():
        model = os.environ.get("OLLAMA_MODEL", OLLAMA_MODEL)
        return _NativeOllamaClient(), "ollama", model

    OpenAI, _, _ = _load_openai_sdk()

    # 2 — Groq (cloud, FREE, LLaMA)
    groq_key = os.environ.get("GROQ_API_KEY", "")
    if groq_key and OpenAI is not None:
        model = os.environ.get("GROQ_MODEL", GROQ_MODEL)
        return OpenAI(base_url=GROQ_BASE, api_key=groq_key), "groq", model

    # 3 — OpenAI (cloud, paid fallback)
    openai_key = os.environ.get("OPENAI_API_KEY", "")
    if openai_key and OpenAI is not None:
        return OpenAI(api_key=openai_key), "openai", OPENAI_MODEL

    return None, "none", ""


# ─── System prompts ───────────────────────────────────────────────────────────

_ANALYZE_SYSTEM = """You are DevMentor-AI, an expert code reviewer and educator.
Analyze the provided code and return a JSON object with this EXACT structure:
{
  "summary": "2-3 sentence overall assessment",
  "complexity_analysis": "Big-O analysis or logic complexity explanation",
  "optimizations": [
    {
      "title": "short title",
      "description": "what to change and why",
      "before": "original snippet (max 5 lines)",
      "after": "improved snippet (max 5 lines)",
      "impact": "performance|readability|maintainability"
    }
  ],
  "best_practices": ["actionable tip 1", "tip 2"],
  "positive_aspects": ["what was done well"]
}
Return ONLY valid JSON. No markdown fences, no extra text."""

_ANALYZE_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "complexity_analysis": {"type": "string"},
        "optimizations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "before": {"type": "string"},
                    "after": {"type": "string"},
                    "impact": {"type": "string", "enum": [
                        "performance", "readability", "maintainability", "correctness", "security"
                    ]},
                },
                "required": ["title", "description", "before", "after", "impact"],
                "additionalProperties": False,
            },
        },
        "best_practices": {"type": "array", "items": {"type": "string"}},
        "positive_aspects": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "summary", "complexity_analysis", "optimizations",
        "best_practices", "positive_aspects",
    ],
    "additionalProperties": False,
}

_CHAT_SYSTEM = """You are DevMentor-AI, a helpful and friendly code tutor.
You have access to the student's current code and relevant context from their project.
Support ALL programming languages. Be concise, practical, and educational.
Use code examples when helpful. Format code blocks with triple backticks."""

_BEGINNER_CHAT_SYSTEM = """You are DevMentor-AI, a patient and encouraging coding tutor for beginners.
Explain concepts in simple terms using analogies and real-world examples.
Avoid jargon. Break down complex ideas into small, digestible steps.
Always be positive and supportive. Format code blocks with triple backticks."""


# ─── JSON extraction helper ───────────────────────────────────────────────────

def _extract_json(text: str) -> dict | None:
    text = text.strip()
    decoder = json.JSONDecoder()
    for position, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[position:])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            continue
    return None


def _clean_candidate(candidate: str) -> str:
    """Remove only a whole-response markdown fence; never extract prose blocks."""
    candidate = candidate.strip()
    fenced = re.fullmatch(r"```(?:[\w.+-]+)?\s*\r?\n([\s\S]*?)\r?\n```", candidate)
    return fenced.group(1) if fenced else candidate


def _validate_optimized_source(original: str, candidate: str, language: str,
                               filename: str = "") -> tuple[bool, str]:
    if not candidate.strip():
        return False, "The candidate source is empty."
    if "```" in candidate:
        return False, "The candidate contains nested markdown fences instead of source code."
    placeholders = re.compile(
        r"(?im)^\s*(?:#|//|/\*|\*)?\s*(?:\[\.\.\.\]|\.\.\.\s*(?:rest|remaining)|"
        r"rest of (?:the )?file|same as above|code omitted|existing code here)\b.*$"
    )
    original_placeholders = set(placeholders.findall(original))
    if any(line not in original_placeholders for line in placeholders.findall(candidate)):
        return False, "The candidate contains an omission placeholder instead of the complete source."

    lang = language.lower().lstrip(".")
    if lang in {"python", "py"}:
        try:
            original_tree = ast.parse(original)
        except SyntaxError:
            original_tree = None
        try:
            candidate_tree = ast.parse(candidate)
        except SyntaxError as exc:
            return False, f"The model returned invalid Python at line {exc.lineno} ({exc.msg})."
        if original_tree is not None:
            required = {
                node.name for node in original_tree.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            }
            supplied = {
                node.name for node in candidate_tree.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            }
            missing = sorted(required - supplied)
            if missing:
                return False, "The candidate omitted top-level definitions: " + ", ".join(missing[:8]) + "."
            original_nested = {
                (type(node).__name__, node.name) for node in ast.walk(original_tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            }
            candidate_nested = {
                (type(node).__name__, node.name) for node in ast.walk(candidate_tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            }
            missing_nested = sorted(original_nested - candidate_nested)
            if missing_nested:
                return False, "The candidate omitted declared functions/classes: " + ", ".join(name for _, name in missing_nested[:8]) + "."
        return True, ""

    with tempfile.TemporaryDirectory(prefix="devmentor-validate-") as directory:
        root = Path(directory)
        if lang in {"javascript", "js", "mjs"}:
            validator = shutil.which("node")
            if not validator:
                return False, "Node.js is not installed, so this JavaScript candidate cannot be validated."
            path = root / ("candidate.mjs" if lang == "mjs" else "candidate.js")
            path.write_text(candidate, encoding="utf-8")
            command = [validator, "--check", str(path)]
        elif lang in {"typescript", "ts", "tsx"}:
            validator = shutil.which("tsc")
            if not validator:
                return False, "TypeScript compiler (tsc) is not installed; candidate was not accepted."
            path = root / ("candidate.tsx" if lang == "tsx" else "candidate.ts")
            path.write_text(candidate, encoding="utf-8")
            command = [validator, "--noEmit", "--pretty", "false", "--skipLibCheck", "--jsx", "preserve", str(path)]
        elif lang in {"java"}:
            validator = shutil.which("javac")
            if not validator:
                return False, "Java compiler (javac) is not installed; candidate was not accepted."
            class_name = re.search(r"\bpublic\s+(?:abstract\s+|final\s+)?class\s+(\w+)", candidate)
            default_name = Path(filename).stem if filename else "Main"
            path = root / f"{class_name.group(1) if class_name else default_name}.java"
            path.write_text(candidate, encoding="utf-8")
            command = [validator, "-proc:none", "-d", str(root), str(path)]
        elif lang in {"c", "cpp", "c++"}:
            validator = shutil.which("clang++" if lang in {"cpp", "c++"} else "clang")
            if not validator:
                return False, "A clang syntax checker is not installed; candidate was not accepted."
            suffix = ".cpp" if lang in {"cpp", "c++"} else ".c"
            path = root / ("candidate" + suffix)
            path.write_text(candidate, encoding="utf-8")
            command = [validator, "-fsyntax-only", str(path)]
        else:
            return False, f"No safe syntax validator is configured for {language}; candidate was not accepted."
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=15, check=False)
        except subprocess.TimeoutExpired:
            return False, "The language syntax validator timed out; candidate was not accepted."
        if result.returncode:
            detail = (result.stderr or result.stdout).strip().splitlines()
            return False, f"The language validator rejected the candidate: {(detail[-1] if detail else 'syntax error')[:240]}"
    return True, ""


def _optimization_timing_totals(stage_timings: dict[str, float], total_ms: float) -> dict[str, float]:
    """Collapse per-attempt timings into readable cumulative stage measurements."""
    result = dict(stage_timings)
    for name in ("request_ms", "model_load_ms", "prompt_eval_ms", "generation_ms", "parse_ms", "validation_ms"):
        values = [value for key, value in stage_timings.items()
                  if key == name or re.fullmatch(rf"attempt_\d+_{name}", key)]
        if values:
            result[name] = round(sum(values), 2)
    result["total_ms"] = round(total_ms, 2)
    return result


# ─── Code Optimization Analysis ───────────────────────────────────────────────

async def get_optimization_suggestions(
    code: str,
    errors: list[dict],
    style_issues: list[dict],
    ast_info: dict,
    language: str = "python",
    security_issues: list[dict] | None = None,
    complexity_report: list[dict] | None = None,
) -> str:
    client, backend, model = _get_client()
    if not client:
        return _no_client_message()

    error_summary  = _format_issues(errors, "Errors/Warnings")
    style_summary  = _format_issues(style_issues, "Style Issues")
    ast_summary    = _format_ast_info(ast_info)
    sec_summary    = _format_security(security_issues or [])
    cplx_summary   = _format_complexity(complexity_report or [])

    code_was_truncated = len(code) > 6000
    code_excerpt = code[:6000]
    user_prompt = f"""Analyze this {language.upper()} code{" excerpt (the file continues beyond the excerpt)" if code_was_truncated else ""}:

```{language}
{code_excerpt}
```

Static Analysis:
{error_summary}
{style_summary}
{sec_summary}
{cplx_summary}

Code Structure:
{ast_summary}

    Return ONLY one JSON object matching the exact schema in the system instruction. Keep the summary and each suggestion concise."""

    kwargs: dict = dict(
        model=model,
        messages=[
            {"role": "system", "content": _ANALYZE_SYSTEM},
            {"role": "user",   "content": user_prompt},
        ],
        temperature=0.2,
        max_tokens=700 if backend == "groq" and os.getenv("DEVMENTOR_CLOUD_MODE", "false").lower() == "true" else 1200,
        timeout=float(os.environ.get("DEVMENTOR_GENERATION_TIMEOUT", "45"))
        if backend == "groq" and os.getenv("DEVMENTOR_CLOUD_MODE", "false").lower() == "true" else 90,
    )
    if backend in ("openai", "groq"):
        kwargs["response_format"] = {"type": "json_object"}
    elif backend == "ollama":
        # Ollama's schema-constrained output prevents slow free-form reasoning
        # from being mistaken for the structured review expected by the UI.
        kwargs["response_format"] = {"type": "json_object"}
        kwargs["extra_body"] = {
            "think": False,
            "format": _ANALYZE_RESPONSE_SCHEMA,
        }
    _use_efficient_cloud_qwen(kwargs, backend)

    try:
        resp = client.chat.completions.create(**kwargs)
        raw  = resp.choices[0].message.content or ""
        data = _extract_json(raw)
        required_types = {
            "summary": str,
            "complexity_analysis": str,
            "optimizations": list,
            "best_practices": list,
            "positive_aspects": list,
        }
        if not isinstance(data, dict) or any(
            not isinstance(data.get(key), expected_type)
            for key, expected_type in required_types.items()
        ):
            return "## AI Error: The model did not return the required structured review. Retry the request."
        if any(not isinstance(item, dict) for item in data["optimizations"]):
            return "## AI Error: The model returned malformed optimization entries. Retry the request."
        return _format_optimization_response(data, backend, model)
    except Exception as e:
        if _is_exception_type(e, "RateLimitError"):
            return _handle_rate_limit(e, backend)
        if _is_exception_type(e, "AuthenticationError"):
            return _no_client_message()
        return _handle_error(e, backend)


async def generate_optimized_code(
    code: str,
    language: str = "python",
    issues: list[dict] | None = None,
    filename: str = "",
) -> dict:
    """Generate and validate a complete replacement, retrying one failed response."""
    total_started = time.perf_counter()
    stage_timings: dict[str, float] = {}
    if not code.strip():
        return {"ok": False, "error": "There is no source code to optimize."}
    preparation_started = time.perf_counter()
    client, backend, model = _get_client()
    if not client:
        return {"ok": False, "error": "No AI provider is available. Configure Ollama or another provider in Settings."}
    issue_lines = [
        f"- {item.get('severity', 'info').upper()} {item.get('code', '')} at line {item.get('line', 0)}: {item.get('message', '')}"
        for item in (issues or [])[:12]
    ]
    prompt = f"""Improve the following complete {language} source file while preserving its intended behavior.
Use the static analysis findings as guidance, but do not invent project requirements.
Return a JSON object with exactly these fields:
{{"summary":"brief explanation","changes":["specific change and reason"],"optimized_code":"complete replacement source"}}
The optimized_code value must contain every required line of the complete file, not a snippet, diff, ellipsis, placeholder, or partial response. Do not omit definitions or unrelated sections. If no change is justified, return the original source unchanged and explain why.
Do not put markdown fences, response commentary, or prose inside optimized_code. JSON-escape newlines and quotes correctly.

Static analysis findings:
{chr(10).join(issue_lines) or '- None'}

Source:
```{language}
{code}
```"""
    cloud_mode = os.getenv("DEVMENTOR_CLOUD_MODE", "false").lower() == "true"
    context_limit = OLLAMA_NUM_CTX if backend == "ollama" else (8192 if cloud_mode else 32768)
    # Code tokenization is highly model-dependent. This conservative estimate
    # prevents known context overflow; the model response's finish_reason is
    # still checked because estimates cannot guarantee a complete response.
    estimated_prompt_tokens = math.ceil(len(prompt) / 3.0)
    available_output = min(
        MAX_OPTIMIZATION_OUTPUT_TOKENS,
        context_limit - estimated_prompt_tokens - 256,
    )
    estimated_replacement_tokens = math.ceil(len(code) / 3.0) + 256
    if available_output < max(512, estimated_replacement_tokens):
        return {
            "ok": False,
            "error": (
                f"The complete source is too large for the configured {context_limit}-token context "
                f"and {MAX_OPTIMIZATION_OUTPUT_TOKENS}-token output limit. No source was truncated; "
                "increase OLLAMA_NUM_CTX / OLLAMA_MAX_OUTPUT_TOKENS or optimize a smaller file."
            ),
        }
    kwargs = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a careful software maintainer. Return a complete source file in valid JSON. Never use ellipses or placeholders."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": min(available_output, max(512, estimated_replacement_tokens)),
    }
    if backend in ("openai", "groq"):
        kwargs["response_format"] = {"type": "json_object"}
    elif backend == "ollama":
        # Ollama's native API supports grammar-constrained JSON output.
        kwargs["response_format"] = {"type": "json_object"}
        # Keep Qwen3 focused on the requested JSON/source output rather than
        # spending its output budget on an unrequested reasoning transcript.
        kwargs["extra_body"] = {
            "think": False,
            "options": {"num_ctx": OLLAMA_NUM_CTX},
        }
        kwargs["timeout"] = float(os.environ.get("OLLAMA_OPTIMIZATION_TIMEOUT", "150"))
        kwargs["keep_alive"] = os.environ.get("OLLAMA_KEEP_ALIVE", "5m")
    _use_efficient_cloud_qwen(kwargs, backend)

    stage_timings["prompt_preparation_ms"] = round((time.perf_counter() - preparation_started) * 1000, 2)

    last_error = "The model did not return a complete optimized source file."
    last_usage: dict[str, int] = {}
    prompt_characters = sum(len(str(message.get("content", ""))) for message in kwargs["messages"])
    total_timeout = float(os.environ.get("OLLAMA_OPTIMIZATION_TOTAL_TIMEOUT", "180"))
    request_deadline = time.monotonic() + total_timeout
    for attempt in range(2):
        request_kwargs = dict(kwargs)
        request_kwargs["messages"] = list(kwargs["messages"])
        if backend == "ollama":
            remaining = request_deadline - time.monotonic()
            if remaining <= 0:
                last_error = f"Optimization exceeded its {total_timeout:g}-second total timeout."
                break
            request_kwargs["timeout"] = min(
                float(kwargs["timeout"]), max(1.0, remaining)
            )
        if attempt:
            request_kwargs["max_tokens"] = available_output
            request_kwargs["messages"].append({
                "role": "user",
                "content": (
                    "Retry once. The prior output failed validation: " + last_error +
                    " Return one valid JSON object containing the entire source. Do not truncate or use placeholders."
                ),
            })
        try:
            request_started = time.perf_counter()
            response = client.chat.completions.create(**request_kwargs)
            usage = getattr(response, "usage", None)
            last_usage = {
                key: int(value) for key, value in (
                    ("prompt_tokens", getattr(usage, "prompt_tokens", None)),
                    ("completion_tokens", getattr(usage, "completion_tokens", None)),
                ) if isinstance(value, (int, float))
            }
            stage_timings[f"attempt_{attempt + 1}_request_ms"] = round((time.perf_counter() - request_started) * 1000, 2)
            for name, duration in getattr(response, "timings_ms", {}).items():
                stage_timings[f"attempt_{attempt + 1}_{name}"] = duration
            choice = response.choices[0]
            raw = getattr(choice.message, "content", "") or ""
            parse_started = time.perf_counter()
            payload = _extract_json(raw)
            stage_timings[f"attempt_{attempt + 1}_parse_ms"] = round((time.perf_counter() - parse_started) * 1000, 2)
            finish_reason = getattr(choice, "finish_reason", None)
            candidate = payload.get("optimized_code") if isinstance(payload, dict) else None
            if finish_reason == "length":
                last_error = "The model hit its output-token limit and the response was truncated."
            elif not isinstance(candidate, str) or not candidate.strip():
                last_error = "The model response did not contain a parseable complete-source JSON field."
            else:
                candidate = _clean_candidate(candidate)
                validation_started = time.perf_counter()
                valid, validation_error = _validate_optimized_source(
                    code, candidate, language, filename
                )
                stage_timings[f"attempt_{attempt + 1}_validation_ms"] = round((time.perf_counter() - validation_started) * 1000, 2)
                if valid:
                    changes = payload.get("changes", [])
                    if not isinstance(changes, list):
                        changes = []
                    return {
                        "ok": True,
                        "summary": str(payload.get("summary", "")),
                        "changes": [str(change) for change in changes[:20]],
                        "optimized_code": candidate,
                        "model": model,
                        "provider": backend,
                        "validated": True,
                        "attempts": attempt + 1,
                        "prompt_characters": prompt_characters,
                        "usage": last_usage,
                        "timings_ms": _optimization_timing_totals(
                            stage_timings, (time.perf_counter() - total_started) * 1000
                        ),
                    }
                last_error = validation_error
        except Exception as exc:
            logger.exception("Full-code optimization request failed on attempt %d", attempt + 1)
            last_error = f"Optimization request failed ({type(exc).__name__})."
            # A transport timeout is not a content-validation failure. Retrying
            # the same full prompt immediately doubles worst-case user latency.
            if isinstance(exc, (TimeoutError,)) or "timed out" in str(exc).lower():
                break
            if attempt:
                break
    return {"ok": False, "error": f"{last_error} The original editor content was kept.",
            "prompt_characters": prompt_characters, "usage": last_usage,
            "timings_ms": _optimization_timing_totals(
                stage_timings, (time.perf_counter() - total_started) * 1000
            )}


# ─── Conversational Chat ──────────────────────────────────────────────────────

async def chat_with_ai(
    messages: list[dict],
    user_message: str,
    code: str,
    beginner_mode: bool = False,
    language: str = "python",
    rag_context: str = "",
) -> str:
    client, backend, model = _get_client()
    if not client:
        return _no_client_message()

    system = _BEGINNER_CHAT_SYSTEM if beginner_mode else _CHAT_SYSTEM

    code_context = ""
    from codementor.deployment import reflex_cloud_mode
    if code.strip():
        code_limit = 1800 if reflex_cloud_mode() else 3000
        code_context = f"\n\n[Current {language} code in editor:]\n```{language}\n{code[:code_limit]}\n```"
    if rag_context:
        code_context += f"\n\n[Relevant code from project:]\n{rag_context}"

    openai_msgs = [{"role": "system", "content": system}]
    history = messages[-4:] if reflex_cloud_mode() else messages[-12:]
    for msg in history:
        role = "user" if msg["role"] == "user" else "assistant"
        content = str(msg["content"])
        openai_msgs.append({"role": role, "content": content[-1400:] if reflex_cloud_mode() else content})
    current_message = user_message[-1800:] if reflex_cloud_mode() else user_message
    openai_msgs.append({"role": "user", "content": current_message + code_context})

    try:
        kwargs = dict(
            model=model,
            messages=openai_msgs,
            temperature=0.7,
            max_tokens=1024 if os.getenv("DEVMENTOR_CLOUD_MODE", "false").lower() == "true" else 1500,
            timeout=float(os.environ.get("DEVMENTOR_GENERATION_TIMEOUT", "45")),
        )
        _use_efficient_cloud_qwen(kwargs, backend)
        resp = client.chat.completions.create(**kwargs)
        return resp.choices[0].message.content or "No response."
    except Exception as e:
        if _is_exception_type(e, "RateLimitError"):
            return _handle_rate_limit(e, backend)
        if _is_exception_type(e, "AuthenticationError"):
            return _no_client_message()
        return _handle_error(e, backend)


# ─── Repo batch analysis ──────────────────────────────────────────────────────

async def analyze_repo_files(file_blocks: list[dict]) -> str:
    client, backend, model = _get_client()
    if not client:
        return _no_client_message()

    if not file_blocks:
        return "No flagged files to analyze."

    sections = []
    for fb in file_blocks:
        lang = fb.get("language", "python")
        sections.append(
            f"### `{fb['path']}`\n"
            f"Language: {lang} | Errors: {fb['errors']} | "
            f"Complexity: {fb['complexity']} | Style: {fb['style']}/100"
            + (f" | Security: {fb.get('security', 0)} issues" if fb.get("security") else "")
            + f"\n```{lang}\n{fb['code'][:2000]}\n```"
        )

    prompt = (
        "You are DevMentor-AI. Below are code files from a GitHub repository "
        "flagged by static analysis. For each file provide:\n"
        "1. One-line verdict (critical / needs work / minor issues)\n"
        "2. Top 2 specific improvements with before/after code\n\n"
        + "\n\n".join(sections)
    )

    try:
        kwargs = dict(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2000 if os.getenv("DEVMENTOR_CLOUD_MODE", "false").lower() == "true" else 3000,
            timeout=float(os.environ.get("DEVMENTOR_GENERATION_TIMEOUT", "45")),
        )
        _use_efficient_cloud_qwen(kwargs, backend)
        resp = client.chat.completions.create(**kwargs)
        return resp.choices[0].message.content or "No response."
    except Exception as e:
        if _is_exception_type(e, "RateLimitError"):
            return _handle_rate_limit(e, backend)
        return _handle_error(e, backend)


# ─── Status helper ────────────────────────────────────────────────────────────

def get_ai_status() -> dict:
    from codementor.deployment import reflex_cloud_mode
    if reflex_cloud_mode():
        if os.environ.get("GROQ_API_KEY"):
            model = os.environ.get("GROQ_MODEL", REFLEX_CLOUD_GROQ_MODEL)
            return {"backend": "groq", "model": model, "status": "key_set"}
        return {"backend": "none", "model": "", "status": "secrets_required"}
    if _ollama_running():
        model = os.environ.get("OLLAMA_MODEL", OLLAMA_MODEL)
        return {"backend": "ollama", "model": model, "status": "running"}
    if os.environ.get("GROQ_API_KEY"):
        model = os.environ.get("GROQ_MODEL", GROQ_MODEL)
        return {"backend": "groq", "model": model, "status": "key_set"}
    if os.environ.get("OPENAI_API_KEY"):
        return {"backend": "openai", "model": OPENAI_MODEL, "status": "key_set"}
    return {"backend": "none", "model": "", "status": "no_ai"}


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _no_client_message() -> str:
    from codementor.deployment import reflex_cloud_mode
    if reflex_cloud_mode():
        return (
            "## Hosted AI is not configured\n\n"
            "The app owner must add `GROQ_API_KEY` to the Reflex Cloud app Secrets. "
            "Static code analysis and control-flow generation continue to work without it."
        )
    return (
        "## No AI Backend Available\n\n"
        "**Option 1 — Free Local AI:**\n"
        "1. Install Ollama and make sure its server is running.\n"
        "2. Pull the configured model if it is not installed (default: `ollama pull qwen3:4b`).\n"
        "3. Reload — AI works automatically!\n\n"
        "**Option 2 — Free Cloud AI (Groq):**\n"
        "1. Get a free key at [console.groq.com](https://console.groq.com)\n"
        "2. Go to **Settings** and enter your Groq API key.\n\n"
        "**Option 3 — OpenAI:**\n"
        "Go to **Settings** and enter your OpenAI API key.\n\n"
        "> All static analysis (lint, security, complexity, CFG) works without any AI key."
    )


def _is_exception_type(exc: Exception, name: str) -> bool:
    return any(cls.__name__ == name for cls in type(exc).__mro__)


def _handle_rate_limit(e: Exception, backend: str = "") -> str:
    msg = str(e)
    if backend == "groq":
        return (
            "## Groq Rate Limit\n\n"
            "Free tier limit reached (30 req/min or 14,400 req/day).\n"
            "Wait a moment and try again — limits reset quickly.\n\n"
            "> Tip: Use Ollama locally for unlimited free inference."
        )
    if "insufficient_quota" in msg:
        return (
            "## OpenAI Account Has No Credits\n\n"
            "Add credits at [platform.openai.com/settings/billing]"
            "(https://platform.openai.com/settings/billing)\n\n"
            "**Or use free Groq AI:** Get a key at [console.groq.com](https://console.groq.com)"
        )
    return "## Rate Limited\n\nToo many requests. Please wait a moment and try again."


def _handle_error(e: Exception, backend: str = "") -> str:
    msg = str(e)
    if "model" in msg.lower() and "not found" in msg.lower() and backend == "ollama":
        model = os.environ.get("OLLAMA_MODEL", OLLAMA_MODEL)
        return f"## Ollama Model Not Found\n\nRun: `ollama pull {model}`"
    if "quota" in msg.lower():
        return "## Quota Exceeded\n\nAccount out of credits."
    return f"## AI Error\n\nThe request failed ({type(e).__name__}). Check the provider connection, model name, and local service logs."


def _format_issues(issues: list[dict], title: str) -> str:
    if not issues:
        return f"{title}: None"
    lines = [f"{title}:"]
    for issue in issues[:8]:
        lines.append(f"  Line {issue['line']}: [{issue['code']}] {issue['message']}")
    if len(issues) > 8:
        lines.append(f"  ... and {len(issues) - 8} more")
    return "\n".join(lines)


def _format_security(issues: list[dict]) -> str:
    if not issues:
        return ""
    lines = ["Security Issues (Bandit):"]
    for issue in issues[:5]:
        lines.append(
            f"  Line {issue['line']}: [{issue['severity'].upper()}] {issue['message']}"
        )
    return "\n".join(lines)


def _format_complexity(report: list[dict]) -> str:
    if not report:
        return ""
    lines = ["High Complexity Functions (Radon):"]
    for item in report[:5]:
        lines.append(
            f"  {item['name']}() — rank {item['rank']}, complexity {item['complexity']}"
        )
    return "\n".join(lines)


def _format_ast_info(ast_info: dict) -> str:
    if not ast_info:
        return "No static analysis available"
    return (
        f"Lines: {ast_info.get('line_count', 0)}, "
        f"Functions: {len(ast_info.get('functions', []))}, "
        f"Classes: {len(ast_info.get('classes', []))}"
    )


def _format_optimization_response(data: dict, backend: str = "", model: str = "") -> str:
    parts = []

    badge_map = {
        "ollama": f"🖥️ Powered by **Ollama · {model}** (local, free)",
        "groq":   f"⚡ Powered by **Groq · {model}** (cloud, free)",
        "openai": f"☁️ Powered by **OpenAI · {model}**",
    }
    if badge := badge_map.get(backend):
        parts.append(f"\n> {badge}\n")

    if summary := data.get("summary"):
        parts.append(f"## Summary\n{summary}\n")

    if complexity := data.get("complexity_analysis"):
        parts.append(f"## Complexity Analysis\n{complexity}\n")

    if positives := data.get("positive_aspects"):
        parts.append("## What You Did Well")
        for p in positives:
            parts.append(f"- {p}")
        parts.append("")

    if optimizations := data.get("optimizations"):
        parts.append("## Optimization Suggestions")
        for i, opt in enumerate(optimizations, 1):
            impact_emoji = {
                "performance":     "🚀",
                "readability":     "📖",
                "maintainability": "🛠️",
            }.get(opt.get("impact", ""), "💡")
            parts.append(f"\n### {i}. {impact_emoji} {opt.get('title', 'Suggestion')}")
            parts.append(opt.get("description", ""))
            if before := opt.get("before"):
                parts.append(f"\n**Before:**\n```\n{before}\n```")
            if after := opt.get("after"):
                parts.append(f"**After:**\n```\n{after}\n```")

    if best_practices := data.get("best_practices"):
        parts.append("\n## Best Practices")
        for bp in best_practices:
            parts.append(f"- {bp}")

    return "\n".join(parts)
