export const dynamic = 'force-dynamic';

const COOKIE_NAME = 'ecoaicle_oauth_tx';
const SAFE_CALLBACK_TARGETS = new Set(['/back-office', '/login?error=signin_failed', '/login?error=invalid_state', '/login?error=unauthorized', '/login?error=signin_unavailable']);

function transactionCookie(request) {
  const raw = request.headers.get('cookie') || '';
  const value = raw.split(';').map((part) => part.trim())
    .find((part) => part.startsWith(`${COOKIE_NAME}=`))?.slice(COOKIE_NAME.length + 1);
  return value && /^[A-Za-z0-9_-]{43}$/.test(value) ? `${COOKIE_NAME}=${value}` : '';
}

function safeTarget(location) {
  if (!location || !location.startsWith('/') || location.startsWith('//')) return null;
  return SAFE_CALLBACK_TARGETS.has(location) ? location : null;
}

function failureRedirect(request) {
  return new Response(null, { status: 303, headers: {
    Location: new URL('/login?error=signin_unavailable', request.url).toString(),
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'no-referrer',
  } });
}

export async function GET(request) {
  const upstream = new URL('/auth/callback', process.env.MODEL_BASE_URL || 'http://127.0.0.1:8001');
  upstream.search = new URL(request.url).search;
  const cookie = transactionCookie(request);
  try {
    const response = await fetch(upstream, {
      method: 'GET',
      headers: cookie ? { Cookie: cookie } : {},
      cache: 'no-store',
      redirect: 'manual',
      signal: AbortSignal.timeout(15_000),
    });
    const target = safeTarget(response.headers.get('location'));
    if (response.status !== 303 || !target) return failureRedirect(request);
    const headers = new Headers({
      Location: target,
      'Cache-Control': 'no-store',
      'Referrer-Policy': 'no-referrer',
    });
    const cookies = response.headers.getSetCookie?.() || [];
    if (cookies.length) {
      for (const value of cookies) headers.append('Set-Cookie', value);
    } else {
      const cookieHeader = response.headers.get('set-cookie');
      if (cookieHeader) headers.append('Set-Cookie', cookieHeader);
    }
    return new Response(null, { status: 303, headers });
  } catch {
    return failureRedirect(request);
  }
}
