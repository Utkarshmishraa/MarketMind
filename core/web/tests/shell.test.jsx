import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard', useRouter: () => ({ push: () => {} }) }));
vi.mock('../components/CardGuide', () => ({ default: () => null, PageAbout: () => null }));

import Shell, {pageViewportBounds, pageDrawerWidths} from '../components/shell/Shell.jsx';
import Strip, { clockView, istHeaderClock } from '../components/shell/Strip.jsx';
import { indicesView, kiteChip, marketPanelView, sessionView } from '../components/shell/market-panel.js';
import { openRiskTotal as openRiskView } from '../lib/open-risk.js';
import { documentTitleFor, isTypingTarget, PAGES, pageFor, pageNameFor, pageTabs, SHORTCUTS } from '../components/shell/nav.js';
import { NO_ORDERS_LINE, countdown, phaseShort } from '../components/shell/model.js';
import { shellPhase } from '../lib/session-phase.js';
import { INDICES_SESSION_MS, shellIndicesPollMs, SHELL_POLL_MS } from '../lib/use-shell-status.js';
import { servedReadiness } from './support/served-readiness.js';
import { OFF_MARKET_POLL_MS } from '../lib/poll-cadence.js';
import {datasetQuery, QUERY_KEYS} from '../hooks/query-core';
import {LAYOUT} from '../lib/ui-layout.js';
import {breakpointFor} from '../lib/ui-core/breakpoint.js';
import { configContext } from './support/config-context.js';

function renderShell(props = {}, children = 'content') {
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  return renderToStaticMarkup(<QueryClientProvider client={client}><Shell {...props}>{children}</Shell></QueryClientProvider>);
}

const REAL = configContext();   // the Orchestrator's config/context answer over MIA's real files (T-1208)
const config = {
  schedule: REAL.schedule,
  calendar: REAL.calendar,
  rules: { lastEntry: '14:45' },     // risk.yaml entry (values asserted below)
  staleSeconds: 120,                                      // ideas.yaml monitoring.quote_stale_seconds
  facts: { misFo: '15:26' },
};
const ist = (date, hhmm) => Date.parse(`${date}T${hhmm}:00+05:30`);
const server = (mode, session, extra = {}) => ({ mode, session, trading_day: true, calendar_verified: true, label: mode, ...extra });

describe('T-2086 drawers remain in the visible page area while its contents scroll', () => {
  // T-2078: 800 x 384 and 781 x 304 are phones held sideways (the one window size class), 1366 x 420 a short desktop
  it.each([[384, 800], [800, 384], [781, 304], [1197, 900], [1366, 768], [1366, 420], [1920, 1080]])('sizes fixed drawers against the measured page rather than viewport at %sx%s', (width, height) => {
    const bounds = pageViewportBounds({top: 100, bottom: height, left: 0, right: width * 0.75}, {width, height});
    const sizes = pageDrawerWidths(bounds.width, {width, height});
    const phone = breakpointFor(width, LAYOUT, height) === 'phone';
    expect(sizes.drawerWidth).toBe(bounds.width * (phone ? 1 : LAYOUT.drawerPct / 100));
    expect(sizes.drawerWideWidth).toBe(bounds.width * (phone ? 1 : LAYOUT.drawerWidePct / 100));
  });
  it.each([[384, 800], [1197, 900], [1366, 768], [1920, 1080]])('uses measured header/rail edges at %sx%s', (width, height) => {
    const rect = {top: height / 8, bottom: height * 7 / 8, left: 0, right: width * 3 / 4};
    const bounds = pageViewportBounds(rect, {width, height});
    expect(bounds.top).toBe(rect.top);
    expect(height - bounds.bottom).toBe(rect.bottom);
    expect(width - bounds.right).toBe(rect.right);
    expect(bounds.width).toBe(rect.right - rect.left);
  });
  it('clamps an offscreen surface to the visible viewport rather than losing the close control', () => {
    const viewport = {width: 384, height: 800};
    const bounds = pageViewportBounds({top: -10, bottom: viewport.height + 10, left: -10, right: viewport.width + 10}, viewport);
    expect(bounds).toEqual({top: 0, bottom: 0, right: 0, width: viewport.width});
  });
});

