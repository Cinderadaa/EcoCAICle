import { proxyAdmin } from '../../../../src/lib/adminProxy.js';
export const dynamic = 'force-dynamic';

function allowedPath(params, method) {
  const path = params?.path?.join('/');
  const staticAllowed = {
    GET: ['ai/providers', 'ai/configuration', 'ai/configuration/history', 'locations', 'audit-logs', 'mapping-schema'],
    PUT: ['ai/configuration'], POST: ['ai/test-connection'],
  };
  const configPath = /^locations\/[A-Za-z0-9._-]+(?:\/bins(?:\/[A-Za-z0-9._-]+)?|\/(?:draft|validate|simulate|publish)|\/versions(?:\/[A-Za-z0-9._-]+\/rollback)?)?$/;
  const kioskBase = 'locations/[A-Za-z0-9._-]+/kiosk';
  const kioskAllowed = {
    GET: new RegExp(`^${kioskBase}(?:/versions)?$`),
    PUT: new RegExp(`^${kioskBase}/draft$`),
    POST: new RegExp(`^${kioskBase}/(?:validate|publish|versions/[A-Za-z0-9_-]+/rollback)$`),
  };
  const rulebookPreview = method === 'POST' && /^locations\/[A-Za-z0-9._-]+\/rulebook\/preview$/.test(path);
  const collectionWrite = path === 'locations' && method === 'POST';
  return staticAllowed[method]?.includes(path) || configPath.test(path) || kioskAllowed[method]?.test(path) || rulebookPreview || collectionWrite
    ? `/admin/${path}` : null;
}
async function proxy(request, { params }) {
  const path = allowedPath(params, request.method);
  if (!path) return new Response(null, { status: 404 });
  return proxyAdmin(request, path);
}
export const GET = proxy;
export const PUT = proxy;
export const POST = proxy;
export const DELETE = proxy;
