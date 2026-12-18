"""Production model adapter for the pinned Qwen3 4B Thinking checkpoint.

Only functions decorated with ``spaces.GPU`` perform generation. Reasoning
tokens are parsed server-side and never returned to the browser.
"""
from __future__ import annotations

import json
import os
import time

_TEST_MODE = os.getenv("DEVMENTOR_TEST_MODE", "false").lower() == "true"
if _TEST_MODE:
    class _SpaceStub:
        @staticmethod
        def GPU(function=None, **options):
            def decorate(target):
                target._spaces_gpu_duration = options.get("duration", 60)
                return target
            return decorate(function) if function is not None else decorate
    spaces = _SpaceStub()
    torch = None
    AutoModelForCausalLM = AutoTokenizer = None
else:
    import spaces
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

from src.prompts import PROMPT_NAME, PROMPT_VERSION, build_rag_prompt

QWEN_MODEL_ID = "Qwen/Qwen3-4B-Thinking-2507"
QWEN_REVISION = "768f209d9ea81521153ed38c47d515654e938aea"
CONTEXT_LIMIT = 8192
RAG_GPU_DURATION_SECONDS = 90
CHAT_GPU_DURATION_SECONDS = 120
RECOMMENDATIONS_GPU_DURATION_SECONDS = 120
OPTIMIZATION_GPU_DURATION_SECONDS = 180
MODEL_LOAD_STARTED = time.perf_counter()
if _TEST_MODE:
    tokenizer = model = None
    MODEL_LOAD_SECONDS = 0.0
else:
    tokenizer = AutoTokenizer.from_pretrained(
        QWEN_MODEL_ID, revision=QWEN_REVISION, use_fast=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        QWEN_MODEL_ID,
        revision=QWEN_REVISION,
        torch_dtype=torch.bfloat16,
        low_cpu_mem_usage=True,
    ).to("cuda")
    model.eval()
    MODEL_LOAD_SECONDS = round(time.perf_counter() - MODEL_LOAD_STARTED, 3)


def _render_prompt(messages: list[dict[str, str]]) -> dict:
    encoded = tokenizer.apply_chat_template(
        messages,
        add_generation_prompt=True,
        tokenize=True,
        return_dict=True,
        return_tensors="pt",
    )
    input_ids = encoded["input_ids"].to(model.device)
    attention_mask = encoded.get("attention_mask")
    if attention_mask is not None:
        attention_mask = attention_mask.to(model.device)
    return {"input_ids": input_ids, "attention_mask": attention_mask}


def _generate(messages: list[dict[str, str]], *, max_new_tokens: int,
              temperature: float = 0.0) -> dict:
    started = time.perf_counter()
    encoded = _render_prompt(messages)
    input_ids = encoded["input_ids"]
    attention_mask = encoded["attention_mask"]
    input_tokens = int(input_ids.shape[-1])
    if input_tokens + max_new_tokens > CONTEXT_LIMIT:
        raise ValueError(
            f"Prompt uses {input_tokens} tokens; {max_new_tokens} output tokens would exceed the configured 8,192-token context. No input was truncated."
        )
    eos_ids = []
    for token in (tokenizer.eos_token_id,
                  tokenizer.convert_tokens_to_ids("<|im_end|>")):
        if isinstance(token, int) and token >= 0 and token not in eos_ids:
            eos_ids.append(token)
    if not eos_ids:
        raise RuntimeError("The pinned tokenizer has no recognized end-of-turn token.")
    torch.cuda.reset_peak_memory_stats()
    with torch.inference_mode():
        generated = model.generate(
            input_ids=input_ids,
            attention_mask=attention_mask,
            max_new_tokens=max_new_tokens,
            do_sample=temperature > 0,
            **({"temperature": temperature, "top_p": 0.95} if temperature > 0 else {}),
            use_cache=True,
            eos_token_id=eos_ids,
            pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
        )
        torch.cuda.synchronize()
    generation_seconds = time.perf_counter() - started
    output_ids = generated[0, input_tokens:].tolist()
    think_end_id = tokenizer.convert_tokens_to_ids("</think>")
    think_positions = [index for index, token in enumerate(output_ids) if token == think_end_id]
    ended = bool(output_ids and output_ids[-1] in eos_ids)
    if not think_positions:
        raise RuntimeError("No completed final answer was produced; internal reasoning was withheld.")
    final_ids = output_ids[think_positions[-1] + 1:]
    final_text = tokenizer.decode(final_ids, skip_special_tokens=True).strip()
    if not final_text or not ended:
        raise RuntimeError("Generation ended without a complete final answer; internal reasoning was withheld.")
    return {
        "text": final_text,
        "model": QWEN_MODEL_ID,
        "revision": getattr(model.config, "_commit_hash", QWEN_REVISION),
        "input_tokens": input_tokens,
        "output_tokens": len(output_ids),
        "final_tokens": len(final_ids),
        "generation_seconds": round(generation_seconds, 3),
        "tokens_per_second": round(len(output_ids) / generation_seconds, 3) if generation_seconds else None,
        "model_load_seconds": MODEL_LOAD_SECONDS,
        "gpu": torch.cuda.get_device_name(0),
        "dtype": str(next(model.parameters()).dtype),
        "peak_gpu_memory_mb": round(torch.cuda.max_memory_allocated() / (1024 ** 2), 1),
    }


