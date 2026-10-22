import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard', useRouter: () => ({ push: () => {} }) }));
vi.mock('../components/CardGuide', () => ({ default: () => null }));

import Shell from '../components/shell/Shell.jsx';
import Strip, { HeaderStatus, istStripClock, stripView } from '../components/shell/Strip.jsx';
import { allLinks, documentTitleFor, footerItems, HOME, isTypingTarget, namedInNav, NAV, navItems, OTHER_PAGES, pageMenuItems, pageNameFor, pageTabItems, SHORTCUTS } from '../components/shell/nav.js';
import { countdown, dataSourcePill, kiteView, modeView, phaseShort, shellPhase } from '../components/shell/model.js';
import { createStatusPoller, kiteBooleans, needsSettingsOverview, shellIndicesPollMs, SHELL_POLL_MS } from '../lib/use-shell-status.js';
import {QUERY_KEYS} from '../hooks/query-core';
import { parseYamlSubset } from '../components/dashboard/schedule.js';
import { MARKETMIND_VERSION } from '../lib/version.js';

function renderShell(props = {}, children = 'content') {
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  return renderToStaticMarkup(<QueryClientProvider client={client}><Shell {...props}>{children}</Shell></QueryClientProvider>);
}

const CONFIG_DIR = path.resolve(__dirname, '../../config');
const config = {
  schedule: parseYamlSubset(readFileSync(path.join(CONFIG_DIR, 'session_schedule.yaml'), 'utf8')),
  calendar: JSON.parse(readFileSync(path.join(CONFIG_DIR, 'market_calendar.json'), 'utf8')),
  rules: { openingMinutes: 15, lastEntry: '14:45' },     // risk.yaml session_rules / entry (values asserted below)
  staleSeconds: 120,                                      // ideas.yaml monitoring.quote_stale_seconds
  machine: 'live',
  facts: { misFo: '15:26' },
};
const ist = (date, hhmm) => Date.parse(`${date}T${hhmm}:00+05:30`);
const server = (mode, session, extra = {}) => ({ mode, session, trading_day: true, calendar_verified: true, label: mode, ...extra });

describe('T-931 shared IST clock formatting', () => {
  it('keeps the shell strip clock in the shared 24-hour IST format', () => {
    expect(istStripClock(Date.parse('2026-10-08T11:41:58+05:30'))).toEqual({time: '11:41:58', day: 'Thu 8 Oct'});
    expect(istStripClock(NaN)).toEqual({time: '', day: ''});
  });
});

describe('T-1266 shared shell reads', () => {
  it('loads settings overview only on System/Settings routes and shares endpoint keys', () => {
    expect(needsSettingsOverview('/system')).toBe(true);
    expect(needsSettingsOverview('/settings')).toBe(true);
    expect(needsSettingsOverview('/system?view=accounts')).toBe(true);
    expect(needsSettingsOverview('/dashboard')).toBe(false);
    expect(shellIndicesPollMs('/dashboard')).toBe(0);
    expect(shellIndicesPollMs('/system')).toBe(0);
    expect(shellIndicesPollMs('/market-insight')).toBe(SHELL_POLL_MS);
    expect(QUERY_KEYS.shellContext).toEqual(['next', '/api/shell/context']);
    expect(QUERY_KEYS.marketIndices).toEqual(['orchestrator', '/api/market/indices']);
    expect(QUERY_KEYS.settingsOverview).toEqual(['orchestrator', '/api/orchestrator/settings-overview']);
  });
});

