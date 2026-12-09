import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';

export async function requireAdminPage() {
  const session = cookies().get('ecoaicle_session')?.value;
  if (!session || !/^[A-Za-z0-9_-]{43}$/.test(session)) redirect('/login');
  let identity;
  try {
    const response = await fetch(new URL('/auth/me', process.env.MODEL_BASE_URL || 'http://127.0.0.1:8001'), {
      headers: { Cookie: `ecoaicle_session=${session}` }, cache: 'no-store',
      redirect: 'error', signal: AbortSignal.timeout(5_000),
    });
    if (response.ok) identity = await response.json();
  } catch { /* Fail closed when the authentication service is unavailable. */ }
  if (identity?.role !== 'administrator') redirect('/login');
  return identity;
}
