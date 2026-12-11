"""Corporate OAuth boundary and route integration tests with mocked provider HTTP."""
import asyncio
import unittest
from unittest.mock import ANY, patch

from internal_api import corporate_auth
from tests.backend.integration.test_back_office import asgi_request


class CorporateBoundaryTest(unittest.TestCase):
    def test_uvicorn_access_filter_removes_all_query_parameters(self):
        import logging
        for path in ('/auth/callback', '/auth/sso-callback', '/api/auth/me'):
            record = logging.LogRecord(
                'uvicorn.access', logging.INFO, '', 0,
                '%s - "%s %s HTTP/%s" %s',
                ('loopback', 'GET', path + '?code=private-code&state=private-state&other=private-data', '1.1', 303),
                None,
            )
            self.assertTrue(corporate_auth.RedactAccessQuery().filter(record))
            self.assertEqual(record.args[2], path)
            self.assertIn('303', record.getMessage())
            self.assertNotIn('private-', record.getMessage())
            self.assertNotIn('?', record.getMessage())

    def test_access_logger_redacts_before_uvicorn_formats_request_line(self):
        import logging
        from uvicorn.logging import AccessFormatter
        record = logging.LogRecord(
            'uvicorn.access', logging.INFO, '', 0,
            '%s - "%s %s HTTP/%s" %s',
            ('loopback', 'GET', '/auth/callback?code=private-code&state=private-state'
             '&access_token=private-token&error_description=private-error', '1.1', 303),
            None,
        )
        self.assertTrue(logging.getLogger('uvicorn.access').filter(record))
        output = AccessFormatter('%(request_line)s %(status_code)s', use_colors=False).format(record)
        self.assertIn('GET /auth/callback HTTP/1.1', output)
        self.assertIn('303', output)
        self.assertNotIn('private-', output)
        self.assertNotIn('?', output)

    def test_origin_diagnostics_do_not_echo_untrusted_headers(self):
        from starlette.requests import Request
        from fastapi import HTTPException
        from internal_api import web_security
        with patch.dict('os.environ', {'ECOAICLE_ADMIN_ORIGIN': 'http://localhost:3002'}):
            for headers, reason in [([], 'missing_origin'),
                    ([(b'origin', b'https://private-origin.invalid/private-data')], 'origin_mismatch')]:
                request = Request({'type': 'http', 'method': 'POST', 'path': '/auth/sso-start', 'headers': headers})
                with self.assertLogs(web_security.__name__, level='INFO') as logs:
                    with self.assertRaises(HTTPException) as error:
                        web_security.check_origin(request)
                self.assertEqual(error.exception.status_code, 403)
                self.assertIn(reason, logs.output[0])
                self.assertNotIn('private-', '\n'.join(logs.output))
            web_security.check_origin(Request({'type': 'http', 'headers': [(b'origin', b'http://localhost:3002')]}))

    def test_oauth_configuration_diagnostics_are_individual_and_redacted(self):
        secret_marker = 'sensitive-client-id-must-not-appear'
        values = {
            'ECOAICLE_ENVIRONMENT': 'production',
            'ECOAICLE_ADMIN_ORIGIN': 'https://ecocaicle.appclouddd.com',
            'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'https://ecocaicle.appclouddd.com/auth/callback',
            'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': secret_marker,
        }
        with patch.dict('os.environ', values), patch.object(
                corporate_auth, '_flow', corporate_auth.AppCloudDDOAuthFlow()):
            with self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
                corporate_auth.log_startup_configuration()
                client_id, redirect_uri = corporate_auth._oauth_profile()
        output = '\n'.join(logs.output)
        for check in (
            'flow_registered', 'client_id_present', 'client_id_format_valid',
            'application_environment_valid', 'admin_origin_valid',
            'production_https_requirement_satisfied', 'development_loopback_requirement_satisfied',
            'redirect_uri_present', 'redirect_uri_matches_expected_callback',
        ):
            self.assertIn(f'name={check}', output)
        self.assertIn('oauth.configuration_summary', output)
        self.assertIn('not_applicable', output)
        self.assertNotIn(secret_marker, output)
        self.assertEqual(client_id, secret_marker)
        self.assertEqual(redirect_uri, values['ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI'])

    def test_oauth_configuration_rejection_logs_specific_reason_but_keeps_public_error(self):
        secret_marker = 'private-client-id-marker'
        values = {
            'ECOAICLE_ENVIRONMENT': 'production',
            'ECOAICLE_ADMIN_ORIGIN': 'https://ecocaicle.appclouddd.com',
            'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'https://wrong.invalid/auth/callback',
            'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': secret_marker,
        }
        with patch.dict('os.environ', values), patch.object(
                corporate_auth, '_flow', corporate_auth.AppCloudDDOAuthFlow()), self.assertLogs(
                    corporate_auth.__name__, level='INFO') as logs:
            with self.assertRaises(Exception) as error:
                corporate_auth._oauth_profile()
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(error.exception.detail, {'error': 'corporate_auth_not_configured'})
        output = '\\n'.join(logs.output)
        self.assertIn('reason_code=redirect_uri_mismatch', output)
        self.assertIn('name=redirect_uri_matches_expected_callback result=fail', output)
        self.assertNotIn(secret_marker, output)
        self.assertNotIn(values['ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI'], output)

    def test_unregistered_flow_logs_reason_without_changing_error_payload(self):
        from fastapi import HTTPException
        with patch.object(corporate_auth, '_flow', None), self.assertLogs(
                corporate_auth.__name__, level='WARNING') as logs:
            with self.assertRaises(HTTPException) as error:
                corporate_auth.require_flow()
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(error.exception.detail, {'error': 'corporate_auth_not_configured'})
        self.assertIn('reason_code=flow_not_registered', logs.output[0])

    def test_each_oauth_profile_rejection_has_exact_sanitized_reason_code(self):
        from fastapi import HTTPException
        values = {
            'ECOAICLE_ENVIRONMENT': 'production',
            'ECOAICLE_ADMIN_ORIGIN': 'https://private-origin.invalid',
            'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'https://private-origin.invalid/auth/callback',
            'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': 'private-client-id',
        }
        cases = [
            ('client_id_missing', {'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': '  '}),
            ('client_id_invalid', {'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': 'x' * 513}),
            ('client_id_invalid', {'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': 'private-client\x01id'}),
            ('client_id_invalid', {'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': 'private-client\x7fid'}),
            ('environment_invalid', {'ECOAICLE_ENVIRONMENT': 'private-invalid-environment'}),
            ('origin_invalid', {'ECOAICLE_ADMIN_ORIGIN': 'https://private-user:private-password@private-origin.invalid'}),
            ('origin_invalid', {'ECOAICLE_ADMIN_ORIGIN': 'https://[private-invalid-origin'}),
            ('production_https_required', {'ECOAICLE_ADMIN_ORIGIN': 'http://localhost:3002',
                'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'http://localhost:3002/auth/callback'}),
            ('development_loopback_required', {'ECOAICLE_ENVIRONMENT': 'development'}),
            ('redirect_uri_missing', {'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': ''}),
            ('redirect_uri_mismatch', {'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'https://private-wrong.invalid/auth/callback?code=private-code'}),
        ]
        for reason, changes in cases:
            with self.subTest(reason=reason), patch.dict('os.environ', {**values, **changes}), \
                 patch.object(corporate_auth, '_flow', corporate_auth.AppCloudDDOAuthFlow()), \
                 self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
                # Startup diagnosis is observational: never makes startup fail.
                corporate_auth.log_startup_configuration()
                with self.assertRaises(HTTPException) as error:
                    corporate_auth._oauth_profile()
            self.assertEqual(error.exception.status_code, 503)
            self.assertEqual(error.exception.detail, {'error': 'corporate_auth_not_configured'})
            output = '\n'.join(logs.output)
            self.assertIn(f'reason_code={reason}', output)
            self.assertIn('stage=startup result=rejected', output)
            self.assertIn('stage=profile result=rejected', output)
            self.assertNotIn('private-', output)
            self.assertNotIn('x' * 513, output)
            self.assertNotIn('Traceback', output)

    def test_all_independent_failures_are_logged_not_only_first_rejection(self):
        values = {
            'ECOAICLE_ENVIRONMENT': 'private-invalid-environment',
            'ECOAICLE_ADMIN_ORIGIN': 'private-invalid-origin',
            'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': '',
            'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': '',
        }
        with patch.dict('os.environ', values), patch.object(corporate_auth, '_flow', None), \
             self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
            corporate_auth.log_startup_configuration()
        output = '\n'.join(logs.output)
        for reason in ('flow_not_registered', 'client_id_missing', 'environment_invalid',
                       'origin_invalid', 'redirect_uri_missing'):
            self.assertIn(f'reason_code={reason}', output)
        self.assertNotIn('private-', output)

    def test_profile_validation_does_not_add_flow_registration_requirement(self):
        values = {
            'ECOAICLE_ENVIRONMENT': 'development',
            'ECOAICLE_ADMIN_ORIGIN': 'http://localhost:3002',
            'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'http://localhost:3002/auth/callback',
            'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': 'private-client-id',
        }
        with patch.dict('os.environ', values), patch.object(corporate_auth, '_flow', None), \
             self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
            self.assertEqual(corporate_auth._oauth_profile(),
                ('private-client-id', 'http://localhost:3002/auth/callback'))
        self.assertIn('stage=profile result=accepted', '\n'.join(logs.output))
        self.assertNotIn('private-client-id', '\n'.join(logs.output))

    def test_unregistered_flow_logs_configuration_summary_on_sso_initialization_failure(self):
        from fastapi import HTTPException
        with patch.object(corporate_auth, '_flow', None), \
             self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
            with self.assertRaises(HTTPException):
                corporate_auth.require_flow()
        output = '\n'.join(logs.output)
        self.assertIn('reason_code=flow_not_registered', output)
        self.assertIn('stage=sso_initialization result=rejected', output)

    def test_registered_flow_logs_pass_and_returns_same_adapter(self):
        flow = corporate_auth.AppCloudDDOAuthFlow()
        with patch.object(corporate_auth, '_flow', flow), \
             self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
            self.assertIs(corporate_auth.require_flow(), flow)
        self.assertIn('registered=true result=pass', '\n'.join(logs.output))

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

    def test_documented_code_exchange_and_bearer_userinfo_parameters(self):
        from urllib.parse import parse_qs
        verifier = corporate_auth.new_pkce()[0]
        with patch.object(corporate_auth, '_provider_request', return_value={'access_token': 'mock'}) as provider:
            self.assertEqual(corporate_auth._exchange_code(
                'one-time-code', 'mock-client', 'http://localhost:3002/auth/callback', verifier),
                {'access_token': 'mock'})
        endpoint, kwargs = provider.call_args.args[0], provider.call_args.kwargs
        self.assertEqual(endpoint, corporate_auth.TOKEN_ENDPOINT)
        self.assertEqual(kwargs['method'], 'POST')
        form = parse_qs(kwargs['data'].decode('ascii'))
        self.assertEqual(form, {
            'grant_type': ['authorization_code'], 'code': ['one-time-code'],
            'client_id': ['mock-client'], 'code_verifier': [verifier],
            'redirect_uri': ['http://localhost:3002/auth/callback'],
        })
        self.assertNotIn('client_secret', form)
        with patch.object(corporate_auth, '_provider_request', return_value={'id': 'mock'}) as provider:
            corporate_auth._get_user_profile('mock-access-token')
        self.assertEqual(provider.call_args.args[0], corporate_auth.USERINFO_ENDPOINT)
        self.assertEqual(provider.call_args.kwargs['method'], 'GET')
        self.assertEqual(provider.call_args.kwargs['headers']['Authorization'], 'Bearer mock-access-token')


class CorporateOAuthIntegrationTest(unittest.TestCase):
    """Exercise FastAPI routes with provider HTTP calls replaced by local mocks."""

    def setUp(self):
        import os
        import tempfile
        from pathlib import Path
        from internal_api import authorization
        from internal_api.database import initialize_database

        self._temp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, {
            'ECOAICLE_DATABASE_PATH': str(Path(self._temp.name) / 'oauth.sqlite3'),
            'ECOAICLE_CORPORATE_OAUTH_CLIENT_ID': 'mock-client-id',
            'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'http://localhost:3002/auth/callback',
            'ECOAICLE_ADMIN_ORIGIN': 'http://localhost:3002',
            'ECOAICLE_LOCAL_AUTH_ENABLED': '0',
            'ECOAICLE_ENVIRONMENT': 'development',
        })
        self._env.start()
        initialize_database()
        self._previous_flow = corporate_auth._flow
        self._previous_provider = authorization._registered_provider
        corporate_auth.register_flow(corporate_auth.AppCloudDDOAuthFlow())
        authorization.register_identity_provider(corporate_auth.CorporateIdentityProvider())

    def tearDown(self):
        from internal_api import authorization
        corporate_auth.register_flow(self._previous_flow)
        authorization.register_identity_provider(self._previous_provider)
        self._env.stop()
        self._temp.cleanup()

    def test_redirect_uri_must_match_runtime_environment(self):
        import os
        from fastapi import HTTPException
        with patch.dict(os.environ, {
                'ECOAICLE_ENVIRONMENT': 'production',
                'ECOAICLE_ADMIN_ORIGIN': 'https://ecocaicle.appclouddd.com',
                'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'https://ecocaicle.appclouddd.com/auth/callback'}):
            client_id, redirect_uri = corporate_auth._oauth_profile()
        self.assertEqual(client_id, 'mock-client-id')
        self.assertEqual(redirect_uri, 'https://ecocaicle.appclouddd.com/auth/callback')
        with patch.dict(os.environ, {
                'ECOAICLE_ENVIRONMENT': 'production',
                'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'http://localhost:3002/auth/callback'}):
            with self.assertRaises(HTTPException):
                corporate_auth._oauth_profile()

    def test_callback_profile_is_environment_owned_and_same_origin(self):
        import os
        from fastapi import HTTPException
        # A different registered deployment can be configured without source edits.
        with patch.dict(os.environ, {
                'ECOAICLE_ENVIRONMENT': 'production',
                'ECOAICLE_ADMIN_ORIGIN': 'https://configured.example',
                'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': 'https://configured.example/auth/callback'}):
            self.assertEqual(corporate_auth._oauth_profile()[1], 'https://configured.example/auth/callback')
            for redirect in ('https://attacker.example/auth/callback',
                             'https://configured.example/auth/callback?next=https://attacker.example',
                             'https://configured.example/auth/callback#fragment',
                             'https://configured.example/auth/callback/',
                             'http://configured.example/auth/callback', ''):
                with self.subTest(redirect=redirect), patch.dict(os.environ, {
                        'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': redirect}):
                    with self.assertRaises(HTTPException):
                        corporate_auth._oauth_profile()
        for environment, origin in (
                ('production', 'http://localhost:3002'),
                ('development', 'https://ecocaicle.appclouddd.com'),
                ('production', 'https://user:password@configured.example'),
                ('production', 'https://configured.example/unexpected-path'),
                ('production', 'https://configured.example?query=value'),
                ('test', 'http://localhost:3002')):
            with self.subTest(environment=environment, origin=origin), patch.dict(os.environ, {
                    'ECOAICLE_ENVIRONMENT': environment, 'ECOAICLE_ADMIN_ORIGIN': origin,
                    'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': origin + '/auth/callback'}):
                with self.assertRaises(HTTPException):
                    corporate_auth._oauth_profile()

    def test_production_registered_callback_pkce_exchange_and_secure_session(self):
        import os
        from internal_api.database import connect_database
        origin = 'https://ecocaicle.appclouddd.com'
        redirect = origin + '/auth/callback'
        with patch.dict(os.environ, {
                'ECOAICLE_ENVIRONMENT': 'production', 'ECOAICLE_ADMIN_ORIGIN': origin,
                'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': redirect}):
            state, cookie = self.start_flow()
            db = connect_database()
            verifier = db.execute('SELECT code_verifier FROM corporate_oauth_transactions WHERE state_hash=?',
                                  (corporate_auth._digest(state),)).fetchone()[0]
            db.close()
            with patch.object(corporate_auth, '_exchange_code', return_value={
                    'access_token': 'private-token', 'token_type': 'Bearer'}) as exchange, \
                 patch.object(corporate_auth, '_get_user_profile', return_value={
                    'id': 'private-subject', 'username': 'private-user'}) as userinfo:
                status, headers, _ = self.callback(state, cookie)
                self.assertEqual(status, 303)
                self.assertEqual(headers['location'], '/back-office')
                exchange.assert_called_once_with('mock-code', 'mock-client-id', redirect, verifier)
                userinfo.assert_called_once_with('private-token')
                for flag in ('Secure', 'HttpOnly', 'SameSite=lax', 'Path=/'):
                    self.assertIn(flag, headers['set-cookie'])
                self.assertNotIn('private-token', str(headers))
                session = headers['set-cookie'].split(';', 1)[0]
                status, _, identity = asyncio.run(asgi_request('GET', '/auth/me', headers={'cookie': session}))
                self.assertEqual(status, 200)
                self.assertEqual(identity['issuer'], 'appclouddd')
                self.assertEqual(asyncio.run(asgi_request('POST', '/auth/logout', headers={
                    'cookie': session, 'origin': origin, 'x-csrf-token': identity['csrf_token']}))[0], 200)
                self.assertEqual(asyncio.run(asgi_request('GET', '/auth/me', headers={'cookie': session}))[0], 401)
                self.assertEqual(self.callback(state, cookie)[1]['location'], '/login?error=invalid_state')
                exchange.assert_called_once()

    def test_localhost_production_mismatch_fails_before_creating_a_transaction(self):
        import os
        from internal_api.database import connect_database
        origin = 'https://ecocaicle.appclouddd.com'
        # Reproduce the deployed development profile rejecting the public Origin.
        status, _, body = asyncio.run(asgi_request('POST', '/auth/sso-start', headers={'origin': origin}))
        self.assertEqual(status, 403)
        self.assertEqual(body['detail']['error'], 'invalid_origin')
        with patch.dict(os.environ, {
                'ECOAICLE_ADMIN_ORIGIN': origin,
                'ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI': origin + '/auth/callback'}):
            status, headers, body = asyncio.run(asgi_request('POST', '/auth/sso-start', headers={'origin': origin}))
            self.assertEqual(status, 503)  # Public development mode is not a secure production profile.
            self.assertNotIn('set-cookie', headers)
        db = connect_database()
        self.assertEqual(db.execute('SELECT count(*) FROM corporate_oauth_transactions').fetchone()[0], 0)
        db.close()

    def start_flow(self):
        import os
        status, headers, body = asyncio.run(asgi_request(
            'POST', '/auth/sso-start', headers={'origin': os.environ['ECOAICLE_ADMIN_ORIGIN']}))
        self.assertEqual(status, 200)
        from urllib.parse import parse_qs, urlsplit
        authorization_url = urlsplit(body['authorization_url'])
        query = parse_qs(authorization_url.query)
        self.assertEqual(authorization_url.scheme, 'https')
        self.assertEqual(authorization_url.netloc, 'accounts.appclouddd.com')
        self.assertEqual(query['response_type'], ['code'])
        self.assertEqual(query['client_id'], ['mock-client-id'])
        self.assertEqual(query['redirect_uri'], [os.environ['ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI']])
        self.assertEqual(query['scope'], ['openid'])
        self.assertEqual(query['code_challenge_method'], ['S256'])
        for flag in ('HttpOnly', 'SameSite=lax', 'Path=/auth/callback'):
            self.assertIn(flag, headers['set-cookie'])
        if os.environ['ECOAICLE_ENVIRONMENT'] == 'production':
            self.assertIn('Secure', headers['set-cookie'])
        cookie = headers['set-cookie'].split(';', 1)[0]
        state = query['state'][0]
        db = __import__('internal_api.database', fromlist=['connect_database']).connect_database()
        row = db.execute('SELECT code_verifier FROM corporate_oauth_transactions WHERE state_hash=?',
                         (corporate_auth._digest(state),)).fetchone()
        db.close()
        self.assertIsNotNone(row)
        self.assertEqual(corporate_auth.pkce_challenge(row['code_verifier']), query['code_challenge'][0])
        return state, cookie

    def callback(self, state, cookie):
        return asyncio.run(asgi_request(
            'GET', f'/auth/callback?code=mock-code&state={state}',
            headers={'cookie': cookie, 'host': 'localhost:3002'}))

    def test_pkce_exchange_identity_retrieval_and_back_office_access(self):
        from internal_api.database import connect_database

        state, cookie = self.start_flow()
        with patch.object(corporate_auth, '_exchange_code', return_value={
                'access_token': 'mock-access-token', 'token_type': 'Bearer', 'expires_in': 1200}) as exchange, \
             patch.object(corporate_auth, '_get_user_profile', return_value={
                'id': 'mock-subject', 'username': 'mock.user'}) as userinfo:
            status, headers, _ = self.callback(state, cookie)
        self.assertEqual(status, 303)
        self.assertEqual(headers['location'], '/back-office')
        exchange.assert_called_once_with('mock-code', 'mock-client-id',
                                         'http://localhost:3002/auth/callback', ANY)
        userinfo.assert_called_once_with('mock-access-token')
        self.assertNotIn('mock-access-token', headers.get('set-cookie', ''))
        session_cookie = headers['set-cookie'].split(';', 1)[0]
        self.assertTrue(session_cookie.startswith('ecoaicle_session='))
        status, _, identity = asyncio.run(asgi_request('GET', '/auth/me', headers={'cookie': session_cookie}))
        self.assertEqual(status, 200)
        self.assertEqual(identity['subject'], 'mock-subject')
        self.assertEqual(identity['role'], 'administrator')
        self.assertEqual(asyncio.run(asgi_request('GET', '/admin/ai/providers',
                                                headers={'cookie': session_cookie}))[0], 200)
        for flag in ('HttpOnly', 'SameSite=lax', 'Path=/'):
            self.assertIn(flag, headers['set-cookie'])
        self.assertEqual(headers['cache-control'], 'no-store')
        self.assertEqual(headers['referrer-policy'], 'no-referrer')
        # Mutations still require origin and CSRF, and logout revokes the session.
        logout_headers = {'cookie': session_cookie, 'origin': 'http://localhost:3002'}
        self.assertEqual(asyncio.run(asgi_request('POST', '/auth/logout', headers=logout_headers))[0], 403)
        logout_headers['x-csrf-token'] = identity['csrf_token']
        self.assertEqual(asyncio.run(asgi_request('POST', '/auth/logout', headers={
            **logout_headers, 'origin': 'https://untrusted.invalid'}))[0], 403)
        db = connect_database()
        self.assertEqual(db.execute('SELECT count(*) FROM corporate_oauth_transactions').fetchone()[0], 0)
        self.assertEqual(db.execute('SELECT count(*) FROM corporate_sessions').fetchone()[0], 1)
        self.assertEqual(db.execute('SELECT count(*) FROM admin_sessions').fetchone()[0], 0)
        db.close()
        self.assertEqual(asyncio.run(asgi_request('POST', '/auth/logout', headers=logout_headers))[0], 200)
        self.assertEqual(asyncio.run(asgi_request('GET', '/auth/me', headers={'cookie': session_cookie}))[0], 401)
        self.assertEqual(asyncio.run(asgi_request('GET', '/admin/ai/providers'))[0], 401)

    def test_any_corporate_role_is_ignored_and_state_is_single_use(self):
        from internal_api.database import connect_database
        state, cookie = self.start_flow()
        with patch.object(corporate_auth, '_exchange_code', return_value={
                'access_token': 'mock-access-token', 'token_type': 'Bearer'}) as exchange, \
             patch.object(corporate_auth, '_get_user_profile', return_value={
                'id': 'mock-subject', 'username': 'mock.user', 'role': 'unconfirmed-role'}):
            status, headers, _ = self.callback(state, cookie)
            self.assertEqual(status, 303)
            self.assertEqual(headers['location'], '/back-office')
            self.assertIn('ecoaicle_session=', headers.get('set-cookie', ''))
            # Replaying the consumed state cannot perform another exchange or create a session.
            replay_status, replay_headers, _ = self.callback(state, cookie)
        self.assertEqual(replay_status, 303)
        self.assertEqual(replay_headers['location'], '/login?error=invalid_state')
        exchange.assert_called_once()
        db = connect_database()
        self.assertEqual(db.execute('SELECT count(*) FROM corporate_sessions').fetchone()[0], 1)
        db.close()

    def test_missing_or_arbitrary_role_claims_do_not_restrict_access(self):
        for claims in ({}, {'role': None}, {'role': 'private-member'},
                       {'role': ['private-role']}, {'role': {'name': 'private-role'}},
                       {'role': 123}, {'role': 'private-\nrole'}):
            with self.subTest(claims=claims):
                state, cookie = self.start_flow()
                with patch.object(corporate_auth, '_exchange_code', return_value={
                        'access_token': 'private-token', 'token_type': 'Bearer'}), \
                     patch.object(corporate_auth, '_get_user_profile', return_value={
                         'id': 'private-id', 'username': 'private-user', **claims}), \
                     self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
                    status, headers, _ = self.callback(state, cookie)
                self.assertEqual(status, 303)
                self.assertEqual(headers['location'], '/back-office')
                self.assertIn('ecoaicle_session=', headers.get('set-cookie', ''))
                self.assertNotIn('private-', '\n'.join(logs.output))

    def test_invalid_identities_never_create_sessions_or_log_claims(self):
        from internal_api.database import connect_database
        for profile in ({'id': 'private-id'}, {'username': 'private-user'},
                        {'id': True, 'username': 'private-user'},
                        {'id': 'private-id', 'username': '   '},
                        {'id': 'private-\nid', 'username': 'private-user'}):
            with self.subTest(profile=profile):
                state, cookie = self.start_flow()
                with patch.object(corporate_auth, '_exchange_code', return_value={
                        'access_token': 'private-token', 'token_type': 'Bearer'}), \
                     patch.object(corporate_auth, '_get_user_profile', return_value=profile), \
                     self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
                    status, headers, _ = self.callback(state, cookie)
                self.assertEqual(status, 303)
                self.assertEqual(headers['location'], '/login?error=unauthorized')
                self.assertNotIn('ecoaicle_session=', headers.get('set-cookie', ''))
                output = '\n'.join(logs.output)
                for expected in ('stage=token_exchange outcome=success', 'identity_valid=False'):
                    self.assertIn(expected, output)
                self.assertNotIn('private-', output)
        db = connect_database()
        try:
            self.assertEqual(db.execute('SELECT count(*) FROM corporate_sessions').fetchone()[0], 0)
        finally:
            db.close()

    def test_invalid_token_and_provider_failures_remain_rejected(self):
        cases = [
            ({'access_token': 'private-token', 'token_type': 'Basic'}, None, 'signin_failed'),
            (ValueError('private-code private-token'), None, 'signin_unavailable'),
            ({'access_token': 'private-token', 'token_type': 'Bearer'},
             ValueError('private-profile'), 'signin_unavailable'),
        ]
        for token, profile_error, reason in cases:
            with self.subTest(reason=reason):
                state, cookie = self.start_flow()
                exchange_kwargs = {'side_effect': token} if isinstance(token, Exception) else {'return_value': token}
                with patch.object(corporate_auth, '_exchange_code', **exchange_kwargs), \
                     patch.object(corporate_auth, '_get_user_profile', side_effect=profile_error) as userinfo, \
                     self.assertLogs(corporate_auth.__name__, level='INFO') as logs:
                    status, headers, _ = self.callback(state, cookie)
                self.assertEqual(status, 303)
                self.assertEqual(headers['location'], '/login?error=' + reason)
                self.assertNotIn('ecoaicle_session=', headers.get('set-cookie', ''))
                self.assertNotIn('private-', '\n'.join(logs.output))
                if profile_error is None:
                    userinfo.assert_not_called()

    def test_invalid_state_never_exchanges_code(self):
        from internal_api.database import connect_database
        state, cookie = self.start_flow()
        wrong_state = corporate_auth.new_state()
        with patch.object(corporate_auth, '_exchange_code') as exchange:
            status, headers, _ = self.callback(wrong_state, cookie)
        self.assertEqual(status, 303)
        self.assertEqual(headers['location'], '/login?error=invalid_state')
        exchange.assert_not_called()
        # The genuine transaction remains valid because a wrong state cannot consume it.
        self.assertTrue(corporate_auth.valid_state(state, state))
        db = connect_database()
        self.assertEqual(db.execute('SELECT count(*) FROM corporate_oauth_transactions').fetchone()[0], 1)
        db.close()

    def test_browser_binding_cookie_is_required(self):
        from internal_api.database import connect_database
        state, cookie = self.start_flow()
        wrong_cookie = f"{corporate_auth.TRANSACTION_COOKIE}={corporate_auth.new_state()}"
        with patch.object(corporate_auth, '_exchange_code') as exchange:
            status, headers, _ = self.callback(state, wrong_cookie)
        self.assertEqual(status, 303)
        self.assertEqual(headers['location'], '/login?error=invalid_state')
        exchange.assert_not_called()
        db = connect_database()
        self.assertEqual(db.execute('SELECT count(*) FROM corporate_oauth_transactions').fetchone()[0], 1)
        db.close()
