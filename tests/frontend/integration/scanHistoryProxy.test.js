import assert from 'node:assert/strict';
import test from 'node:test';
import { proxyScanHistory } from '../../../Frontend/src/lib/scanHistoryProxy.js';

const request = (ip = '192.0.2.10') => ({
  ip,
  url: 'http://localhost:3002/api/scan-history?limit=1&offset=0',
  headers: new Headers({ host: 'localhost:3002', Cookie: `ecoaicle_session=${'c'.repeat(43)}` }),
});

test('Scan History proxy forwards the administrator session and query to the backend', async () => {
  const originalFetch = globalThis.fetch;
  const original = {
    enabled: process.env.ECOAICLE_SCAN_HISTORY_ENABLED,
  };
  let received;
  process.env.ECOAICLE_SCAN_HISTORY_ENABLED = '1';
  globalThis.fetch = async (url, options) => {
    received = { url: String(url), options };
    return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const response = await proxyScanHistory(request());
    assert.equal(response.status, 200);
    assert.equal(received.url, 'http://127.0.0.1:8001/scan-history?limit=1&offset=0');
    assert.equal(received.options.headers.get('Cookie'), `ecoaicle_session=${'c'.repeat(43)}`);
    assert.equal(received.options.headers.get('X-Reviewer-Token'), null);
  } finally {
    globalThis.fetch = originalFetch;
    for (const [key, value] of Object.entries({
      ECOAICLE_SCAN_HISTORY_ENABLED: original.enabled,
    })) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
  }
});

test('Scan History proxy allows a normal browser request without an IP allowlist', async () => {
  const original = process.env.ECOAICLE_SCAN_HISTORY_ENABLED;
  process.env.ECOAICLE_SCAN_HISTORY_ENABLED = '1';
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(JSON.stringify({ items: [], total: 0 }), { status: 200, headers: { 'content-type': 'application/json' } });
  try {
    const response = await proxyScanHistory(request('192.0.2.11'));
    assert.equal(response.status, 200);
  } finally {
    globalThis.fetch = previousFetch;
    if (original === undefined) delete process.env.ECOAICLE_SCAN_HISTORY_ENABLED; else process.env.ECOAICLE_SCAN_HISTORY_ENABLED = original;
  }
});