describe('the one app shell (T-1198: the v1 shell and its ?shell= switch are retired)', () => {
  it('the shell renders on the first render (no flash of an old shell)', () => {
    const html = renderShell();
    expect(html).toContain('data-shell="app"');
    expect(html).not.toContain('<header class="topbar"');
  });

  it('the shell renders MarketMind, one flat bar, strip, skip link first', () => {
    const html = renderShell();
    expect(html).toContain('data-shell="app"');
    expect(html).toContain('data-testid="marketmind-version"');
    expect(html).toContain(`aria-label="Version ${MARKETMIND_VERSION}"`);
    expect(html).not.toContain('class="topbar"');
    // T-607 (user 9 Oct): no group labels (TRADE / MARKET) and no group wrappers
    expect(html).not.toContain('aria-label="Trade"');
    expect(html).not.toContain('aria-label="Market"');
    expect(html).not.toMatch(/>(TRADE|MARKET|Trade|Market)</);
    expect(html).toContain('data-testid="shell-strip"');
    // "Skip to content" is the first focusable element
    const firstFocusable = html.search(/<(a|button)\b/);
    expect(html.slice(firstFocusable, firstFocusable + 120)).toContain('Skip to content');
    // T-983: only the selected page tabs sit in the top bar; all other links stay in the footer.
    expect(html).not.toContain('data-shell-more');
    expect(html).not.toContain('role="menu"');
    expect(html).toContain('aria-label="Page tabs"');
    expect(html).toContain('aria-label="Other pages"');
  });
});

