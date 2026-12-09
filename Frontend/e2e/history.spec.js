import { test, expect } from '@playwright/test';
import { authenticateAdmin, scan } from './helpers.js';

test.beforeEach(async ({ page }) => { await authenticateAdmin(page); });

async function mockHistory(page, handler) {
  await page.route('**/api/scan-history**', (route) => handler(route, new URL(route.request().url())));
}

test('history lists scans, opens details, closes dialog and refreshes', async ({ page }) => {
  let requests = 0;
  await mockHistory(page, (route) => { requests++; return route.fulfill({ json: { items: [scan], total: 1 } }); });
  await page.goto('/scan-history');
  await expect(page.getByRole('heading', { name: 'Scan History', exact: true })).toBeVisible();
  await page.getByRole('button', { name: /กล่องกระดาษ/ }).click();
  await expect(page.getByRole('dialog')).toContainText('e2e-paper');
  await expect(page.getByRole('dialog')).toContainText('ไม่มีภาพสำหรับรายการนี้');
  await page.getByRole('button', { name: 'ปิดรายละเอียด' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const before = requests;
  await page.getByRole('button', { name: 'รีเฟรช' }).click();
  await expect.poll(() => requests).toBeGreaterThan(before);
});

test('history filters are sent to API and pagination appends records', async ({ page }) => {
  const queries = [];
  await mockHistory(page, (route, url) => {
    queries.push(url.searchParams.toString());
    const offset = url.searchParams.get('offset');
    return route.fulfill({ json: { items: [{ ...scan, request_id: offset === '0' ? 'e2e-first' : 'e2e-second' }], total: 2 } });
  });
  await page.goto('/scan-history');
  await page.getByRole('combobox', { name: 'สถานะ', exact: true }).selectOption('success');
  await expect.poll(() => queries.at(-1)).toContain('status=success');
  await page.getByRole('combobox', { name: 'ประเภทขยะ', exact: true }).selectOption('paper');
  await expect.poll(() => queries.at(-1)).toContain('waste_category=paper');
  await page.getByLabel('ต้องตรวจ glass / PET').check();
  await expect.poll(() => queries.at(-1)).toContain('needs_glass_pet_review=true');
  await page.getByRole('button', { name: 'โหลดรายการเก่าเพิ่ม' }).click();
  await expect(page.getByText('e2e-second', { exact: true })).toBeVisible();
  await expect(page.getByText('e2e-first', { exact: true })).toBeVisible();
  expect(queries.at(-1)).toContain('offset=1');
});

test('history empty and POC read-only mode', async ({ page }) => {
  const paths = [];
  await mockHistory(page, (route, url) => { paths.push(url.pathname); return route.fulfill({ json: { items: [], total: 0 } }); });
  await page.goto('/scan-history');
  await expect(page.getByText('ยังไม่มีรายการสแกนที่ตรงกับตัวกรอง')).toBeVisible();
  await page.getByRole('combobox', { name: 'ชุดข้อมูล', exact: true }).selectOption('poc');
  await expect(page.getByRole('region', { name: 'POC historical verified metrics' })).toBeVisible();
  await expect.poll(() => paths.at(-1)).toBe('/api/scan-history/poc');
  await expect(page.getByRole('combobox', { name: 'ประเภทข้อมูล POC' })).toBeVisible();
});

for (const status of [404, 500]) {
  test(`history surfaces ${status} and can recover`, async ({ page }) => {
    let failing = true;
    await mockHistory(page, (route) => route.fulfill({ status: failing ? status : 200, json: { items: [], total: 0 } }));
    await page.goto('/scan-history');
    await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toBeVisible();
    failing = false;
    await page.getByRole('button', { name: 'รีเฟรช' }).click();
    await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toHaveCount(0);
    await expect(page.getByText('ยังไม่มีรายการสแกนที่ตรงกับตัวกรอง')).toBeVisible();
  });
}
