import { test, expect } from '@playwright/test';
import { result, seedResult } from './helpers.js';

const destinations = [
  ['general', 'ขยะทั่วไป'], ['pet_bottle', 'ขวดพลาสติก PET'], ['plastic', 'พลาสติก'],
  ['paper', 'กระดาษ'], ['glass', 'ขวดแก้ว'], ['metal', 'โลหะ'],
  ['ewaste', 'ขยะอิเล็กทรอนิกส์'], ['fuel', 'ขยะเชื้อเพลิง'],
  ['hazardous', 'ขยะอันตราย'], ['infectious', 'ขยะติดเชื้อ'],
];
for (const [index, [category, name]] of destinations.entries()) {
  test(`result renders authoritative destination ${index + 1}: ${category}`, async ({ page }) => {
    await seedResult(page, result(category, index + 1, name));
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(category === 'pet_bottle' ? 'ขวดพลาสติก' : name);
    const sticker = page.getByRole('img', { name: `ป้ายหน้าถัง ${index + 1} ${name}`, exact: true });
    await expect(sticker).toBeVisible();
    await expect.poll(() => sticker.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  });
}

for (const value of [null, '{invalid-json']) {
  test(`missing or malformed result shows recovery dialog: ${value}`, async ({ page }) => {
    if (value) await page.addInitScript((raw) => sessionStorage.setItem('tt:last', raw), value);
    await page.goto('/result');
    await expect(page.getByRole('dialog')).toContainText('สแกนไม่สำเร็จ');
    await expect(page.getByRole('img', { name: /ป้ายหน้าถัง/ })).toHaveCount(0);
  });
}

test('unknown uses explicit fallback destination', async ({ page }) => {
  const payload = result('unknown', 1, 'ขยะทั่วไป');
  payload.status = 'unknown';
  payload.classification_status = 'unknown';
  payload.mappedBin.fallback = true;
  await seedResult(page, payload);
  await expect(page.getByRole('status')).toContainText('คำแนะนำสำรอง');
});

test('missing mapping does not invent a destination', async ({ page }) => {
  await seedResult(page, { ...result(), status: 'missing_mapping', mappedBin: null });
  await expect(page.getByText('ยังไม่มีคำแนะนำการทิ้งสำหรับจุดนี้')).toBeVisible();
  await expect(page.getByRole('img', { name: /ป้ายหน้าถัง/ })).toHaveCount(0);
});

test('API error gives a retry message, not a bin', async ({ page }) => {
  await seedResult(page, { request_id: 'e2e-error', status: 'api_error', classification_status: 'api_error', valid_prediction: false });
  await expect(page.locator('[role="alert"]:not(#__next-route-announcer__)')).toContainText('ไม่สามารถเชื่อมต่อระบบวิเคราะห์ได้');
  await expect(page.getByRole('img', { name: /ป้ายหน้าถัง/ })).toHaveCount(0);
});

test('object removal resets result and clears stored payload', async ({ page }) => {
  await seedResult(page, result());
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('กระดาษ');
  await page.evaluate(() => window.dispatchEvent(new Event('tt:object-gone')));
  await expect(page).toHaveURL('/');
  expect(await page.evaluate(() => sessionStorage.getItem('tt:last'))).toBeNull();
  await expect(page.getByRole('button', { name: /วางขยะหน้ากล้อง/ })).toBeVisible();
});
