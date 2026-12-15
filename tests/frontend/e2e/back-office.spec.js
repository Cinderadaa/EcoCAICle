import { test, expect } from './helpers.js';
import { authenticateAdmin } from './helpers.js';

test('unauthenticated administrative pages redirect and APIs reject access', async ({ page }) => {
  for (const path of ['/back-office', '/back-office/scan-history', '/scan-history', '/review', '/review/errors']) {
    await page.goto(path);
    await expect(page).toHaveURL('/login');
  }
  for (const path of ['/api/admin/ai/configuration', '/api/review/metrics', '/api/scan-history']) {
    const response = await page.request.get(path);
    expect(response.status()).toBe(401);
  }
});

test('Kiosk hides the Back Office entry; direct login and Open Kiosk navigation remain available', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveURL('/');
  await expect(page.getByRole('link', { name: /Back Office|เข้าสู่ระบบ|ล็อกอิน|log\s*in/i })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Back Office|เข้าสู่ระบบ|ล็อกอิน|log\s*in/i })).toHaveCount(0);
  await expect(page.locator('a[href="/login"], a[href="/back-office"]')).toHaveCount(0);
  await page.goto('/login');
  await expect(page.getByRole('button', { name: 'เข้าสู่ระบบด้วยบัญชีบริษัท', exact: true })).toBeVisible();
  await authenticateAdmin(page);
  await page.goto('/back-office');
  await expect(page.locator('html')).toHaveCSS('cursor', 'default');
  await expect(page.locator('.admin-shell')).toHaveCSS('cursor', 'default');
  await expect(page.getByRole('link', { name: 'ไปหน้าคัดแยก', exact: true })).toHaveCSS('cursor', 'pointer');
  await page.getByRole('link', { name: 'ไปหน้าคัดแยก', exact: true }).click();
  await expect(page).toHaveURL('/');
});

test('shared Add/Edit modals stay viewport-centered, layered, responsive and lock background scroll', async ({ page }) => {
  await authenticateAdmin(page);
  const checkModal = async () => {
    const dialog = page.locator('dialog.admin-dialog');
    await expect(dialog).toBeVisible();
    const geometry = await dialog.evaluate(el => {
      const rect = el.getBoundingClientRect();
      const backdrop = getComputedStyle(el, '::backdrop');
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height,
        viewportWidth: innerWidth, viewportHeight: innerHeight,
        position: getComputedStyle(el).position, overflowY: getComputedStyle(el).overflowY,
        backdropColor: backdrop.backgroundColor,
        rootOverflow: document.documentElement.style.overflow,
        mainOverflow: document.querySelector('.admin-main').style.overflow,
        topLayer: document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)?.closest('dialog') === el };
    });
    expect(Math.abs(geometry.x + geometry.width / 2 - geometry.viewportWidth / 2)).toBeLessThanOrEqual(1);
    expect(Math.abs(geometry.y + geometry.height / 2 - geometry.viewportHeight / 2)).toBeLessThanOrEqual(1);
    expect(geometry.position).toBe('fixed');
    expect(geometry.overflowY).toBe('auto');
    expect(geometry.backdropColor).not.toBe('rgba(0, 0, 0, 0)');
    expect(geometry.rootOverflow).toBe('hidden');
    expect(geometry.mainOverflow).toBe('hidden');
    expect(geometry.topLayer).toBe(true);
  };
  await page.goto('/back-office/locations');
  await expect(page.locator('.location-card').first()).toBeVisible();
  await page.getByRole('button', { name: '+ เพิ่มสถานที่' }).click();
  await checkModal();
  await page.getByRole('button', { name: 'ปิดหน้าต่าง' }).click();
  await page.locator('.location-card').filter({ hasText: 'ICT-001' }).getByRole('button', { name: 'แก้ไขสถานที่' }).click();
  await checkModal();
  await page.getByRole('button', { name: 'ปิดหน้าต่าง' }).click();
  await page.goto('/back-office/bins');
  await expect(page.locator('.bin-card').first()).toBeVisible();
  await page.getByRole('button', { name: '+ เพิ่มถัง' }).click();
  await checkModal();
  await page.getByRole('button', { name: 'ปิดหน้าต่าง' }).click();
  await page.locator('.bin-card').first().getByRole('button', { name: 'แก้ไขข้อมูลถัง' }).click();
  await checkModal();
  await page.getByRole('button', { name: 'ปิดหน้าต่าง' }).click();
  await expect(page.locator('.admin-main')).toHaveCSS('overflow', 'auto');
});

