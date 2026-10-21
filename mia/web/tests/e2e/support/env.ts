// T-618: ONE base-URL convention for every client Playwright spec. The release gate and `scripts/precheck.sh client`
// serve the production build with `next start` on a free port and export PLAYWRIGHT_BASE_URL; locally it defaults to
// the dev server on :3000 (playwright.config.ts starts it when PLAYWRIGHT_BASE_URL is unset). Specs use relative
// page.goto paths and BASE_URL only to tell same-origin page assets from backend calls in their catch-all routes.
export const BASE_URL = (process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3000').replace(/\/$/, '');
export const BASE_ORIGIN = new URL(BASE_URL).origin;
