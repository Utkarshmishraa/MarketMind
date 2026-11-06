import {defineConfig, devices} from '@playwright/test';
import {BASE_URL} from './tests/e2e/support/env';

// T-618: one base URL for every spec. The release gate and `scripts/precheck.sh client` serve the production build
// (`next start` on a free port, dead backend ports) and set PLAYWRIGHT_BASE_URL (tests/e2e/support/env.ts refuses to run
// without it; T-1575 retired the third "dev server on :3000"). Run the gate's exact step with `bash scripts/client-e2e.sh`.

// T-2307 (owner 29 Oct 2026): the browser set. Playwright keeps only what needs a real browser (layout, layout shift,
// focus and keys, touch sizes, scroll, real routing and hydration, canvas charts, audio); every text, number, link or
// model check lives in Vitest (tests/*.test.*). One line per spec with the reason it needs a browser. This list is the
// set: a spec not named here never runs (tests/t2307-browser-set.test.js fails on a spec file missing from it, or a
// name without a file). The change gate runs it on every web change (scripts/hotfix_plan.py impact: PLAYWRIGHT) and the
// nightly full suite runs it as a report.
export const BROWSER_SET: Record<string, string> = {
  'home-hydration.spec.ts': 'real routing: / redirects to /dashboard and the server render hydrates without a mismatch error',
  'live-23oct-clipped-text.spec.ts': 'layout: words and figures are never clipped at 1366 and 851 px (rendered box sizes)',
  'live-23oct-page-shift.spec.ts': 'scroll: opening and closing drawers never pans the page (animation, focus scroll)',
  'live-23oct-popovers.spec.ts': 'focus and keys: Esc and an outside click close a popover, focus returns, nothing paints over it',
  'personal-trades-v2-layout.spec.ts': 'layout: the trade detail and the ladder fit side by side at 1280 without overlap',
  't1019-ui.spec.ts': 'layout: the Performance cards fit with no inner scroll and no sideways page at phone and laptop sizes',
  't1081-phone-overflow.spec.ts': 'layout: tables, popups and groups stay within a 390 px phone',
  't1105-chart-older-candles.spec.ts': 'canvas chart: a mouse drag back on the chart loads the older candles',
  't1170-shell-fit.spec.ts': 'layout: the header and Market panel hold their items and no page scrolls sideways at ten sizes',
  't1171-phone-scroll.spec.ts': 'scroll: every page gets the screen under the pinned bar and scrolls as one page on phones',
  't1309-sparse-pair-sync.spec.ts': 'canvas chart: the paired charts stay aligned through timeframe changes, both axes inside',
  't1334-hard-to-exit-sound.spec.ts': 'audio: the browser audio gesture, the shell poll clock and the chime count',
  't1376-themed-scrollbars.spec.ts': 'scroll: themed scrollbars still scroll by keys, wheel and thumb drag',
  't1384-system-scroll.spec.ts': 'scroll: Service health in the drawer is reached by wheel and by keys',
  't1394-charts.spec.ts': 'layout shift: the Charts KPI strip over the chart at three sizes, nothing moves as data lands',
  't1394-feature-inventory.spec.ts': 'real routing: the no-loss inventory walks every hydrated page with its clicks',
  't1394-shell.spec.ts': 'layout: one header line, the strip under it, the rail at the header bottom, no shift across polls',
  't1439-options-first-paint.spec.ts': 'layout shift and timing: Options first client navigation paints the OI cards first',
  't1481-phone-no-sideways.spec.ts': 'touch scroll: a sideways swipe never pans any page at phone width',
  't1484-keyboard-focus.spec.ts': 'focus and keys: tab order, Skip to alerts and focus rings no clipping box hides',
  't1574-react-desk-suites.spec.ts': 'focus, keys and layout: Desk KPI drawers, Esc, case card order by position, visible text',
  't1576-page-help-rail.spec.ts': 'focus and keys: About this page from the ? menu by keyboard, Esc returns focus',
  't1594-day-review.spec.ts': 'real flow: Day review marks posted and kept after a reload, no page or card scroll, phone taps',
  't1604-holdings-fit.spec.ts': 'layout: the Kite holdings card fits whole at 1366, 1673 and 1920 (rows, link, table width)',
  't1607-react-desk-keys.spec.ts': 'focus and keys: the Desk keys (j/k, g 1-3, 1-9, Enter, ?) and the tour hit targets',
  't1609-options-card-fit.spec.ts': 'layout: the change-in-OI rows fit their card; the spot label covers no value',
  't1666-one-drawer.spec.ts': 'focus and keys: one drawer at a time with Back and Esc on every page, focus in and back',
  't1939-chart-watch-mobile.spec.ts': 'layout: the manual watch controls keep a readable width on touch phones',
  't1942-outside-close.spec.ts': 'pointer: an outside click closes drawers and panels, an inside click keeps them',
  't1951-touch-targets.spec.ts': 'touch sizes: every control is a 44 px target on a coarse-pointer phone, none cut by its box',
  't2074-chart-phone-scroll.spec.ts': 'scroll: the phone Charts page scrolls to its plot and Levels control',
  't2086-page-scroll.spec.ts': 'scroll: a Desk row below the fold reveals its case; a drawer keeps its close control in view',
  't2116-alerts-rail-strip.spec.ts': 'pointer and keys: the alerts rail opens on the icon, closes on Esc and outside; strip layout',
  't2118-chart-space-and-scroll.spec.ts': 'touch and wheel: the chart owns its pan gesture, the page scrolls outside it, size kept',
  't2555-loading-no-shift.spec.ts': 'layout shift: titled loading cards hold their boxes while the first reads are pending',
  't2604-trades-phone-cls.spec.ts': 'layout shift: Trades on a phone does not jump while its reads land late',
  't2605-touch-areas.spec.ts': 'touch sizes: the Ready chip and checkboxes take a 44 px tap (elementFromPoint, a real tap)',
  't2971-control-size.spec.ts': 'control-size audit: every control on every page within the one size config at 4 widths',
  't3133-page-crash.spec.ts': 'real routing: a page chunk the browser cannot fetch reaches the error page, reloads once and then shows the card under the header',
  't895-insight-redesign.spec.ts': 'layout shift: Market Insight does not move during polls or when a read answers late',
};

export default defineConfig({
  testDir: './tests/e2e',
  testMatch: Object.keys(BROWSER_SET).map(spec => `**/${spec}`),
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
