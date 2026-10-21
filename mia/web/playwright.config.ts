import {defineConfig, devices} from '@playwright/test';
import {BASE_URL} from './tests/e2e/support/env';

// T-618: one base URL for every spec. The release gate and `scripts/precheck.sh client` serve the production build
// (`next start` on a free port, dead backend ports) and set PLAYWRIGHT_BASE_URL; without it a local dev server on :3000
// is started (or reused). Specs use relative page.goto paths. Run the gate's exact step with `bash scripts/client-e2e.sh`.
const external = Boolean(process.env.PLAYWRIGHT_BASE_URL);

export default defineConfig({
  testDir: './tests/e2e',
  // Live audits that call the real backends run only with playwright.verification.config.ts against a running build.
  testIgnore: ['all-pages-verification.spec.ts'],
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: 0,   // a flaky spec is a defect to fix at its root cause, never retried away (CLAUDE.md, 9 Oct)
  workers: process.env.CI ? Number(process.env.PW_WORKERS || 4) : undefined,   // T-1132: the gate raises it outside market hours
  reporter: 'list',
  // Visual baselines: one PNG per page and viewport, rendered by Linux Chromium (the gate's browser).
  snapshotPathTemplate: '{testDir}/__screenshots__/{testFileName}/{arg}-{platform}{ext}',
  expect: {
    toHaveScreenshot: {
      // maxDiffPixelRatio 0.0002 = 0.02% of the viewport: about 210 px at 1366x768 and 300 px at 1673x908.
      // Measured on 9 Oct (T-618): 50 renders of the same build on the gate machine differed from the baseline by at most
      // 10 px even at threshold 0 (anti-aliasing on the chart canvas and one glyph edge), and by 0 px at threshold 0.2, so
      // the margin is ~20x the noise. A real layout change is far larger: moving the Dashboard v2 top bar's padding by 4 px
      // changed 2,739 px at each size. The first try, 0.002 (3,100 px at 1673x908), let that same 4 px shift PASS at
      // 1673x908, so it was too loose. A Chromium or font update that moves text is a re-baseline with a stated reason.
      maxDiffPixelRatio: 0.0002,
      threshold: 0.2,   // per-pixel colour distance (Playwright default): sub-pixel text smoothing is not a diff
      animations: 'disabled',
      caret: 'hide',
      scale: 'css',
    },
  },
  use: {
    baseURL: BASE_URL,
    trace: 'retain-on-failure',
    timezoneId: 'Asia/Kolkata',   // the market's clock, whatever the machine's zone
    contextOptions: {reducedMotion: 'reduce'},
  },
  webServer: external ? undefined : {
    command: 'npm run dev',
    cwd: __dirname,
    url: BASE_URL,
    reuseExistingServer: !process.env.CI,
    timeout: 120000,
  },
  projects: [
    {
      name: 'chromium',
      use: {...devices['Desktop Chrome']},
    },
  ],
});
