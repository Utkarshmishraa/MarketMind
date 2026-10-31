# Client end-to-end tests (T-618)

Every `*.spec.ts` here runs in the release gate (`scripts/release-gate.sh`, step "client e2e") and in `scripts/precheck.sh client`, through `scripts/client-e2e.sh`: the MIA production build is served
on a free port with dead backend ports and stopped on exit; `PLAYWRIGHT_BASE_URL` points the specs at that build.
(T-1225: the separate AIAD web app is retired; every AI screen is a MIA page under /ai.)

- **Test app URLs.** MIA specs use relative `page.goto('/dashboard')` paths; `playwright.config.ts` reads
  `PLAYWRIGHT_BASE_URL` (default `http://127.0.0.1:3000`, a dev server it starts). `support/env.ts` exports it.
- **No live data.** Import `test` from `./support/test`: it answers every unmocked backend request with a 503, so a
  spec cannot read live market data or live personal P&L. Mock what the page needs with `page.route`, and fix the clock
  with `page.clock.setFixedTime`.
- **Run it (WSL):** `bash scripts/precheck.sh client` runs exactly the gate's step on a clean copy of HEAD. Against a
  server you already run: `PLAYWRIGHT_BASE_URL=http://127.0.0.1:3105 npx playwright test t552`. Without
  `PLAYWRIGHT_BASE_URL`, Playwright starts (or reuses) the dev server on :3000.
- **Live audits** (`all-pages-verification.spec.ts`) call real backends and run only with
  `playwright.verification.config.ts` against an already running build; the gate ignores them.
- **Quarantine.** A test that fails on a known, ticketed defect is marked `test.fixme(..., 'T-618 quarantine ...
  repair ticket T-nnn')` with its root cause in a comment. The gate counts it as skipped and prints the count; it is
  never deleted, retried or weakened to go green. Removing the `fixme` is part of the repair ticket.

- **Wall-clock specs.** A spec that asserts elapsed time carries `@timing` in its title; `scripts/client-e2e.sh` runs
  those after the rest on one worker, inside the same "client e2e" verdict.

## No screenshot baselines (owner, 24 Oct 2026)

Visual regression (`toHaveScreenshot` baselines) and evidence screenshots are retired: specs assert behaviour (data,
states, and the geometry a trader needs, such as "nothing clipped" or "no page scroll"), and how a page looks is checked
live in Chrome with the `mm-live-check` skill. Do not add `toHaveScreenshot`, `page.screenshot` evidence or a
`__screenshots__` folder; `tests/ops/test_client_e2e_runner.py` fails when one comes back. The old baseline change log
is in git history.

`t617-route-coverage.spec.ts` sweeps every MIA route (including /ai and /ai/news) at 1366x768 and 1673x908. It blocks
service workers, fixes the clock, mocks backend responses, and checks browser errors, failed requests, HTTP errors,
horizontal overflow and visible text below 12 px. It does not fix findings; each confirmed defect gets a board row.
