import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from codementor.deployment import allow_action, public_mode
from codementor.services.code_runner import run_code
from codementor.services.github_service import _safe_opener


class PublicDeploymentSecurityTests(unittest.TestCase):
    def test_code_runner_is_blocked_at_service_boundary_in_public_mode(self):
        with patch.dict(os.environ, {"DEVMENTOR_PUBLIC_DEPLOYMENT": "true"}):
            result = run_code("raise RuntimeError('must not execute')")
        self.assertTrue(result.get("disabled"))
        self.assertNotIn("must not execute", result["stderr"])

    def test_local_mode_remains_enabled(self):
        with patch.dict(os.environ, {"DEVMENTOR_PUBLIC_DEPLOYMENT": "false"}):
            self.assertFalse(public_mode())
            result = run_code("print('local-ok')")
        self.assertEqual(result["stdout"].strip(), "local-ok")

    def test_github_opener_rejects_non_github_and_plain_http(self):
        with self.assertRaises(ValueError):
            _safe_opener("https://127.0.0.1/private")
        with self.assertRaises(ValueError):
            _safe_opener("http://api.github.com/repos/x/y")

    def test_github_cross_host_redirect_drops_authentication(self):
        from urllib.request import Request
        handler = __import__("codementor.services.github_service", fromlist=["_SafeGitHubRedirect"])._SafeGitHubRedirect()
        request = Request("https://api.github.com/repos/o/r", headers={"Authorization": "Bearer test-token"})
        redirected = handler.redirect_request(request, None, 302, "Found", {},
                                               "https://raw.githubusercontent.com/o/r/main/x.py")
        self.assertIsNotNone(redirected)
        self.assertNotIn("Authorization", redirected.headers)
        self.assertIsNone(handler.redirect_request(request, None, 302, "Found", {},
                                                   "http://127.0.0.1/internal"))

    def test_workspace_rate_limit_is_enforced(self):
        owner = "test-security-owner"
        self.assertTrue(allow_action(owner, "unit-test", limit=1))
        self.assertFalse(allow_action(owner, "unit-test", limit=1))

    def test_production_config_fails_closed_without_signing_key(self):
        env = os.environ.copy()
        env.update({
            "DEVMENTOR_PUBLIC_DEPLOYMENT": "true",
            "REFLEX_SECRET_KEY": "",
            "REFLEX_DEPLOY_URL": "https://mentor.example.test",
            "REFLEX_API_URL": "https://api.example.test",
            "REFLEX_CORS_ALLOWED_ORIGINS": "https://mentor.example.test",
        })
        result = subprocess.run(
            [sys.executable, "-c", "import rxconfig"], env=env,
            capture_output=True, text=True, timeout=15,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("persistent REFLEX_SECRET_KEY", result.stderr)

    def test_valid_production_config_imports_with_https_and_origins(self):
        env = os.environ.copy()
        env.update({
            "DEVMENTOR_PUBLIC_DEPLOYMENT": "true",
            "REFLEX_SECRET_KEY": "test-only-" + ("x" * 64),
            "REFLEX_DEPLOY_URL": "https://mentor.example.test",
            "REFLEX_API_URL": "https://api.example.test",
            "REFLEX_CORS_ALLOWED_ORIGINS": "https://mentor.example.test",
        })
        result = subprocess.run(
            [sys.executable, "-c", "import rxconfig; assert rxconfig.config.deploy_url == 'https://mentor.example.test'; assert rxconfig.config.cors_allowed_origins == ['https://mentor.example.test']"],
            env=env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_health_route_is_registered_on_reflex_backend(self):
        from starlette.testclient import TestClient
        from codementor.codementor import app
        response = TestClient(app._api).get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
