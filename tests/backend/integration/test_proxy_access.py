from __future__ import annotations

import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from starlette.datastructures import Headers

from internal_api import app, authorization as admin_auth


class InternalWebProxyAccessTest(unittest.TestCase):
    @staticmethod
    def request(host: str, **headers: str):
        return SimpleNamespace(client=SimpleNamespace(host=host), headers=Headers(headers))

    def test_scan_history_allows_ipv4_and_ipv6_backend_clients(self):
        with patch.dict(os.environ, {"ECOAICLE_SCAN_HISTORY_ENABLED": "1"}), patch.object(admin_auth, "require_admin") as authorize:
            app._require_local_scan_history(self.request("172.21.0.3"))
            app._require_local_scan_history(self.request("2001:db8::10"))
            self.assertEqual(authorize.call_count, 2)

    def test_review_delegates_to_backend_administrator_authentication(self):
        with patch.object(admin_auth, "require_admin") as authorize:
            request = self.request("172.21.0.3")
            app._require_reviewer(request)
            authorize.assert_called_once_with(request)

    def test_legacy_reviewer_token_alone_does_not_authorize(self):
        from starlette.requests import Request
        request = Request({"type": "http", "method": "GET", "headers": [(b"x-reviewer-token", b"reviewer")]})
        with patch.dict(os.environ, {"ECOAICLE_ENVIRONMENT": "development", "ECOAICLE_LOCAL_AUTH_ENABLED": "1"}):
            with self.assertRaises(Exception) as raised:
                app._require_reviewer(request)
            self.assertEqual(raised.exception.status_code, 401)

    def test_compose_does_not_publish_backend_port(self):
        compose = Path(__file__).parents[3] / "docker-compose.yml"
        import yaml
        services = yaml.safe_load(compose.read_text(encoding="utf-8"))["services"]
        self.assertFalse(services["backend"].get("ports"))
        self.assertIn("127.0.0.1:3002:3002", services["frontend"]["ports"])


if __name__ == "__main__":
    unittest.main()
