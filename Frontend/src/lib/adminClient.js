export async function adminRequest(path, options = {}) {
  const headers = new Headers(options.headers);
  if (options.method && options.method !== 'GET') {
    const session = await fetch('/api/auth/me', { cache: 'no-store' });
    if (!session.ok) throw new Error('Session expired. Please log in again.');
    const identity = await session.json();
    headers.set('X-CSRF-Token', identity.csrf_token);
    headers.set('Content-Type', 'application/json');
  }
  const response = await fetch(path, { ...options, headers, cache: 'no-store' });
  const body = await response.json();
  if (!response.ok) {
    const error = new Error(body?.detail?.message || body?.detail?.error || body?.message || body?.error || `Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return body;
}
