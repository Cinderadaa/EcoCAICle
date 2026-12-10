import test from 'node:test';
import assert from 'node:assert/strict';
import { GET } from '../../../Frontend/app/auth/callback/route.js';

const tx = 'A'.repeat(43);
const productionOrigin = 'https://ecocaicle.appclouddd.com';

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
    const request = new Request(`${productionOrigin}/auth/callback?code=private-code&state=sample-state`, {
      headers: { cookie: `ecoaicle_session=${'B'.repeat(43)}; other=value; ecoaicle_oauth_tx=${tx}` },
    });
    const response = await GET(request);
    assert.equal(response.status, 303);
    assert.equal(response.headers.get('location'), '/back-office');
    assert.equal(response.headers.get('cache-control'), 'no-store');
    assert.equal(captured.url.origin, 'http://backend.internal:8001');
    assert.equal(captured.url.pathname, '/auth/callback');
    assert.equal(captured.url.searchParams.get('state'), 'sample-state');
    assert.equal(captured.url.searchParams.get('code'), 'private-code');
    assert.equal(captured.options.headers.Cookie, `ecoaicle_oauth_tx=${tx}`);
    assert.equal(captured.options.redirect, 'manual');
    const cookies = response.headers.getSetCookie();
    assert.equal(cookies.length, 2);
    assert.match(cookies[0], /ecoaicle_oauth_tx=/);
    assert.match(cookies[1], /ecoaicle_session=/);
    assert.doesNotMatch(response.headers.get('set-cookie'), /private-code|sample-state/);
  } finally {
    globalThis.fetch = originalFetch;
    if (originalBase === undefined) delete process.env.MODEL_BASE_URL;
    else process.env.MODEL_BASE_URL = originalBase;
  }
});

test('callback failure stays relative behind a proxy and allows both backend provider deadlines', async () => {
  const originalFetch = globalThis.fetch;
  const originalTimeout = AbortSignal.timeout;
  let timeout;
  AbortSignal.timeout = (milliseconds) => {
    timeout = milliseconds;
    return new AbortController().signal;
  };
  globalThis.fetch = async () => { throw new Error('private provider failure'); };
  try {
    const response = await GET(new Request('http://localhost:3002/auth/callback?code=private-code&state=private-state', {
      headers: { 'x-forwarded-host': 'attacker.example', 'x-forwarded-proto': 'https' },
    }));
    assert.equal(timeout, 25_000);
    assert.equal(response.status, 303);
    assert.equal(response.headers.get('location'), '/login?error=signin_unavailable');
    assert.equal(new URL(response.headers.get('location'), productionOrigin).origin, productionOrigin);
    assert.equal(response.headers.get('cache-control'), 'no-store');
    assert.equal(response.headers.get('referrer-policy'), 'no-referrer');
    assert.doesNotMatch(response.headers.get('location'), /localhost|attacker|private-/);
    assert.equal(response.headers.get('set-cookie'), null);
  } finally {
    globalThis.fetch = originalFetch;
    AbortSignal.timeout = originalTimeout;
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
    assert.equal(response.headers.get('location'), '/login?error=signin_unavailable');
    assert.doesNotMatch(response.headers.get('location'), /secret-code|secret-state/);
  } finally {
    globalThis.fetch = originalFetch;
    if (originalBase === undefined) delete process.env.MODEL_BASE_URL;
    else process.env.MODEL_BASE_URL = originalBase;
  }
});
