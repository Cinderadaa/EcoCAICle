import assert from 'node:assert/strict';
import test from 'node:test';
import { GET, POST } from '../../../Frontend/app/api/review/[...path]/route.js';

const token = 'a'.repeat(43);

test('Review proxy forwards session proof, never the shared reviewer credential', async () => {
  const previousFetch = globalThis.fetch;
  const previousModel = process.env.MODEL_BASE_URL;
  const previousReviewer = process.env.ECOCAICLE_REVIEWER_TOKEN;
  process.env.MODEL_BASE_URL = 'http://backend:8001';
  process.env.ECOCAICLE_REVIEWER_TOKEN = 'must-not-be-forwarded';
  let received;
  globalThis.fetch = async (url, options) => {
    received = { url: String(url), options };
    return Response.json({ pending_reviews: 0 });
  };
  try {
    const request = new Request('http://localhost:3002/api/review/metrics', {
      headers: { Cookie: `unrelated=secret; ecoaicle_session=${token}`, 'X-Reviewer-Token': 'forged' },
    });
    const response = await GET(request, { params: { path: ['metrics'] } });
    assert.equal(response.status, 200);
    assert.equal(received.url, 'http://backend:8001/review/metrics');
    assert.equal(received.options.headers.get('Cookie'), `ecoaicle_session=${token}`);
    assert.equal(received.options.headers.get('X-Reviewer-Token'), null);
    assert.equal(received.options.redirect, 'error');
  } finally {
    globalThis.fetch = previousFetch;
    if (previousModel === undefined) delete process.env.MODEL_BASE_URL; else process.env.MODEL_BASE_URL = previousModel;
    if (previousReviewer === undefined) delete process.env.ECOCAICLE_REVIEWER_TOKEN; else process.env.ECOCAICLE_REVIEWER_TOKEN = previousReviewer;
  }
});

test('Review proxy preserves backend authentication rejection for unauthenticated callers', async () => {
  const previous = globalThis.fetch;
  globalThis.fetch = async (_url, options) => {
    assert.equal(options.headers.get('Cookie'), null);
    assert.equal(options.headers.get('X-Reviewer-Token'), null);
    return Response.json({ detail: { error: 'authentication_required' } }, { status: 401 });
  };
  try {
    const response = await GET(new Request('http://localhost:3002/api/review/metrics'), { params: { path: ['metrics'] } });
    assert.equal(response.status, 401);
  } finally { globalThis.fetch = previous; }
});

test('Review mutations forward browser Origin and CSRF rather than generating proof', async () => {
  const previous = globalThis.fetch;
  globalThis.fetch = async (_url, options) => {
    assert.equal(options.headers.get('Origin'), 'http://localhost:3002');
    assert.equal(options.headers.get('X-CSRF-Token'), 'browser-proof');
    assert.equal(options.method, 'POST');
    return Response.json({ ok: true });
  };
  try {
    const response = await POST(new Request('http://localhost:3002/api/review/annotations/example', {
      method: 'POST', headers: { Cookie: `ecoaicle_session=${token}`, Origin: 'http://localhost:3002', 'X-CSRF-Token': 'browser-proof' }, body: '{}',
    }), { params: { path: ['annotations', 'example'] } });
    assert.equal(response.status, 200);
  } finally { globalThis.fetch = previous; }
});
