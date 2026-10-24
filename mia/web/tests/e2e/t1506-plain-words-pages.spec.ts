import {test, expect, type Page} from './support/test';
import {settle, sweep, report} from './support/visible-text';
import * as P from '../../lib/ui-core/plain-words.js';
import {PAGES} from './support/sweep-pages';
import {POSITIONS, mockTrades} from './support/trades-fixtures';
import {SHELL_NOW} from './support/shell-fixtures';
import LAYOUT from '../../lib/ui-layout.js';

// T-1506 (plain words, part 2; left by T-1473): on the Dashboard, Trades, News and Holdings pages, and in every KPI and
// card drawer of them, the visible text shows no ticket or decision id (T-400, T-391.BE4, D-006), no API path
// (/api/orchestrator/risk-day) and no raw single-word status in capitals (UNAVAILABLE, UNKNOWN, UNVERIFIED, UNPROVEN,
// MODELLED), on top of the T-1473 list (SCREAMING_SNAKE / snake_case codes). STALE stays: it is the T-1445 age chip.
// Ids and paths may stay in a title tooltip. SIMULATED data, fixed clock, at the phone and laptop sizes. The page area
// only: the shell's Market panel and Alert box are swept by T-1473 (they belong to the shell, not to these pages).
// T-1728: the list is the shared one (lib/ui-core/plain-words.js SCREEN_FORBIDDEN_SOURCE), the same T-1473 sweeps every page with.
const FORBIDDEN = P.SCREEN_FORBIDDEN_SOURCE as string;
const PAGE_AREA = '[data-shell="app"] .app-content';

// the Tracker's own texts for the open leg without a stop, as personal_trades.py sends them (raw status word, decision id)
const TRACKER_TEXTS = {...POSITIONS, items: POSITIONS.items.map(p => (p.id !== 'O2' ? p : {...p,
  risk_now: {...p.risk_now, text: 'UNKNOWN: no stop set'},
  time_facts: {plan_exit_at: '2026-10-23T15:15:00+05:30', minutes_before: 20, mis_applies: false, fo_close_at: '15:40', expires_today: false,
    mis_note: 'NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)'}}))};

const MINE = ['Dashboard', 'Trades › Today', 'Trades › History', 'Holdings', 'News › India', 'News › World'];
const VIEWS = [...PAGES.filter(p => MINE.includes(p.name)),
  // a closed leg's trade file, and an open leg whose levels the Orchestrator could not give (status UNAVAILABLE)
  {name: 'Trades › closed leg file', path: '/personal-trades?trade=C0', when: SHELL_NOW, mock: (page: Page) => mockTrades(page)},
  {name: 'Trades › open leg file', path: '/personal-trades?trade=O2', when: SHELL_NOW, mock: (page: Page) => mockTrades(page, {positions: TRACKER_TEXTS})}];

test('T-1506 the pattern catches what the old pages showed, and passes plain words', () => {
  const rx = new RegExp(FORBIDDEN, 'g');
  expect('Tracker r_basis; T-400 · not recorded (T-391.BE4) · D-006 · GET /api/orchestrator/risk-day · UNAVAILABLE · MODELLED'.match(rx))
    .toEqual(['r_basis', 'T-400', 'T-391.BE4', 'D-006', '/api/', 'UNAVAILABLE', 'MODELLED']);
  expect('NIFTY 25200 CE · STALE · not available · modelled cost · SHADOW · P&L'.match(rx)).toBeNull();
});

for (const size of [LAYOUT.viewports.phone, LAYOUT.viewports.laptop]) {
  for (const p of VIEWS) {
    test(`T-1506 ${p.name} at ${size.w}x${size.h}: no ticket id, API path or raw status word on screen, page and drawers`, async ({page}) => {
      test.setTimeout(150_000);
      await page.setViewportSize({width: size.w, height: size.h});
      await page.clock.setFixedTime(new Date(p.when));
      await p.mock(page);
      await page.goto(p.path);
      await settle(page);
      expect(report(await sweep(page, FORBIDDEN, p.name, PAGE_AREA)), `${p.name}: internal ids, paths or codes on screen`).toEqual([]);
    });
  }
}