describe('T-2076 navigation hierarchy', () => {
  it('keeps global pages before the complete page-tab set in reading order', () => {
    const html = renderToStaticMarkup(<Strip pages={[{href: '/dashboard', label: 'Dashboard'}, {href: '/personal-trades', label: 'Trades', active: true}]}
      tabs={[{href: '/personal-trades', label: 'Today'}, {href: '/personal-trades?tab=history', label: 'History', active: true}, {href: '/portfolio', label: 'Holdings'}]}
      now={Date.parse('2026-10-26T15:00:00Z')} pollMs={1000} />);
    expect(html.indexOf('aria-label="Pages"')).toBeLessThan(html.indexOf('data-testid="page-tabs"'));
    for (const label of ['Today', 'History', 'Holdings']) expect(html).toContain(`>${label}</a>`);
    expect(html).toMatch(/<a(?=[^>]*href="\/personal-trades\?tab=history")(?=[^>]*aria-current="page")[^>]*>History<\/a>/);
  });
});

describe('T-931 / T-1399 shared IST clock formatting', () => {
  it('keeps the header clock in the shared 24-hour IST format, HH:MM (layout.json header.clock)', () => {
    expect(istHeaderClock(Date.parse('2026-10-08T11:41:58+05:30'))).toEqual({time: '11:41', day: 'Thu 8 Oct'});
    expect(istHeaderClock(NaN)).toEqual({time: '', day: ''});
    const now = Date.parse('2026-10-08T11:41:58+05:30');
    const fresh = clockView(now, now - 12_000, now - 3_000, SHELL_POLL_MS);
    expect(fresh.title).toBe('11:41 IST · Thu 8 Oct · refreshed 3 s ago');
    expect(fresh.stale).toBe(false);
    expect(clockView(now, null, now - 4 * SHELL_POLL_MS, SHELL_POLL_MS).stale).toBe(true);   // amber after 3 polls missed
  });
});

describe('T-1266 / T-1399 shared shell reads', () => {
  it('ONE indices poll at the session cadence; shared keys', () => {
    expect(shellIndicesPollMs(undefined)).toBe(INDICES_SESSION_MS);   // not known yet: the fast rate
    expect(shellIndicesPollMs(server('LIVE', 'ACTIVE'))).toBe(SHELL_POLL_MS);
    expect(shellIndicesPollMs(server('PRE_OPEN', 'PRE_MARKET'))).toBe(SHELL_POLL_MS);
    // time-awareness G10 #10: off-market the one slow cadence (was 60 s, its own session list)
    expect(shellIndicesPollMs(server('CLOSED', 'POST_MARKET'))).toBe(OFF_MARKET_POLL_MS);
    expect(shellIndicesPollMs({mode: 'HOLIDAY', trading_day: false})).toBe(OFF_MARKET_POLL_MS);
    expect(OFF_MARKET_POLL_MS).toBe(15 * 60_000);
    expect(QUERY_KEYS.configContext).toEqual(['orchestrator', '/api/ideas/config-context']);   // T-1208
    expect(QUERY_KEYS.shellMachine).toEqual(['next', '/api/shell/machine']);
    expect(QUERY_KEYS.marketIndices).toEqual(['orchestrator', '/api/ideas/market/indices']);
    expect(QUERY_KEYS.settingsOverview).toEqual(['orchestrator', '/api/ideas/settings-overview']);
  });
});

describe('the one app shell (T-1198; T-1399 one layout: header + right rail, no footer)', () => {
  it('the shell renders on the first render (no flash of an old shell)', () => {
    const html = renderShell();
    expect(html).toContain('data-shell="app"');
    expect(html).not.toContain('<header class="topbar"');
  });

  it('renders MarketMind, one header line, the rail (Market panel + Alert box), no footer, skip link first', () => {
    const html = renderShell({pathname: '/backtesting', local: true});
    expect(html).toContain('data-testid="shell-header"');
    expect(html).toContain('data-testid="market-panel"');
    // T-1655: the server render draws the Alert box's frame; its rules and content arrive right after the first paint
    expect(html).toContain('data-testid="alert-box-pending"');
    expect(html).not.toContain('<footer');
    expect(html).not.toContain('data-testid="shell-strip"');
    expect(html).not.toContain('aria-label="Other pages"');
    expect(html).toContain('data-chip="clock"');
    expect(html).toContain('data-control="refresh"');
    expect(html).toContain('data-control="menu"');
    const firstFocusable = html.search(/<(a|button)\b/);
    expect(html.slice(firstFocusable, firstFocusable + 120)).toContain('Skip to content');
    // owner 4 Nov 2026: the status chips (session, Kite, data) are in the header, once; the strip under it has none
    const header = html.slice(html.indexOf('<header'), html.indexOf('</header>'));
    expect(header).toMatch(/data-chip="phase"/);
    expect(header).not.toMatch(/data-chip="(ws|mode|system|alerts)"/);
    expect(header).toContain('>MarketMind</b>');
  });
});

