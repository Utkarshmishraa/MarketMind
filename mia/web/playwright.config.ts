import {defineConfig, devices} from '@playwright/test';
import {BASE_URL} from './tests/e2e/support/env';

// T-618: one base URL for every spec. The release gate and `scripts/precheck.sh client` serve the production build
// (`next start` on a free port, dead backend ports) and set PLAYWRIGHT_BASE_URL (tests/e2e/support/env.ts refuses to run
// without it; T-1575 retired the third "dev server on :3000"). Run the gate's exact step with `bash scripts/client-e2e.sh`.

export default defineConfig({
  testDir: './tests/e2e',
  // Live audits that call the real backends run only with playwright.verification.config.ts against a running build.
  testIgnore: ['all-pages-verification.spec.ts'],
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,   // a flaky spec is a defect to fix at its root cause, never retried away (CLAUDE.md, 9 Oct)
  workers: process.env.CI ? Number(process.env.PW_WORKERS || 4) : undefined,   // T-1132: the gate raises it outside market hours
  reporter: 'list',
  // Owner 24 Oct 2026: no screenshot baselines (visual regression retired); specs assert behaviour, and the look of a
  // page is checked live in Chrome (the mm-live-check skill).
  use: {
    baseURL: BASE_URL,
    trace: 'retain-on-failure',
    timezoneId: 'Asia/Kolkata',   // the market's clock, whatever the machine's zone
    contextOptions: {reducedMotion: 'reduce'},
  },
  projects: [
    {
      name: 'chromium',
      use: {...devices['Desktop Chrome']},
    },
  ],
});
