"""Focused tests for optional SDK loading and full-source optimization behavior."""
from __future__ import annotations

import asyncio
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from codementor.services import gemini_service as ai
from codementor.services.analysis_service import (
    apply_optimization_code,
    prepare_optimization_baseline,
    sync_editor_file,
)


def model_response(content: str, finish_reason: str = "stop"):
    return SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=content), finish_reason=finish_reason,
    )])


def json_result(source: str, **fields) -> str:
    return json.dumps({
        "summary": "Retained the full source and improved clarity.",
        "changes": ["Kept the existing behavior and definitions."],
        "optimized_code": source,
        **fields,
    })


class OpenAISDKTests(unittest.TestCase):
    def test_installed_openai_sdk_imports_independently(self):
        result = subprocess.run(
            [sys.executable, "-c",
             "from openai import OpenAI, RateLimitError, AuthenticationError; "
             "import openai; print(openai.__version__, openai.__file__)"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("3.72.0", result.stdout)
        self.assertIn("site-packages/openai/__init__.py", result.stdout)

    def test_sdk_import_failure_does_not_break_native_ollama_selection(self):
        with patch.object(ai, "_load_openai_sdk", side_effect=AssertionError("SDK must remain optional")) as sdk_load, \
             patch.object(ai, "_ollama_running", return_value=True), \
             patch.dict(os.environ, {"GROQ_API_KEY": "", "OPENAI_API_KEY": ""}):
            client, backend, model = ai._get_client()
        sdk_load.assert_not_called()
        self.assertIsInstance(client, ai._NativeOllamaClient)
        self.assertEqual(backend, "ollama")
        self.assertEqual(model, ai.OLLAMA_MODEL)

    def test_native_ollama_adapter_passes_context_and_output_limits(self):
        body = {
            "message": {"content": "Native adapter response"},
            "done_reason": "stop", "prompt_eval_count": 20, "eval_count": 4,
            "load_duration": 2_000_000, "prompt_eval_duration": 3_000_000,
            "eval_duration": 4_000_000,
        }
        with patch("codementor.services.gemini_service.urllib.request.urlopen",
                   return_value=io.BytesIO(json.dumps(body).encode())) as open_url:
            result = ai._NativeOllamaCompletions().create(
                model="qwen3:4b", messages=[{"role": "user", "content": "x"}],
                max_tokens=700, temperature=0, extra_body={"think": False},
                response_format={"type": "json_object"},
            )
        request = open_url.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload["options"]["num_ctx"], ai.OLLAMA_NUM_CTX)
        self.assertEqual(payload["options"]["num_predict"], 700)
        self.assertFalse(payload["think"])
        self.assertEqual(payload["format"], "json")
        self.assertEqual(payload["keep_alive"], "5m")
        self.assertEqual(result.choices[0].message.content, "Native adapter response")
        self.assertEqual(result.timings_ms["model_load_ms"], 2)
        self.assertEqual(result.timings_ms["prompt_eval_ms"], 3)
        self.assertEqual(result.timings_ms["generation_ms"], 4)


class OptimizerTests(unittest.TestCase):
    def _client(self, responses):
        client = Mock()
        client.chat.completions.create.side_effect = responses
        return client

    def test_multiline_full_source_and_fence_are_parsed_without_truncating_input(self):
        original = "# preserve original\ndef calculate(values):\n    return sum(values)\n"
        candidate = "# optimized\ndef calculate(values):\n    return sum(values)\n"
        client = self._client([model_response(
            "Explanatory wrapper: " + json_result(f"```python\n{candidate.rstrip()}\n```")
        )])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(original, "python", []))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["optimized_code"], candidate.rstrip())
        sent_prompt = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
        self.assertIn(original, sent_prompt)
        self.assertTrue(result["validated"])
        self.assertIn("prompt_preparation_ms", result["timings_ms"])
        self.assertIn("parse_ms", result["timings_ms"])
        self.assertIn("validation_ms", result["timings_ms"])
        self.assertGreaterEqual(result["timings_ms"]["total_ms"], 0)

    def test_ollama_transport_timeout_is_not_retried(self):
        source = "def f(value):\n    return value\n"
        client = self._client([TimeoutError("model request timed out")])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(source))
        self.assertFalse(result["ok"])
        self.assertEqual(client.chat.completions.create.call_count, 1)
        self.assertIn("total_ms", result["timings_ms"])

    def test_truncated_response_retries_once_and_accepts_complete_second_response(self):
        source = "def calc(x):\n    return x * 2\n"
        client = self._client([
            model_response(json_result("def calc(x):\n    return"), "length"),
            model_response(json_result(source)),
        ])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(source))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(client.chat.completions.create.call_count, 2)

    def test_invalid_python_retries_then_accepts_valid_source(self):
        source = "def run(value):\n    return value\n"
        client = self._client([
            model_response(json_result("def run(value):\n    return (\n")),
            model_response(json_result(source)),
        ])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(source))
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["attempts"], 2)

    def test_omitted_definition_is_rejected_and_retried(self):
        original = "def first():\n    return 1\n\ndef second():\n    return 2\n"
        incomplete = "def first():\n    return 1\n"
        client = self._client([
            model_response(json_result(incomplete)),
            model_response(json_result(incomplete)),
        ])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(original))
        self.assertFalse(result["ok"])
        self.assertIn("omitted top-level definitions", result["error"])
        self.assertEqual(client.chat.completions.create.call_count, 2)

    def test_explanatory_text_is_never_accepted_as_source(self):
        source = "def f():\n    return 1\n"
        raw = "Here is optimized code:\n```python\ndef f():\n return 2\n```"
        client = self._client([model_response(raw), model_response(raw)])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(source))
        self.assertFalse(result["ok"])
        self.assertIn("complete-source JSON", result["error"])

    def test_repeated_truncation_is_rejected_without_partial_code(self):
        source = "def f():\n    return 1\n"
        client = self._client([
            model_response(json_result(source), "length"),
            model_response(json_result(source), "length"),
        ])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(source))
        self.assertFalse(result["ok"])
        self.assertNotIn("optimized_code", result)
        self.assertIn("truncated", result["error"])

    def test_context_overflow_rejects_full_source_without_sending_truncated_text(self):
        client = self._client([])
        source = "x = 1\n" * 5000
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.generate_optimized_code(source))
        self.assertFalse(result["ok"])
        self.assertIn("No source was truncated", result["error"])
        client.chat.completions.create.assert_not_called()

    def test_javascript_source_is_validated_without_execution(self):
        if shutil.which("node") is None:
            self.skipTest("Node.js syntax checker unavailable")
        valid, error = ai._validate_optimized_source(
            "function sum(a, b) { return a + b; }",
            "function sum(a, b) { return a + b; }", "javascript",
        )
        self.assertTrue(valid, error)
        valid, error = ai._validate_optimized_source("", "function broken( {", "javascript")
        self.assertFalse(valid)
        self.assertIn("validator rejected", error)

    def test_apply_requires_confirmation_fresh_source_file_and_language(self):
        original = "# original\ndef f():\n\treturn 1  \n"
        candidate = "# candidate\ndef f():\n    return 1\n"
        self.assertFalse(apply_optimization_code(
            original, original, candidate, confirmed=False,
            current_filename="f.py", original_filename="f.py",
        )[0])
        self.assertFalse(apply_optimization_code(
            original, original, candidate, confirmed=True,
            current_filename="other.py", original_filename="f.py",
        )[0])
        ok, applied, _ = apply_optimization_code(
            original, original, candidate, confirmed=True,
            current_filename="f.py", original_filename="f.py",
            current_language="python", original_language="python",
        )
        self.assertTrue(ok)
        self.assertEqual(applied, candidate)
        restored = sync_editor_file([{"name": "f.py", "code": candidate}], "f.py", original)
        self.assertEqual(restored[0]["code"], original)

    def test_consecutive_optimization_requests_keep_original_baseline_per_file(self):
        initial, filename, ready = prepare_optimization_baseline("original", "one.py", "", "", False)
        second, filename2, ready2 = prepare_optimization_baseline("first candidate", "one.py", initial, filename, ready)
        third, filename3, ready3 = prepare_optimization_baseline("other file", "two.py", second, filename2, ready2)
        self.assertEqual(initial, "original")
        self.assertEqual(second, "original")
        self.assertEqual(third, "other file")
        self.assertEqual(filename3, "two.py")
        self.assertTrue(ready3)

    def test_ai_recommendations_validate_json_and_use_bounded_provider_timeout(self):
        payload = {
            "summary": "The function is readable.",
            "complexity_analysis": "O(n) time.",
            "optimizations": [{"title": "Handle empty input", "description": "Avoid division by zero.",
                               "before": "return total / len(values)", "after": "return total / len(values) if values else 0",
                               "impact": "correctness"}],
            "best_practices": ["Document the empty-input behavior."],
            "positive_aspects": ["The function is short."],
        }
        client = self._client([model_response(json.dumps(payload))])
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.get_optimization_suggestions(
                "def average(values):\n return sum(values)/len(values)\n", [], [], {},
            ))
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertIn("## Summary", result)
        self.assertIn("Handle empty input", result)
        self.assertEqual(kwargs["timeout"], 90)
        self.assertEqual(kwargs["max_tokens"], 1200)
        self.assertEqual(kwargs["extra_body"]["format"], ai._ANALYZE_RESPONSE_SCHEMA)

    def test_ai_recommendations_reject_unstructured_prose_and_mark_excerpt(self):
        client = self._client([model_response("Here are some thoughts, not JSON.")])
        source = "x = 1\n" * 4000
        with patch.object(ai, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            result = asyncio.run(ai.get_optimization_suggestions(source, [], [], {}))
        prompt = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
        self.assertTrue(result.startswith("## AI Error"))
        self.assertIn("file continues beyond the excerpt", prompt)
        self.assertEqual(client.chat.completions.create.call_count, 1)


if __name__ == "__main__":
    unittest.main()