describe('T-1399 navigation: 8 pages, page tabs, no page lost (review must-fix 4)', () => {
  // Every route the old bar and footer linked.
  const todayRoutes = ['/system', '/personal-trades', '/dashboard', '/market-insight', '/orchestrator', '/portfolio',
    '/backtesting', '/chart', '/development', '/paper-ledger', '/news'];   // T-1403: /ai and /ai/news redirect to System › AI and News

  it('links every old route, as a page or a page tab', () => {
    // every link the shell offers: the pages and each page's tabs (this PC's tabs only when local)
    const links = local => PAGES.flatMap(p => [p, ...pageTabs(p.href, '', local)]).map(i => i.href);
    const hrefs = links(true).map(h => h.split('?')[0]);
    for (const route of todayRoutes) expect(hrefs).toContain(route);
    expect(links(false)).not.toContain('/development');   // this PC only
    expect(hrefs.some(h => /^https?:/.test(h))).toBe(false);
  });

  it('eight pages in header order; each route belongs to one page', () => {
    expect(PAGES.map(p => p.label)).toEqual(['Dashboard', 'Desk', 'Trades', 'Options', 'Charts', 'News', 'Backtest', 'System']);
    expect(pageFor('/portfolio').id).toBe('trades');
    expect(pageFor('/paper-ledger').id).toBe('backtest');
    expect(pageFor('/ai').id).toBe('system');
    expect(pageFor('/ai/news').id).toBe('news');
    expect(pageFor('/development').id).toBe('system');
    expect(pageFor('/insight').id).toBe('options');
    expect(pageFor('/').id).toBe('dashboard');
    expect(pageFor('/ui-fixture')).toBe(null);
    const html = renderShell({pathname: '/portfolio', local: true}, 'x');
    expect(html).toMatch(/href="\/personal-trades"[^>]*aria-current="page"|aria-current="page"[^>]*href="\/personal-trades"/);
  });

  it('page tabs mark the active view, including query views; Dev board only on this PC', () => {
    expect(pageTabs('/system', 'view=services', true).find(t => t.active).label).toBe('Services and jobs');
    expect(pageTabs('/system', 'view=kite', true).find(t => t.active).label).toBe('Kite and accounts');
    // T-2507: five System tabs (and the Dev board on this PC)
    expect(pageTabs('/system', '', true).map(t => t.label)).toEqual(['Health', 'Kite and accounts', 'Services and jobs', 'Storage and settings', 'AI', 'Dev board']);
    expect(pageTabs('/system', '', true).find(t => t.active).label).toBe('Health');
    expect(pageTabs('/system', 'tab=ai', true).find(t => t.active).label).toBe('AI');
    expect(pageTabs('/news', 'tab=knowledge', true).map(t => t.label)).toEqual(['India', 'World']);   // T-2448: no Knowledge tab
    expect(pageTabs('/system', '', false).map(t => t.label)).not.toContain('Dev board');
    expect(pageTabs('/system', '', true).map(t => t.label)).toContain('Dev board');
    expect(pageTabs('/portfolio').find(t => t.active).label).toBe('Holdings');
    expect(pageTabs('/dashboard')).toEqual([]);
  });

  it('names pages once; document titles use the same names', () => {
    expect(pageNameFor('/orchestrator')).toBe('Desk');
    expect(pageNameFor('/market-insight')).toBe('Options');
    expect(pageNameFor('/portfolio')).toBe('Trades · Holdings');
    expect(pageNameFor('/paper-ledger')).toBe('Backtest · Paper');
    expect(pageNameFor('/system', 'tab=ai')).toBe('System · AI');
    expect(pageNameFor('/system', 'view=storage')).toBe('System · Storage and settings');
    expect(pageNameFor('/')).toBe('Dashboard');
    for (const gone of ['/fno', '/signals', '/analysis']) expect(pageNameFor(gone)).toBe('');
    expect(documentTitleFor('/ai/news')).toBe('News');
  });

  it('shortcuts; ignored while typing; the unreachable phone page menu is gone (T-1971)', () => {
    expect(SHORTCUTS).toEqual({h: '/dashboard', d: '/orchestrator', t: '/personal-trades', i: '/market-insight', c: '/chart', n: '/news',
      b: '/backtesting', s: '/system', a: '/system?tab=ai'});
    expect(isTypingTarget({ tagName: 'INPUT' })).toBe(true);
    expect(isTypingTarget({ tagName: 'textarea' })).toBe(true);
    expect(isTypingTarget({ tagName: 'DIV', isContentEditable: true })).toBe(true);
    expect(isTypingTarget({ tagName: 'BODY' })).toBe(false);
    const html = renderShell({pathname: '/dashboard', local: true}, 'x');
    expect(html).not.toContain('page menu');   // T-1971: every page is reached from the nav tabs, never a hidden menu
  });

  it('T-607: the phase chip keeps its warning word in the short form', () => {
    expect(phaseShort({ label: 'NO CALENDAR · no new alerts · the exchange calendar could not be read' })).toBe('NO CALENDAR');
  });

  it('page name rule: in-page titles hidden except on the Kite callback page', () => {
    expect(renderShell({pathname: '/dashboard'}, 'x')).toContain('data-page-title="strip"');
    expect(renderShell({pathname: '/kite-callback'}, 'x')).toContain('data-page-title="page"');
  });
});