describe('shell v2 navigation: no page lost (review must-fix 4)', () => {
  // Every route the retired v1 shell linked (its PRIMARY_GROUPS + MORE_ITEMS, removed by T-1198).
  const todayRoutes = ['/system', '/personal-trades', '/dashboard', '/market-insight', '/orchestrator', '/portfolio',
    '/backtesting', '/chart', '/development'];

  it('links every shell route, with News reached inside the AI pages (T-1278)', () => {
    expect(todayRoutes.length).toBeGreaterThanOrEqual(9);
    const hrefs = allLinks(true).map(i => i.href);
    for (const route of todayRoutes) expect(hrefs).toContain(route);
    expect(hrefs).toContain('/ai');
    expect(hrefs).not.toContain('/ai/news');
    expect(hrefs.some(h => /^https?:/.test(h))).toBe(false);   // no external AIAD page any more
  });

  it('keeps one AI entry in the shell and secondary pages in the footer', () => {
    const html = renderShell({pathname: '/ai/news', local: false}, 'x');
    expect(pageTabItems(true).map(i => i.label)).toEqual(['Dashboard', 'Desk', 'Trades', 'Insight', 'Charts', 'AI', 'Backtest', 'System', 'Development board']);
    expect(pageTabItems(false).map(i => i.label)).toEqual(['Dashboard', 'Desk', 'Trades', 'Insight', 'Charts', 'AI', 'Backtest', 'System']);
    // T-1096 adds Paper ledger to the footer; T-1278 drops the duplicate News and AI & Data footer entries.
    expect(footerItems(false).map(i => i.label)).toEqual(['Portfolio', 'Paper ledger']);
    for (const label of ['Dashboard', 'Desk', 'Trades', 'Insight', 'Charts', 'AI', 'Backtest', 'System', 'Paper ledger']) {
      expect(html).toContain(`>${label}</a>`);
    }
    expect(html).not.toContain('href="/ai/news"');
    expect(html).not.toContain('AI &amp; Data');
    expect(NAV.map(i => i.label)).toEqual(['Desk', 'Trades', 'Insight', 'Charts', 'AI', 'Portfolio', 'Backtest',
      'Paper ledger', 'System', 'Development board']);
    expect(navItems(true).map(i => i.href)).not.toEqual(expect.arrayContaining(['/session', '/settings', '/batches']));
    const offPc = navItems(false).map(i => i.label);
    expect(offPc).not.toContain('Development board');
    expect(navItems(null).some(i => i.localOnly)).toBe(false);
    expect(NAV.some(i => i.external)).toBe(false);
    expect(OTHER_PAGES).toHaveProperty('/ai/news', 'News');
    for (const retired of ['/audit', '/ledger-maintenance', '/chat']) expect(OTHER_PAGES).not.toHaveProperty(retired);
  });

  it('T-983: Dashboard is a page tab; version sits in the footer and header links are unique', () => {
    const html = renderShell({pathname: '/dashboard', local: true}, 'x');
    const header = html.slice(html.indexOf('<header'), html.indexOf('</header>'));
    const nav = header.slice(header.indexOf('<nav'), header.indexOf('</nav>'));
    const hrefs = [...nav.matchAll(/<a [^>]*href="([^"]+)"/g)].map(m => m[1]);
    expect(new Set(hrefs).size).toBe(hrefs.length);
    // T-1141: outside the tabs the top bar links only the status group (System) and Alerts (the Desk inbox)
    const rest = header.slice(header.indexOf('</nav>'));
    expect([...rest.matchAll(/<a [^>]*href="([^"]+)"/g)].map(m => m[1]).sort()).toEqual(['/orchestrator?focus=latest', '/system']);
    expect(header).toContain('>MarketMind</b>');
    expect(hrefs).toContain('/dashboard');
    expect(header).not.toContain('data-testid="marketmind-version"');
    expect(html.slice(html.indexOf('<footer'), html.indexOf('</footer>'))).toMatch(/data-testid="marketmind-version"/);
    expect(HOME.href).toBe('/dashboard');
    expect(NAV.some(i => i.href === '/dashboard' || i.href === '/')).toBe(false);
    expect(namedInNav('/dashboard')).toBe(true);
    expect(namedInNav('/portfolio')).toBe(false);
  });

  it('T-983: every page tab is fixed and secondary pages remain in the footer and phone menu', () => {
    expect(pageTabItems(true).map(i => i.href)).toEqual(['/dashboard', '/orchestrator', '/personal-trades', '/market-insight', '/chart', '/ai', '/backtesting', '/system', '/development']);
    expect(pageMenuItems(false).map(i => i.href)).toContain('/portfolio');
      expect(pageMenuItems(true).map(i => i.href)).toContain('/system');
      expect(pageMenuItems(true).map(i => i.href)).not.toEqual(expect.arrayContaining(['/session', '/settings', '/batches']));
    expect(pageMenuItems(true).map(i => i.href)).toContain('/ai');
    expect(pageMenuItems(true).map(i => i.href)).not.toContain('/ai/news');
    const menu = pageMenuItems(true).map(i => i.href);
    expect(new Set(menu).size).toBe(menu.length);
  });

  it('names pages once, including pages outside the bar; /fno /signals /analysis are gone (redirected)', () => {
    expect(pageNameFor('/orchestrator')).toBe('Desk');
    expect(pageNameFor('/dashboard')).toBe('Dashboard');
    expect(pageNameFor('/backtesting')).toBe('Backtest');
    expect(pageNameFor('/paper-ledger')).toBe('Paper ledger');
    const ledger = renderShell({pathname: '/paper-ledger', local: true}, 'x');
    expect(ledger).toMatch(/aria-current="page"[^>]*href="\/paper-ledger"/);
    for (const gone of ['/fno', '/signals', '/analysis']) expect(pageNameFor(gone)).not.toMatch(/F&O|Signals|Analysis/);
    expect(pageNameFor('/')).toBe('Dashboard');
  });

  it('uses the same names for document titles and navigation', () => {
    expect(['/personal-trades', '/market-insight', '/chart', '/ai', '/ai/news', '/backtesting', '/paper-ledger', '/system'].map(documentTitleFor))
      .toEqual(['Trades', 'Insight', 'Charts', 'AI', 'News', 'Backtest', 'Paper ledger', 'System']);
    expect(pageNameFor('/personal-trades')).toBe('Trades');
    expect(pageNameFor('/market-insight')).toBe('Insight');
  });

  it('phone menu uses the page names; shortcuts g d/t/i/h/c/n; ignored while typing', () => {
    expect(SHORTCUTS).toEqual({ d: '/orchestrator', t: '/personal-trades', i: '/market-insight', h: '/dashboard', c: '/chart', a: '/ai', n: '/ai/news' });
    expect(isTypingTarget({ tagName: 'INPUT' })).toBe(true);
    expect(isTypingTarget({ tagName: 'textarea' })).toBe(true);
    expect(isTypingTarget({ tagName: 'DIV', isContentEditable: true })).toBe(true);
    expect(isTypingTarget({ tagName: 'BODY' })).toBe(false);
    const html = renderShell({pathname: '/dashboard', local: true}, 'x');
    expect(html).toContain('aria-label="Open page menu"');
    expect(html).toContain('aria-controls="shell-pages"');
    expect(SHORTCUTS.h).toBe('/dashboard');
  });

  it('T-607: pills have a short form for the one-row header that keeps every warning word', () => {
    const now = Date.parse('2026-10-08T11:00:00+05:30');
    expect(kiteView({ kite: { connected: false, hasCredentials: true, tokenExpired: true }, phase: { id: 'SESSION' }, now }).short).toBe('Kite: log in (expired 06:00)');
    expect(kiteView({ kite: null, now }).short).toBe('Kite status unreadable');
    expect(kiteView({ kite: { connected: true }, machine: 'live', phase: { id: 'SESSION' }, stamps: ['2026-10-08T05:20:00Z'], staleSeconds: 120, now }).short).toMatch(/^Kite STALE /);
    expect(dataSourcePill({ indices: 'REPLAY' }).short).toBe('Data: not Kite');
    expect(phaseShort({ label: 'UNVERIFIED · no new alerts · the exchange calendar could not be read' })).toBe('UNVERIFIED');
    expect(modeView(null).short).toBe('Mode not reported');
    // T-1141: the Kite pill lives in the top bar (HeaderStatus), once, on every page
    const st = { session: null, kite: { connected: false, tokenExpired: true, hasCredentials: true }, overview: null, context: config };
    const html = renderToStaticMarkup(<HeaderStatus status={st} now={now} />);
    expect(html).toContain('title="Kite token expired');                 // full text in the tooltip
    expect(html).toContain('>Kite: log in (expired 06:00)<');             // short form
    expect(html).toContain('Kite token expired at 06:00 next day');       // full text kept for screen readers
    const strip = renderToStaticMarkup(<Strip pageName="Market news" pageInNav status={st} now={now} density="comfort" onDensity={() => {}} />);
    expect(strip).not.toMatch(/data-chip="(kite|phase|ws|clock)"/);       // the footer never repeats them
  });

  it('page name rule only inside v2: in-page titles hidden except on the Kite callback page', () => {
    expect(renderShell({pathname: '/dashboard'}, 'x')).toContain('data-page-title="strip"');
    expect(renderShell({pathname: '/kite-callback'}, 'x')).toContain('data-page-title="page"');
  });
});

describe('shell phase (review must-fix 1)', () => {
  it('reads the config files it relies on', () => {
    const risk = readFileSync(path.join(CONFIG_DIR, 'risk.yaml'), 'utf8');
    expect(risk).toMatch(/opening_session_no_trade_minutes: null\b/);        // T-874: removed
    expect(risk).toMatch(/last_new_entry_time_ist: "INDEX.close"/);           // T-874: the sourced boundary
  });

  it('08:00 on a trading day is EARLY with the Kite 06:00 expiry', () => {
    const p = shellPhase({ server: server('CLOSED', 'CLOSED'), config, now: ist('2026-10-08', '08:00') });
    expect(p.id).toBe('EARLY');
    expect(p.label).toContain('Kite token expires 06:00 · log in on the live PC after 06:00');
    expect(shellPhase({ server: server('PRE_OPEN', 'CLOSED', { opens_in_seconds: 4500 }), config, now: ist('2026-10-08', '08:30') }).id).toBe('EARLY');
    // before 06:00 it is still the closed night, not EARLY
    expect(shellPhase({ server: server('CLOSED', 'CLOSED'), config, now: ist('2026-10-08', '05:30') }).id).toBe('CLOSED');
  });

  it('09:05 is PRE-OPEN with the F&O pre-open 09:00–09:08 from session_schedule.yaml', () => {
    const p = shellPhase({ server: server('PRE_OPEN', 'PRE_MARKET'), config, now: ist('2026-10-08', '09:05') });
    expect(p.id).toBe('PREOPEN');
    expect(p.label).toBe('PRE-OPEN · F&O pre-open 09:00–09:08 · opens 09:15');
  });

  it('09:16 is OPENING (quiet) until 09:30', () => {
    const p = shellPhase({ server: server('LIVE', 'OPENING'), config, now: ist('2026-10-08', '09:16') });
    expect(p.id).toBe('OPENING');
    expect(p.label).toBe('OPENING (quiet) · no new entries until 09:30');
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
    expect(p.label).toContain('next session Fri 09 Oct');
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
      expect(p.label).toMatch(/^UNVERIFIED · no new alerts/);
    }
    expect(shellPhase({ server: null, config: null, now: ist('2026-10-08', '11:00') }).id).toBe('UNVERIFIED');
    expect(shellPhase({ server: server('UNKNOWN', 'UNKNOWN'), config, now: ist('2026-10-08', '11:00') }).id).toBe('UNVERIFIED');
    expect(shellPhase({ server: server('LIVE', 'ACTIVE', { calendar_verified: false }), config, now: ist('2026-10-08', '11:00') }).id).toBe('UNVERIFIED');
    // The server says trading day but mia/config says holiday: the calendars disagree
    expect(shellPhase({ server: server('LIVE', 'ACTIVE'), config, now: ist('2026-10-20', '11:00') }).id).toBe('UNVERIFIED');
  });

  it('the countdown uses the server boundary less the time since it was read', () => {
    const at = ist('2026-10-08', '15:20');
    expect(countdown({ closes_in_seconds: 1200, session: 'CLOSING_AUCTION' }, at, at + 60000).text).toBe('F&O closes in 19 min');
    expect(countdown({ opens_in_seconds: 30 }, at, at + 5000).text).toBe('opens in 25 s');
    expect(countdown({}, at, at)).toBeNull();
  });
});

