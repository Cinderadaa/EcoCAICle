import { createRequire } from 'node:module';

const require = createRequire(new URL('../../../Frontend/package.json', import.meta.url));
const { test: base, expect } = require('@playwright/test');

// Browser requests may reach only the disposable local test servers. Individual
// tests register more-specific route mocks after this safety net.
export const test = base.extend({
  context: async ({ context }, use) => {
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (!['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) {
        await route.abort('blockedbyclient');
        throw new Error(`External browser networking prohibited: ${url.origin}`);
      }
      await route.continue();
    });
    await use(context);
  },
});
export { expect };

export async function authenticateAdmin(page) {
  const session = process.env.ECOAICLE_E2E_SESSION;
  if (!session) throw new Error('Use the isolated run_back_office_e2e.py runner to provision a test administrator session.');
  await page.context().addCookies([{ name: 'ecoaicle_session', value: session,
    url: process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:3002', httpOnly: true, sameSite: 'Strict' }]);
}

export const scan = {
  request_id: 'e2e-paper', timestamp: '2026-01-01T12:00:00Z',
  object_name_th: 'กล่องกระดาษ', waste_category: 'paper', confidence: 0.95,
  status: 'success', classification_status: 'confirmed', location_id: 'ICT-001',
  bin_number: 4, bin_name: 'กระดาษ', image_available: false,
  review: { status: 'pending', revision: 0 },
  top_candidates: [{ waste_category: 'paper', object_name_th: 'กล่องกระดาษ', confidence: 0.95 }],
};

export function result(category = 'paper', number = 4, name = 'กระดาษ') {
  return {
    request_id: `e2e-${category}`, status: 'success', classification_status: 'confirmed',
    prediction: { wasteType: category, itemNameTh: name, confidence: 0.95 },
    mappedBin: { id: `test-${number}`, number, nameTh: name, wasteType: category, fallback: false },
  };
}

export async function seedResult(page, payload) {
  await page.addInitScript((value) => {
    if (location.pathname === '/result') sessionStorage.setItem('tt:last', value);
  }, JSON.stringify(payload));
  await page.goto('/result');
}

// Every review request, including mutations, is intercepted: no real annotations are changed.
export async function mockReview(page, { items = [scan], status = 200, onAnnotation } = {}) {
  await page.route('**/api/review/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.includes('/annotations/')) {
      onAnnotation?.(route.request().postDataJSON());
      return route.fulfill({ json: { ok: true } });
    }
    if (status !== 200) return route.fulfill({ status, json: { message: 'Review service unavailable' } });
    return route.fulfill({ json: path.endsWith('/metrics') ? {
      total_scans: 1, pending_reviews: 1, reviewed_samples: 0,
      categories: ['paper', 'glass', 'unknown'],
      classification_accuracy: { value: 0.95 }, bin_recommendation_accuracy: { value: 1 },
    } : { items } });
  });
}
