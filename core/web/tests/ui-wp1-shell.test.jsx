// @vitest-environment node
// UI refinement X14 / section 19 (review of 16 Nov 2026): on a 375 px phone the page links ran to 486 px (News, Research,
// AI and System off screen) and the tabs to 617 px; the market strip took about 150 px. The new research pages had no
// place. Now: a phone header of two menus (Pages, this page's tabs) that name the open page and tab and list every one;
// a one-line index row (Nifty, Bank Nifty, VIX, "+N"); the tabs Simulations, Jump risk, Companies and News › Insights
// exist and say "Being built" with no data. Fails on the old code: no PhoneNav, no phoneIndexRows, no such tabs.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {PAGE_TABS, PAGES, foldTabs, pageTabs} from '../components/shell/nav';
import {PhoneNav} from '../components/shell/Strip';
import {phoneIndexRows} from '../components/shell/market-panel';
import {LAYOUT} from '../lib/ui-layout.js';

describe('section 19: the new research and news tabs', () => {
  it('Research: Strategies · Paper; News: India · World · Insights · Drishti', () => {
    expect(PAGE_TABS.research.map(t => t.label)).toEqual(['Strategies', 'Paper']);   // owner 11 Dec 2026
    expect(PAGE_TABS.news.map(t => t.label)).toEqual(['India', 'World', 'Insights', 'Drishti']);   // T-4119
    expect(foldTabs(pageTabs('/news?tab=drishti')).more).toEqual([]);
    expect(pageTabs('/research', '?tab=paper').find(t => t.active).label).toBe('Paper');
    expect(pageTabs('/news', '?tab=insights').find(t => t.active).label).toBe('Insights');
    expect(PAGE_TABS.research.reduce((n, t) => n + t.label.length, 0)).toBeLessThanOrEqual(LAYOUT.header.tabChars);
  });
});

describe('X14: the phone header', () => {
  const pages = PAGES.map((p, i) => ({...p, active: i === PAGES.length - 1}));
  const tabs = pageTabs('/logs', '', true);

  it('two menus name the open page and the open tab', () => {
    const html = renderToStaticMarkup(<PhoneNav pages={pages} tabs={tabs} />);
    expect(html).toContain('data-testid="phone-pages"');
    expect(html).toMatch(/data-testid="phone-pages"[^>]*>System ▾/);
    expect(html).toMatch(/data-testid="phone-tabs"[^>]*>Logs ▾/);
    // every page and tab is named in the menus' accessible labels (reachable in one tap)
    for (const p of PAGES) expect(html).toContain(p.label);
    for (const t of tabs) expect(html).toContain(t.label);
  });

  it('a page with one tab has no tab menu', () => {
    expect(renderToStaticMarkup(<PhoneNav pages={pages} tabs={[]} />)).not.toContain('phone-tabs');
  });

  it('the phone index row keeps Nifty, Bank Nifty and VIX', () => {
    const rows = ['NIFTY 50', 'NIFTY BANK', 'FIN NIFTY', 'MIDCAP', 'India VIX', 'GIFT NIFTY'].map(name => ({name, short: name === 'India VIX' ? 'VIX' : name}));
    expect([...phoneIndexRows(rows)]).toEqual(['NIFTY 50', 'NIFTY BANK', 'India VIX']);
  });
});
