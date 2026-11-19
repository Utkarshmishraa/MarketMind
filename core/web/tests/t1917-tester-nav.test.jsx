// T-1917 / T-1953 / T-1981 / T-2307 (moved from the Playwright spec t1917-tester-nav.spec.ts): what the header and Trades
// show by the server's role answer (/api/shell/machine access), rendered on the server with that answer in the query
// cache (no browser behaviour was in the old spec except "nothing in the header moves", which is the held placeholder:
// same element, same class and content, hidden with visibility so its box stays). The server-side refusal of the other
// pages and of every write is tests/t1917-tester-access.test.js. SIMULATED answers.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));

import Shell from '../components/shell/Shell.jsx';
import PersonalTrades from '../components/trades/TradesPage.jsx';
import {QUERY_KEYS, useOwnerReadOpen} from '../hooks/query-core';
import {PRIVATE_LINE} from '../lib/owner-private.mjs';
import {AI_HIDDEN_SWITCH, AI_SWITCH_KEY} from '../lib/ai-visibility';

const here = path.dirname(fileURLToPath(import.meta.url));
const TESTER = ['Home', 'Ideas', 'Trades', 'Option chain', 'Charts', 'News', 'Research', 'AI'];   // owner 16 Nov 2026: all but System
const OWNER = ['Home', 'Ideas', 'Trades', 'Option chain', 'Charts', 'News', 'Research', 'AI', 'System'];   // T-3409: AI is its own page

