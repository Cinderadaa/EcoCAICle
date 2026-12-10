import assert from 'node:assert/strict';
import test from 'node:test';
import { sessionHeaders, proxyAdmin } from '../../../Frontend/src/lib/adminProxy.js';
import { GET as authGET, POST as authPOST } from '../../../Frontend/app/api/auth/[action]/route.js';
import { GET as configGET, POST as configPOST } from '../../../Frontend/app/api/admin/[...path]/route.js';

const token = 'b'.repeat(43);

test('Session forwarding excludes unrelated cookies, credentials and forged identity headers', () => {
  const headers = sessionHeaders(new Request('http://localhost:3002', { headers: {
    Cookie: `other=secret; ecoaicle_session=${token}`, Authorization: 'Bearer forged',
    'X-Reviewer-Token': 'forged', 'X-Admin-Role': 'administrator', Origin: 'https://evil.example',
  } }));
  assert.equal(headers.get('Cookie'), `ecoaicle_session=${token}`);
  assert.equal(headers.get('Authorization'), null);
  assert.equal(headers.get('X-Reviewer-Token'), null);
  assert.equal(headers.get('X-Admin-Role'), null);
  assert.equal(headers.get('Origin'), 'https://evil.example');
});

test('Authentication and configuration proxies allow only explicit paths', async () => {
  const request = new Request('http://localhost:3002/api/auth/register');
  assert.equal((await authPOST(request, { params: { action: 'register' } })).status, 404);
  assert.equal((await authGET(request, { params: { action: 'login' } })).status, 404);
  assert.equal((await configGET(request, { params: { path: ['..', 'predict'] } })).status, 404);
  assert.equal((await configPOST(new Request(request.url, { method: 'POST', body: '{}' }), { params: { path: ['ai', 'configuration'] } })).status, 404);
});

test('Auth proxy preserves HttpOnly session cookie and backend rejection status', async () => {
  const previous = globalThis.fetch;
  globalThis.fetch = async (_url, options) => {
    assert.equal(options.headers.get('X-Reviewer-Token'), null);
    return Response.json({ role: 'administrator' }, { headers: {
      'Set-Cookie': `ecoaicle_session=${token}; HttpOnly; SameSite=strict; Path=/`,
    } });
  };
  try {
    const response = await proxyAdmin(new Request('http://localhost:3002/api/auth/login', {
      method: 'POST', headers: { Origin: 'http://localhost:3002' }, body: '{}',
    }), '/auth/login');
    assert.match(response.headers.get('set-cookie'), /HttpOnly/);
    assert.equal(response.headers.get('cache-control'), 'no-store');
  } finally { globalThis.fetch = previous; }
});