describe('shell phase (review must-fix 1)', () => {
  it('reads the config values it relies on (the config/context answer)', () => {
    // T-874: the opening window is removed; the last entry is the sourced boundary
    expect(REAL.rules).toEqual({ lastEntry: 'INDEX.close' });   // T-2122: no openingMinutes
  });

  it('08:00 on a trading day is EARLY with the Kite 06:00 expiry', () => {
    const p = shellPhase({ server: server('CLOSED', 'CLOSED'), config, now: ist('2026-10-08', '08:00') });
    expect(p.id).toBe('EARLY');
    expect(p.label).toContain('Kite token expires 06:00 · log in on the live PC after 06:00');
    expect(shellPhase({ server: server('PRE_OPEN', 'CLOSED', { opens_in_seconds: 4500 }), config, now: ist('2026-10-08', '08:30') }).id).toBe('EARLY');
    // before 06:00 it is still the closed night, not EARLY
    expect(shellPhase({ server: server('CLOSED', 'CLOSED'), config, now: ist('2026-10-08', '05:30') }).id).toBe('CLOSED');
  });

  it('09:05 is PRE-OPEN with the F&O pre-open 09:00–09:10 from session_schedule.yaml (T-1543, era from 7 Sep 2026)', () => {
    const p = shellPhase({ server: server('PRE_OPEN', 'PRE_MARKET'), config, now: ist('2026-10-08', '09:05') });
    expect(p.id).toBe('PREOPEN');
    expect(p.label).toBe('PRE-OPEN · F&O pre-open 09:00–09:10 · opens 09:15');
  });

  it('T-2122 09:16 is IN SESSION: no OPENING (quiet) phase, the 15-minute opening block is deleted', () => {
    const p = shellPhase({ server: server('LIVE', 'ACTIVE'), config, now: ist('2026-10-08', '09:16') });
    expect(p.id).toBe('SESSION');
    expect(p.label).not.toMatch(/OPENING|no new entries/);
  });

  it('11:00 is IN SESSION; LAST HOUR is not shown because no config names its start', () => {
    const p = shellPhase({ server: server('LIVE', 'LATE_SESSION'), config, now: ist('2026-10-08', '14:50') });
    expect(p.id).toBe('SESSION');
    expect(p.label).toBe('IN SESSION · entries closed 14:45 · auction 15:15 · F&O to 15:40');
    const withStart = { ...config, rules: { ...config.rules, lastHourStart: '14:15' } };
    expect(shellPhase({ server: server('LIVE', 'ACTIVE'), config: withStart, now: ist('2026-10-08', '14:20') }).id).toBe('LASTHOUR');
  });

  it('15:20 is AUCTION (cash and index frozen, options to 15:40); 15:37 is AFTER AUCTION', () => {
    const p = shellPhase({ server: server('CLOSING', 'CLOSING_AUCTION', { closes_in_seconds: 1200 }), config, now: ist('2026-10-08', '15:20') });
    expect(p.id).toBe('AUCTION');
    expect(p.label).toBe('AUCTION 15:15–15:35 · cash and index frozen · options trade to 15:40');
    const after = shellPhase({ server: server('CLOSING', 'CLOSING_AUCTION'), config, now: ist('2026-10-08', '15:37') });
    expect(after.id).toBe('POSTAUCTION');
    expect(after.label).toBe('AFTER AUCTION · index close known · F&O to 15:40');
  });

  it('15:40 is CLOSED with the next session', () => {
    const p = shellPhase({ server: server('CLOSED', 'POST_MARKET'), config, now: ist('2026-10-08', '15:40') });
    expect(p.id).toBe('CLOSED');
    expect(p.label).toContain('next session Fri 9 Oct');
  });

  it('a holiday (Tue 20 Oct) names the next session Wed 21 Oct; a weekend says weekend', () => {
    const p = shellPhase({ server: { mode: 'HOLIDAY', session: 'HOLIDAY', trading_day: false, calendar_verified: true }, config, now: ist('2026-10-20', '10:00') });
    expect(p.id).toBe('HOLIDAY');
    expect(p.label).toBe('HOLIDAY · next session Wed 21 Oct');
    const w = shellPhase({ server: { mode: 'CLOSED', session: 'CLOSED', trading_day: false, calendar_verified: true }, config, now: ist('2026-10-10', '10:00') });
    expect(w.label).toBe('CLOSED · weekend · next session Mon 12 Oct');
  });

  it('a failure is UNVERIFIED, never open', () => {
    for (const s of [null, undefined, { nope: 1 }]) {
      const p = shellPhase({ server: s, config, now: ist('2026-10-08', '11:00') });
      expect(p.id).toBe('UNVERIFIED');
      expect(p.label).toMatch(/^NO CALENDAR · no new alerts/);   // T-1728: plain words (old: 'UNVERIFIED · ...'), the id stays
    }
    expect(shellPhase({ server: null, config: null, now: ist('2026-10-08', '11:00') }).id).toBe('UNVERIFIED');
    expect(shellPhase({ server: server('UNKNOWN', 'UNKNOWN'), config, now: ist('2026-10-08', '11:00') }).id).toBe('UNVERIFIED');
    expect(shellPhase({ server: server('LIVE', 'ACTIVE', { calendar_verified: false }), config, now: ist('2026-10-08', '11:00') }).id).toBe('UNVERIFIED');
    // The server says trading day but core/config says holiday: the calendars disagree
    expect(shellPhase({ server: server('LIVE', 'ACTIVE'), config, now: ist('2026-10-20', '11:00') }).id).toBe('UNVERIFIED');
  });

  it('the countdown uses the server boundary less the time since it was read', () => {
    const at = ist('2026-10-08', '15:20');
    expect(countdown({ closes_in_seconds: 1200, session: 'CLOSING_AUCTION' }, at, at + 60000).text).toBe('F&O closes in 19 min');
    expect(countdown({ opens_in_seconds: 30 }, at, at + 5000).text).toBe('opens in 25 s');
    expect(countdown({}, at, at)).toBeNull();
  });
});

