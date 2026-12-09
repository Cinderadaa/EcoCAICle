import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  workers: 2,
  timeout: 30_000,
  expect: { timeout: 10_000 },
  outputDir: process.env.ECOAICLE_E2E_ARTIFACTS ? `${process.env.ECOAICLE_E2E_ARTIFACTS}/results` : './test-results',
  reporter: [['list'], ['html', { open: 'never', outputFolder: process.env.ECOAICLE_E2E_ARTIFACTS ? `${process.env.ECOAICLE_E2E_ARTIFACTS}/report` : './playwright-report' }]],
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:3002',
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
