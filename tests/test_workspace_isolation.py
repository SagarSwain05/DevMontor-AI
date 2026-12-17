"""Regression coverage for anonymous workspace identity and owner predicates."""
from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
import re
import hashlib
import json
from types import SimpleNamespace
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from codementor.workspace_identity import (
    COOKIE_NAME, WorkspaceIdentityMiddleware, bind_workspace_session,
    current_workspace_owner, sign_identity, verify_identity,
    WorkspaceIdentityError,
)
from codementor.services.audit_store import (
    clear_owner_audits, delete_audit, export_owner_audits, get_audit,
    get_history_enabled, list_audits, save_audit, set_history_enabled,
    update_audit_summary,
)


class WorkspaceIdentityTests(unittest.TestCase):
    def test_signature_validation_expiry_and_tampering(self):
        secret = b"isolated-test-signing-key-0123456789"
        token = sign_identity("a" * 32, 2000, secret=secret)
        self.assertEqual(verify_identity(token, now=1000, secret=secret), "a" * 32)
        self.assertIsNone(verify_identity(token, now=2000, secret=secret))
        self.assertIsNone(verify_identity(token + "x", now=1000, secret=secret))
        self.assertIsNone(verify_identity("b" * 32 + ".2000.invalid", now=1000, secret=secret))
        from codementor.workspace_identity import _secure_cookie
        with patch.dict(os.environ, {"REFLEX_ENV": "production"}):
            self.assertTrue(_secure_cookie({"scheme": "http"}))

    def test_cookie_identity_persists_and_profiles_are_separate(self):
        async def exercise():
            async def endpoint(scope, receive, send):
                scope["state"]["seen_owner"] = True
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"ok"})

            async def request(cookie=None):
                sent = []
                headers = [(b"cookie", cookie.encode())] if cookie else []
                scope = {"type": "http", "scheme": "http", "headers": headers, "state": {}}
                async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
                async def send(message): sent.append(message)
                # Constructing a new wrapper models a process restart; the
                # signed cookie remains verifiable with the same secret.
                await WorkspaceIdentityMiddleware(endpoint)(scope, receive, send)
                set_cookie = [v.decode() for m in sent for k, v in m.get("headers", []) if k.lower() == b"set-cookie"]
                return scope["state"]["workspace_owner_id"], set_cookie

            first, cookie_lines = await request()
            self.assertEqual(len(cookie_lines), 1)
            self.assertIn("HttpOnly", cookie_lines[0])
            self.assertIn("SameSite=Lax", cookie_lines[0])
            self.assertNotIn("Secure", cookie_lines[0])
            token_cookie = cookie_lines[0].split(";", 1)[0]
            again, no_new_cookie = await request(token_cookie)
            second, _ = await request()
            self.assertEqual(first, again)
            self.assertNotEqual(first, second)
            self.assertFalse(no_new_cookie)

        with patch.dict(os.environ, {"REFLEX_SECRET_KEY": "test-only-secret-key-value-0123456789"}):
            asyncio.run(exercise())

    def test_https_cookie_is_secure_and_tampered_cookie_is_replaced(self):
        async def endpoint(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        async def run():
            captured = []
            async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
            async def send(message): captured.append(message)
            await WorkspaceIdentityMiddleware(endpoint)(
                {"type": "http", "scheme": "https", "headers": [(b"cookie", f"{COOKIE_NAME}=tampered".encode())], "state": {}},
                receive, send,
            )
            return [v.decode() for m in captured for k,v in m.get("headers", []) if k.lower() == b"set-cookie"]

        with patch.dict(os.environ, {"REFLEX_SECRET_KEY": "test-only-secret-key-value-0123456789"}):
            cookie = asyncio.run(run())[0]
        self.assertIn("Secure", cookie)
        self.assertNotIn("tampered", cookie)

    def test_reflex_websocket_handshake_receives_identity_cookie(self):
        async def endpoint(scope, receive, send):
            await send({"type": "websocket.accept", "headers": []})
        async def run():
            captured = []
            async def receive(): return {"type": "websocket.connect"}
            async def send(message): captured.append(message)
            await WorkspaceIdentityMiddleware(endpoint)(
                {"type": "websocket", "scheme": "http", "headers": [], "state": {}},
                receive, send,
            )
            return captured
        with patch.dict(os.environ, {"REFLEX_SECRET_KEY": "test-only-secret-key-value-0123456789"}):
            messages = asyncio.run(run())
        cookie_headers = [value for item in messages for key, value in item.get("headers", [])
                          if key.lower() == b"set-cookie"]
        self.assertEqual(len(cookie_headers), 1)
        self.assertIn(b"HttpOnly", cookie_headers[0])

    def test_verified_reflex_event_context_resolves_owner_after_asgi_task_ends(self):
        """Reproduce the reported failure: State runs outside middleware ContextVar."""
        from reflex_base.event.context import EventContext

        async def bind_over_websocket(session_id, cookie=None):
            sent = []
            headers = [(b"cookie", cookie.encode())] if cookie else []
            session = SimpleNamespace(id=session_id)

            async def endpoint(scope, receive, send):
                await send({"type": "websocket.accept", "headers": []})

            async def receive():
                return {"type": "websocket.connect"}

            async def send(message):
                sent.append(message)

            await WorkspaceIdentityMiddleware(endpoint)(
                {"type": "websocket", "scheme": "http", "headers": headers,
                 "state": {}, "reflex.session": session}, receive, send,
            )
            owner = next(value.decode().split("=", 1)[1].split(";", 1)[0]
                         for item in sent for key, value in item.get("headers", [])
                         if key.lower() == b"set-cookie")
            return owner

        with tempfile.TemporaryDirectory(prefix="devmentor-session-binding-") as temp, \
             patch.dict(os.environ, {
                 "REFLEX_SECRET_KEY": "test-only-secret-key-value-0123456789",
                 "DEVMENTOR_WORKSPACE_IDENTITY_DB": str(Path(temp) / "identity.sqlite3"),
             }), patch("reflex_base.event.context.EventContext.get") as get_context:
            session_id = "c" * 64
            owner_cookie = asyncio.run(bind_over_websocket(session_id))
            owner = verify_identity(owner_cookie, secret=b"test-only-secret-key-value-0123456789")
            # The request ContextVar is gone, while Reflex provides the signed
            # SessionToken on the independent event-processing context.
            get_context.return_value = SimpleNamespace(session_token=SimpleNamespace(id=session_id))
            self.assertEqual(current_workspace_owner(), owner)
            self.assertEqual(bind_workspace_session(session_id, "d" * 32), owner)

    def test_session_binding_survives_restart_and_recovers_invalid_cookie(self):
        async def handshake(session_id, cookie=None):
            sent = []
            headers = [(b"cookie", cookie.encode())] if cookie else []
            async def app(scope, receive, send):
                await send({"type": "websocket.accept", "headers": []})
            async def receive(): return {"type": "websocket.connect"}
            async def send(message): sent.append(message)
            await WorkspaceIdentityMiddleware(app)(
                {"type": "websocket", "scheme": "http", "headers": headers,
                 "state": {}, "reflex.session": SimpleNamespace(id=session_id)}, receive, send,
            )
            return [v.decode().split("=", 1)[1].split(";", 1)[0]
                    for m in sent for k, v in m.get("headers", []) if k.lower() == b"set-cookie"]

        with tempfile.TemporaryDirectory(prefix="devmentor-session-restart-") as temp, \
             patch.dict(os.environ, {
                 "REFLEX_SECRET_KEY": "test-only-secret-key-value-0123456789",
                 "DEVMENTOR_WORKSPACE_IDENTITY_DB": str(Path(temp) / "identity.sqlite3"),
             }):
            session_id = "e" * 64
            first_cookie = asyncio.run(handshake(session_id))[0]
            first_owner = verify_identity(first_cookie, secret=b"test-only-secret-key-value-0123456789")
            # A new middleware instance models backend restart; the stable
            # Reflex session binding repairs a missing/tampered workspace cookie.
            repaired = asyncio.run(handshake(session_id, f"{COOKIE_NAME}=tampered"))
            self.assertEqual(len(repaired), 1)
            self.assertEqual(verify_identity(repaired[0], secret=b"test-only-secret-key-value-0123456789"), first_owner)

    def test_independent_verified_reflex_sessions_get_distinct_owners(self):
        with tempfile.TemporaryDirectory(prefix="devmentor-session-isolation-") as temp, \
             patch.dict(os.environ, {
                 "DEVMENTOR_WORKSPACE_IDENTITY_DB": str(Path(temp) / "identity.sqlite3"),
             }):
            owner_a = bind_workspace_session("1" * 64, "a" * 32)
            owner_b = bind_workspace_session("2" * 64, "b" * 32)
            self.assertEqual(owner_a, "a" * 32)
            self.assertEqual(owner_b, "b" * 32)
            self.assertNotEqual(owner_a, owner_b)

    def test_owner_resolution_fails_closed_without_reflex_event_session(self):
        from reflex_base.event.context import EventContext
        with patch("reflex_base.event.context.EventContext.get", side_effect=LookupError):
            with self.assertRaises(WorkspaceIdentityError):
                current_workspace_owner()

    def test_reflex_session_exchange_binds_browser_cookie_to_socket_session(self):
        from reflex_base.session import SessionTokenManager
        from codementor.workspace_identity import lookup_workspace_session

        async def exercise(session_id_token):
            messages = [{"type": "http.request",
                         "body": json.dumps({"session_token": session_id_token}).encode(),
                         "more_body": False}]
            sent = []
            async def receive(): return messages.pop(0) if messages else {"type": "http.disconnect"}
            async def endpoint(scope, recv, send):
                request = await recv()
                assert request.get("body", b"")
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"ok"})
            async def send(message): sent.append(message)
            scope = {"type": "http", "method": "POST", "path": "/_reflex/session",
                     "scheme": "http", "headers": [(b"content-type", b"application/json")],
                     "state": {}, "reflex.session": None}
            await WorkspaceIdentityMiddleware(endpoint)(scope, receive, send)
            cookies = [value.decode() for item in sent for key, value in item.get("headers", [])
                       if key.lower() == b"set-cookie" and value.startswith(b"devmentor_workspace=")]
            return scope, cookies

        with tempfile.TemporaryDirectory(prefix="devmentor-reflex-exchange-") as temp, \
             patch.dict(os.environ, {
                 "REFLEX_SECRET_KEY": "test-only-secret-key-value-0123456789",
                 "DEVMENTOR_WORKSPACE_IDENTITY_DB": str(Path(temp) / "identity.sqlite3"),
             }), patch("reflex.session_middleware._trusted_origin", return_value=True):
            manager = SessionTokenManager("codementor")
            session = manager.create()
            exchange_token = manager.encode(session, exchange=True)
            scope, cookies = asyncio.run(exercise(exchange_token))
            self.assertEqual(len(cookies), 1)
            self.assertEqual(lookup_workspace_session(session.id), scope["state"]["workspace_owner_id"])
            self.assertEqual(verify_identity(cookies[0].split("=", 1)[1].split(";", 1)[0]),
                             scope["state"]["workspace_owner_id"])
            from reflex_base.event.context import EventContext
            with patch("reflex_base.event.context.EventContext.get",
                       return_value=SimpleNamespace(session_token=session)):
                self.assertEqual(current_workspace_owner(), scope["state"]["workspace_owner_id"])

    def test_untrusted_reflex_exchange_origin_cannot_create_a_binding(self):
        from reflex_base.session import SessionTokenManager
        from codementor.workspace_identity import lookup_workspace_session

        with tempfile.TemporaryDirectory(prefix="devmentor-untrusted-exchange-") as temp, \
             patch.dict(os.environ, {
                 "REFLEX_SECRET_KEY": "test-only-secret-key-value-0123456789",
                 "DEVMENTOR_WORKSPACE_IDENTITY_DB": str(Path(temp) / "identity.sqlite3"),
             }), patch("reflex.session_middleware._trusted_origin", return_value=False):
            manager = SessionTokenManager("codementor")
            session = manager.create()
            token = manager.encode(session, exchange=True)
            async def run():
                requests = [{"type": "http.request",
                             "body": json.dumps({"session_token": token}).encode(),
                             "more_body": False}]
                async def receive(): return requests.pop(0)
                async def endpoint(scope, recv, send):
                    await recv()
                    await send({"type": "http.response.start", "status": 403, "headers": []})
                    await send({"type": "http.response.body", "body": b"forbidden"})
                async def send(_message): pass
                await WorkspaceIdentityMiddleware(endpoint)(
                    {"type": "http", "method": "POST", "path": "/_reflex/session",
                     "scheme": "http", "headers": [], "state": {}, "reflex.session": None},
                    receive, send,
                )
            asyncio.run(run())
            self.assertIsNone(lookup_workspace_session(session.id))