test('corporate login without a role reaches Back Office and logout revokes access', async ({ page }) => {
  await page.goto('/login');
  await expect(page.getByRole('heading', { name: 'เข้าสู่ระบบผู้ดูแล' })).toBeVisible();
  await expect(page.locator('html')).toHaveCSS('cursor', 'default');
  await expect(page.locator('body')).toHaveCSS('cursor', 'default');
  await expect(page.locator('main.admin-interactive')).toHaveCSS('cursor', 'default');
  await expect(page.getByRole('button', { name: 'เข้าสู่ระบบด้วยบัญชีบริษัท', exact: true })).toHaveCSS('cursor', 'pointer');
  await expect(page.getByRole('img', { name: 'EcoAICle', exact: true })).toBeVisible();
  await expect(page.locator('input')).toHaveCount(0);
  await expect(page.getByRole('button')).toHaveCount(1);
  await page.route('**/api/auth/sso-start', async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.authorization_url = body.authorization_url.replace(/^http:/, 'https:');
    await route.fulfill({ response, body: JSON.stringify(body) });
  });
  await page.route('**/__test__/authorize**', async (route) => {
    const url = route.request().url().replace(/^https:/, 'http:');
    const response = await route.fetch({ url, maxRedirects: 0 });
    await route.fulfill({ response });
  });
  await page.getByRole('button', { name: 'เข้าสู่ระบบด้วยบัญชีบริษัท', exact: true }).click();
  await expect(page).toHaveURL('/back-office');
  const identity = await page.request.get('/api/auth/me');
  expect(identity.status()).toBe(200);
  expect((await identity.json()).subject).toBe('e2e-corporate-user');
  await expect(page.getByRole('heading', { name: 'ตั้งค่า AI', exact: true })).toBeVisible();
  const cookies = await page.context().cookies();
  expect(cookies.find(cookie => cookie.name === 'ecoaicle_session').httpOnly).toBe(true);
  await page.getByRole('button', { name: 'ออกจากระบบ', exact: true }).click();
  await expect(page).toHaveURL('/login');
  expect((await page.request.get('/api/admin/ai/configuration')).status()).toBe(401);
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
  await expect(page.getByRole('heading', { name: 'ตั้งค่า AI', exact: true })).toBeVisible();
  await expect(page.getByText(/เงื่อนไข Azure OpenAI/)).toBeVisible();
  await expect(page.getByText(/No Azure deployment is configured/i)).toBeVisible();
  await page.getByLabel('เวลารอคำตอบ (5–180 วินาที)').fill('70');
  await page.getByRole('button', { name: 'บันทึกการตั้งค่า', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('บันทึกการตั้งค่าแล้ว');
  await page.reload();
  await expect(page.getByLabel('เวลารอคำตอบ (5–180 วินาที)')).toHaveValue('70');
  await expect(page.locator('tbody')).toContainText('แก้ไข');
  await page.getByRole('button', { name: 'ออกจากระบบ', exact: true }).click();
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
  await expect(page.getByRole('combobox', { name: 'ผู้ให้บริการ AI', exact: true })).toBeVisible();
  await expect(page.getByRole('option', { name: /Azure OpenAI/ })).toBeEnabled();
  await page.getByRole('button', { name: 'ทดสอบการเชื่อมต่อ (ไม่ส่งภาพ)', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('Mocked metadata check');
});
