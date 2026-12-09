import assert from 'node:assert/strict';
import test from 'node:test';
import { GET } from '../../app/api/review/[...path]/route.js';

test('Review proxy forwards reviewer token to the internal backend', async () => {
  const originalFetch = globalThis.fetch;
  const previousBackend = process.env.BACKEND_BASE_URL;
  const previousReviewer = process.env.ECOCAICLE_REVIEWER_TOKEN;
  let received;
  process.env.BACKEND_BASE_URL = 'http://backend:8001';
  process.env.ECOCAICLE_REVIEWER_TOKEN = 'reviewer-test-token';
  globalThis.fetch = async (url, options) => {
    received = { url: String(url), options };
    return new Response(JSON.stringify({ pending_reviews: 0 }), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const request = new Request('http://kiosk.example/api/review/metrics', { headers: { host: 'kiosk.example' } });
    const response = await GET(request, { params: { path: ['metrics'] } });
    assert.equal(response.status, 200);
    assert.equal(received.url, 'http://backend:8001/review/metrics');
    assert.equal(received.options.headers.get('X-Reviewer-Token'), 'reviewer-test-token');
  } finally {
    globalThis.fetch = originalFetch;
    if (previousBackend === undefined) delete process.env.BACKEND_BASE_URL; else process.env.BACKEND_BASE_URL = previousBackend;
    if (previousReviewer === undefined) delete process.env.ECOCAICLE_REVIEWER_TOKEN; else process.env.ECOCAICLE_REVIEWER_TOKEN = previousReviewer;
  }
});

test('Review proxy allows a normal browser host', async () => {
  const previousReviewer = process.env.ECOCAICLE_REVIEWER_TOKEN;
  const previousFetch = globalThis.fetch;
  process.env.ECOCAICLE_REVIEWER_TOKEN = 'reviewer-test-token';
  globalThis.fetch = async () => new Response(JSON.stringify({ pending_reviews: 0 }), { status: 200, headers: { 'content-type': 'application/json' } });
  try {
    const request = new Request('http://kiosk.example/api/review/metrics', { headers: { host: 'kiosk.example' } });
    const response = await GET(request, { params: { path: ['metrics'] } });
    assert.equal(response.status, 200);
  } finally {
    globalThis.fetch = previousFetch;
    if (previousReviewer === undefined) delete process.env.ECOCAICLE_REVIEWER_TOKEN; else process.env.ECOCAICLE_REVIEWER_TOKEN = previousReviewer;
  }
});
