import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');

const legacySource = source('../../../Frontend/app/scan-history/page.js').replace(
  "import { redirect } from 'next/navigation';",
  "const redirect = (location) => { throw Object.assign(new Error('redirect'), { location }); };",
);
const legacy = await import(`data:text/javascript;base64,${Buffer.from(legacySource).toString('base64')}`);

test('legacy Scan History redirects into Back Office and preserves query parameters', () => {
  assert.throws(() => legacy.default({ searchParams: { mode: 'poc', status: ['correct', 'incorrect'] } }),
    (error) => error.location === '/back-office/scan-history?mode=poc&status=correct&status=incorrect');
  assert.throws(() => legacy.default({}),
    (error) => error.location === '/back-office/scan-history');
});

test('Scan History uses the existing protected Back Office layout and feature gate', () => {
  const page = source('../../../Frontend/app/back-office/scan-history/page.js');
  assert.match(page, /ECOAICLE_SCAN_HISTORY_ENABLED !== '1'/);
  assert.match(page, /notFound\(\)/);
  assert.match(page, /import ScanHistory from '\.\.\/\.\.\/scan-history\/scan-history'/);
  assert.match(source('../../../Frontend/app/back-office/layout.js'), /src\/components\/AdminLayout/);
  assert.match(source('../../../Frontend/src/components/AdminLayout.js'), /await requireAdminPage\(\)/);
  assert.match(source('../../../Frontend/src/components/admin/AdminWorkspace.js'), /\['ประวัติการคัดแยก','\/back-office\/scan-history','history'\]/);
});

test('kiosk hides the Back Office entry while direct login retains the existing OAuth flow', () => {
  const kiosk = source('../../../Frontend/app/page.js');
  assert.doesNotMatch(kiosk, /tt-admin-entry|href=["']\/(?:login|back-office)["']/);
  const login = source('../../../Frontend/app/login/page.js');
  assert.match(login, /fetch\('\/api\/auth\/sso-start'/);
  assert.match(login, /messages\[reason\]/);
});
