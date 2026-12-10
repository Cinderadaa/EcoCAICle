import { test, expect } from './helpers.js';
import { authenticateAdmin, mockReview } from './helpers.js';

test.beforeEach(async ({ page }) => { await authenticateAdmin(page); });

test('review queue displays metrics, details and filter query', async ({ page }) => {
  await mockReview(page);
  await page.goto('/review');
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('ตรวจทานและประเมินผล');
  await expect(page.getByRole('region', { name: 'ตัวชี้วัดการประเมิน' })).toContainText('0.95');
  await expect(page.getByText('e2e-paper', { exact: true })).toBeVisible();
  const request = page.waitForRequest((r) => r.url().includes('/api/review/queue?') && new URL(r.url()).searchParams.get('review_status') === 'reviewed');
  await page.getByRole('combobox', { name: 'สถานะตรวจทาน', exact: true }).selectOption('reviewed');
  await request;
  await expect(page.getByText('ไม่มีภาพ', { exact: false })).toBeVisible();
});

for (const action of ['confirm', 'correct', 'unreviewable']) {
  test(`review ${action} uses authenticated reviewer and sends mocked annotation`, async ({ page }) => {
    const annotations = [];
    await mockReview(page, { onAnnotation: (body) => annotations.push(body) });
    await page.goto('/review');
    await expect(page.getByRole('textbox', { name: 'ผู้ตรวจทานที่เข้าสู่ระบบ' })).toHaveValue('e2e-reviewer');
    await expect(page.getByRole('textbox', { name: 'ผู้ตรวจทานที่เข้าสู่ระบบ' })).toHaveAttribute('readonly', '');
    expect(annotations).toHaveLength(0);
    await page.getByLabel('บันทึกเพิ่มเติม (ไม่บังคับ)').fill(' Test annotation ');
    if (action === 'correct') await page.getByRole('combobox', { name: 'ประเภทที่ถูกต้อง', exact: true }).selectOption('glass');
    await page.getByRole('button', { name: action === 'unreviewable' ? 'ระบุว่าตรวจทานไม่ได้' : action === 'correct' ? 'บันทึกการแก้ไข' : 'ยืนยันผลการคัดแยก' }).click();
    await expect.poll(() => annotations.length).toBe(1);
    expect(annotations[0]).toEqual({ reviewer_id: 'e2e-reviewer', review_action: action === 'unreviewable' ? action : 'label', category: action === 'unreviewable' ? null : action === 'correct' ? 'glass' : 'paper', note: 'Test annotation', expected_revision: 0 });
    expect(await page.evaluate(() => localStorage.getItem('ecocaicle.review.reviewer_id'))).toBeNull();
  });
}

test('review empty queue', async ({ page }) => {
  await mockReview(page, { items: [] });
  await page.goto('/review');
  await expect(page.getByText('ไม่พบรายการตามตัวกรองนี้')).toBeVisible();
});

test('review service error is displayed', async ({ page }) => {
  await mockReview(page, { status: 503 });
  await page.goto('/review');
  await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toHaveText('Review service unavailable');
});

test('error explorer navigation and error filter', async ({ page }) => {
  await mockReview(page, { items: [] });
  await page.goto('/review');
  await page.getByRole('link', { name: 'รายการที่ต้องแก้ไข', exact: true }).click();
  await expect(page).toHaveURL('/review/errors');
  const request = page.waitForRequest((r) => r.url().includes('/api/review/errors?error_type=api_error'));
  await page.getByRole('combobox', { name: 'ประเภทข้อผิดพลาด', exact: true }).selectOption('api_error');
  await request;
  await expect(page.getByRole('heading', { name: /รายการที่ต้องตรวจสอบ/ })).toBeVisible();
  await page.getByRole('link', { name: 'หน้าคัดแยก', exact: true }).click();
  await expect(page).toHaveURL('/');
});
