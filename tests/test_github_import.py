"""GitHub HTTPS helpers retain certificate verification with the bundled CA set."""
from __future__ import annotations

import io
import json
import ssl
import unittest
from unittest.mock import MagicMock, patch

from codementor.services import github_service


class GitHubTLSConfigTests(unittest.TestCase):
    def test_api_fetch_uses_verified_ssl_context(self):
        response = io.BytesIO(json.dumps({"ok": True}).encode())
        response.status = 200
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(github_service.urllib.request, "build_opener", return_value=opener) as build_opener:
            result = github_service._get("https://api.github.com/repos/example/project")
        self.assertTrue(result["ok"])
        handlers = build_opener.call_args.args
        https_handler = next(handler for handler in handlers if isinstance(handler, github_service.urllib.request.HTTPSHandler))
        self.assertIsInstance(https_handler._context, ssl.SSLContext)
        self.assertTrue(https_handler._context.check_hostname)
        self.assertEqual(https_handler._context.verify_mode, ssl.CERT_REQUIRED)

    def test_raw_file_fetch_uses_verified_ssl_context(self):
        response = io.BytesIO(b"print('public source')\n")
        response.status = 200
        opener = MagicMock()
        opener.open.return_value = response
        with patch.object(github_service.urllib.request, "build_opener", return_value=opener) as build_opener:
            result = github_service._get_raw("https://raw.githubusercontent.com/example/project/main/x.py")
        self.assertTrue(result["ok"])
        self.assertIn("public source", result["content"])
        handlers = build_opener.call_args.args
        https_handler = next(handler for handler in handlers if isinstance(handler, github_service.urllib.request.HTTPSHandler))
        self.assertIsInstance(https_handler._context, ssl.SSLContext)


if __name__ == "__main__":
    unittest.main()
