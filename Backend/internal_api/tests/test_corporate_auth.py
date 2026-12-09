"""Offline scaffolding checks, NOT corporate authentication integration tests."""
import asyncio
import unittest
from unittest.mock import patch

from internal_api import corporate_auth
from internal_api.tests.test_back_office import asgi_request


class CorporateBoundaryTest(unittest.TestCase):
    def test_rfc7636_s256_vector(self):
        self.assertEqual(corporate_auth.pkce_challenge(
            'dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk'),
            'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM')
        with self.assertRaises(ValueError):
            corporate_auth.pkce_challenge('short')

    def test_random_pkce_and_state_primitives(self):
        verifier, challenge = corporate_auth.new_pkce()
        self.assertEqual(challenge, corporate_auth.pkce_challenge(verifier))
        self.assertNotEqual(verifier, corporate_auth.new_pkce()[0])
        state = corporate_auth.new_state()
        self.assertTrue(corporate_auth.valid_state(state, state))
        for received in ['', None, state + 'x', corporate_auth.new_state()]:
            self.assertFalse(corporate_auth.valid_state(received, state))
        self.assertFalse(corporate_auth.valid_state('', ''))

    def test_missing_adapter_fails_closed_without_session_or_redirect(self):
        with patch.object(corporate_auth, '_flow', None), patch.dict(
                'os.environ', {'ECOAICLE_ADMIN_ORIGIN': 'http://localhost:3002'}):
            for method, path in [('POST', '/auth/sso-start'), ('GET', '/auth/sso-callback')]:
                status, headers, body = asyncio.run(asgi_request(
                    method, path, headers={'origin': 'http://localhost:3002'}))
                self.assertEqual(status, 503)
                self.assertEqual(body['detail']['error'], 'corporate_auth_not_configured')
                self.assertNotIn('set-cookie', headers)
                self.assertNotIn('location', headers)
                self.assertEqual(headers['cache-control'], 'no-store')

    def test_start_requires_same_origin(self):
        status, _, _ = asyncio.run(asgi_request('POST', '/auth/sso-start', headers={'origin': 'https://untrusted.invalid'}))
        self.assertEqual(status, 403)
