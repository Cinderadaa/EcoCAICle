from __future__ import annotations

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from starlette.datastructures import Headers

from internal_api import app


class InternalWebProxyAccessTest(unittest.TestCase):
    @staticmethod
    def request(host: str, **headers: str):
        return SimpleNamespace(client=SimpleNamespace(host=host), headers=Headers(headers))

    def test_scan_history_allows_ipv4_and_ipv6_backend_clients(self):
        with patch.dict(os.environ, {"ECOAICLE_SCAN_HISTORY_ENABLED": "1"}):
            app._require_local_scan_history(self.request("172.21.0.3"))
            app._require_local_scan_history(self.request("2001:db8::10"))

    def test_review_allows_backend_client_with_reviewer_token(self):
        with patch.object(app, "REVIEWER_TOKEN", "reviewer"):
            app._require_reviewer(self.request("172.21.0.3", **{"X-Reviewer-Token": "reviewer"}))

    def test_review_still_requires_reviewer_token(self):
        with patch.object(app, "REVIEWER_TOKEN", "reviewer"):
            with self.assertRaises(Exception) as raised:
                app._require_reviewer(self.request("172.21.0.3"))
            self.assertEqual(raised.exception.status_code, 401)

    def test_compose_does_not_publish_backend_port(self):
        compose = Path(__file__).parents[2] / "docker-compose.yml"
        text = compose.read_text(encoding="utf-8")
        backend_block = text.split("  frontend:", 1)[0]
        self.assertNotIn('"8001:8001"', backend_block)
        self.assertIn('"3002:3002"', text)


if __name__ == "__main__":
    unittest.main()
