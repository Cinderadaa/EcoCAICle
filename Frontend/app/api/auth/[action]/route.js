import { proxyAdmin } from '../../../../src/lib/adminProxy.js';
export const dynamic = 'force-dynamic';

export async function GET(request, { params }) {
  if (!['me', 'sso-callback'].includes(params.action)) return new Response(null, { status: 404 });
  return proxyAdmin(request, `/auth/${params.action}`);
}
export async function POST(request, { params }) {
  // Dev-only local login is gated server-side by the isolated environment.
  if (params.action === 'dev-login') {
    if (process.env.ECOAICLE_ENVIRONMENT !== 'development' || process.env.ECOAICLE_LOCAL_AUTH_ENABLED !== '1') return new Response(null, { status: 404 });
    return proxyAdmin(request, '/auth/login');
  }
  if (!['sso-start', 'logout'].includes(params.action)) return new Response(null, { status: 404 });
  return proxyAdmin(request, `/auth/${params.action}`);
}