describe('Kite, quote age, data source and mode (review must-fix 2)', () => {
  const now = ist('2026-10-08', '15:20');
  const old = new Date(now - 300_000).toISOString();
  const fresh = new Date(now - 4_000).toISOString();
  const kite = { connected: true, hasCredentials: true, tokenExpired: false, tokenUnverified: false };

  it('during the auction a frozen quote reads "frozen (auction)", not STALE', () => {
    const v = kiteView({ kite, machine: 'live', phase: { id: 'AUCTION' }, stamps: [fresh, old], staleSeconds: 120, now });
    expect(v.text).toBe('Kite logged in · quotes frozen (auction)');
    expect(v.text).not.toContain('STALE');
  });

  it('after close shows a muted close marker from the schedule, never an amber stale age', () => {
    // T-913: the F&O close of the era (session_schedule.yaml NSE-CAS-2026-08: 15:40), was the constant "last 15:30"
    const phase = shellPhase({ server: server('CLOSED', 'POST_MARKET'), config, now: ist('2026-10-08', '16:05') });
    const v = kiteView({ kite, machine: 'live', phase, stamps: [old], staleSeconds: 120, now });
    expect(v).toMatchObject({ text: 'Kite logged in · closed · last 15:40', short: 'Kite connected', tone: 'info', kind: 'closed' });
    expect(v.text).not.toContain('STALE');
    // no schedule: no close time is invented
    const bare = kiteView({ kite, machine: 'live', phase: { id: 'CLOSED', afterClose: true }, stamps: [old], staleSeconds: 120, now });
    expect(bare).toMatchObject({ text: 'Kite logged in · closed · close time UNAVAILABLE (session schedule)', short: 'Kite connected', kind: 'closed' });
  });

  it('in session the OLDEST quote decides, and over the limit is STALE', () => {
    expect(kiteView({ kite, machine: 'live', phase: { id: 'SESSION' }, stamps: [fresh, old], staleSeconds: 120, now }).text)
      .toBe('Kite logged in · quotes 5 min · STALE (over 120 s)');
    expect(kiteView({ kite, machine: 'live', phase: { id: 'SESSION' }, stamps: [fresh], staleSeconds: 120, now }).text).toBe('Kite connected · quotes 4 s');
  });

  it('T-839: with the login time the chip shows "since HH:MM", the same on every poll and page', () => {
    const since = { ...kite, connectedSince: '2026-10-16T02:09:00+00:00' };   // 07:39 IST
    const a = kiteView({ kite: since, machine: 'live', phase: { id: 'SESSION' }, stamps: [fresh], staleSeconds: 120, now });
    const b = kiteView({ kite: since, machine: 'live', phase: { id: 'SESSION' }, stamps: [new Date(now - 14_000).toISOString()], staleSeconds: 120, now });
    expect(a.short).toBe('Kite connected · 07:39');
    expect(b.short).toBe(a.short);                       // the quote age moves; the chip does not
    expect(a.text).toBe('Kite connected · 07:39 IST · quotes 4 s');
    expect(kiteBooleans({ connected: true, connectedSince: 'nope' }).connectedSince).toBe(null);
  });

  it('expired names the 06:00 token end; the dev PC is neutral; unreadable is not "connected"', () => {
    expect(kiteView({ kite: { connected: false, hasCredentials: true, tokenExpired: true }, phase: { id: 'EARLY' }, now }))
      .toMatchObject({text: 'Kite token expired at 06:00 next day · log in on the live PC', short: 'Kite: log in (expired 06:00)', tone: 'critical'});
    expect(kiteView({ kite, machine: 'dev', now })).toMatchObject({ text: 'dev PC · never logs in to Kite', tone: 'info' });
    expect(kiteView({ kite: null, now }).text).toBe('Kite status unreadable');
  });

  it('keeps only the Kite booleans (no key hint)', () => {
    expect(kiteBooleans({ connected: true, apiKeyHint: 'ab…12', hasCredentials: true })).toEqual({ connected: true, hasCredentials: true, tokenExpired: false, tokenUnverified: false, connectedSince: null });
    expect(kiteBooleans({})).toBeNull();
  });

  it('a data-source pill appears only when a source is not Kite', () => {
    expect(dataSourcePill({ indices: 'KITE', option_chain: 'KITE' })).toBeNull();
    expect(dataSourcePill({ indices: 'REPLAY' }).text).toBe('Data: REPLAY');
    expect(dataSourcePill({ indices: 'REPLAY' }).tone).toBe('action');
    expect(dataSourcePill(null)).toBeNull();
  });

  it('the mode pill reads the settings overview and always says no orders', () => {
    const overview = { settings: [{ id: 'rules.trading_mode', display: 'SHADOW' }] };
    expect(modeView(overview)).toMatchObject({ text: 'SHADOW · no orders', short: 'SHADOW', tone: 'info' });
    expect(modeView(overview).phone).toBe('SHADOW');
    expect(modeView(null).text).toBe('Mode not reported · no orders');
    for (const view of [modeView(overview), modeView(null)]) expect(`${view.text} ${view.short} ${view.phone}`).not.toMatch(/forwarding|fwd/i);   // T-1183
    expect(modeView({settings: [{id: 'rules.trading_mode', value: 'LIVE'}]}).short).not.toContain('?');
  });
});