describe('T-2507 / T-2514 the Kite chip (the server\'s kite item; the quote age is the Data chip\'s)', () => {
  const now = ist('2026-10-08', '11:00');
  // the shell's lean board view carries header.readiness; its kite item is the one Kite reading (no Kite status read here)
  const withKite = (over) => ({operations: {header: {readiness: servedReadiness({kite: over})}}});

  it('logged in: "Kite OK until 06:00" whatever the quote age, steady on every poll and page', () => {
    const a = kiteChip(withKite({}), now, {id: 'SESSION'});
    expect(a).toMatchObject({text: 'Kite OK until 06:00', tone: 'ok'});
    expect(a.full).toBe('Logged in; good until 06:00 tomorrow (Kite ends every login then)');
  });

  it('logged out is red in session, amber when closed; the dev PC is neutral; unreadable is never OK', () => {
    const out = withKite({state: 'expired', level: 'act', words: 'Kite login needed: the token has expired'});
    expect(kiteChip(out, now, {id: 'SESSION'})).toMatchObject({text: 'Kite logged out', tone: 'crit', loggedOut: true,
      full: 'Kite login needed: the token has expired: log in on the live PC'});
    expect(kiteChip(out, now, {id: 'CLOSED'})).toMatchObject({text: 'Kite logged out', tone: 'act'});
    const dev = withKite({state: 'dev', machine: 'dev', words: 'Dev PC: no Kite login, by design'});
    expect(kiteChip(dev, now, null)).toMatchObject({text: 'Dev PC', tone: 'info'});
    expect(kiteChip({operations: null, operationsError: true}, now, null)).toMatchObject({text: 'Kite not known', tone: 'act'});
    expect(kiteChip({operations: null, operationsPending: true}, now, null)).toMatchObject({text: 'Kite …', tone: 'info'});
    expect(kiteChip(withKite({state: 'unverified', level: 'watch', words: 'Kite login not checked yet today'}), now, null).text).toBe('Kite not verified');
  });

  it('T-2514: one Kite reading: a broker status the board does not agree with never changes the chip', () => {
    // old code: the chip read the shell's own /kite/status booleans and said "Kite OK" beside a Health "to fix"
    const status = {kite: {connected: true, hasCredentials: true}, machine: {role: 'live'},
      ...withKite({state: 'expired', level: 'act', words: 'Kite login needed: the token has expired'})};
    expect(kiteChip(status, now, {id: 'SESSION'}).text).toBe('Kite logged out');
    const src = readFileSync(new URL('../lib/use-shell-status.js', import.meta.url), 'utf8');
    expect(src).not.toMatch(/kiteStatus|kiteBooleans/);
  });

  it('T-1166: no data-source read or pill (Kite is the one provider)', async () => {
    const model = await import('../components/shell/model.js');
    expect('dataSourcePill' in model).toBe(false);
    expect(() => datasetQuery('dataSources')).toThrow();
  });

  it('T-2507 "No orders" is a fixed fact in the ? menu, not a strip chip; no trading mode is read or shown', async () => {
    const model = await import('../components/shell/model.js');
    expect('NO_ORDERS_CHIP' in model || 'readinessModeView' in model || 'readinessMode' in model).toBe(false);
    expect(NO_ORDERS_LINE).toMatch(/^No orders: MarketMind is decision support only/);
    expect(NO_ORDERS_LINE).not.toMatch(/SHADOW|PAPER|forwarding|fwd/i);   // T-1183
    const v = marketPanelView({}, now, null);
    expect('mode' in v || 'status' in v).toBe(false);
  });
});

