// T-2574 / T-2575 / T-2576 (e2e sweep 31 Oct): the shell's header and Market strip fit their screens.
//  - T-2574: System's six page tabs made the header 1,503 px wide at 1366 (clock, alerts and ? off screen). The header
//    draws the tabs that fit layout.json header.tabChars (the open tab always) and folds the rest into a More menu.
//  - T-2575: "Log in to Kite: System › Kite and accounts" was cut off in its strip slot; the line is short now and the
//    place is the link's name and the title.
//  - T-2576: on a 384 px phone the index row measured 0 px (the fixed part was 484 px); the row keeps layout.json
//    ticker.phoneMinW (owner 4 Nov 2026: the status chips left the strip for the header, StatusChips; the T-2577 Alerts
//    chip is gone, the alert count is the header bell).
// Fixed clock, mocked status, no network, no pixels. Old code: no foldTabs (every tab drawn), the long Kite line, no phone
// share for the index row.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/system', useRouter: () => ({push: () => {}})}));

import Strip from '../components/shell/Strip.jsx';
import StatusChips from '../components/shell/StatusChips.jsx';
import {foldTabs, pageTabs} from '../components/shell/nav.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {servedReadiness} from './support/served-readiness.js';

const NOW = Date.parse('2026-10-29T11:00:00+05:30');
const chars = (tabs) => tabs.reduce((n, t) => n + t.label.length, 0);
const labels = (tabs) => tabs.map((t) => t.label);

describe('T-2574 the page tabs fit the header; the rest are in a More menu', () => {
  const SYSTEM_VIEWS = ['', 'view=setup'];

  it('System keeps the open tab and every tab that still fits, in order; the rest fold into More', () => {
    // T-3409 (owner 12 Nov 2026): three System pages, so the row fits and nothing folds
    const health = foldTabs(pageTabs('/system', '', true));
    expect(labels(health.shown)).toEqual(['Health', 'Settings', 'Dev board']);
    expect(health.more).toEqual([]);
    // a row that does not fit keeps the open tab, then each tab that still fits after the More button's own characters
    const long = [...pageTabs('/system', 'view=setup', true), {href: '/x', label: 'An extra tab with a much longer name than fits', active: false}];
    expect(labels(foldTabs(long).shown)).toContain('Settings');
    expect(labels(foldTabs(long).more)).toEqual(['An extra tab with a much longer name than fits']);
    for (const view of SYSTEM_VIEWS) {
      const {shown, more} = foldTabs(pageTabs('/system', view, true));
      expect(shown.some((t) => t.active), `${view}: the open tab is drawn`).toBe(true);
      expect(more.some((t) => t.active), `${view}: the open tab is never folded`).toBe(false);
      expect(chars(shown), `${view}: drawn labels within header.tabChars`).toBeLessThanOrEqual(LAYOUT.header.tabChars);
      expect(labels([...shown, ...more]).sort(), `${view}: no tab lost`).toEqual(labels(pageTabs('/system', view, true)).sort());
    }
  });

  it('a page whose tabs fit keeps them all (Backtest, Trades, News)', () => {
    for (const [route, search] of [['/research', ''], ['/trades', ''], ['/news', '']]) {
      const tabs = pageTabs(route, search, true);
      expect(foldTabs(tabs)).toEqual({shown: tabs, more: []});
    }
  });

  it('the header draws the folded tabs behind one More button, not as tabs in the row', () => {
    // a tab row that does not fit (the System tabs plus one long extra): the extra folds behind More
    const extra = {href: '/system?view=extra', label: 'An extra tab with a name so long that it cannot fit the header row beside the others', active: false};
    const html = renderToStaticMarkup(<Strip pages={[{href: '/system', label: 'System', active: true}]} tabs={[...pageTabs('/system', '', true), extra]}
      now={NOW} pollMs={1000} />);
    expect(html).toContain('data-testid="page-tabs-more"');
    expect(html).toContain('aria-label="More tabs: An extra tab with a name so long that it cannot fit the header row beside the others"');
    expect(html).not.toMatch(/class="ui-tab"[^>]*>An extra tab with a name so long that it cannot fit the header row beside the others</);
    const backtest = renderToStaticMarkup(<Strip pages={[]} tabs={pageTabs('/research', '', true)} now={NOW} pollMs={1000} />);
    expect(backtest).not.toContain('page-tabs-more');
  });
});

describe('T-2575 the Kite login line fits its chip (owner 4 Nov 2026: in the header chips)', () => {
  // T-3410 (owner 12 Nov 2026: Kite information once): the one Kite chip says it in short words, the full words are its
  // title and name; its popover holds the Log in link (tests/t3410-header-once.test.jsx opens it)
  it('logged out: the one Kite chip says so in short words, the full words in its name and title, no second item', () => {
    const status = {operations: {header: {readiness: servedReadiness({kite: {state: 'expired', level: 'act', words: 'Kite login needed: the token has expired'}})}}};
    const html = renderToStaticMarkup(<StatusChips status={status} now={NOW} risk={null} />);
    const chip = html.match(/<button[^>]*data-chip="kite"[^>]*>(.*?)<\/button>/);
    expect(chip?.[1]).toBe('Kite logged out');
    expect(chip[0]).toContain('title="Kite login needed: the token has expired: log in on the live PC"');
    expect(chip[0]).toContain('aria-controls="kite-accounts"');
    expect(html).not.toContain('data-testid="kite-warn"');   // the Log in link is inside the closed popover
  });
});

describe('T-2576 the phone index row keeps its share of the strip', () => {
  const css = readFileSync(new URL('../components/shell/Shell.module.css', import.meta.url), 'utf8');
  const tokens = readFileSync(new URL('../app/ui-tokens.css', import.meta.url), 'utf8');
  const phone = css.slice(css.indexOf('@media (max-width: 599px)'));

  it('the row keeps layout.json ticker.phoneMinW', () => {
    expect(tokens).toContain(`--ticker-phone-min-w: ${LAYOUT.ticker.phoneMinW}px;`);
    expect(phone).toMatch(/\.ticker \{ flex: 1 0 var\(--ticker-phone-min-w\); \}/);
  });
});
