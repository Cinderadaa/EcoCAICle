import { test, expect } from '@playwright/test';
import { authenticateAdmin } from './helpers.js';

test('unauthenticated administrative pages redirect and APIs reject access', async ({ page }) => {
  for (const path of ['/back-office', '/scan-history', '/review', '/review/errors']) {
    await page.goto(path);
    await expect(page).toHaveURL('/login');
  }
  for (const path of ['/api/admin/ai/configuration', '/api/review/metrics', '/api/scan-history']) {
    const response = await page.request.get(path);
    expect(response.status()).toBe(401);
  }
});

test('corporate login is single-button and fails closed without registration', async ({ page }) => {
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: 'Administration Portal' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'EcoAICle', exact: true })).toBeVisible();
  await expect(page.locator('input')).toHaveCount(0);
  await expect(page.getByRole('button')).toHaveCount(1);
  await page.getByRole('button', { name: 'Sign in with Corporate SSO', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Administration Portal' }).getByRole('alert')).toContainText('Corporate sign-in is unavailable');
  await expect(page).toHaveURL('/login');
  expect((await page.request.post('/api/auth/login', { data: {} })).status()).toBe(404);
});

test('development session fixture, configuration save/history and logout', async ({ page }) => {
  // Separate development-only session: logout must not revoke the shared fixture.
  // This directly exercises the isolated backend, never a local login UI.
  expect(process.env.ECOAICLE_ENVIRONMENT).toBe('test');
  const login = await page.request.post(`${process.env.MODEL_BASE_URL}/auth/login`, {
    headers: { Origin: process.env.ECOAICLE_ADMIN_ORIGIN },
    data: { username: 'e2e-reviewer', password: process.env.ECOAICLE_E2E_PASSWORD },
  });
  expect(login.status()).toBe(200);
  await page.goto('/back-office');
  await expect(page.getByRole('heading', { name: 'AI Configuration', exact: true })).toBeVisible();
  await expect(page.getByText(/Azure OpenAI requirements/)).toBeVisible();
  await expect(page.getByText(/No Azure deployment is configured/i)).toBeVisible();
  await page.getByLabel('Request timeout (5–180 seconds)').fill('70');
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('Configuration saved');
  await page.reload();
  await expect(page.getByLabel('Request timeout (5–180 seconds)')).toHaveValue('70');
  await expect(page.locator('tbody')).toContainText('update');
  await page.getByRole('button', { name: 'Logout', exact: true }).click();
  await expect(page).toHaveURL('/login');
  expect((await page.request.get('/api/admin/ai/configuration')).status()).toBe(401);
});

test('connection button uses mocked metadata test and displays feedback', async ({ page }) => {
  await authenticateAdmin(page);
  await page.route('**/api/admin/ai/test-connection', (route) => {
    expect(route.request().postDataJSON()).not.toHaveProperty('image');
    return route.fulfill({ json: { ok: true, message: 'Mocked metadata check; no inference performed.' } });
  });
  await page.goto('/back-office');
  await expect(page.getByRole('combobox', { name: 'AI provider', exact: true })).toBeVisible();
  await expect(page.getByRole('option', { name: /Azure OpenAI/ })).toBeEnabled();
  await page.getByRole('button', { name: 'Test connection (no images)', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('Mocked metadata check');
});
