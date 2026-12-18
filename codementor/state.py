"""
Single unified application state for DevMentor-AI.
All state variables and event handlers live here.
"""

import os
import time
import logging
import asyncio
import json
import os
import tempfile
import reflex as rx
from dotenv import load_dotenv

# Load .env at import time so GEMINI_API_KEY is available immediately
load_dotenv()
logger = logging.getLogger(__name__)


class _AuditSavingDisabled(Exception):
    """Internal control flow when a workspace opts out of future audit saves."""


SAMPLE_CODE = '''# Welcome to DevMentor-AI! Your AI-powered coding mentor.
# Paste your Python code here and click Analyze 🔍

def calculate_average(numbers):
    total = 0
    for i in range(len(numbers)):
        total = total + numbers[i]
    avg = total / len(numbers)
    return avg

import os  # noqa: E402  (unused import example)

data = [10,20,30,40,50]
result = calculate_average(data)
print("Average:", result)
'''


class State(rx.State):
    """Main application state."""

    # ─── Editor ──────────────────────────────────────────────────────────────
    code: str = SAMPLE_CODE
    language: str = "python"
    current_file: str = "example.py"
    files: list[dict] = [{"name": "example.py", "code": SAMPLE_CODE}]

    # ─── Analysis results ────────────────────────────────────────────────────
    terminal_output: str = ""
    stdin_input: str = ""
    error_report: list[dict] = []
    style_report: list[dict] = []
    security_report: list[dict] = []
    complexity_report: list[dict] = []
    maintainability_index: int = 100
    ai_optimizations: str = ""
    cfg_image: str = ""
    cfg_error: str = ""
    cfg_summary: dict = {}
    cfg_summary_text: str = ""
    style_score: int = 0
    total_issues: int = 0
    ast_info: dict = {}
    is_running: bool = False
    is_analyzing: bool = False
    is_ai_recommending: bool = False
    is_generating_cfg: bool = False
    analysis_revision: int = 0
    analysis_source: str = ""
    analysis_language: str = "python"
    analysis_filename: str = "example.py"
    analysis_duration_ms: float = 0
    ai_recommendation_duration_ms: float = 0
    ai_recommendation_status: str = "idle"
    quality_score: int = 0
    quality_score_status: str = "not_analyzed"
    quality_grade: str = "Not available"
    quality_category_scores: dict = {"correctness": None, "security": None, "maintainability": None, "readability": None, "complexity": None}
    quality_category_status: dict = {"correctness": "not_analyzed", "security": "not_analyzed", "maintainability": "not_analyzed", "readability": "not_analyzed", "complexity": "not_analyzed"}
    quality_severity_counts: dict = {"error": 0, "warning": 0, "info": 0}
    quality_explanations: list[str] = []
    quality_algorithm_version: str = "quality-v1"
    quality_comparison: dict = {}
    assistant_layout_mode: str = "normal"
    assistant_width: int = 320
    optimization_original: str = ""
    optimization_request_source: str = ""
    optimization_filename: str = ""
    optimization_language: str = ""
    optimization_baseline_filename: str = ""
    optimization_baseline_ready: bool = False
    optimization_previous_version: str = ""
    optimization_previous_filename: str = ""
    optimization_code: str = ""
    optimization_summary: str = ""
    optimization_changes: list[str] = []
    optimization_preview_visible: bool = False
    optimization_audit_id: str = ""
    optimization_latency_ms: float = 0
    optimization_timing_summary: str = ""
    optimization_progress: str = ""
    optimization_revision: int = 0
    is_generating_optimization: bool = False
    editor_revision: int = 0

    # ─── RAG (repo context for chat) ─────────────────────────────────────────
    current_repo_id: str = ""

    # ─── AI chat ─────────────────────────────────────────────────────────────
    chat_messages: list[dict] = []
    chat_input: str = ""
    explain_to_beginner: bool = False
    ai_chat_visible: bool = True
    is_asking_ai: bool = False
    rag_chat_enabled: bool = False
    rag_status: str = ""
    rag_session_id: str = ""
    cloud_external_ai_consent: bool = False
    save_audit_history: bool = True
    workspace_notice: str = "Private anonymous browser workspace active."

    def toggle_rag_chat(self):
        self.rag_chat_enabled = not self.rag_chat_enabled
        self.rag_status = "Hybrid RAG active; upload .txt, .md, or .py files in the explorer." if self.rag_chat_enabled else ""

    def toggle_cloud_external_ai_consent(self):
        self.cloud_external_ai_consent = not self.cloud_external_ai_consent
        self._notify(
            "External AI enabled. Re-upload files added before consent to index them."
            if self.cloud_external_ai_consent else
            "External AI processing disabled for this browser workspace.",
            "info",
        )

    # ─── UI ──────────────────────────────────────────────────────────────────
    active_bottom_tab: str = "terminal"
    sidebar_visible: bool = True
    mobile_nav_open: bool = False
    bottom_panel_height: int = 280  # px — drag/button resizable

    @rx.var
    def panel_height_px(self) -> str:
        return f"{self.bottom_panel_height}px"

    @rx.var
    def quality_score_display(self) -> str:
        if self.quality_score_status != "available":
            return "Not available"
        return f"{self.quality_score}/100 · {self.quality_grade}"

    @rx.var
    def has_quality_comparison(self) -> bool:
        return bool(self.quality_comparison)

    @rx.var
    def quality_comparison_before(self) -> str:
        item = (self.quality_comparison or {}).get("original", {})
        score = item.get("overall_score")
        return f"{score}/100 · {item.get('grade', 'Not available')}" if score is not None else "Not available"

    @rx.var
    def quality_comparison_after(self) -> str:
        item = (self.quality_comparison or {}).get("optimized", {})
        score = item.get("overall_score")
        return f"{score}/100 · {item.get('grade', 'Not available')}" if score is not None else "Not available"

    @rx.var
    def quality_comparison_change(self) -> str:
        change = (self.quality_comparison or {}).get("change")
        return f"{change:+d} points" if isinstance(change, (int, float)) else "Comparison unavailable"

    @rx.var
    def quality_comparison_rows(self) -> list[dict]:
        result = self.quality_comparison or {}
        before = result.get("original", {}).get("category_scores", {})
        after = result.get("optimized", {}).get("category_scores", {})
        labels = (("correctness", "Correctness"), ("security", "Security"),
                  ("maintainability", "Maintainability"), ("readability", "Readability and style"),
                  ("complexity", "Complexity"))
        rows = [{"label": label,
                 "before": f"{before[key]}/100" if before.get(key) is not None else "N/A",
                 "after": f"{after[key]}/100" if after.get(key) is not None else "N/A"}
                for key, label in labels]
        for key, label in (("errors", "Errors"), ("warnings", "Warnings"), ("security", "Security findings"), ("complexity", "Complexity findings")):
            old = result.get("original_findings", {}).get(key)
            new = result.get("optimized_findings", {}).get(key)
            rows.append({"label": label, "before": str(old) if old is not None else "N/A",
                         "after": str(new) if new is not None else "N/A"})
        return rows

    def expand_panel(self):
        self.bottom_panel_height = min(self.bottom_panel_height + 80, 650)

    def shrink_panel(self):
        self.bottom_panel_height = max(self.bottom_panel_height - 80, 80)

    def reset_panel_height(self):
        self.bottom_panel_height = 280

    def set_panel_height(self, h: int):
        self.bottom_panel_height = max(80, min(h, 650))

    # ─── History ─────────────────────────────────────────────────────────────
    history: list[dict] = []
    audit_history: list[dict] = []
    selected_audit: dict = {}
    audit_delete_pending_id: str = ""
    is_loading_history: bool = False
    history_load_error: str = ""

    @rx.var
    def has_audit_history(self) -> bool:
        return bool(self.audit_history or [])

    @rx.var
    def has_saved_snippets(self) -> bool:
        return bool(self.history or [])

    @rx.var
    def has_optimization_changes(self) -> bool:
        return bool(self.optimization_changes or [])

    @rx.var
    def optimization_action_label(self) -> str:
        if any(word in self.optimization_summary.lower() for word in ("failed", "timeout", "timed out", "rejected", "did not return")):
            return "Retry Optimization"
        return "Generate Full Optimized Version"

    @rx.var
    def ai_recommendation_action_label(self) -> str:
        if self.ai_recommendation_status == "timeout":
            return "Retry AI Recommendations"
        if self.ai_recommendation_status in {"error", "cancelled"}:
            return "Try AI Recommendations Again"
        if self.ai_recommendation_status == "success":
            return "Refresh AI Recommendations"
        return "Get AI Recommendations"

    @rx.var
    def has_previous_optimization_version(self) -> bool:
        return bool(self.optimization_previous_version) and self.current_file == self.optimization_previous_filename

    @rx.var
    def has_selected_audit(self) -> bool:
        return bool(self.selected_audit or {})

    @rx.var
    def selected_audit_issues(self) -> list[dict]:
        issues = (self.selected_audit or {}).get("issues", [])
        return issues if isinstance(issues, list) else []

    @rx.var
    def selected_audit_quality_rows(self) -> list[dict]:
        rows = (self.selected_audit or {}).get("quality_category_rows", [])
        return rows if isinstance(rows, list) else []

    @rx.var
    def has_selected_audit_issues(self) -> bool:
        return bool(self.selected_audit_issues or [])

    @rx.var
    def editor_key(self) -> str:
        """Remount the uncontrolled editor only after a programmatic replacement."""
        return f"{self.current_file}:{self.editor_revision}"

    # ─── Notification toast ──────────────────────────────────────────────────
    notification: str = ""
    notification_type: str = "info"
    workspace_initialized: bool = False
    workspace_initializing: bool = False
    workspace_initialization_error: str = ""

    # ─── Settings ────────────────────────────────────────────────────────────
    gemini_api_key_input: str = ""
    api_key_saved: bool = bool(os.environ.get("OPENAI_API_KEY", "") or os.environ.get("GEMINI_API_KEY", ""))
    github_token: str = ""
    github_token_input: str = ""
    github_token_saved: bool = False
    ollama_model_input: str = os.environ.get("OLLAMA_MODEL", "qwen3:4b")
    ollama_status_label: str = "checking..."
    ollama_status_color: str = "gray"

    def set_ollama_model_input(self, value: str):
        self.ollama_model_input = value

    @rx.var
    def ollama_status_display(self) -> str:
        return self.ollama_status_label

    def save_ollama_model(self):
        from codementor.deployment import reflex_cloud_mode
        if reflex_cloud_mode():
            self._notify("The hosted Reflex Cloud model is configured by the app owner; this setting only applies to local Ollama.", "info")
            return
        model = self.ollama_model_input.strip()
        if model:
            os.environ["OLLAMA_MODEL"] = model
            # Reset client cache in gemini_service
            try:
                import codementor.services.gemini_service as _ai
                _ai._ollama_ok = None  # force re-check
            except Exception:
                pass
            self._notify(f"Ollama model set to: {model}", "success")

    def refresh_ollama_status(self):
        from codementor.services.gemini_service import _ollama_running, get_ai_status
        import codementor.services.gemini_service as _ai
        _ai._ollama_ok = None  # force fresh check
        status = get_ai_status()
        if status["backend"] == "ollama":
            self.ollama_status_label = f"Running — {status['model']}"
            self.ollama_status_color = "green"
        elif status["backend"] == "groq":
            self.ollama_status_label = f"Hosted — {status['model']}"
            self.ollama_status_color = "green"
        elif status.get("status") == "secrets_required":
            self.ollama_status_label = "Hosted AI secrets not configured"
            self.ollama_status_color = "yellow"
        elif status["backend"] == "openai":
            self.ollama_status_label = "Offline (OpenAI fallback active)"
            self.ollama_status_color = "yellow"
        else:
            self.ollama_status_label = "Offline — check the existing Ollama server"
            self.ollama_status_color = "red"

    # ─── GitHub import ───────────────────────────────────────────────────────
    github_url_input: str = ""
    github_import_open: bool = False
    github_token_section_visible: bool = False
    github_is_fetching: bool = False
    github_fetch_error: str = ""

    # ─── Repo scan results ───────────────────────────────────────────────────
    repo_scan_results: list[dict] = []
    repo_scan_progress: str = ""
    repo_scan_gemini_output: str = ""
    is_repo_scanning: bool = False
    repo_name_display: str = ""
    repo_directory_input: str = ""
    repo_scan_root: str = ""

    # ─── Simple setters ──────────────────────────────────────────────────────

    def _invalidate_pending_analysis(self):
        self.analysis_revision += 1
        self.is_analyzing = False
        self.is_ai_recommending = False
        self.ai_recommendation_status = "idle"
        self.ai_recommendation_duration_ms = 0
        self.ai_optimizations = ""
        self.is_generating_cfg = False
        if self.quality_score_status != "not_analyzed":
            self.quality_score_status = "stale"

    def set_code(self, code: str):
        if code != self.code:
            self._invalidate_pending_analysis()
        self.code = code

    def set_language(self, language: str):
        if language != self.language:
            self._invalidate_pending_analysis()
        self.language = language

    def set_active_bottom_tab(self, tab: str):
        self.active_bottom_tab = tab

    def set_chat_input(self, text: str):
        self.chat_input = text

    def set_stdin_input(self, text: str):
        self.stdin_input = text

    def set_gemini_api_key_input(self, value: str):
        self.gemini_api_key_input = value

    def set_github_url_input(self, value: str):
        self.github_url_input = value
        self.github_fetch_error = ""

    def set_repo_directory_input(self, value: str):
        self.repo_directory_input = value

    def set_github_token_input(self, value: str):
        self.github_token_input = value

    def open_github_import(self):
        self.github_import_open = True
        self.github_fetch_error = ""

    def close_github_import(self):
        self.github_import_open = False
        self.github_fetch_error = ""
        self.github_token_section_visible = False

    def toggle_github_token_section(self):
        self.github_token_section_visible = not self.github_token_section_visible

    def toggle_beginner_mode(self):
        self.explain_to_beginner = not self.explain_to_beginner

    def toggle_ai_chat(self):
        self.ai_chat_visible = not self.ai_chat_visible

    def toggle_sidebar(self):
        self.sidebar_visible = not self.sidebar_visible

    def toggle_mobile_nav(self):
        self.mobile_nav_open = not self.mobile_nav_open

    def close_mobile_nav(self):
        self.mobile_nav_open = False

    def clear_notification(self):
        self.notification = ""

    async def initialize_workspace(self):
        """Confirm the verified Reflex session has its private owner binding."""
        from codementor.workspace_identity import (
            WorkspaceIdentityError,
            current_workspace_owner,
        )

        if self.workspace_initializing:
            return
        self.workspace_initializing = True
        self.workspace_initialization_error = ""
        try:
            # Reflex 0.12 may open the event socket before completing its
            # one-time session-token exchange. The exchange is verified and
            # bound by WorkspaceIdentityMiddleware; give that normal startup
            # round trip a short bounded window before showing Retry.
            identity_error = None
            for attempt in range(12):
                try:
                    current_workspace_owner()
                    identity_error = None
                    break
                except WorkspaceIdentityError as exc:
                    identity_error = exc
                    if attempt < 11:
                        await asyncio.sleep(0.1)
            if identity_error is not None:
                raise identity_error
            self.workspace_initialized = True
            self.workspace_initialization_error = ""
            if self.notification == "Your private workspace could not be initialized. Retry, or reload this page.":
                self.notification = ""
        except WorkspaceIdentityError:
            logger.info("Private workspace binding is not ready for this Reflex session")
            self.workspace_initialized = False
            self.workspace_initialization_error = (
                "Your private workspace could not be initialized. Retry, or reload this page."
            )
            self._notify(self.workspace_initialization_error, "error")
        except Exception:
            logger.exception("Private workspace initialization failed")
            self.workspace_initialized = False
            self.workspace_initialization_error = (
                "Private workspace setup is temporarily unavailable. Retry in a moment."
            )
            self._notify(self.workspace_initialization_error, "error")
        finally:
            self.workspace_initializing = False

    async def retry_workspace_initialization(self):
        self.workspace_initialized = False
        self.workspace_initialization_error = ""
        return await self.initialize_workspace()

    # ─── Editor actions ──────────────────────────────────────────────────────

    def clear_editor(self):
        self._invalidate_pending_analysis()
        self.code = ""
        self.terminal_output = ""
        self.error_report = []
        self.style_report = []
        self.ai_optimizations = ""
        self.cfg_image = ""
        self.cfg_error = ""
        self.cfg_summary = {}
        self.cfg_summary_text = ""
        self.optimization_code = ""
        self.optimization_preview_visible = False
        self.optimization_original = ""
        self.optimization_request_source = ""
        self.optimization_baseline_filename = ""
        self.optimization_baseline_ready = False
        self.optimization_previous_version = ""
        self.ast_info = {}
        self.style_score = 0
        self.total_issues = 0
        self._notify("Editor cleared", "info")

    def new_file(self):
        self._invalidate_pending_analysis()
        name = f"file_{len(self.files) + 1}.py"
        self.files = self.files + [{"name": name, "code": ""}]
        self.current_file = name
        self.code = ""

    def delete_file(self, filename: str):
        if len(self.files) <= 1:
            self._notify("Cannot delete the last file.", "error")
            return
        updated = [f for f in self.files if f["name"] != filename]
        self.files = updated
        if self.current_file == filename:
            self._invalidate_pending_analysis()
            self.current_file = updated[0]["name"]
            self.code = updated[0]["code"]
        self._notify(f"'{filename}' deleted.", "info")

    def select_file(self, filename: str):
        if filename != self.current_file:
            self._invalidate_pending_analysis()
        # Save current code to current file entry
        updated = []
        for f in self.files:
            if f["name"] == self.current_file:
                updated.append({"name": f["name"], "code": self.code})
            else:
                updated.append(f)
        self.files = updated

        # Load selected
        self.current_file = filename
        for f in self.files:
            if f["name"] == filename:
                self.code = f["code"]
                break

    def apply_fix(self, fix_code: str):
        if fix_code:
            if fix_code != self.code:
                self._invalidate_pending_analysis()
            self.code = fix_code
            self._notify("Fix applied to editor!", "success")

    def clear_chat(self):
        self.chat_messages = []
        self.rag_session_id = ""

    async def send_quick_prompt(self, prompt: str):
        self.chat_input = prompt
        yield State.send_chat_message

    # ─── File upload ─────────────────────────────────────────────────────────

    async def handle_upload(self, files: list[rx.UploadFile]):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.deployment import allow_action
        owner_id = current_workspace_owner()
        if not allow_action(owner_id, "upload", limit=20):
            self._notify("Upload limit reached. Please wait a minute and retry.", "error")
            return
        if not files or len(files) > 10:
            self._notify("Upload up to 10 files at a time.", "error")
            return
        max_file_bytes = 2 * 1024 * 1024
        max_workspace_bytes = 25 * 1024 * 1024
        _ext_lang = {
            ".py": "python", ".js": "javascript", ".ts": "typescript",
            ".jsx": "javascript", ".tsx": "typescript",
            ".java": "java", ".c": "c", ".cpp": "cpp", ".cc": "cpp",
            ".go": "go", ".rs": "rust", ".rb": "ruby", ".php": "php",
            ".swift": "swift", ".kt": "kotlin", ".cs": "csharp",
            ".sh": "bash", ".html": "html", ".css": "css",
            ".json": "json", ".sql": "sql", ".md": "markdown",
        }
        from codementor.rag_lab.pipeline import workspace_upload_dir
        upload_dir = workspace_upload_dir(owner_id)
        existing_bytes = sum(p.stat().st_size for p in upload_dir.iterdir()
                             if p.is_file() and not p.is_symlink()) if upload_dir.exists() else 0
        existing_count = sum(p.is_file() and not p.is_symlink() for p in upload_dir.iterdir()) if upload_dir.exists() else 0
        incoming_bytes = 0
        incoming_names: set[str] = set()
        for file in files:
            content = await file.read(max_file_bytes + 1)
            incoming_bytes += len(content)
            if len(content) > max_file_bytes:
                self._notify("Each upload must be 2 MiB or smaller.", "error")
                continue
            if existing_bytes + incoming_bytes > max_workspace_bytes:
                self._notify("This workspace has reached its 25 MiB upload storage limit.", "error")
                break
            try:
                decoded = content.decode("utf-8")
                fname = file.filename or "uploaded.txt"
                ext = "." + fname.rsplit(".", 1)[-1].lower() if "." in fname else ""
                detected_lang = _ext_lang.get(ext, self.language)
                if decoded != self.code or fname != self.current_file:
                    self._invalidate_pending_analysis()
                self.code = decoded
                self.current_file = fname
                self.language = detected_lang
                existing_names = [f["name"] for f in self.files]
                if fname not in existing_names:
                    self.files = self.files + [{"name": fname, "code": decoded}]
                else:
                    # Update existing
                    self.files = [
                        {"name": f["name"], "code": decoded if f["name"] == fname else f["code"]}
                        for f in self.files
                    ]
                self._notify(f"'{fname}' uploaded! Language: {detected_lang}", "success")
                # Preserve normal editor upload behavior and also index supported
                # knowledge files for the optional assignment RAG chat.
                if ext in {".txt", ".md", ".py"}:
                    try:
                        from pathlib import Path
                        upload_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                        try:
                            os.chmod(upload_dir, 0o700)
                        except OSError:
                            logger.warning("Could not restrict private upload directory permissions")
                        safe_name = Path(fname.replace("\\", "/")).name
                        if safe_name in incoming_names:
                            self._notify("The upload contains duplicate filenames; each filename can be uploaded once per batch.", "error")
                            continue
                        incoming_names.add(safe_name)
                        if safe_name not in {p.name for p in upload_dir.iterdir()} and existing_count + len(incoming_names) > 50:
                            self._notify("A workspace can store at most 50 uploaded files.", "error")
                            break
                        saved_path = upload_dir / safe_name
                        temp_path = None
                        try:
                            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=upload_dir,
                                                             prefix=".upload-", delete=False) as temporary:
                                temp_path = Path(temporary.name)
                                temporary.write(decoded)
                            os.chmod(temp_path, 0o600)
                            temp_path.replace(saved_path)
                            os.chmod(saved_path, 0o600)
                        finally:
                            if temp_path and temp_path.exists():
                                temp_path.unlink(missing_ok=True)
                        from codementor.deployment import external_ai_allowed
                        if not external_ai_allowed(self.cloud_external_ai_consent):
                            self.rag_status = (
                                f"Uploaded {safe_name} to this temporary workspace. Enable external AI consent to index it."
                            )
                        else:
                            from codementor.rag_lab.pipeline import ingest_documents
                            chunks = ingest_documents([saved_path], owner_id=owner_id,
                                                      external_consent=self.cloud_external_ai_consent)
                            self.rag_status = f"Indexed {safe_name}: {chunks} private chunks."
                    except Exception as ingest_error:
                        logger.warning("Private RAG ingestion failed (%s)", type(ingest_error).__name__)
                        self.rag_status = f"Upload succeeded; RAG indexing failed ({type(ingest_error).__name__})."
            except Exception as e:
                self._notify(f"Error reading file: {e}", "error")

    # ─── Code execution ──────────────────────────────────────────────────────

    async def run_code(self):
        from codementor.services.code_runner import run_code, format_terminal_output

        if self.is_running:
            return
        from codementor.deployment import public_mode
        if public_mode():
            self.terminal_output = "Code execution is disabled on the public deployment. Use a trusted local installation."
            self.active_bottom_tab = "terminal"
            return
        self.is_running = True
        self.active_bottom_tab = "terminal"
        self.terminal_output = f"⏳ Running {self.language}..."
        yield

        try:
            source, language, stdin = self.code, self.language, self.stdin_input
            result = await asyncio.to_thread(run_code, source, language, stdin=stdin)
            self.terminal_output = format_terminal_output(result)
        except Exception as exc:
            logger.exception("Code execution failed")
            self.terminal_output = f"Execution failed: {type(exc).__name__}: {exc}"
            self._notify("Code execution failed. See the terminal for details.", "error")
        finally:
            self.is_running = False

    # ─── Full analysis ───────────────────────────────────────────────────────

    async def analyze_code(self):
        from codementor.workspace_identity import current_workspace_owner
        owner_id = current_workspace_owner()
        if self.is_analyzing:
            return
        if not self.code.strip():
            self._notify("Please write some code first!", "error")
            return

        analysis_code = self.code
        analysis_language = self.language
        analysis_filename = self.current_file
        self.analysis_revision += 1
        request_revision = self.analysis_revision
        self.optimization_revision += 1
        self.is_generating_optimization = False
        self.analysis_source = analysis_code
        self.analysis_language = analysis_language
        self.analysis_filename = analysis_filename
        self.analysis_duration_ms = 0
        self.ai_recommendation_duration_ms = 0
        self.is_ai_recommending = False
        self.ai_recommendation_status = "idle"
        self.is_generating_cfg = False
        self.quality_score_status = "analyzing"
        self.quality_grade = "Not available"
        self.quality_category_scores = {"correctness": None, "security": None,
                                        "maintainability": None, "readability": None,
                                        "complexity": None}
        self.quality_category_status = {key: "not_analyzed" for key in self.quality_category_scores}
        self.quality_explanations = []
        self.quality_comparison = {}

        self.is_analyzing = True
        self.active_bottom_tab = "errors"
        self.error_report = []
        self.style_report = []
        self.security_report = []
        self.complexity_report = []
        self.ai_optimizations = ""
        self.cfg_image = ""
        self.cfg_error = ""
        self.cfg_summary = {}
        self.cfg_summary_text = ""
        self.optimization_audit_id = ""
        self.optimization_previous_version = ""
        self.optimization_summary = ""
        self.optimization_changes = []
        self.optimization_request_source = ""
        self.optimization_code = ""
        self.optimization_preview_visible = False
        yield

        try:
            lang = analysis_language
            analysis_started = time.perf_counter()
            # Import optional analyzers and run all deterministic work off the
            # Reflex event loop. CFG rendering is scheduled independently below.
            def run_static():
                from codementor.services.analysis_service import analyze_source
                from codementor.services.quality_scoring import score_analysis
                result = analyze_source(analysis_code, lang, include_cfg=False, owner_id=owner_id)
                result["quality"] = score_analysis(result, lang)
                return result

            report = await asyncio.to_thread(run_static)
            duration_ms = (time.perf_counter() - analysis_started) * 1000
            from codementor.services.analysis_service import is_analysis_snapshot_current
            if not is_analysis_snapshot_current(
                    request_revision, self.analysis_revision, analysis_code, self.code,
                    lang, self.language, analysis_filename, self.current_file):
                if request_revision == self.analysis_revision:
                    self.is_analyzing = False
                    self.quality_score_status = "stale"
                    self._notify("Source changed during analysis. Run Analyze again for current code.", "info")
                return
            self.ast_info = report["ast_info"]
            self.error_report = report["errors"]
            self.style_report = report["style"]["issues"]
            self.style_score = report["style"]["score"]
            self.complexity_report = report["complexity"]
            self.security_report = report["security"]
            self.maintainability_index = report["maintainability"]
            self.cfg_image = ""
            from codementor.services.analysis_service import control_flow_status_message
            self.cfg_error = control_flow_status_message(report, lang)
            self.cfg_summary = {}
            self.cfg_summary_text = ""
            quality = report["quality"]
            self.quality_score_status = quality["status"]
            self.quality_grade = quality["grade"]
            self.quality_score = quality["overall_score"] if quality["overall_score"] is not None else 0
            self.quality_category_scores = quality["category_scores"]
            self.quality_category_status = quality["category_status"]
            self.quality_severity_counts = quality["severity_counts"]
            self.quality_explanations = quality["explanations"]
            self.quality_algorithm_version = quality["algorithm_version"]
            self.analysis_duration_ms = duration_ms
            self.total_issues = (
                len(self.error_report)
                + len(self.style_report)
                + len(self.security_report)
                + len(self.complexity_report)
            )

            # Persist the completed static audit without blocking Reflex's loop.
            try:
                from codementor.services.audit_store import save_audit
                from codementor.services.analysis_service import audit_analysis_payload
                from codementor.services.audit_store import get_history_enabled
                self.save_audit_history = await asyncio.to_thread(get_history_enabled, owner_id)
                if not self.save_audit_history:
                    self.optimization_audit_id = ""
                    raise _AuditSavingDisabled
                audit_issues = (self.error_report + self.style_report
                                + self.security_report + self.complexity_report)
                self.optimization_audit_id = await asyncio.to_thread(
                    lambda: save_audit(
                        owner_id=owner_id,
                        filename=analysis_filename, language=analysis_language, code=analysis_code,
                        issues=audit_issues, style_score=self.style_score,
                        analysis_results=audit_analysis_payload(report), quality=quality,
                        analysis_duration_ms=duration_ms,
                    )
                )
            except _AuditSavingDisabled:
                pass
            except Exception:
                logger.exception("Could not persist completed code audit")
                self.optimization_audit_id = ""
                self._notify("Analysis completed, but audit history could not be saved.", "error")
            # The primary Analyze action finishes with deterministic results.
            # Slower model suggestions and CFG rendering have independent task
            # states, so neither holds the Analyze button or editor hostage.
            self.is_analyzing = False
            self.ai_optimizations = ""
            self.is_ai_recommending = False
            self.is_generating_cfg = lang == "python" and bool(report["ast_info"].get("syntax_ok"))
            yield
            quality_display = (f"{self.quality_score}/100 ({self.quality_grade})"
                               if self.quality_score_status == "available" else "not available")
            msg = (f"Analysis complete — {self.total_issues} findings. Quality: {quality_display}."
                   if self.quality_score_status == "available" else
                   f"Static analysis complete — {self.total_issues} findings; quality score {self.quality_grade.lower()}.")
            self._notify(msg, "success" if self.total_issues == 0 else "info")
            # Refresh history before starting background work. Reflex event
            # chains can supersede a background task when another event is
            # queued immediately after it.
            yield State.load_history
            if self.is_generating_cfg:
                yield State.generate_control_flow(request_revision)
        except Exception as exc:
            logger.exception("Code analysis failed")
            self.is_analyzing = False
            self.is_ai_recommending = False
            self.is_generating_cfg = False
            self._notify(f"Analysis failed: {type(exc).__name__}", "error")

    @rx.event(background=True, supersedes=False)
    async def generate_ai_recommendations(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.deployment import allow_action, inference_slot
        owner_id = current_workspace_owner()
        if not allow_action(owner_id, "ai_recommendations", limit=8):
            self._notify("AI recommendation rate limit reached. Wait a minute and retry.", "error")
            return
        async with self:
            if self.is_ai_recommending:
                return
            from codementor.deployment import external_ai_allowed
            if not external_ai_allowed(self.cloud_external_ai_consent):
                self._notify("Enable external AI consent in the workspace notice before requesting hosted recommendations.", "info")
                return
            if not self.analysis_source or self.quality_score_status in {"not_analyzed", "analyzing"}:
                self._notify("Run Analyze before requesting AI recommendations.", "info")
                return
            revision = self.analysis_revision
            code, language, filename = self.analysis_source, self.analysis_language, self.analysis_filename
            audit_id = self.optimization_audit_id
            errors, style, ast_info = self.error_report, self.style_report, self.ast_info
            security, complexity = self.security_report, self.complexity_report
            self.is_ai_recommending = True
            self.ai_recommendation_status = "running"
            self.ai_optimizations = ""
        started = time.perf_counter()
        try:
            from codementor.services.gemini_service import get_optimization_suggestions
            from codementor.services.analysis_service import run_blocking_with_retry

            def request():
                with inference_slot():
                    return asyncio.run(get_optimization_suggestions(
                        code, errors, style, ast_info, language=language,
                        security_issues=security, complexity_report=complexity,
                    ))

            suggestions = await run_blocking_with_retry(
                request, timeout=100,
            )
        except asyncio.CancelledError:
            logger.info("AI recommendation task superseded by a newer analysis")
            async with self:
                if revision == self.analysis_revision:
                    self.is_ai_recommending = False
                    self.ai_recommendation_status = "cancelled"
                    self.ai_optimizations = "AI recommendations were cancelled; static analysis is still available."
            raise
        except asyncio.TimeoutError:
            suggestions = "AI recommendations timed out. Static analysis is complete; you can retry from Analyze."
            status = "timeout"
        except Exception as exc:
            logger.exception("AI recommendations failed")
            suggestions = f"AI recommendations unavailable ({type(exc).__name__}); static results are ready."
            status = "error"
        else:
            status = "error" if suggestions.startswith("## AI Error") else "success"
        elapsed_ms = (time.perf_counter() - started) * 1000
        async with self:
            from codementor.services.analysis_service import is_analysis_snapshot_current
            if not is_analysis_snapshot_current(revision, self.analysis_revision, code,
                                                self.code, language, self.language,
                                                filename, self.current_file):
                return
            self.is_ai_recommending = False
            self.ai_recommendation_status = status
            self.ai_recommendation_duration_ms = elapsed_ms
            self.ai_optimizations = suggestions
        if audit_id:
            from codementor.services.audit_store import update_audit_summary
            from codementor.workspace_identity import current_workspace_owner
            await asyncio.to_thread(update_audit_summary, audit_id, owner_id=owner_id, ai_summary=suggestions)

    @rx.event(background=True, supersedes=False)
    async def generate_control_flow(self, revision: int):
        from codementor.workspace_identity import current_workspace_owner
        owner_id = current_workspace_owner()
        async with self:
            if revision != self.analysis_revision:
                return
            code, language, filename = self.analysis_source, self.analysis_language, self.analysis_filename
        try:
            from codementor.services.analysis_service import analyze_control_flow
            result = await asyncio.to_thread(analyze_control_flow, code, language, owner_id=owner_id)
        except asyncio.CancelledError:
            async with self:
                if revision == self.analysis_revision:
                    self.is_generating_cfg = False
                    self.cfg_error = "Control-flow generation was cancelled; run Analyze again."
            raise
        except Exception as exc:
            logger.exception("Control flow generation failed")
            result = {"image": "", "error": f"Control-flow generation failed ({type(exc).__name__}).",
                      "summary": {}, "summary_text": ""}
        async with self:
            from codementor.services.analysis_service import is_analysis_snapshot_current
            if not is_analysis_snapshot_current(revision, self.analysis_revision, code,
                                                self.code, language, self.language,
                                                filename, self.current_file):
                return
            self.cfg_image = result["image"]
            self.cfg_error = result["error"]
            self.cfg_summary = result["summary"]
            self.cfg_summary_text = result["summary_text"]
            self.is_generating_cfg = False

    async def generate_optimization(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.deployment import allow_action, inference_slot, external_ai_allowed
        owner_id = current_workspace_owner()
        if not external_ai_allowed(self.cloud_external_ai_consent):
            self._notify("Enable external AI consent in the workspace notice before requesting hosted optimization.", "info")
            return
        if self.is_generating_optimization:
            return
        if not self.code.strip():
            self._notify("Add code before requesting an optimization.", "error")
            return
        if not allow_action(owner_id, "optimization", limit=6):
            self._notify("Optimization rate limit reached. Wait a minute and retry.", "error")
            return
        self.active_bottom_tab = "optimizations"
        source = self.code
        language = self.language
        filename = self.current_file
        self.optimization_revision += 1
        request_revision = self.optimization_revision
        audit_id = self.optimization_audit_id
        from codementor.services.analysis_service import prepare_optimization_baseline
        (self.optimization_original, self.optimization_baseline_filename,
         self.optimization_baseline_ready) = prepare_optimization_baseline(
            source, self.current_file, self.optimization_original,
            self.optimization_baseline_filename, self.optimization_baseline_ready,
        )
        self.optimization_request_source = source
        self.optimization_filename = filename
        self.optimization_language = language
        self.optimization_code = ""
        self.optimization_summary = ""
        self.optimization_changes = []
        self.optimization_preview_visible = False
        self.optimization_timing_summary = ""
        self.optimization_progress = "Preparing the complete source and static findings..."
        self.is_generating_optimization = True
        started = time.perf_counter()
        yield
        try:
            from codementor.services.gemini_service import generate_optimized_code
            findings = self.error_report + self.style_report + self.security_report + self.complexity_report
            def optimize():
                with inference_slot():
                    return asyncio.run(generate_optimized_code(
                        source, language, findings,
                        filename=filename,
                    ))
            optimization_task = asyncio.create_task(asyncio.to_thread(
                optimize
            ))
            while not optimization_task.done():
                elapsed = time.perf_counter() - started
                self.optimization_progress = (
                    f"Configured model is processing the complete source ({elapsed:.0f}s elapsed). "
                    "Static analysis is already complete."
                    if request_revision == self.optimization_revision else
                    "Source changed during inference; this response will be discarded when it returns."
                )
                await asyncio.sleep(1)
                yield
            result = await optimization_task
            timings = result.get("timings_ms", {})
            self.optimization_timing_summary = " · ".join(
                f"{label}: {timings[key] / 1000:.2f}s"
                for key, label in (
                    ("prompt_preparation_ms", "Prompt/setup"),
                    ("model_load_ms", "Model load"),
                    ("prompt_eval_ms", "Prompt evaluation"),
                    ("generation_ms", "Generation"),
                    ("parse_ms", "Parse"),
                    ("validation_ms", "Validation"),
                ) if isinstance(timings.get(key), (int, float))
            )
            if timings.get("total_ms") is not None:
                self.optimization_timing_summary = (
                    f"Total: {timings['total_ms'] / 1000:.2f}s · "
                    + self.optimization_timing_summary
                )
            usage = result.get("usage", {})
            if usage:
                self.optimization_timing_summary += (
                    f" · tokens: {usage.get('prompt_tokens', '?')} prompt / "
                    f"{usage.get('completion_tokens', '?')} generated"
                )
            if not result.get("ok"):
                self.optimization_summary = result.get("error", "The model did not return a usable optimization.")
                self.optimization_progress = ""
                self._notify("Optimization preview was not created; editor content is unchanged.", "error")
                return
            if (request_revision != self.optimization_revision or self.code != source
                    or self.current_file != filename or self.language != language):
                self.optimization_summary = "Editor source changed while optimizing; the stale response was discarded."
                self.optimization_progress = ""
                return
            self.optimization_code = result["optimized_code"]
            self.optimization_summary = result.get("summary", "")
            self.optimization_changes = result.get("changes", [])
            self.optimization_latency_ms = (time.perf_counter() - started) * 1000
            self.optimization_progress = "Complete source validated; preview is ready."
            from codementor.services.analysis_service import compare_quality
            self.quality_comparison = await asyncio.to_thread(
                compare_quality, source, self.optimization_code, language, owner_id=owner_id
            )
            if audit_id:
                from codementor.services.audit_store import update_audit_summary
                await asyncio.to_thread(
                    update_audit_summary,
                    audit_id,
                    owner_id=owner_id,
                    optimization={"summary": self.optimization_summary,
                                  "changes": self.optimization_changes,
                                  "optimized_code": self.optimization_code,
                                  "quality_comparison": self.quality_comparison,
                                  "model": result.get("model", ""),
                                  "provider": result.get("provider", "")},
                )
            self._notify("Optimization ready. Review the preview before applying it.", "success")
        except Exception as exc:
            logger.exception("Optimization generation failed")
            self.optimization_summary = f"Optimization failed ({type(exc).__name__}); original code is unchanged."
            self.optimization_progress = ""
            self._notify("Optimization failed; the editor content is unchanged.", "error")
        finally:
            if request_revision == self.optimization_revision:
                self.is_generating_optimization = False

    def preview_optimization(self):
        if self.optimization_code:
            self.optimization_preview_visible = True

    def cancel_optimization_preview(self):
        self.optimization_preview_visible = False

    def apply_optimization(self):
        from codementor.services.analysis_service import apply_optimization_code
        applied, source, error = apply_optimization_code(
            self.code, self.optimization_request_source, self.optimization_code,
            confirmed=self.optimization_preview_visible,
            current_filename=self.current_file,
            original_filename=self.optimization_filename,
            current_language=self.language,
            original_language=self.optimization_language,
        )
        if not applied:
            self.optimization_preview_visible = False
            self._notify(error, "error")
            return
        self.optimization_previous_version = self.code
        self.optimization_previous_filename = self.current_file
        self.code = source
        self._sync_current_file_code()
        self.optimization_preview_visible = False
        self._notify("Reviewed optimization applied to the editor.", "success")

    def revert_to_optimization_original(self):
        """Restore the exact baseline captured before the current optimization chain."""
        if (not self.optimization_baseline_ready
                or self.current_file != self.optimization_baseline_filename):
            self._notify("There is no optimization source to revert to.", "error")
            return
        if self.code != self.optimization_original:
            self.optimization_previous_version = self.code
            self.optimization_previous_filename = self.current_file
        self.code = self.optimization_original
        self._sync_current_file_code()
        self.optimization_preview_visible = False
        self._notify("Restored the exact source captured before optimization.", "success")

    def restore_previous_optimization_version(self):
        """Undo the latest editor replacement while retaining the candidate for review."""
        if (not self.optimization_previous_version
                or self.current_file != self.optimization_previous_filename):
            self._notify("There is no previous editor version to restore.", "error")
            return
        self.code, self.optimization_previous_version = (
            self.optimization_previous_version, self.code
        )
        self._sync_current_file_code()
        self.optimization_preview_visible = False
        self._notify("Previous editor version restored.", "success")

    def _sync_current_file_code(self):
        from codementor.services.analysis_service import sync_editor_file
        self._invalidate_pending_analysis()
        self.files = sync_editor_file(self.files, self.current_file, self.code)
        self.editor_revision += 1

    # ─── AI Chat ─────────────────────────────────────────────────────────────

    async def send_chat_message(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.deployment import allow_action, inference_slot, external_ai_allowed
        owner_id = current_workspace_owner()
        msg = self.chat_input.strip()
        if not msg or self.is_asking_ai:
            return
        if not external_ai_allowed(self.cloud_external_ai_consent):
            self._notify("Enable external AI consent in the workspace notice before sending code or questions to hosted AI.", "info")
            return
        if not allow_action(owner_id, "chat", limit=20):
            self.chat_input = ""
            self._notify("Assistant rate limit reached. Wait a minute and retry.", "error")
            return

        self.chat_messages = self.chat_messages + [{
            "role": "user",
            "content": msg,
            "ts": str(int(time.time())),
        }]
        self.chat_input = ""
        self.is_asking_ai = True
        yield

        if self.rag_chat_enabled:
            try:
                from codementor.rag_lab.pipeline import answer as rag_answer
                if not self.rag_session_id:
                    import uuid
                    self.rag_session_id = str(uuid.uuid4())
                def answer_with_slot():
                    with inference_slot():
                        return rag_answer(msg, owner_id=owner_id, session_id=self.rag_session_id,
                                          external_consent=self.cloud_external_ai_consent)
                result = await asyncio.to_thread(answer_with_slot)
                response = result["answer"]
                refs = result.get("citations", [])
                from pathlib import Path
                # The on-disk upload path contains the private workspace key;
                # render only stable source filenames in browser-visible text.
                for reference in refs:
                    response = response.replace(reference, Path(reference).name)
                self.rag_status = (
                    f"Retrieved {len(result.get('retrieved', []))} chunks in {result['latency_ms']} ms."
                    if result.get("retrieved") else "No sufficiently relevant source found; returned grounded refusal."
                )
                if refs:
                    response += "\n\nSources:\n" + "\n".join(f"- {Path(p).name}" for p in refs)
            except Exception as rag_error:
                logger.exception("RAG request failed")
                from codementor.deployment import reflex_cloud_mode
                if reflex_cloud_mode():
                    from codementor.rag_lab.cloud_pipeline import CloudRAGError
                    if isinstance(rag_error, CloudRAGError):
                        response = str(rag_error)
                        self.rag_status = "Hosted RAG request could not complete."
                    else:
                        response = "The hosted knowledge assistant could not complete this request. Retry later or check the app status."
                        self.rag_status = "Hosted RAG request failed."
                else:
                    response = "The knowledge assistant could not complete this request. Check that Ollama is running and that documents are indexed, then try again."
                    self.rag_status = "RAG request failed; check Ollama and the local index."
                self._notify(f"RAG request failed ({type(rag_error).__name__}).", "error")
            self.chat_messages = self.chat_messages + [{
                "role": "assistant", "content": response, "ts": str(int(time.time())),
            }]
            self.is_asking_ai = False
            return

        try:
            from codementor.services.gemini_service import chat_with_ai

            # Retrieve relevant repo context if a repository has been scanned.
            rag_context = ""
            if self.current_repo_id:
                from codementor.services.rag_service import retrieve_context
                rag_context = await asyncio.to_thread(
                    retrieve_context, self.current_repo_id, msg, top_k=3, owner_id=owner_id
                )
            def chat_with_slot():
                with inference_slot():
                    return asyncio.run(chat_with_ai(
                        messages=self.chat_messages[:-1],
                        user_message=msg,
                        code=self.code,
                        beginner_mode=self.explain_to_beginner,
                        language=self.language,
                        rag_context=rag_context,
                    ))
            response = await asyncio.to_thread(chat_with_slot)
        except Exception as exc:
            logger.exception("Assistant chat request failed")
            response = f"The assistant request failed ({type(exc).__name__}). Check the selected AI provider and try again."
            self._notify("Assistant request failed. Check AI settings and logs.", "error")

        self.chat_messages = self.chat_messages + [{
            "role": "assistant",
            "content": response,
            "ts": str(int(time.time())),
        }]
        self.is_asking_ai = False

    async def send_chat_on_enter(self, key: str):
        if key == "Enter":
            yield State.send_chat_message

    # ─── History / persistence ───────────────────────────────────────────────

    async def save_snippet(self):
        from codementor.services.db_service import save_snippet
        from codementor.workspace_identity import current_workspace_owner

        result = save_snippet({
            "title": self.current_file,
            "code": self.code,
            "language": self.language,
            "style_score": self.style_score,
            "error_count": len(self.error_report),
            "style_issue_count": len(self.style_report),
        }, owner_id=current_workspace_owner())

        if result:
            self._notify("Snippet saved!", "success")
            yield State.load_history
        else:
            self._notify("Failed to save snippet.", "error")

    async def load_history(self):
        from codementor.services.db_service import get_snippets
        from codementor.services.audit_store import list_audit_summaries
        from codementor.services.history_service import normalize_snippets, normalize_audit_summaries
        from codementor.workspace_identity import current_workspace_owner
        from codementor.services.audit_store import get_history_enabled
        try:
            owner_id = current_workspace_owner()
        except Exception:
            logger.info("History load deferred because workspace initialization is incomplete")
            self.history_load_error = (
                "Your private workspace is still initializing. Use Retry above or reload this page."
            )
            self.is_loading_history = False
            self.workspace_initialized = False
            self.workspace_initialization_error = self.history_load_error
            self._notify(self.history_load_error, "error")
            return
        self.save_audit_history = await asyncio.to_thread(get_history_enabled, owner_id)

        if self.is_loading_history:
            return
        self.is_loading_history = True
        self.history_load_error = ""
        yield
        errors = []
        try:
            self.history = normalize_snippets(await asyncio.to_thread(get_snippets, owner_id=owner_id))
        except Exception as exc:
            logger.exception("Could not load saved snippets")
            self.history = []
            errors.append(f"Saved snippets unavailable ({type(exc).__name__})")
        try:
            self.audit_history = normalize_audit_summaries(
                await asyncio.to_thread(list_audit_summaries, owner_id=owner_id, limit=100, raise_errors=True)
            )
        except Exception as exc:
            logger.exception("Could not load code audit history")
            self.audit_history = []
            errors.append(f"Code audits unavailable ({type(exc).__name__})")
        if errors:
            self.history_load_error = ". ".join(errors) + ". Check database access and refresh."
        self.is_loading_history = False

    async def delete_snippet(self, snippet_id: int):
        from codementor.services.db_service import delete_snippet
        from codementor.workspace_identity import current_workspace_owner

        delete_snippet(snippet_id, owner_id=current_workspace_owner())
        yield State.load_history

    def inspect_audit(self, audit_id: str):
        from codementor.services.audit_store import get_audit
        from codementor.services.history_service import normalize_audit_detail
        from codementor.workspace_identity import current_workspace_owner
        audit = get_audit(audit_id, owner_id=current_workspace_owner())
        if audit is None:
            self._notify("That audit could not be loaded.", "error")
            return
        self.selected_audit = normalize_audit_detail(audit)

    def close_audit_inspection(self):
        self.selected_audit = {}

    @rx.var
    def selected_audit_has_optimization(self) -> bool:
        return bool(self.selected_audit.get("optimization", {}).get("optimized_code"))

    @rx.var
    def selected_audit_optimization_summary(self) -> str:
        return str(self.selected_audit.get("optimization", {}).get("summary", ""))

    @rx.var
    def selected_audit_optimization_quality_display(self) -> str:
        return str(self.selected_audit.get("optimization_quality_display", "Not available"))

    @rx.var
    def selected_audit_optimized_code(self) -> str:
        return str(self.selected_audit.get("optimization", {}).get("optimized_code", ""))

    def request_delete_audit(self, audit_id: str):
        self.audit_delete_pending_id = audit_id

    def cancel_delete_audit(self):
        self.audit_delete_pending_id = ""

    async def confirm_delete_audit(self, audit_id: str):
        from codementor.services.audit_store import delete_audit
        from codementor.workspace_identity import current_workspace_owner
        if self.audit_delete_pending_id != audit_id:
            self._notify("Confirm the selected audit deletion first.", "error")
            return
        if delete_audit(audit_id, owner_id=current_workspace_owner()):
            self.audit_delete_pending_id = ""
            if self.selected_audit.get("audit_id") == audit_id:
                self.selected_audit = {}
            self._notify("Audit deleted.", "success")
            yield State.load_history
        else:
            self._notify("Audit could not be deleted.", "error")

    async def set_audit_history_enabled(self, enabled: bool):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.services.audit_store import set_history_enabled
        owner_id = current_workspace_owner()
        await asyncio.to_thread(set_history_enabled, owner_id, bool(enabled))
        self.save_audit_history = bool(enabled)
        self._notify("Future code audit saving enabled." if enabled else
                     "Future code audit saving disabled. Existing history is retained.", "success")

    async def load_privacy_settings(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.services.audit_store import get_history_enabled
        try:
            owner_id = current_workspace_owner()
        except Exception:
            logger.info("Privacy settings load deferred because workspace initialization is incomplete")
            self.workspace_initialized = False
            self.workspace_initialization_error = (
                "Your private workspace is still initializing. Use Retry above or reload this page."
            )
            self._notify(self.workspace_initialization_error, "error")
            return
        self.save_audit_history = await asyncio.to_thread(get_history_enabled, owner_id)

    async def export_my_audit_history(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.services.audit_store import export_owner_audits
        records = await asyncio.to_thread(export_owner_audits, current_workspace_owner())
        payload = json.dumps(records, ensure_ascii=False, indent=2, default=str)
        return rx.download(data=payload, filename="devmentor-my-audit-history.json",
                           mime_type="application/json")

    async def clear_my_audit_history(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.services.audit_store import clear_owner_audits
        count = await asyncio.to_thread(clear_owner_audits, current_workspace_owner())
        self.selected_audit = {}
        self.audit_delete_pending_id = ""
        self._notify(f"Deleted {count} audits from this workspace.", "success")
        yield State.load_history

    async def clear_my_documents(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.rag_lab.pipeline import clear_owner_documents
        count = await asyncio.to_thread(clear_owner_documents, current_workspace_owner())
        self.rag_status = f"Removed {count} private document chunks. Shared sample documents remain available."
        self._notify("Private uploaded documents cleared.", "success")

    async def reset_private_workspace(self):
        from codementor.workspace_identity import current_workspace_owner
        from codementor.services.audit_store import clear_owner_audits, set_history_enabled
        from codementor.services.db_service import clear_owner_records
        from codementor.rag_lab.pipeline import clear_owner_documents
        from codementor.services.rag_service import clear_owner_repos
        from codementor.services.analysis_service import clear_owner_analysis_cache
        owner_id = current_workspace_owner()
        audits = await asyncio.to_thread(clear_owner_audits, owner_id)
        records = await asyncio.to_thread(clear_owner_records, owner_id=owner_id)
        documents = await asyncio.to_thread(clear_owner_documents, owner_id)
        await asyncio.to_thread(clear_owner_repos, owner_id=owner_id)
        await asyncio.to_thread(clear_owner_analysis_cache, owner_id)
        await asyncio.to_thread(set_history_enabled, owner_id, True)
        self.chat_messages = []
        self.chat_input = ""
        self.current_repo_id = ""
        self.repo_scan_results = []
        self.repo_scan_gemini_output = ""
        self.repo_scan_progress = ""
        self.repo_scan_root = ""
        self.repo_name_display = ""
        self.files = [{"name": "example.py", "code": SAMPLE_CODE}]
        self.current_file, self.code, self.language = "example.py", SAMPLE_CODE, "python"
        self.analysis_revision += 1
        self.optimization_revision += 1
        self.analysis_source = ""
        self.error_report = []
        self.style_report = []
        self.security_report = []
        self.complexity_report = []
        self.optimization_changes = []
        self.selected_audit = {}
        self.history = []
        self.audit_history = []
        self.save_audit_history = True
        self.rag_chat_enabled = False
        self.rag_session_id = ""
        self.rag_status = ""
        self.github_token = ""
        self.github_token_input = ""
        self.github_token_saved = False
        self.gemini_api_key_input = ""
        self.api_key_saved = bool(os.environ.get("OPENAI_API_KEY", "") or os.environ.get("GEMINI_API_KEY", ""))
        self.optimization_code = ""
        self.optimization_original = ""
        self.optimization_audit_id = ""
        self._notify(f"Private workspace reset: {audits} audits, {records['snippets']} snippets, {documents} document chunks removed.", "success")
        yield State.load_history

    def load_audit_into_editor(self):
        audit = self.selected_audit
        if not audit:
            return
        self._invalidate_pending_analysis()
        self.code = audit.get("code_snapshot", "")
        self.language = audit.get("language", "python")
        self.current_file = audit.get("filename", "audit.py")
        if any(item["name"] == self.current_file for item in self.files):
            self.files = [{"name": item["name"],
                           "code": self.code if item["name"] == self.current_file else item["code"]}
                          for item in self.files]
        else:
            self.files = self.files + [{"name": self.current_file, "code": self.code}]
        self._notify("Audit snapshot loaded into the editor.", "success")

    def load_snippet_into_editor(self, code: str, language: str, title: str):
        self._invalidate_pending_analysis()
        self.code = code
        self.language = language
        self.current_file = title
        self._notify(f"Loaded '{title}' into editor!", "success")

    # ─── Settings ────────────────────────────────────────────────────────────

    def save_api_key(self):
        from codementor.deployment import reflex_cloud_mode
        if reflex_cloud_mode():
            self.gemini_api_key_input = ""
            self._notify("Provider keys can only be configured by the app owner in Reflex Cloud Secrets.", "error")
            return
        key = self.gemini_api_key_input.strip()
        if key:
            # Auto-detect key type
            if key.startswith("sk-"):
                os.environ["OPENAI_API_KEY"] = key
            else:
                os.environ["GEMINI_API_KEY"] = key
            self.api_key_saved = True
            self._notify("API key saved for this session!", "success")
        else:
            self._notify("Please enter a valid API key.", "error")

    def save_github_token(self):
        token = self.github_token_input.strip()
        if token:
            self.github_token = token
            self.github_token_saved = True
            self._notify("GitHub token saved for this session!", "success")
        else:
            self._notify("Please enter a valid GitHub token.", "error")

    # ─── GitHub import ───────────────────────────────────────────────────────

    async def import_from_github(self):
        """Main handler: single file import OR trigger repo scan."""
        from codementor.services.github_service import parse_github_url, fetch_single_file

        if self.github_is_fetching:
            return
        url = self.github_url_input.strip()
        if not url:
            self.github_fetch_error = "Please enter a GitHub URL."
            return

        self.github_is_fetching = True
        self.github_fetch_error = ""
        yield

        parsed = parse_github_url(url)

        if parsed["type"] == "unknown":
            self.github_fetch_error = (
                "Cannot parse URL. Supported formats:\n"
                "• https://github.com/owner/repo\n"
                "• https://github.com/owner/repo/blob/main/file.py\n"
                "• https://raw.githubusercontent.com/owner/repo/main/file.py"
            )
            self.github_is_fetching = False
            return

        if parsed["type"] == "single_file":
            result = await asyncio.to_thread(
                fetch_single_file,
                parsed["owner"], parsed["repo"],
                parsed["branch"], parsed["path"],
                token=self.github_token or None,
            )
            if result["ok"]:
                fname = parsed["filename"]
                self._invalidate_pending_analysis()
                self.code = result["content"]
                self.current_file = fname
                existing_names = [f["name"] for f in self.files]
                if fname not in existing_names:
                    self.files = self.files + [{"name": fname, "code": result["content"]}]
                self.github_import_open = False
                self.github_is_fetching = False
                self._notify(f"'{fname}' imported from GitHub!", "success")
            else:
                self.github_fetch_error = result.get("error", "Failed to fetch file.")
                self.github_is_fetching = False
            return

        # Repo scan
        self.github_is_fetching = False
        self.github_import_open = False
        yield State.start_repo_scan

    async def start_repo_scan(self):
        """
        Full repo analysis:
        1. Fetch file tree
        2. Run AST + linting on every Python file (no API cost)
        3. Triage: flag files with complexity > 10, errors > 0, or style < 70
        4. Send top-5 flagged files to Gemini only
        """
        from codementor.services.github_service import (
            parse_github_url, fetch_repo_tree,
            fetch_file_content, triage_files,
        )
        from codementor.services.ast_analyzer import analyze_ast
        from codementor.services.linter_service import (
            check_errors, check_style, check_security, check_complexity,
        )
        from codementor.services.project_scanner import suspicious_code_checks
        from codementor.services.gemini_service import get_optimization_suggestions

        if self.is_repo_scanning:
            return
        parsed = parse_github_url(self.github_url_input.strip())
        owner = parsed.get("owner", "")
        repo = parsed.get("repo", "")
        branch = parsed.get("branch", "main")

        self.is_repo_scanning = True
        self.repo_scan_root = ""
        self.repo_scan_results = []
        self.repo_scan_gemini_output = ""
        self.notification = ""
        self.notification_type = "info"
        self.active_bottom_tab = "repo_scan"
        self.repo_name_display = f"{owner}/{repo}"
        self.repo_scan_progress = f"Fetching file tree for {owner}/{repo}..."
        yield

        # Step 1: Get file tree
        tree_result = await asyncio.to_thread(
            fetch_repo_tree, owner, repo, branch, token=self.github_token or None
        )
        if not tree_result["ok"]:
            self.repo_scan_progress = ""
            self.is_repo_scanning = False
            self._notify(tree_result.get("error", "Failed to fetch repo"), "error")
            return

        files = tree_result["files"]
        resolved_branch = tree_result["branch"]
        truncated = tree_result.get("truncated", False)
        total = len(files)

        if total == 0:
            self.repo_scan_progress = ""
            self.is_repo_scanning = False
            self._notify("No Python files found in this repository.", "info")
            return

        self.repo_scan_progress = f"Found {total} Python files. Analyzing..."
        yield

        # Step 2: Fetch + analyze each file
        file_analyses = []
        for i, file_meta in enumerate(files):
            path = file_meta["path"]
            self.repo_scan_progress = f"Analyzing {i + 1}/{total}: {path}"
            yield

            fetched = await asyncio.to_thread(
                fetch_file_content, owner, repo, resolved_branch, path,
                token=self.github_token or None,
            )
            if fetched.get("content") is None:
                file_analyses.append({
                    "path": path,
                    "filename": file_meta["filename"],
                    "content": "",
                    "ast_info": {},
                    "errors": [],
                    "style_issues": [],
                    "issues": [],
                    "issue_preview": "",
                    "style_score": 100,
                    "fetch_error": fetched.get("error", "fetch failed"),
                    "flagged": False,
                    "priority_score": 0,
                    "complexity": 0,
                    "error_count": 0,
                })
                continue

            content = fetched["content"]
            ast_info = analyze_ast(content)
            errors = check_errors(content)
            style_result = check_style(content)
            style_issues = style_result["issues"]
            security_issues = check_security(content) + suspicious_code_checks(content)
            complexity_issues = check_complexity(content)
            all_issues = errors + style_issues + security_issues + complexity_issues
            all_issues = [
                {**item, "recommendation": item.get("recommendation")
                 or f"Review and correct this finding at line {item.get('line', 0)}."}
                for item in all_issues
            ]
            issue_preview = "\n".join(
                f"L{item.get('line', 0)} {item.get('severity', 'info').upper()}: {item.get('message', '')}"
                for item in all_issues[:8]
            )

            file_analyses.append({
                "path": path,
                "filename": file_meta["filename"],
                "content": content,
                "ast_info": ast_info,
                "errors": all_issues,
                "style_issues": style_issues,
                "issues": all_issues,
                "issue_preview": issue_preview,
                "style_score": style_result["score"],
                "fetch_error": "",
            })

        # Step 3: Triage
        triage = triage_files(file_analyses, max_gemini=5)
        from codementor.deployment import external_ai_allowed
        cloud_ai_consent = external_ai_allowed(self.cloud_external_ai_consent)
        ai_targets = triage["gemini_targets"] if cloud_ai_consent else []
        flagged_count = len(triage["flagged"])
        clean_count = len(triage["clean"])

        # Build display results (no content, no ast_info — keep state small)
        display_results = []
        for item in file_analyses:
            triaged = next(
                (t for t in triage["flagged"] + triage["clean"]
                 if t["path"] == item["path"]), item
            )
            display_results.append({
                "path": item["path"],
                "filename": item["filename"],
                "complexity": triaged.get("complexity", 0),
                "error_count": triaged.get("error_count", 0),
                "style_score": triaged.get("style_score", 100),
                "flagged": triaged.get("flagged", False),
                "priority_score": triaged.get("priority_score", 0),
                "fetch_error": item.get("fetch_error", ""),
                "issue_preview": item.get("issue_preview", ""),
                "issues": [
                    {**issue,
                     "recommendation": issue.get("recommendation")
                     or f"Review the finding and correct the code at line {issue.get('line', 0)}."}
                    for issue in item.get("issues", item.get("errors", []) + item.get("style_issues", []))
                ],
                # pre-computed display fields
                "score_color": (
                    "green" if triaged.get("style_score", 100) >= 80
                    else ("yellow" if triaged.get("style_score", 100) >= 50 else "red")
                ),
                "complexity_color": (
                    "red" if triaged.get("complexity", 0) > 10
                    else ("yellow" if triaged.get("complexity", 0) > 5 else "green")
                ),
                "error_color": "red" if triaged.get("error_count", 0) > 0 else "green",
                "status_label": "FLAGGED" if triaged.get("flagged") else "CLEAN",
                "status_color": "red" if triaged.get("flagged") else "green",
            })

        # Sort: flagged first, then by priority
        display_results.sort(key=lambda x: (not x["flagged"], -x["priority_score"]))
        self.repo_scan_results = display_results

        # ── Populate the sidebar with all fetched files ────────────────────
        repo_files = [
            {"name": item["filename"], "code": item["content"]}
            for item in file_analyses
            if item.get("content")
        ]
        if repo_files:
            self.files = repo_files
            # Auto-open the first flagged file (or first file if none flagged)
            first = next(
                (item for item in file_analyses
                 if item.get("content") and (item.get("errors") or item.get("style_score", 100) < 70)),
                next((item for item in file_analyses if item.get("content")), None),
            )
            if first:
                self._invalidate_pending_analysis()
                self.current_file = first["filename"]
                self.code = first["content"]
                # Detect language from extension
                ext = first["filename"].rsplit(".", 1)[-1].lower() if "." in first["filename"] else ""
                self.language = {
                    "py": "python", "js": "javascript", "ts": "typescript",
                    "jsx": "javascript", "tsx": "typescript", "java": "java",
                    "cpp": "cpp", "c": "c", "go": "go", "rs": "rust",
                    "rb": "ruby", "php": "php", "cs": "csharp", "swift": "swift",
                }.get(ext, "python")

        self.repo_scan_progress = (
            f"Static analysis done — {flagged_count} flagged, {clean_count} clean."
            + (" (Repo truncated at 200 files)" if truncated else "")
            + (f"\n\nSending {len(ai_targets)} flagged files to AI..."
               if cloud_ai_consent else
               "\n\nAI suggestions were skipped because external AI consent is disabled.")
        )
        yield

        # Step 4: Gemini on flagged files only
        gemini_parts = []
        for idx, target in enumerate(ai_targets):
            self.repo_scan_progress = (
                f"Getting AI analysis for flagged file {idx + 1}/{len(triage['gemini_targets'])}: "
                f"{target['filename']}..."
            )
            yield

            suggestions = await asyncio.to_thread(
                lambda: asyncio.run(get_optimization_suggestions(
                    target["content"][:4000],
                    target["errors"][:10],
                    [],  # style_issues passed separately to save tokens
                    target["ast_info"],
                ))
            )
            gemini_parts.append(
                f"## 📄 `{target['path']}`\n"
                f"> Complexity: {target['complexity']} | "
                f"Errors: {target['error_count']} | "
                f"Style: {target['style_score']}/100\n\n"
                f"{suggestions}\n\n---\n"
            )

        self.repo_scan_gemini_output = "\n".join(gemini_parts) if gemini_parts else ""
        self.repo_scan_progress = (
            f"✅ Repo scan complete — {total} files analyzed, "
            f"{flagged_count} flagged, "
            f"{len(ai_targets)} AI-reviewed."
        )
        self.is_repo_scanning = False
        self._notify(
            f"Repo scan done: {flagged_count}/{total} files flagged for review.",
            "success" if flagged_count == 0 else "info",
        )

    async def start_local_repo_scan(self):
        """Run read-only static analysis over a selected local folder."""
        from pathlib import Path
        from codementor.deployment import public_mode
        if public_mode():
            self.repo_scan_progress = "Local filesystem scanning is disabled on the public deployment. Import a repository through GitHub instead."
            self.repo_scan_root = ""
            self._notify(self.repo_scan_progress, "info")
            return
        if self.is_repo_scanning:
            return
        root = self.repo_directory_input.strip()
        if not root:
            self._notify("Enter a project directory path to scan.", "error")
            return
        self.is_repo_scanning = True
        self.active_bottom_tab = "repo_scan"
        self.repo_scan_results = []
        self.repo_scan_gemini_output = ""
        self.repo_scan_progress = "Scanning source files without executing them..."
        self.repo_scan_root = ""
        yield
        try:
            from codementor.services.project_scanner import scan_project_directory
            result = await asyncio.to_thread(scan_project_directory, root)
            rows = []
            for item in result["files"]:
                severity = item.get("severity_breakdown", {})
                issues = item.get("issues", [])
                rows.append({
                    **item,
                    "status_label": "FLAGGED" if item.get("flagged") else "CLEAN",
                    "status_color": "red" if item.get("flagged") else "green",
                    "score_color": "green" if item.get("style_score", 0) >= 80 else ("yellow" if item.get("style_score", 0) >= 50 else "red"),
                    "complexity_color": "red" if item.get("complexity", 0) > 10 else ("yellow" if item.get("complexity", 0) > 5 else "green"),
                    "error_color": "red" if severity.get("error", 0) else "green",
                    "issue_preview": " · ".join(
                        f"L{finding.get('line', 0)} {finding.get('severity', 'info').upper()}: {finding.get('message', '')} — {finding.get('recommendation', '')}"
                        for finding in issues[:8]
                    ) or "No static findings.",
                })
            self.repo_scan_root = result["root"]
            self.repo_name_display = Path(result["root"]).name or result["root"]
            self.repo_scan_results = rows
            summary = result["summary"]
            self.repo_scan_progress = (
                f"Scanned {summary['files_scanned']} files; {summary['files_flagged']} flagged; "
                f"{summary['files_with_errors']} with errors."
                + (" File limit reached; remaining files were skipped." if result["truncated"] else "")
                + (f" Skipped {result['skipped_oversize']} oversized files." if result["skipped_oversize"] else "")
            )
            self.is_repo_scanning = False
            self._notify(self.repo_scan_progress, "success" if not summary["files_flagged"] else "info")
        except Exception as exc:
            logger.exception("Local project scan failed")
            self.is_repo_scanning = False
            self.repo_scan_root = ""
            self.repo_scan_progress = f"Scan failed ({type(exc).__name__}). Check the directory and permissions."
            self._notify(self.repo_scan_progress, "error")

    def load_repo_file_into_editor(self, path: str):
        """Load a repo scan file into the editor — find it in self.files by filename."""
        # Find the matching scan result to get the filename
        target_filename = None
        for item in self.repo_scan_results:
            if item["path"] == path:
                target_filename = item["filename"]
                break

        if not target_filename:
            return

        if self.repo_scan_root:
            from pathlib import Path
            root = Path(self.repo_scan_root).resolve()
            candidate = (root / path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                try:
                    content = candidate.read_text(encoding="utf-8")
                except (OSError, UnicodeError) as exc:
                    self._notify(f"Could not read selected file ({type(exc).__name__}).", "error")
                    return
                self._invalidate_pending_analysis()
                self.current_file = target_filename
                self.code = content
                self.language = next((item.get("language", "python") for item in self.repo_scan_results if item.get("path") == path), "python")
                if any(item["name"] == target_filename for item in self.files):
                    self.files = [{"name": item["name"], "code": content if item["name"] == target_filename else item["code"]} for item in self.files]
                else:
                    self.files = self.files + [{"name": target_filename, "code": content}]
                self._notify(f"'{target_filename}' opened from the local scan.", "success")
                return

        # Find the actual code in self.files (populated during scan)
        for f in self.files:
            if f["name"] == target_filename:
                self._invalidate_pending_analysis()
                self.current_file = target_filename
                self.code = f["code"]
                # Detect language from extension
                ext = target_filename.rsplit(".", 1)[-1].lower() if "." in target_filename else ""
                self.language = {
                    "py": "python", "js": "javascript", "ts": "typescript",
                    "jsx": "javascript", "tsx": "typescript", "java": "java",
                    "cpp": "cpp", "c": "c", "go": "go", "rs": "rust",
                    "rb": "ruby", "php": "php", "cs": "csharp", "swift": "swift",
                }.get(ext, "python")
                self._notify(
                    f"'{target_filename}' opened — click 🔍 Analyze to run full analysis.",
                    "success",
                )
                return

        # File wasn't fetched (e.g., fetch error during scan)
        self._notify(f"Could not load '{target_filename}' — it may have failed to fetch.", "error")

    # ─── Internal helpers ────────────────────────────────────────────────────

    def _notify(self, message: str, ntype: str = "info"):
        self.notification = message
        self.notification_type = ntype