@spaces.GPU(duration=RAG_GPU_DURATION_SECONDS)
def generate_rag_answer(query: str, context: str, output_tokens: int = 512) -> dict:
    prompt = build_rag_prompt(context, query)
    result = _generate([{"role": "user", "content": prompt}], max_new_tokens=output_tokens)
    result.update({"prompt_name": PROMPT_NAME, "prompt_version": PROMPT_VERSION})
    return result


@spaces.GPU(duration=CHAT_GPU_DURATION_SECONDS)
def generate_chat_answer(history: list[dict], question: str, code: str,
                         language: str, beginner: bool = False) -> dict:
    if len(question) > 12_000 or len(code) > 100_000:
        raise ValueError("The prompt or editor source exceeds its safe input limit.")
    system = (
        "You are DevMentor-AI, a patient and encouraging coding tutor for beginners. "
        "Explain concepts in simple terms using analogies and real-world examples. Avoid jargon. "
        "Break down complex ideas into small steps and format code blocks with triple backticks."
        if beginner else
        "You are DevMentor-AI, a helpful and friendly code tutor. Support all programming languages. "
        "Be concise, practical, and educational. Use examples when helpful and format code blocks with triple backticks."
    )
    messages = [{"role": "system", "content": system}]
    for item in (history or [])[-12:]:
        if isinstance(item, dict) and item.get("role") in {"user", "assistant"} and isinstance(item.get("content"), str):
            messages.append({"role": item["role"], "content": item["content"]})
    code_context = f"\n\n[Current {language} code in editor:]\n```{language}\n{code}\n```" if code.strip() else ""
    messages.append({"role": "user", "content": question + code_context})
    return _generate(messages, max_new_tokens=1500, temperature=0.7)


