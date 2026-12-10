import test from 'node:test';
import assert from 'node:assert/strict';
import { GET } from '../../../Frontend/app/auth/callback/route.js';

const tx = 'A'.repeat(43);

test('public callback forwards only the transaction cookie and relays the backend session cookie', async () => {
  const originalFetch = globalThis.fetch;
  const originalBase = process.env.MODEL_BASE_URL;
  process.env.MODEL_BASE_URL = 'http://backend.internal:8001';
  let captured;
  globalThis.fetch = async (url, options) => {
    captured = { url: new URL(url), options };
    const headers = new Headers({ location: '/back-office' });
    headers.append('set-cookie', 'ecoaicle_oauth_tx=; Path=/auth/callback; Max-Age=0; HttpOnly; SameSite=Lax');
    headers.append('set-cookie', 'ecoaicle_session=opaque-session; Path=/; HttpOnly; SameSite=Lax');
    Object.defineProperty(headers, 'getSetCookie', { value: () => [
      'ecoaicle_oauth_tx=; Path=/auth/callback; Max-Age=0; HttpOnly; SameSite=Lax',
      'ecoaicle_session=opaque-session; Path=/; HttpOnly; SameSite=Lax',
    ] });
    return new Response(null, { status: 303, headers });
  };
  try {
    const request = new Request('https://frontend.example/auth/callback?code=private-code&state=sample-state', {
      headers: { cookie: `ecoaicle_session=${'B'.repeat(43)}; other=value; ecoaicle_oauth_tx=${tx}` },
    });
    const response = await GET(request);
    assert.equal(response.status, 303);
    assert.equal(response.headers.get('location'), '/back-office');
    assert.equal(response.headers.get('cache-control'), 'no-store');
    assert.equal(captured.url.origin, 'http://backend.internal:8001');
    assert.equal(captured.url.pathname, '/auth/callback');
    assert.equal(captured.url.searchParams.get('code'), 'private-code');
    assert.equal(captured.options.headers.Cookie, `ecoaicle_oauth_tx=${tx}`);
    assert.equal(captured.options.redirect, 'manual');
    assert.match(response.headers.get('set-cookie'), /ecoaicle_oauth_tx=/);
    assert.doesNotMatch(response.headers.get('set-cookie'), /private-code|sample-state/);
  } finally {
    globalThis.fetch = originalFetch;
    if (originalBase === undefined) delete process.env.MODEL_BASE_URL;
    else process.env.MODEL_BASE_URL = originalBase;
  }
});

test('callback rejects an upstream open redirect and does not expose callback parameters', async () => {
  const originalFetch = globalThis.fetch;
  const originalBase = process.env.MODEL_BASE_URL;
  process.env.MODEL_BASE_URL = 'http://backend.internal:8001';
  globalThis.fetch = async () => new Response(null, {
    status: 303, headers: { location: 'https://attacker.example/collect' },
  });
  try {
    const request = new Request('https://frontend.example/auth/callback?code=secret-code&state=secret-state');
    const response = await GET(request);
    assert.equal(response.status, 303);
    assert.equal(new URL(response.headers.get('location')).pathname, '/login');
    assert.doesNotMatch(response.headers.get('location'), /secret-code|secret-state/);
  } finally {
    globalThis.fetch = originalFetch;
    if (originalBase === undefined) delete process.env.MODEL_BASE_URL;
    else process.env.MODEL_BASE_URL = originalBase;
  }
});
