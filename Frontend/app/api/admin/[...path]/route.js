import { proxyAdmin } from '../../../../src/lib/adminProxy.js';
export const dynamic = 'force-dynamic';

function allowedPath(params, method) {
  const path = params?.path?.join('/');
  const allowed = {
    GET: ['ai/providers', 'ai/configuration', 'ai/configuration/history'],
    PUT: ['ai/configuration'], POST: ['ai/test-connection'],
  };
  return allowed[method]?.includes(path) ? `/admin/${path}` : null;
}
async function proxy(request, { params }) {
  const path = allowedPath(params, request.method);
  if (!path) return new Response(null, { status: 404 });
  return proxyAdmin(request, path);
}
export const GET = proxy;
export const PUT = proxy;
export const POST = proxy;
