import { proxyAdmin } from '../../../../src/lib/adminProxy.js';
export const dynamic = 'force-dynamic';

export async function GET(request, { params }) {
  if (!['me', 'sso-callback'].includes(params.action)) return new Response(null, { status: 404 });
  return proxyAdmin(request, `/auth/${params.action}`);
}
export async function POST(request, { params }) {
  if (!['sso-start', 'logout'].includes(params.action)) return new Response(null, { status: 404 });
  return proxyAdmin(request, `/auth/${params.action}`);
}