class AuditOwnerIsolationTests(unittest.TestCase):
    def test_read_update_export_and_delete_are_owner_scoped_and_legacy_hidden(self):
        with tempfile.TemporaryDirectory(prefix="devmentor-audit-isolation-") as temp:
            db = Path(temp) / "audit.sqlite3"
            a = save_audit(owner_id="owner-a", filename="a.py", language="python", code="secret_a=1", issues=[], style_score=90, db_path=db)
            b = save_audit(owner_id="owner-b", filename="b.py", language="python", code="secret_b=2", issues=[], style_score=80, db_path=db)
            with sqlite3.connect(db) as conn:
                conn.execute("INSERT INTO code_audits(audit_id,created_at,filename,language,code_snapshot,code_sha256,issues_json,severity_json,style_score,owner_id) VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                             ("legacy", "2020-01-01", "old.py", "python", "legacy", "x", "[]", "{}", 50))
            self.assertEqual([x["audit_id"] for x in list_audits(owner_id="owner-a", db_path=db)], [a])
            self.assertIsNone(get_audit(b, owner_id="owner-a", db_path=db))
            self.assertIsNone(get_audit("legacy", owner_id="owner-a", db_path=db))
            self.assertFalse(update_audit_summary(b, owner_id="owner-a", ai_summary="tamper", db_path=db))
            self.assertFalse(delete_audit(b, owner_id="owner-a", db_path=db))
            exported = export_owner_audits("owner-a", db_path=db)
            self.assertEqual([x["audit_id"] for x in exported], [a])
            self.assertNotIn("owner_id", exported[0])
            self.assertEqual(clear_owner_audits("owner-a", db_path=db), 1)
            self.assertIsNotNone(get_audit(b, owner_id="owner-b", db_path=db))
            self.assertIsNone(get_audit(a, owner_id="owner-a", db_path=db))
            self.assertIsNone(get_audit("legacy", owner_id="owner-b", db_path=db))

    def test_history_preference_is_per_owner(self):
        with tempfile.TemporaryDirectory(prefix="devmentor-pref-isolation-") as temp:
            db = Path(temp) / "audit.sqlite3"
            self.assertTrue(get_history_enabled("owner-a", db_path=db))
            set_history_enabled("owner-a", False, db_path=db)
            self.assertFalse(get_history_enabled("owner-a", db_path=db))
            self.assertTrue(get_history_enabled("owner-b", db_path=db))


class SnippetOwnerIsolationTests(unittest.TestCase):
    def test_additive_migration_and_owner_scoped_snippet_chat_crud(self):
        import reflex as rx
        from sqlalchemy import create_engine
        from sqlmodel import Session
        import codementor.services.db_service as db_service

        with tempfile.TemporaryDirectory(prefix="devmentor-model-isolation-") as temp:
            db = Path(temp) / "legacy-models.sqlite3"
            with sqlite3.connect(db) as conn:
                conn.executescript("""
                    CREATE TABLE snippet (id INTEGER PRIMARY KEY, title VARCHAR NOT NULL, code TEXT NOT NULL,
                        language VARCHAR NOT NULL, style_score INTEGER NOT NULL, error_count INTEGER NOT NULL,
                        style_issue_count INTEGER NOT NULL, created_at VARCHAR NOT NULL);
                    CREATE TABLE chatlog (id INTEGER PRIMARY KEY, snippet_id INTEGER NOT NULL,
                        role VARCHAR NOT NULL, content TEXT NOT NULL, timestamp VARCHAR NOT NULL);
                    INSERT INTO snippet VALUES (1,'legacy.py','legacy secret','python',50,0,0,'2020');
                """)
            engine = create_engine(f"sqlite:///{db}")
            original_done = db_service._migration_done
            try:
                db_service._migration_done = False
                with patch.object(rx.Model, "create_all", return_value=None), \
                     patch.object(rx, "session", side_effect=lambda: Session(engine)):
                    self.assertEqual(db_service.get_snippets(owner_id="owner-a"), [])
                    a = db_service.save_snippet({"title": "a.py", "code": "private A"}, owner_id="owner-a")
                    b = db_service.save_snippet({"title": "b.py", "code": "private B"}, owner_id="owner-b")
                    self.assertIsNotNone(a)
                    self.assertNotIn("owner_id", a)
                    self.assertEqual([s["title"] for s in db_service.get_snippets(owner_id="owner-a")], ["a.py"])
                    self.assertIsNone(db_service.get_snippet_by_id(b["id"], owner_id="owner-a"))
                    self.assertFalse(db_service.save_chat_message(b["id"], "user", "cross-owner", owner_id="owner-a"))
                    self.assertTrue(db_service.save_chat_message(a["id"], "user", "private chat", owner_id="owner-a"))
                    self.assertEqual([m["content"] for m in db_service.get_chat_history(a["id"], owner_id="owner-a")], ["private chat"])
                    self.assertEqual(db_service.get_chat_history(a["id"], owner_id="owner-b"), [])
                    self.assertFalse(db_service.delete_snippet(b["id"], owner_id="owner-a"))
                    self.assertTrue(db_service.delete_snippet(a["id"], owner_id="owner-a"))
                    self.assertIsNotNone(db_service.get_snippet_by_id(b["id"], owner_id="owner-b"))
                with sqlite3.connect(db) as conn:
                    self.assertIn("owner_id", {row[1] for row in conn.execute("PRAGMA table_info(snippet)")})
                    self.assertIn("owner_id", {row[1] for row in conn.execute("PRAGMA table_info(chatlog)")})
            finally:
                db_service._migration_done = original_done
                engine.dispose()


class RagOwnerIsolationTests(unittest.TestCase):
    def test_langfuse_prompt_export_requires_explicit_private_data_opt_in(self):
        from dataclasses import replace
        from codementor.rag_lab import pipeline
        from codementor.rag_lab.config import settings
        with patch.object(pipeline, "settings", replace(settings, langfuse_enabled=True)), \
             patch.dict(os.environ, {"LANGFUSE_PRIVATE_DATA_OPT_IN": "false"}):
            self.assertIsNone(pipeline._langfuse_handler("0" * 32, allow_private=True))

    def test_vector_and_bm25_are_owner_filtered_while_shared_samples_remain_available(self):
        from dataclasses import replace
        from codementor.rag_lab import pipeline
        from codementor.rag_lab.config import settings
        from langchain_core.embeddings import Embeddings

        class DeterministicEmbeddings(Embeddings):
            @staticmethod
            def _embed(text):
                vector = [0.0] * 128
                for token in re.findall(r"[a-z0-9]+", text.lower()):
                    idx = int(hashlib.sha256(token.encode()).hexdigest()[:8], 16) % len(vector)
                    vector[idx] += 1.0
                norm = sum(value * value for value in vector) ** 0.5 or 1.0
                return [value / norm for value in vector]
            def embed_documents(self, texts): return [self._embed(text) for text in texts]
            def embed_query(self, text): return self._embed(text)

        with self.assertRaises(ValueError):
            pipeline.ingest_documents([], reset=True)

        with tempfile.TemporaryDirectory(prefix="devmentor-rag-isolation-") as temp:
            old_settings = pipeline.settings
            pipeline.settings = replace(settings, chroma_path=str(Path(temp) / "chroma"),
                                        collection="isolation_test", upload_path=str(Path(temp) / "uploads"))
            patcher = patch.object(pipeline, "_embedding", return_value=DeterministicEmbeddings())
            patcher.start()
            try:
                root = Path(temp) / "docs"
                root.mkdir()
                shared = root / "shared.md"
                doc_a = root / "private-a.md"
                doc_b = root / "private-b.md"
                shared.write_text("Shared reference: Python dictionaries use key value mappings.", encoding="utf-8")
                doc_a.write_text("PRIVATEALPHA unique orchid vault phrase for owner A.", encoding="utf-8")
                doc_b.write_text("PRIVATEBRAVO unique glacier vault phrase for owner B.", encoding="utf-8")
                pipeline.ingest_documents([shared], owner_id=pipeline.SHARED_OWNER)
                pipeline.ingest_documents([doc_a], owner_id="a" * 32)
                pipeline.ingest_documents([doc_b], owner_id="b" * 32)
                # Simulate old index entries: promote only a bundled sample
                # whose exact packaged source path is on the allowlist.
                store = pipeline._store()
                Document = pipeline._deps()[4]
                bundled = next(path for path in (Path(__file__).parents[1] / "codementor/rag_lab/data").iterdir()
                               if path.suffix in {".txt", ".md", ".py"})
                store.add_documents([
                    Document(page_content="BUNDLED migrationprobe shared sample.", metadata={
                        "source": str(bundled.resolve()), "filename": bundled.name,
                        "document_type": bundled.suffix.lstrip("."),
                    }),
                    Document(page_content="LEGACYPRIVATE migrationprobe must stay hidden.", metadata={
                        "source": str(root / "old-global-upload.txt"), "filename": "old-global-upload.txt",
                        "document_type": "txt",
                    }),
                ], ids=["legacy-bundled-sample", "legacy-unowned-upload"])
                pipeline._mark_bundled_samples_shared(store)
                migrated = store.get(ids=["legacy-bundled-sample", "legacy-unowned-upload"], include=["metadatas"])
                by_id = dict(zip(migrated["ids"], migrated["metadatas"]))
                self.assertEqual(by_id["legacy-bundled-sample"]["owner_id"], pipeline.SHARED_OWNER)
                self.assertNotIn("owner_id", by_id["legacy-unowned-upload"])
                self.assertTrue(any(d.page_content.startswith("BUNDLED migrationprobe")
                                    for d in pipeline.retrieve("BUNDLED migrationprobe", owner_id="a" * 32, k=5)))
                self.assertFalse(any("LEGACYPRIVATE" in d.page_content
                                     for d in pipeline.retrieve("LEGACYPRIVATE migrationprobe", owner_id="b" * 32, k=5)))
                index_root = Path(pipeline.settings.chroma_path)
                self.assertEqual(index_root.stat().st_mode & 0o777, 0o700)
                self.assertTrue(all(path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)
                                    for path in index_root.rglob("*")))
                from_a = pipeline.retrieve("PRIVATEBRAVO glacier vault", owner_id="a" * 32, k=5)
                from_b = pipeline.retrieve("PRIVATEALPHA orchid vault", owner_id="b" * 32, k=5)
                self.assertFalse(any(d.metadata.get("filename") == doc_b.name for d in from_a))
                self.assertFalse(any(d.metadata.get("filename") == doc_a.name for d in from_b))
                user_a = pipeline.retrieve("PRIVATEALPHA orchid vault", owner_id="a" * 32, k=5)
                user_b = pipeline.retrieve("PRIVATEBRAVO glacier vault", owner_id="b" * 32, k=5)
                self.assertTrue(all("owner_id" not in d.metadata for d in user_a + user_b))
                self.assertTrue(all("a" * 32 not in d.metadata.get("source", "")
                                    and "b" * 32 not in d.metadata.get("source", "")
                                    for d in user_a + user_b))
                self.assertTrue(any(d.metadata.get("filename") == doc_a.name for d in user_a))
                self.assertTrue(any(d.metadata.get("filename") == doc_b.name for d in user_b))
                self.assertTrue(any(d.metadata.get("filename") == shared.name
                                    for d in pipeline.retrieve("Python dictionaries key value mappings", owner_id="a" * 32, k=5)))
                # Re-uploading the same source replaces stale chunks without
                # touching the other user's docs or shared material.
                doc_a.write_text("NEWALPHA replacement text for the same owner A file.", encoding="utf-8")
                pipeline.ingest_documents([doc_a], owner_id="a" * 32)
                current_a = pipeline._store().get(where={"owner_id": "a" * 32}, include=["documents", "metadatas"])
                self.assertFalse(any("PRIVATEALPHA" in text for text in current_a["documents"]))
                self.assertTrue(any("NEWALPHA" in text for text in current_a["documents"]))
                # Independently exercise BM25 over the owner-filtered corpus and vector search.
                bm25 = pipeline._deps()[-1].from_documents(user_a)
                bm25.k = 5
                self.assertTrue(all(d.metadata.get("filename") in {doc_a.name, shared.name, bundled.name}
                                    for d in bm25.invoke("PRIVATEALPHA orchid")))
                vector_docs = pipeline._store().similarity_search(
                    "PRIVATEALPHA orchid vault", k=5,
                    filter=pipeline._workspace_filter("a" * 32),
                )
                self.assertTrue(any(d.metadata.get("filename") == doc_a.name for d in vector_docs))
                filtered = pipeline.retrieve("PRIVATEALPHA orchid vault", owner_id="a" * 32,
                                             filters={"document_type": "md"}, k=5)
                self.assertTrue(filtered and all(d.metadata.get("document_type") == "md" for d in filtered))
                # A fresh Persistent Chroma wrapper can reopen the isolated index.
                reopened = pipeline._store()
                self.assertGreaterEqual(reopened._collection.count(), 3)
                upload_a = pipeline.workspace_upload_dir("a" * 32)
                upload_b = pipeline.workspace_upload_dir("b" * 32)
                upload_a.mkdir(parents=True, exist_ok=True)
                upload_b.mkdir(parents=True, exist_ok=True)
                (upload_a / "private-a.md").write_text("owner A only", encoding="utf-8")
                (upload_b / "private-b.md").write_text("owner B only", encoding="utf-8")
                deleted = pipeline.clear_owner_documents("a" * 32)
                self.assertGreater(deleted, 0)
                self.assertFalse(upload_a.exists())
                self.assertTrue((upload_b / "private-b.md").is_file())
                self.assertFalse(any(d.metadata.get("filename") == doc_a.name
                                     for d in pipeline.retrieve("PRIVATEALPHA orchid vault", owner_id="a" * 32, k=5)))
                self.assertTrue(any(d.metadata.get("filename") == doc_b.name
                                    for d in pipeline.retrieve("PRIVATEBRAVO glacier vault", owner_id="b" * 32, k=5)))
                self.assertTrue(any(d.metadata.get("filename") == shared.name
                                    for d in pipeline.retrieve("Python dictionaries", owner_id="a" * 32, k=5)))
            finally:
                patcher.stop()
                cache_key = (str((Path(temp) / "chroma").resolve()), "isolation_test",
                             settings.embedding_model, settings.ollama_base_url)
                test_store = pipeline._STORE_CACHE.pop(cache_key, None)
                pipeline._SHARED_MIGRATED.discard(cache_key[:2])
                if test_store is not None:
                    test_store._client.close()
                pipeline.settings = old_settings


if __name__ == "__main__":
    unittest.main()
