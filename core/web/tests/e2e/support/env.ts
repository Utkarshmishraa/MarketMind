// T-618: ONE base-URL convention for every client Playwright spec. The release gate, `scripts/precheck.sh client` and
// `scripts/collaboration-targeted-playwright.sh` serve the production build with `node server.mjs` on a free port and export
// PLAYWRIGHT_BASE_URL (docs/COMMANDS.md). T-1575 (owner 24 Oct: one local and one prod env): there is no third
// "dev server on :3000" any more, so an unset PLAYWRIGHT_BASE_URL is an error, never a guessed port. Specs use relative
// page.goto paths and BASE_URL only to tell same-origin page assets from backend calls in their catch-all routes.
const raw = process.env.PLAYWRIGHT_BASE_URL;
if (!raw) throw new Error('PLAYWRIGHT_BASE_URL is not set: run the specs through scripts/client-e2e.sh or scripts/collaboration-targeted-playwright.sh (docs/COMMANDS.md)');
export const BASE_URL = raw.replace(/\/$/, '');
export const BASE_ORIGIN = new URL(BASE_URL).origin;
