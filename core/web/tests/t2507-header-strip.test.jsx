// T-2507 (design 8.1 / 8.2 / 8.4): the header strip answers "can I trust the system right now, and does anything need
// me?": Session (+ holiday / special-session line) · Kite "OK until 06:00" · Data "Prices 2 s · capture OK" · Ready (opens
// System › Health) · Open risk (Trades by risk) · Alerts "2 need you · 1 new since HH:MM". The System pill and the
// "No orders" chip are gone (the ? menu says No orders). Each case fails on the old code (no Ready or Data chip of this
// kind, no alerts chip, no day line). SIMULATED bodies, a fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {dataFreshness} from '../lib/data-freshness.js';
import {alertsChipView, ALERT_HISTORY_HREF} from '../components/alerts-global/alert-count.js';
import {dayLine, marketPanelView} from '../components/shell/market-panel.js';
import {shellHealth} from '../lib/shell-health.js';
import {configContext} from './support/config-context.js';
import {servedData, servedReadiness} from './support/served-readiness.js';

vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));

const NOW = Date.parse('2026-10-29T10:00:00+05:30');
const ago = s => new Date(NOW - s * 1000).toISOString();
const lean = (header) => shellHealth({schema: 'mm.operations_board.v1', computed_at: ago(5), header});

// T-2509 W: the Data chip only words the server's header.data (core/ideas/header_facts.py data_freshness). Old code: it
// computed prices from the index stamps and capture from the board cards, and read a {prices, capture} block the server
// never sends.
describe('the Data chip: prices and capture in one, read from the server (lib/data-freshness.js)', () => {
  it('"Prices 2 s · capture OK"; the status read age is only the tooltip', () => {
    const d = dataFreshness({lean: lean({data: servedData()}), at: NOW - 4000, now: NOW});
    expect(d).toMatchObject({text: 'Prices 2 s · capture OK', tone: 'ok'});
    expect(d.title).toContain('status read 4 s ago');
    expect(d.title).toContain('Newest tick 2 s old (old after 60 s)');
  });
  it('capture: a gap is amber with its reason, down is red in session and amber off-market, resting is information', () => {
    const gap = dataFreshness({lean: lean({data: servedData({prices_age_seconds: 300, capture: 'GAP', capture_reason: 'newest tick 300 s old (limit 60 s)'})}), now: NOW});
    expect(gap).toMatchObject({text: 'Prices 5 min · capture gap', tone: 'act'});
    expect(gap.title).toContain('newest tick 300 s old (limit 60 s)');
    expect(dataFreshness({lean: lean({data: servedData({capture: 'DOWN', capture_reason: 'not answering: Collector'})}), now: NOW}))
      .toMatchObject({text: 'Prices 2 s · capture down', tone: 'crit'});
    expect(dataFreshness({lean: lean({data: servedData({market_open: false, capture: 'DOWN'})}), now: NOW}))
      .toMatchObject({text: 'Prices closed · capture down', tone: 'act'});
    expect(dataFreshness({lean: lean({data: servedData({market_open: false, capture: 'RESTING'})}), now: NOW}))
      .toMatchObject({text: 'Prices closed · capture resting', tone: 'info'});
  });
  it('an older board without header.data says "Not checked"; no answer at all is not known, never fine', () => {
    expect(dataFreshness({lean: lean({}), now: NOW})).toMatchObject({text: 'Data: not checked', tone: 'act'});
    expect(dataFreshness({lean: null, failed: true, now: NOW})).toMatchObject({text: 'Data: not known', tone: 'act'});
    expect(dataFreshness({lean: null, pending: true, now: NOW}).text).toBe('Data …');
    const kept = dataFreshness({lean: lean({data: servedData()}), failed: true, now: NOW});
    expect(kept.tone).toBe('act');
    expect(kept.title).toMatch(/^Last known status/);
  });
});

describe('the Alerts chip and the rail\'s alert history link', () => {
  it('"2 need you · 1 new since HH:MM" counts what arrived after this viewer last opened the rail', () => {
    const seen = Date.parse('2026-10-29T10:42:00+05:30');
    const v = alertsChipView({open: 2, state: 'live', times: [seen - 60_000, seen + 60_000]}, seen);
    expect(v).toMatchObject({text: '2 need you', fresh: '1 new since 10:42', tone: 'act'});
    expect(alertsChipView({open: 1, state: 'live', times: [seen + 1]}, null).fresh).toBe('');   // never opened: nothing called new
    expect(alertsChipView({open: 0, state: 'live'}).text).toBe('No alerts');
    expect(alertsChipView({open: 1, critical: 1, state: 'live'}).tone).toBe('crit');
    expect(ALERT_HISTORY_HREF).toBe('/orchestrator?review=alerts');
  });
});

describe('the Session chip day line (design 8.4.5)', () => {
  it('names a holiday with the next session, a weekend, and nothing on a regular day', () => {
    expect(dayLine({id: 'HOLIDAY', next: '2026-11-03'}, null)).toBe('Exchange holiday · opens Tue 3 Nov');
    expect(dayLine({id: 'CLOSED', weekend: true, next: '2026-11-02'}, null)).toBe('Weekend · opens Mon 2 Nov');
    expect(dayLine({id: 'SESSION', date: '2026-10-29'}, configContext())).toBe('');
  });
});

describe('the strip as drawn', () => {
  // T-2514: the Kite chip and the Ready chip read the same server kite item (old code: the chip read its own broker status
  // booleans, here still "connected", and said "Kite OK until 06:00" beside "1 to fix: Kite login")
  const status = {session: undefined, kite: {connected: true, hasApiKey: true}, at: NOW,
    operations: lean({readiness: servedReadiness({kite: {state: 'expired', level: 'act', words: 'Kite login needed: the token has expired'}}), data: servedData()})};
  it('the model has Ready, Data, Kite and no mode or System pill', () => {
    const v = marketPanelView(status, NOW, {data: {open_risk: 1000, legs: [{current_stop: 1}]}});
    expect(v.ready).toMatchObject({state: 'fix', word: '1 to fix: Kite login'});
    expect(v.kite).toMatchObject({text: 'Kite logged out', loggedOut: true});
    expect(v.data.text).toBe('Prices 2 s · capture OK');
    expect(v.risk).toMatchObject({text: '1 open · ₹1,000 at stops', href: '/personal-trades?sort=risk'});
    expect('mode' in v || 'status' in v).toBe(false);
  });
  it('renders the Ready link to Health in the header chips and the alert count on the bell; no "No orders" chip, no System pill', async () => {
    vi.doMock('@/lib/use-shell-status', () => ({useShellStatus: () => ({...status, busy: false, reload: () => {}, machine: {access: 'owner'}})}));
    const {default: Shell} = await import('../components/shell/Shell.jsx');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><Shell pathname="/dashboard" local>x</Shell></QueryClientProvider>);
    // owner 4 Nov 2026: the chips are in the header (StatusChips), next to the clock
    const chips = html.slice(html.indexOf('data-testid="status-chips"'), html.indexOf('data-testid="shell-header-end"'));
    const ready = /<a([^>]*data-chip="ready"[^>]*)>([^<]*)<\/a>/.exec(chips);
    expect(ready?.[2]).toBe('1 to fix: Kite login');
    expect(ready?.[1]).toContain('href="/system"');
    expect(html).toContain('data-testid="alerts-button"');
    expect(chips).toContain('href="/personal-trades?sort=risk"');
    expect(html).not.toMatch(/data-chip="(mode|system|alerts)"|>No orders</);
    vi.doUnmock('@/lib/use-shell-status');
  });
});
