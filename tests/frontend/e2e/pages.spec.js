import { test, expect } from './helpers.js';

test('kiosk welcome renders and opens scan with camera denied', async ({ page }) => {
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('Denied', 'NotAllowedError'); };
  });
  await page.goto('/');
  await expect(page).toHaveTitle(/EcoCAICle/);
  await expect(page.getByRole('heading', { name: 'EcoCAICle', exact: true })).toBeVisible();
  await page.getByRole('button', { name: /วางขยะหน้ากล้อง/ }).click();
  await expect(page.getByRole('heading', { name: /กำลังสแกนขยะ/ })).toBeVisible();
  await expect(page.getByRole('status')).toContainText('กำลังเปิดกล้อง');
});

test('about documents all ten destinations and fallback', async ({ page }) => {
  await page.goto('/about');
  await expect(page.getByRole('heading', { level: 1 })).toContainText('EcoCAICle');
  await expect(page.locator('tbody tr')).toHaveCount(11);
  for (let number = 1; number <= 10; number++) {
    await expect(page.locator('.mapping-bin-number').getByText(`ถัง ${number}`, { exact: true }).first()).toBeAttached();
  }
  await expect(page.getByRole('link', { name: '@EcoCAICle' })).toHaveAttribute('rel', 'noopener noreferrer');
});

test('unknown and removed development-only routes return 404', async ({ page }) => {
  const response = await page.goto('/e2e-page-does-not-exist');
  expect(response.status()).toBe(404);
  for (const path of ['/dev/login', '/api/dev/rule-simulation', '/api/auth/ui-preview']) {
    const removed = await page.request.get(path);
    expect(removed.status(), path).toBe(404);
  }
});