describe('owner status strip', () => {
  it('does not display a legacy Wi-Fi read-only indicator', () => {
    const base = { session: server('LIVE', 'ACTIVE'), sessionAt: ist('2026-10-08', '11:00'), kite: undefined, overview: null };
    const html = renderToStaticMarkup(<Strip pageName="Dashboard" status={{ ...base, context: { ...config, readOnly: true } }} now={ist('2026-10-08', '11:00')} density="comfort" onDensity={() => {}} />);
    expect(html).not.toContain('Read-only (LAN)');
    expect(html).toContain('>Dashboard<');
    expect(html).toContain('data-control="learn"');
    expect(html).toContain('data-control="tour"');
    expect(html).toContain('data-control="refresh"');
    expect(html).toContain('aria-label="Display density"');
  });

  it('before the first read the phase says checking, not open and not UNVERIFIED', () => {
    expect(stripView({ session: undefined }, ist('2026-10-08', '11:00')).loading).toBe(true);
    expect(stripView({ session: null, context: config }, ist('2026-10-08', '11:00')).phase.id).toBe('UNVERIFIED');
  });

  it('T-1266 marks the mode unavailable when settings overview is not requested and the readiness read has no mode', () => {
    const now = ist('2026-10-08', '11:00');
    expect(stripView({overviewNotRequested: true, today: null}, now).mode.text).toBe('mode UNAVAILABLE');
    expect(stripView({overviewNotRequested: true, today: {checks: [{name: 'Trading mode SHADOW', status: 'UNKNOWN', detail: 'Mode unknown'}]}}, now).mode.text)
      .toBe('mode UNAVAILABLE');
    expect(stripView({overviewNotRequested: true}, now).mode.text).toBe('mode …');   // readiness not read yet
  });

  it('T-1291 pages without the settings overview show the mode from the readiness read (GET /session/today)', () => {
    const today = {checks: [{name: 'Services', status: 'PASS', detail: 'platform healthy'},
      {name: 'Trading mode SHADOW', status: 'PASS', detail: 'Mode SHADOW'}]};
    const mode = stripView({overviewNotRequested: true, today}, ist('2026-10-08', '11:00')).mode;
    expect(mode).toMatchObject({text: 'SHADOW · no orders', short: 'SHADOW', tone: 'info', mode: 'SHADOW'});
    // a non-SHADOW mode is shown as reported and flagged, never rewritten
    const paper = stripView({overviewNotRequested: true, today: {checks: [{name: 'Trading mode SHADOW', status: 'FAIL', detail: 'Mode PAPER'}]}},
      ist('2026-10-08', '11:00')).mode;
    expect(paper).toMatchObject({short: 'PAPER', tone: 'action'});
  });

  it('T-1141: before anything is read the top bar keeps every slot (session, Kite, WS, clock placeholders), so it never shifts', () => {
    const loading = renderToStaticMarkup(<HeaderStatus status={{}} now={null} />);
    for (const chip of ['phase', 'kite', 'ws', 'alerts', 'clock']) expect(loading).toContain(`data-chip="${chip}"`);
    expect(loading).toContain('Session …');
    expect(loading).toContain('WS …');
    expect(loading).toContain('--:--:--');
    expect(loading).toContain('data-control="sound"');
    const known = renderToStaticMarkup(<HeaderStatus status={{ session: null, context: config, stream: { connected: true, subscribed: 42, lastTickAgeS: 1 } }} now={ist('2026-10-08', '11:00')} />);
    expect(known).toContain('Kite stream connected · 42 symbols · last tick 1 s ago');
    expect(known).toContain('href="/orchestrator?focus=latest"');    // alerts open the Desk on the newest alert (T-1261)
    expect(renderToStaticMarkup(<HeaderStatus status={{ stream: { state: 'unreadable', reason: 'timeout' } }} now={null} />)).toContain('Kite stream unreadable: timeout');
  });
});

