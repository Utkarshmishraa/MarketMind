// T-2507 (design 8.1 / 8.2 / 8.4): the header strip answers "can I trust the system right now, and does anything need
// me?": Session (+ holiday / special-session line) · Kite "OK until 06:00" · Data "Prices 2 s · capture OK" · Ready (opens
// System › Health) · Open risk (Trades by risk) · Alerts "2 need you · 1 new since HH:MM". The System pill and the
// "No orders" chip are gone (the ? menu says No orders). Each case fails on the old code (no Ready or Data chip of this
// kind, no alerts chip, no day line). SIMULATED bodies, a fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {capturePart, dataFreshness, pricesPart} from '../lib/data-freshness.js';
import {alertsChipView, ALERT_HISTORY_HREF} from '../components/alerts-global/alert-count.js';
import {dayLine, marketPanelView} from '../components/shell/market-panel.js';
import {shellHealth} from '../lib/shell-health.js';
import {configContext} from './support/config-context.js';

vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));

const NOW = Date.parse('2026-10-29T10:00:00+05:30');
const ago = s => new Date(NOW - s * 1000).toISOString();
const card = (id, health, extra = {}) => ({id, label: id === 'collector' ? 'Collector' : 'Market data', health, ...extra});
const lean = (cards, header = {overall: 'OK', causes: []}) => shellHealth({schema: 'mm.operations_board.v1', computed_at: ago(5), header, cards});

describe('the Data chip: prices and capture in one (lib/data-freshness.js)', () => {
  it('"Prices 2 s · capture OK"; the status read age is only the tooltip', () => {
    const status = {stamps: [ago(2), ago(1)], operations: lean([card('collector', 'OK'), card('market-data', 'OK')]), at: NOW - 4000};
    const d = dataFreshness({status, now: NOW, staleSeconds: 60});
    expect(d).toMatchObject({text: 'Prices 2 s · capture OK', tone: 'ok'});
    expect(d.title).toContain('status read 4 s ago');
  });
  it('the oldest quote decides; over the limit is amber; a stopped stream is No feed; closed says so', () => {
    expect(pricesPart({stamps: [ago(1), ago(300)], now: NOW, staleSeconds: 120})).toMatchObject({word: 'Prices 5 min', tone: 'act'});
    expect(pricesPart({stamps: [ago(1)], now: NOW, wsDown: true})).toMatchObject({word: 'No feed', tone: 'crit'});
    expect(pricesPart({stamps: [ago(9000)], now: NOW, closed: true}).word).toBe('Prices closed');
    expect(pricesPart({stamps: null, now: NOW, indicesError: 'HTTP 502'}).word).toBe('Prices not read');
  });
  it('capture: down is red in session, resting at night is information, a late card is slow', () => {
    expect(capturePart({c: card('collector', 'FAULT')}, {trading: true})).toMatchObject({word: 'capture down', tone: 'crit'});
    expect(capturePart({c: card('collector', 'UNAVAILABLE', {resting: true})})).toMatchObject({word: 'capture resting', tone: 'info'});
    expect(capturePart({m: card('market-data', 'OK', {freshness: {over_budget: true}})}).word).toBe('capture slow');
    expect(capturePart(null, {failed: true}).word).toBe('capture not known');
  });
  it('the board\'s own data verdict wins once it is served (T-2509)', () => {
    const status = {operations: {header: {data: {prices: 'Prices 3 s', capture: 'capture OK', tone: 'ok'}}}, at: NOW};
    expect(dataFreshness({status, now: NOW}).text).toBe('Prices 3 s · capture OK');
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
  const status = {session: undefined, kite: {connected: true, hasApiKey: true}, stamps: [ago(2)], at: NOW,
    operations: lean([card('collector', 'OK'), card('market-data', 'OK')], {overall: 'FAULT', causes: [{id: 'kite', label: 'Kite login', status: 'FAULT'}]})};
  it('the model has Ready, Data, Kite and no mode or System pill', () => {
    const v = marketPanelView(status, NOW, {data: {open_risk: 1000, legs: [{current_stop: 1}]}});
    expect(v.ready).toMatchObject({state: 'fix', word: '1 to fix: Kite login'});
    expect(v.kite.text).toBe('Kite OK until 06:00');
    expect(v.data.text).toBe('Prices 2 s · capture OK');
    expect(v.risk).toMatchObject({text: '1 open · ₹1,000 at stops', href: '/personal-trades?sort=risk'});
    expect('mode' in v || 'status' in v).toBe(false);
  });
  it('renders the Ready link to Health and the alerts chip; no "No orders" chip and no System pill on the strip', async () => {
    vi.doMock('@/lib/use-shell-status', () => ({useShellStatus: () => ({...status, busy: false, reload: () => {}, machine: {access: 'owner'}})}));
    const {default: Shell} = await import('../components/shell/Shell.jsx');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><Shell pathname="/dashboard" local>x</Shell></QueryClientProvider>);
    const strip = html.slice(html.indexOf('data-testid="market-status"'), html.indexOf('data-testid="index-ticker"'));
    const ready = /<a([^>]*data-chip="ready"[^>]*)>([^<]*)<\/a>/.exec(strip);
    expect(ready?.[2]).toBe('1 to fix: Kite login');
    expect(ready?.[1]).toContain('href="/system"');
    expect(strip).toContain('data-chip="alerts"');
    expect(strip).toContain('href="/personal-trades?sort=risk"');
    expect(strip).not.toMatch(/data-chip="(mode|system)"|>No orders</);
    vi.doUnmock('@/lib/use-shell-status');
  });
});
