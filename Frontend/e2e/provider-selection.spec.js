import { test, expect } from '@playwright/test';
import { authenticateAdmin } from './helpers.js';

// Catalog/approval below are browser-only fixtures, never real provider approval.
// The isolated backend runner continues to block all AI networking.
test('authorized administrator can select, test and save mocked Azure provider configuration', async ({ page }) => {
  await authenticateAdmin(page);
  let settings = { version: 1, provider: 'litellm', model: 'qwen3.8:27b', timeout_seconds: 60 };
  let saved;
  let probe;
  await page.route('**/api/admin/ai/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.endsWith('/providers')) return route.fulfill({ json: {
      providers: [
        { id: 'litellm', label: 'Qwen — internal LiteLLM', models: ['qwen3.8:27b'], enabled: true },
        { id: 'azure_openai', label: 'OpenAI — Azure POC integration', models: ['synthetic-test-deployment'], enabled: true },
      ], external_openai: { enabled: true, reason: 'Synthetic browser fixture only' },
    } });
    if (path.endsWith('/history')) return route.fulfill({ json: { items: [], limit: 20, offset: 0 } });
    if (path.endsWith('/test-connection')) {
      probe = request.postDataJSON();
      return route.fulfill({ json: { ok: true, message: 'Mocked synthetic text-only check; no image sent.' } });
    }
    if (path.endsWith('/configuration') && request.method() === 'PUT') {
      saved = request.postDataJSON();
      settings = { version: settings.version + 1, provider: saved.provider, model: saved.model, timeout_seconds: saved.timeout_seconds };
    }
    return route.fulfill({ json: settings });
  });
  await page.goto('/back-office');
  await page.getByRole('combobox', { name: 'AI provider', exact: true }).selectOption('azure_openai');
  await expect(page.getByRole('combobox', { name: 'Approved model / deployment', exact: true })).toHaveValue('synthetic-test-deployment');
  await page.getByLabel('Request timeout (5–180 seconds)').fill('45');
  await page.getByRole('button', { name: 'Test connection (no images)', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('Mocked synthetic text-only check');
  expect(probe).toEqual({ provider: 'azure_openai', model: 'synthetic-test-deployment', timeout_seconds: 45 });
  await page.getByRole('button', { name: 'Save configuration', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('Configuration saved');
  expect(saved).toEqual({ ...probe, expected_version: 1 });
  expect(saved).not.toHaveProperty('api_key');
  expect(saved).not.toHaveProperty('endpoint');
});

test('restricted Azure remains visible/selectable but cannot be saved or probed', async ({ page }) => {
  await authenticateAdmin(page);
  await page.route('**/api/admin/ai/**', async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith('/providers')) return route.fulfill({ json: {
      providers: [
        { id: 'litellm', label: 'Qwen — internal LiteLLM', models: ['qwen3.8:27b'], enabled: true, selectable: true, status: 'available', reason: 'Approved internal provider.' },
        { id: 'azure_openai', label: 'Azure OpenAI', models: ['synthetic-test-deployment'], enabled: false, selectable: true, status: 'restricted', reason: 'Synthetic fixture: external inference approval is off.' },
      ], external_openai: { enabled: false, status: 'restricted', reason: 'Synthetic fixture only.' },
    } });
    if (path.endsWith('/history')) return route.fulfill({ json: { items: [], limit: 20, offset: 0 } });
    return route.fulfill({ json: { version: 1, provider: 'litellm', model: 'qwen3.8:27b', timeout_seconds: 60 } });
  });
  await page.goto('/back-office');
  await page.getByRole('combobox', { name: 'AI provider', exact: true }).selectOption('azure_openai');
  await expect(page.getByRole('combobox', { name: 'Approved model / deployment', exact: true })).toHaveValue('synthetic-test-deployment');
  await expect(page.locator('.warning-notice')).toContainText('Synthetic fixture: external inference approval is off.');
  await expect(page.getByRole('button', { name: 'Save configuration', exact: true })).toBeDisabled();
  await expect(page.getByRole('button', { name: 'Test connection (no images)', exact: true })).toBeDisabled();
});
