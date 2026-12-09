import { NextResponse } from 'next/server.js';
import { sessionHeaders } from './adminProxy.js';

const BASE_URL = process.env.MODEL_BASE_URL || 'http://127.0.0.1:8001';

export function scanHistoryError(error, message, status) {
  return NextResponse.json({ error, message }, { status, headers: { 'Cache-Control': 'no-store' } });
}

export function scanHistoryRequestAllowed() {
  return process.env.ECOAICLE_SCAN_HISTORY_ENABLED === '1';
}

export async function proxyScanHistory(request, suffix = '') {
  if (!scanHistoryRequestAllowed(request)) {
    if (process.env.NODE_ENV === 'development') {
      console.warn('[ScanHistoryProxy] request returned 404 before upstream fetch', {
        stage: 'proxy_guard',
        requestIpPresent: Boolean(request.ip),
        host: request.headers.get('host'),
        origin: request.headers.get('origin'),
      });
    }
    return scanHistoryError('scan_history_unavailable', 'Scan history is unavailable.', 404);
  }
  const upstream = new URL(`/scan-history${suffix}`, BASE_URL);
  upstream.search = new URL(request.url).search;
  try {
    const response = await fetch(upstream, {
      cache: 'no-store', headers: sessionHeaders(request), redirect: 'error',
      signal: AbortSignal.timeout(15_000),
    });
    if (process.env.NODE_ENV === 'development' && response.status === 404) {
      console.warn('[ScanHistoryProxy] upstream returned 404', { path: upstream.pathname });
    }
    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      return NextResponse.json(await response.json(), {
        status: response.status,
        headers: { 'Cache-Control': 'no-store' },
      });
    }
    return new NextResponse(await response.arrayBuffer(), {
      status: response.status,
      headers: {
        'Content-Type': contentType || 'application/octet-stream',
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
      },
    });
  } catch (error) {
    return scanHistoryError('scan_history_unavailable', 'Scan history service is unavailable.', 502);
  }
}