@spaces.GPU(duration=RECOMMENDATIONS_GPU_DURATION_SECONDS)
def generate_recommendations(code: str, language: str, report_json: str,
                             ast_json: str) -> dict:
    from codementor.services.gemini_service import _ANALYZE_SYSTEM, _extract_json
    report = json.loads(report_json or "{}")
    ast_info = json.loads(ast_json or "{}")
    if not code.strip() or len(code) > 100_000:
        raise ValueError("Source is empty or exceeds the 100,000-character limit.")
    from codementor.services.gemini_service import (
        _format_complexity, _format_issues, _format_security, _format_ast_info,
    )
    prompt = f"""Analyze this complete {language.upper()} source file. Do not omit any portion of it.

```{language}
{code}
```

Static Analysis:
{_format_issues(report.get('errors', []), 'Errors/Warnings')}
{_format_issues((report.get('style') or {}).get('issues', []), 'Style Issues')}
{_format_security(report.get('security', []))}
{_format_complexity(report.get('complexity', []))}

Code Structure:
{_format_ast_info(ast_info)}

Return ONLY one JSON object matching the exact schema in the system instruction. Keep suggestions concise."""
    prompt_tokens = len(_render_prompt([
        {"role": "system", "content": _ANALYZE_SYSTEM},
        {"role": "user", "content": prompt},
    ])["input_ids"][0])
    budget = min(2048, CONTEXT_LIMIT - prompt_tokens)
    if budget < 256:
        raise ValueError("The complete source and structured response do not fit the configured context without truncation.")
    result = _generate([
        {"role": "system", "content": _ANALYZE_SYSTEM},
        {"role": "user", "content": prompt},
    ], max_new_tokens=budget, temperature=0.2)
    parsed = _extract_json(result["text"])
    required = {"summary": str, "complexity_analysis": str,
                "optimizations": list, "best_practices": list,
                "positive_aspects": list}
    if not isinstance(parsed, dict) or any(not isinstance(parsed.get(key), typ) for key, typ in required.items()):
        raise ValueError("Model response failed the structured recommendation schema.")
    if any(not isinstance(item, dict) for item in parsed["optimizations"]):
        raise ValueError("Model returned an invalid optimization list.")
    result["structured"] = parsed
    return result


@spaces.GPU(duration=OPTIMIZATION_GPU_DURATION_SECONDS)
def generate_optimized_source(code: str, language: str, filename: str,
                              report_json: str) -> dict:
    from codementor.services.gemini_service import (
        _extract_json, _validate_optimized_source,
    )
    if not code.strip() or len(code) > 100_000:
        raise ValueError("Source is empty or exceeds the 100,000-character limit.")
    report = json.loads(report_json or "{}")
    issue_lines = [
        f"- {item.get('severity', 'info').upper()} {item.get('code', '')} at line {item.get('line', 0)}: {item.get('message', '')}"
        for item in (report.get("issues") or [])[:12]
    ]
    prompt = f"""Improve this complete {language} source file without changing intended behavior. Use the real static findings below as guidance. Return a JSON object with exactly these fields: {{"summary":"brief explanation","changes":["specific change and reason"],"optimized_code":"the complete replacement source"}}. The replacement must include the whole file, not a snippet, diff, ellipsis, or placeholder. If no improvement is justified, return the original source unchanged. Return no markdown fences or prose outside the JSON object.

Static findings:
{chr(10).join(issue_lines) or '- None'}

Complete source:
```{language}
{code}
```"""
    messages = [
        {"role": "system", "content": "You are a careful software maintainer. Return a complete source file in valid JSON. Never omit definitions or use placeholders."},
        {"role": "user", "content": prompt},
    ]
    prompt_tokens = len(_render_prompt(messages)["input_ids"][0])
    expected_source_tokens = len(tokenizer(code, add_special_tokens=False)["input_ids"])
    budget = min(4096, CONTEXT_LIMIT - prompt_tokens)
    if budget < expected_source_tokens + 128:
        raise ValueError("The full replacement cannot fit in the remaining 8,192-token context; no source was truncated.")
    result = _generate(messages, max_new_tokens=budget, temperature=0.1)
    parsed = _extract_json(result["text"])
    candidate = parsed.get("optimized_code") if isinstance(parsed, dict) else None
    if not isinstance(candidate, str):
        raise ValueError("Model response did not include a complete optimized_code field.")
    valid, reason = _validate_optimized_source(code, candidate, language, filename)
    if not valid:
        raise ValueError(f"Optimization failed source validation: {reason}")
    if not isinstance(parsed.get("changes"), list):
        raise ValueError("Optimization response has no valid changes list.")
    result.update({
        "summary": str(parsed.get("summary", "")),
        "changes": [str(item) for item in parsed["changes"][:20]],
        "optimized_code": candidate,
        "validated": True,
    })
    return result