function render(element, machine, aiHidden) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, staleTime: Infinity}}});
  if (machine !== undefined) client.setQueryData(QUERY_KEYS.shellMachine, machine);
  if (aiHidden !== undefined) client.setQueryData(AI_SWITCH_KEY, {switches: {[AI_HIDDEN_SWITCH]: {value: aiHidden}}});
  try { return renderToStaticMarkup(<QueryClientProvider client={client}>{element}</QueryClientProvider>); } finally { client.clear(); }
}
const header = html => html.slice(html.indexOf('<header'), html.indexOf('</header>'));
const textOf = s => s.replace(/<[^>]+>/g, '').trim();
/** [label, held?, href] of each entry of the header's page menu, in order. */
function navOf(html) {
  const h = header(html), nav = h.slice(h.indexOf('aria-label="Pages"'), h.indexOf('</nav>'));
  return [...nav.matchAll(/<(a|span) ([^>]*class="[^"]*"[^>]*)>([\s\S]*?)<\/\1>(?=<(?:a|span) [^>]*class|$)/g)]
    .map(m => [textOf(m[3]), /data-held="role"/.test(m[2]), (m[2].match(/href="([^"]+)"/) || [])[1] || null]);
}
const tabsOf = html => {
  const h = header(html), bar = h.slice(h.indexOf('data-testid="page-tabs"'));
  return [...bar.matchAll(/<(a|span) [^>]*class="ui-tab"([^>]*)>([^<]*)<\/\1>/g)].map(m => [m[3], /data-held="role"/.test(m[2])]);
};

describe('T-1917 the header by role', () => {
  it('a tester sees every page but System, and every Trades tab (owner 16 Nov 2026)', () => {
    const html = render(<Shell>content</Shell>, {role: 'live', access: 'tester', readOnly: true});
    const nav = navOf(html);
    expect(nav.map(n => n[0])).toEqual(TESTER);
    expect(nav.some(n => n[1])).toBe(false);
    expect(nav.find(n => n[0] === 'AI')[2]).toBe('/ai');
    expect(tabsOf(html)).toEqual([['Open', false], ['History', false], ['Day review', false], ['Strategies', false], ['Holdings', false]]);
  });
  it('the owner keeps every page and the Holdings tab', () => {
    const html = render(<Shell>content</Shell>, {role: 'live', access: 'owner', readOnly: false});
    expect(navOf(html).map(n => n[0])).toEqual(OWNER);
    expect(navOf(html).some(n => n[1])).toBe(false);
    expect(tabsOf(html)).toEqual([['Open', false], ['History', false], ['Day review', false], ['Strategies', false], ['Holdings', false]]);
  });
  // T-3409: AI is a page of its own, so the owner's demo switch (T-1082) takes it out of the owner's menu too
  it('the owner menu has no AI page while AI is hidden for a demo', () => {
    const access = {role: 'live', access: 'owner', readOnly: false};
    expect(navOf(render(<Shell>content</Shell>, access, true)).map(n => n[0])).toEqual(OWNER.filter(l => l !== 'AI'));
    expect(navOf(render(<Shell>content</Shell>, access, false)).map(n => n[0])).toEqual(OWNER);
  });
});

describe('T-1953 before the role arrives', () => {
  it('no owner-only page is a link: System is held in place, the rest are links (owner 16 Nov 2026)', () => {
    const html = render(<Shell>content</Shell>);
    const nav = navOf(html);
    expect(nav.map(n => n[0])).toEqual(OWNER);   // drawn in the owner's order, so nothing moves when the owner's answer lands
    expect(nav.filter(n => n[1]).map(n => n[0])).toEqual(['System']);
    expect(nav.filter(n => !n[1]).map(n => n[0])).toEqual(TESTER);
    expect(nav.filter(n => n[1]).every(n => n[2] === null)).toBe(true);   // a held entry has no href: nothing to click
    // the page menu and page tabs (the status chips' Ready chip links System › Health for every viewer: not a page link)
    const h = header(html), menus = h.slice(h.indexOf('aria-label="Pages"'), h.indexOf('data-testid="status-chips"'));
    expect(menus).not.toMatch(/<a [^>]*href="\/system"/);
    expect(tabsOf(html)).toEqual([['Open', false], ['History', false], ['Day review', false], ['Strategies', false], ['Holdings', false]]);
  });
  it('a held entry keeps its box: the same element class and content, hidden by visibility (never display: none)', () => {
    // T-3380: the held entries are checked on the drawn header (they were regexes over Strip.jsx and PageBar.tsx)
    const h = header(render(<Shell>content</Shell>));
    const held = [...h.matchAll(/<span ([^>]*data-held="role"[^>]*)>([\s\S]*?)<\/span>(?=<(?:a|span) |<\/nav>|<\/div>)/g)];
    const pages = held.filter(m => !/class="ui-tab"/.test(m[1])), tabs = held.filter(m => /class="ui-tab"/.test(m[1]));
    expect(pages.map(m => textOf(m[2]))).toEqual(['System']);
    expect(tabs).toEqual([]);   // owner 16 Nov 2026: every Trades tab is a tester's too
    for (const [, attrs] of held) {
      expect(attrs).toContain('aria-hidden="true"');   // not announced, not a link (no href)
      expect(attrs).not.toMatch(/href=|hidden=""|style="[^"]*display/);
    }
    // the page link's own class and the tab's own class, so the box is the same size as the link it becomes
    const link = h.match(/<a [^>]*class="([^"]*)"[^>]*href="\/home"/)?.[1];
    expect(pages.every(m => m[1].includes(`class="${link}"`))).toBe(true);
    // hidden by visibility in the shared stylesheet, never display: none (the box keeps its room)
    const css = readFileSync(path.join(here, '../lib/ui-core/ui.css'), 'utf8');
    expect(css).toMatch(/\[data-held="role"\] \{[^}]*visibility: hidden/);
    expect(css).not.toMatch(/\[data-held="role"\] \{[^}]*display: none/);
  });
});

describe('T-1981 the owner\'s trades: the owner and a tester (owner 16 Nov 2026), never a viewer', () => {
  it('a viewer\'s Trades page is one plain line and no trade row or money', () => {
    const html = render(<PersonalTrades />, {role: 'live', access: 'viewer', readOnly: true});
    expect(html).toContain('data-testid="personal-trades-private"');
    expect(textOf(html.slice(html.indexOf('data-testid="owner-trades-private"')))).toContain(PRIVATE_LINE);
    expect(html).not.toContain('data-testid="pt-page"');
    expect(html).not.toMatch(/₹/);
  });
  it('a tester gets the owner\'s Trades page, not the private line (old code: the private line)', () => {
    const html = render(<PersonalTrades />, {role: 'live', access: 'tester', readOnly: true});
    expect(html).not.toContain('personal-trades-private');
    expect(html).not.toContain(PRIVATE_LINE);
  });
  it('before the answer it is loading, never the owner\'s page', () => {
    const html = render(<PersonalTrades />);
    expect(html).not.toContain('data-testid="pt-page"');
    expect(html).not.toContain('owner-trades-private');
  });
});

describe('owner 16 Nov 2026: a tester screen reads ideas; a viewer screen asks no private read (T-3383)', () => {
  function Probe({url}) { return <i data-open={String(useOwnerReadOpen(url))} />; }
  const openOf = (url, machine) => /data-open="true"/.test(render(<Probe url={url} />, machine));
  it('the monitor, the idea list, Next up and the plan are asked on the owner and tester screens, never a viewer screen', () => {
    for (const url of ['/api/ideas/monitor?mode=live&view=alerts', '/api/ideas/list?mode=live', '/api/ideas/next-up', '/api/ideas/premarket-plan']) {
      expect(openOf(url, {role: 'live', access: 'tester', readOnly: true}), url).toBe(true);   // old code: false
      expect(openOf(url, {role: 'live', access: 'viewer', readOnly: true}), url).toBe(false);
      expect(openOf(url, {role: 'live', access: 'owner', readOnly: false}), url).toBe(true);
    }
    expect(openOf('/api/ideas/market/indices', {role: 'live', access: 'viewer', readOnly: true})).toBe(true);
  });
  it('the alert rail (it reads the monitor) is mounted on a tester screen too (old code: not mounted), never a viewer screen', () => {
    expect(render(<Shell>content</Shell>, {role: 'live', access: 'tester', readOnly: true})).toContain('alert-box-pending');
    expect(render(<Shell>content</Shell>, {role: 'live', access: 'owner', readOnly: false})).toContain('alert-box-pending');
    expect(render(<Shell>content</Shell>, {role: 'live', access: 'viewer', readOnly: true})).not.toContain('alert-box-pending');
  });
});
