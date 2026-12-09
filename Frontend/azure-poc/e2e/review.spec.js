import { test, expect } from '@playwright/test';
import { mockReview } from './helpers.js';

test('review queue displays metrics, details and filter query', async ({ page }) => {
  await mockReview(page);
  await page.goto('/review');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('EcoCAICle Review & Evaluation');
  await expect(page.getByRole('region', { name: 'Evaluation metrics' })).toContainText('0.95');
  await expect(page.getByText('e2e-paper', { exact: true })).toBeVisible();
  const request = page.waitForRequest((r) => r.url().includes('/api/review/queue?') && new URL(r.url()).searchParams.get('review_status') === 'reviewed');
  await page.getByRole('combobox', { name: 'Review status', exact: true }).selectOption('reviewed');
  await request;
  await expect(page.getByText('Image unavailable.', { exact: false })).toBeVisible();
});

for (const action of ['confirm', 'correct', 'unreviewable']) {
  test(`review ${action} validates reviewer and sends mocked annotation`, async ({ page }) => {
    const annotations = [];
    await mockReview(page, { onAnnotation: (body) => annotations.push(body) });
    await page.goto('/review');
    await page.getByRole('button', { name: 'Confirm prediction' }).click();
    await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toContainText('กรุณาระบุรหัสผู้ตรวจสอบ');
    expect(annotations).toHaveLength(0);
    await page.getByLabel('Reviewer ID', { exact: true }).fill(' e2e-reviewer ');
    await page.getByLabel('Review note (optional)').fill(' Test annotation ');
    if (action === 'correct') await page.getByRole('combobox', { name: 'Canonical ground-truth category', exact: true }).selectOption('glass');
    await page.getByRole('button', { name: action === 'unreviewable' ? 'Mark unreviewable' : action === 'correct' ? 'Save correction' : 'Confirm prediction' }).click();
    await expect.poll(() => annotations.length).toBe(1);
    expect(annotations[0]).toEqual({ reviewer_id: 'e2e-reviewer', review_action: action === 'unreviewable' ? action : 'label', category: action === 'unreviewable' ? null : action === 'correct' ? 'glass' : 'paper', note: 'Test annotation', expected_revision: 0 });
    expect(await page.evaluate(() => localStorage.getItem('ecocaicle.review.reviewer_id'))).toBe('e2e-reviewer');
  });
}

test('review empty queue', async ({ page }) => {
  await mockReview(page, { items: [] });
  await page.goto('/review');
  await expect(page.getByText('No samples match the current filters.')).toBeVisible();
});

test('review service error is displayed', async ({ page }) => {
  await mockReview(page, { status: 503 });
  await page.goto('/review');
  await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toHaveText('Review service unavailable');
});

test('error explorer navigation and error filter', async ({ page }) => {
  await mockReview(page, { items: [] });
  await page.goto('/review');
  await page.getByRole('link', { name: 'Error explorer', exact: true }).click();
  await expect(page).toHaveURL('/review/errors');
  const request = page.waitForRequest((r) => r.url().includes('/api/review/errors?error_type=api_error'));
  await page.getByRole('combobox', { name: 'Error type', exact: true }).selectOption('api_error');
  await request;
  await expect(page.getByRole('heading', { name: /Samples requiring analysis/ })).toBeVisible();
  await page.getByRole('link', { name: 'Kiosk', exact: true }).click();
  await expect(page).toHaveURL('/');
});
