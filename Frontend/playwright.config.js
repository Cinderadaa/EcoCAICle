import { defineConfig, devices } from '@playwright/test';

const baseURL = process.env.PLAYWRIGHT_BASE_URL;
if (process.env.ECOAICLE_ENVIRONMENT !== 'test' || !baseURL ||
    !['127.0.0.1', 'localhost', '[::1]'].includes(new URL(baseURL).hostname)) {
  throw new Error('Use the isolated run_back_office_e2e.py runner; deployed services are prohibited.');
}

export default defineConfig({
  testDir: '../tests/frontend/e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 2,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  outputDir: process.env.ECOAICLE_E2E_ARTIFACTS ? `${process.env.ECOAICLE_E2E_ARTIFACTS}/results` : '../test-artifacts/e2e/results',
  reporter: [['list'], ['html', { open: 'never', outputFolder: process.env.ECOAICLE_E2E_ARTIFACTS ? `${process.env.ECOAICLE_E2E_ARTIFACTS}/report` : '../test-artifacts/e2e/report' }],
    ['junit', { outputFile: `${process.env.ECOAICLE_E2E_ARTIFACTS || '../test-artifacts/e2e/results'}/junit.xml` }],
    ['json', { outputFile: `${process.env.ECOAICLE_E2E_ARTIFACTS || '../test-artifacts/e2e/results'}/summary.json` }]],
  use: {
    baseURL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    reducedMotion: 'reduce',
  },
  projects: [
    { name: 'chromium', use: { ...devices['Desktop Chrome'] } },
    { name: 'mobile-chromium', use: { ...devices['Pixel 7'], defaultBrowserType: 'chromium' } },
  ],
});
