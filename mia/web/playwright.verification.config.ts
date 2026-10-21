import {defineConfig} from '@playwright/test';

// Verify an already-running build. Never start/restart a concurrent agent's server.
export default defineConfig({
  testDir: './tests/e2e',
  testMatch: ['all-pages-verification.spec.ts','market-desk-readability.spec.ts','dashboard-index-selection.spec.ts','dashboard-redesign.spec.ts'],
  workers: 1,
  retries: 0,
  timeout: 45000,
  expect: {timeout: 10000},
  outputDir: './test-results/page-verification',
  reporter: [['list'], ['json', {outputFile: './test-results/page-verification-results.json'}]],
  use: {baseURL: process.env.UI_QA_BASE_URL || 'http://127.0.0.1:3000', trace: 'off', screenshot: 'off', video: 'off'},
  projects: [
    {name: 'desktop', use: {viewport: {width: 1440, height: 900}}},
    {name: 'mobile', use: {viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true}},
  ],
});