describe('T-1399 Market & status panel model (one place for session, Kite, data, ready, open risk, indices)', () => {
  const now = ist('2026-10-08', '11:00');
  it('before the first read the session says checking, not open and not UNVERIFIED; a failure is UNVERIFIED', () => {
    expect(sessionView({ session: undefined }, now).text).toBe('Session …');
    expect(sessionView({ session: null, context: config }, now).id).toBe('UNVERIFIED');
    const live = sessionView({ session: server('LIVE', 'ACTIVE', {closes_in_seconds: 3 * 3600 + 19 * 60}), sessionAt: now, context: config }, now);
    expect(live.text).toBe('IN SESSION · 3 h 19 min left');
    expect(live.tone).toBe('ok');
    expect(live.line).toBe('');   // a regular day has no extra line
  });

  it('open risk from /risk-day: "3 open · ₹x at stops", never a P&L figure; honest when unknown; Trades riskiest first', () => {
    expect(openRiskView({open_risk: 16394, realised_net: -42264, legs: [{}, {}, {}]}).text).toBe('3 open · ₹16,394 at stops');
    expect(openRiskView({open_risk: 0, legs: []}).text).toBe('No open trades');
    expect(openRiskView({open_risk: null, legs: [{}], unavailable: {used: 'charges unknown on X'}})).toMatchObject({text: '1 open · risk not known', title: 'charges unknown on X'});
    expect(openRiskView(null, {loading: true}).text).toBe('Open risk …');
    expect(openRiskView(null).text).toBe('Open risk not known');
    expect(openRiskView({open_risk: 16394, realised_net: -42264, legs: [{}]}).text).not.toMatch(/42,264|P&L|realised/);
    const html = renderShell({pathname: '/dashboard'}, 'x');
    expect(html).toContain('href="/personal-trades?sort=risk"');
  });

  it('indices: four indices + India VIX with change cue and age; stale, closed and unreadable are said in words', () => {
    const at = new Date(now - 7000).toISOString();
    const body = {indices: [{symbol: 'NIFTY', last: 22687.65, percent_change: -0.54, timestamp: at}, {symbol: 'BANKNIFTY', last: 54925.7, percent_change: 0.09, timestamp: at}],
      vix: {current: 15.76, percent_change: 0.51}, orchestrator: {observed_at: at}};
    const v = indicesView({indices: body, context: {staleSeconds: 60}}, now, {id: 'SESSION'});
    expect(v.rows.map(r => r.name)).toEqual(['NIFTY 50', 'BANK NIFTY', 'FIN NIFTY', 'MIDCAP', 'India VIX']);
    expect(v.rows[0]).toMatchObject({last: '22,687.65', change: '▼ −0.54%', tone: 'down', age: '7 s'});
    expect(v.rows[1]).toMatchObject({change: '▲ +0.09%', tone: 'up'});
    expect(v.rows[2]).toMatchObject({last: '—', ageState: 'unavailable'});
    expect(v.state).toBe('live');
    const old = new Date(now - 180_000).toISOString();
    const stale = indicesView({indices: {...body, indices: body.indices.map(r => ({...r, timestamp: old})), orchestrator: {observed_at: old}}, context: {staleSeconds: 60}}, now, {id: 'SESSION'});
    expect(stale.state).toBe('stale');
    expect(stale.warn).toBe('Prices 3 min old: stops still watched');
    expect(stale.warnTitle).toBe('Index prices 3 min old: stops are still checked from the trade feed');
    expect(indicesView({indices: body, context: {staleSeconds: 60}}, now, {id: 'CLOSED'}).rows[0].age).toBe('close');
    expect(indicesView({indices: null, indicesError: 'Kite session expired'}, now, null)).toMatchObject({state: 'unreadable', warn: 'Prices not readable yet', warnTitle: 'Index prices not readable: Kite session expired'});
    // pre-open: the last session's close and move, labelled, never today's 0.00 %
    const pre = {indices: [{symbol: 'NIFTY', last: 22811.35, percent_change: 0, timestamp: at,
      last_session: {date: '2026-10-07', close: 22811.35, previous_close: 22888.95, change: -77.6, change_pct: -0.34}}], orchestrator: {observed_at: at}};
    expect(indicesView({indices: pre, context: {staleSeconds: 60}}, now, {id: 'PREOPEN'}).rows[0]).toMatchObject({change: '▼ −0.34%', age: 'close', title: '−77.60 pts vs previous close · last session · Wed 7 Oct'});
    expect(indicesView({indices: pre, context: {staleSeconds: 60}}, now, {id: 'SESSION'}).rows[0].change).toBe('• 0.00%');
    expect(indicesView({indices: pre, context: {staleSeconds: 60}}, now, {id: 'UNVERIFIED'}).rows[0].change, 'session unknown, no move yet: last session').toBe('▼ −0.34%');
  });
});

describe('one shared poll every 15 s, paused while hidden', () => {
  // the shell's status reads are the query-core datasets (one leader tab per browser reads them; React Query's focus
  // manager pauses each poll while the tab is hidden and re-reads it when the tab is visible again). The old private
  // poll loop (createStatusPoller) is gone.
  it('reads session, WS line and readiness (with the Kite item) as datasets at the strip cadence, never in the background', () => {
    expect(SHELL_POLL_MS).toBe(15000);
    for (const name of ['sessionMode', 'shellStream', 'shellHealth']) {
      const q = datasetQuery(name);
      expect(q.refetchInterval({state: {}})).toBe(SHELL_POLL_MS);
      expect(q.refetchIntervalInBackground).toBe(false);
      expect(q.refetchOnWindowFocus).toBe(true);
    }
    expect(datasetQuery('sessionToday').refetchInterval({state: {}})).toBe(60_000);   // readiness changes slowly: once a minute
    const src = readFileSync(new URL('../lib/use-shell-status.js', import.meta.url), 'utf8');
    expect(src).not.toMatch(/setInterval|createStatusPoller|\bfetch\(/);
  });
});
