// Forward browser session proof only. Never synthesize backend reviewer credentials.
export function sessionHeaders(request) {
  const headers = new Headers();
  const raw = request.headers.get('cookie') || '';
  const session = raw.split(';').map((part) => part.trim()).find((part) => /^ecoaicle_session=[A-Za-z0-9_-]{43}$/.test(part));
  if (session) headers.set('Cookie', session);
  for (const name of ['origin', 'x-csrf-token']) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  return headers;
}

export async function boundedText(request, maxBytes = 8192) {
  const reader = request.body?.getReader();
  if (!reader) return '';
  const chunks = [];
  let size = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > maxBytes) { await reader.cancel(); throw new RangeError('request_too_large'); }
    chunks.push(value);
  }
  return new TextDecoder().decode(Buffer.concat(chunks));
}

export async function proxyAdmin(request, path) {
  const headers = sessionHeaders(request);
  const method = request.method;
  if (method !== 'GET') headers.set('Content-Type', 'application/json');
  try {
    const upstream = new URL(path, process.env.MODEL_BASE_URL || 'http://127.0.0.1:8001');
    upstream.search = new URL(request.url).search;
    const response = await fetch(upstream, {
      method, headers, cache: 'no-store', redirect: 'error',
      body: method === 'GET' ? undefined : await boundedText(request,
        /^\/admin\/locations\/[A-Za-z0-9._-]+\/(?:draft|validate|simulate|publish|rulebook\/preview)$/.test(path) ? 1_048_576 : 8192),
      signal: AbortSignal.timeout(15_000),
    });
    const output = new Headers({ 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
    const cookie = response.headers.get('set-cookie');
    if (cookie) output.set('Set-Cookie', cookie);
    const retryAfter = response.headers.get('retry-after');
    if (retryAfter) output.set('Retry-After', retryAfter);
    return new Response(await response.text(), { status: response.status, headers: output });
  } catch (error) {
    if (error instanceof RangeError) return Response.json({ detail: { error: 'request_too_large' } }, { status: 413, headers: { 'Cache-Control': 'no-store' } });
    return Response.json({ detail: { error: 'administration_unavailable' } }, { status: 503, headers: { 'Cache-Control': 'no-store' } });
  }
}