describe('one shared poll every 15 s, paused while hidden', () => {
  function fakeDoc() {
    const listeners = new Map();
    return {
      hidden: false,
      addEventListener: (t, fn) => listeners.set(t, fn),
      removeEventListener: (t) => listeners.delete(t),
      fire: (t) => listeners.get(t)?.(),
      listeners,
    };
  }
  function fakeTimers() {
    const t = { fn: null, ms: null, cleared: false };
    return { t, setInterval: (fn, ms) => { t.fn = fn; t.ms = ms; return 1; }, clearInterval: () => { t.cleared = true; } };
  }

  it('loads on start, polls while visible, skips while hidden, re-reads on becoming visible, stops cleanly', () => {
    const calls = [];
    const doc = fakeDoc();
    const timers = fakeTimers();
    const poller = createStatusPoller({ load: (why) => calls.push(why), doc, timers });
    poller.start();
    expect(SHELL_POLL_MS).toBe(15000);
    expect(timers.t.ms).toBe(15000);
    expect(calls).toEqual(['start']);
    timers.t.fn();
    expect(calls).toEqual(['start', 'poll']);
    doc.hidden = true;
    timers.t.fn(); timers.t.fn();
    doc.fire('visibilitychange');
    expect(calls).toEqual(['start', 'poll']);   // nothing while hidden
    doc.hidden = false;
    doc.fire('visibilitychange');
    expect(calls).toEqual(['start', 'poll', 'visible']);
    poller.stop();
    expect(timers.t.cleared).toBe(true);
    expect(doc.listeners.has('visibilitychange')).toBe(false);
  });
});
