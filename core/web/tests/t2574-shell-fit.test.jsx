// T-2574 / T-2575 / T-2576 (e2e sweep 31 Oct): the shell's header and Market strip fit their screens.
//  - T-2574: System's six page tabs made the header 1,503 px wide at 1366 (clock, alerts and ? off screen). The header
//    draws the tabs that fit layout.json header.tabChars (the open tab always) and folds the rest into a More menu.
//  - T-2575: "Log in to Kite: System › Kite and accounts" was cut off in its strip slot; the line is short now and the
//    place is the link's name and the title.
//  - T-2576: on a 384 px phone the index row measured 0 px (the fixed part was 484 px); the fixed part shortens its words
//    and the row keeps layout.json ticker.phoneMinW.
//  - T-2577: the Alerts chip was sized to its words, so "Alerts …" -> "3 need you" moved the strip's ? and index row.
// Fixed clock, mocked status, no network, no pixels. Old code: no foldTabs (every tab drawn), the long Kite line, no phone
// share for the index row.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/system', useRouter: () => ({push: () => {}})}));

import Strip from '../components/shell/Strip.jsx';
import MarketPanel from '../components/shell/MarketPanel.jsx';
import {foldTabs, pageTabs} from '../components/shell/nav.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {servedReadiness} from './support/served-readiness.js';

const NOW = Date.parse('2026-10-29T11:00:00+05:30');
const chars = (tabs) => tabs.reduce((n, t) => n + t.label.length, 0);
const labels = (tabs) => tabs.map((t) => t.label);

describe('T-2574 the page tabs fit the header; the rest are in a More menu', () => {
  const SYSTEM_VIEWS = ['', 'view=kite', 'view=services', 'view=storage', 'tab=ai'];

  it('System keeps the open tab and every tab that still fits, in order; the rest fold into More', () => {
    const health = foldTabs(pageTabs('/system', '', true));
    expect(labels(health.shown)).toEqual(['Health', 'Kite and accounts', 'Services and jobs', 'AI']);
    expect(labels(health.more)).toEqual(['Storage and settings', 'Dev board']);
    for (const view of SYSTEM_VIEWS) {
      const {shown, more} = foldTabs(pageTabs('/system', view, true));
      expect(shown.some((t) => t.active), `${view}: the open tab is drawn`).toBe(true);
      expect(more.some((t) => t.active), `${view}: the open tab is never folded`).toBe(false);
      expect(chars(shown), `${view}: drawn labels within header.tabChars`).toBeLessThanOrEqual(LAYOUT.header.tabChars);
      expect(labels([...shown, ...more]).sort(), `${view}: no tab lost`).toEqual(labels(pageTabs('/system', view, true)).sort());
    }
    expect(labels(foldTabs(pageTabs('/system', 'view=storage', true)).shown)).toContain('Storage and settings');
  });

  it('a page whose tabs fit keeps them all (Backtest, Trades, News)', () => {
    for (const [route, search] of [['/backtesting', ''], ['/personal-trades', ''], ['/news', '']]) {
      const tabs = pageTabs(route, search, true);
      expect(foldTabs(tabs)).toEqual({shown: tabs, more: []});
    }
  });

  it('the header draws the folded tabs behind one More button, not as tabs in the row', () => {
    const html = renderToStaticMarkup(<Strip pages={[{href: '/system', label: 'System', active: true}]} tabs={pageTabs('/system', '', true)}
      now={NOW} pollMs={1000} />);
    expect(html).toContain('data-testid="page-tabs-more"');
    expect(html).toContain('aria-label="More tabs: Storage and settings, Dev board"');
    expect(html).not.toMatch(/class="ui-tab"[^>]*>Storage and settings</);
    const backtest = renderToStaticMarkup(<Strip pages={[]} tabs={pageTabs('/backtesting', '', true)} now={NOW} pollMs={1000} />);
    expect(backtest).not.toContain('page-tabs-more');
  });
});

describe('T-2575 the Kite login line fits the strip', () => {
  it('logged out: a short line that links to System › Kite and accounts, the full words in its name and title', () => {
    const status = {operations: {header: {readiness: servedReadiness({kite: {state: 'expired', level: 'act', words: 'Kite login needed: the token has expired'}})}}};
    const html = renderToStaticMarkup(<MarketPanel status={status} now={NOW} risk={null} />);
    const warn = html.match(/<span[^>]*data-testid="kite-warn"[^>]*>(.*?)<\/span>/);
    expect(warn).not.toBeNull();
    expect(warn[0]).toContain('title="Kite logged out: prices stop updating. Log in on System › Kite and accounts (the live PC only)."');
    expect(warn[1]).toMatch(/^<a[^>]*href="\/system\?view=kite"[^>]*>Log in to Kite ›<\/a>$/);
    expect(warn[1]).toContain('aria-label="Log in to Kite: System › Kite and accounts"');
  });
});

describe('T-2577 the strip\'s Alerts chip is a fixed slot (its words arriving never move the ? or the index row)', () => {
  it('the chip has a width of its own, not a width up to a maximum', () => {
    const css = readFileSync(new URL('../components/shell/Shell.module.css', import.meta.url), 'utf8');
    const chip = css.match(/\n\.alertsChip \{([^}]*)\}/)[1];
    expect(chip).toMatch(/(^|[;\s])width: \d+px;/);
    expect(chip).not.toMatch(/max-width/);
  });
});

describe('T-2576 the phone index row keeps its share of the strip', () => {
  const css = readFileSync(new URL('../components/shell/Shell.module.css', import.meta.url), 'utf8');
  const tokens = readFileSync(new URL('../app/ui-tokens.css', import.meta.url), 'utf8');
  const phone = css.slice(css.indexOf('@media (max-width: 599px)'));

  it('the row keeps layout.json ticker.phoneMinW and the fixed part shrinks around it', () => {
    expect(tokens).toContain(`--ticker-phone-min-w: ${LAYOUT.ticker.phoneMinW}px;`);
    expect(phone).toMatch(/\.ticker \{ flex: 1 0 var\(--ticker-phone-min-w\); \}/);
    expect(phone).toMatch(/\.mktFixed \{ flex: 0 1 auto;/);
    expect(phone).toMatch(/\.mktFixed > \[data-chip='phase'\], \.slotKite \{ flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; \}/);
  });
});
