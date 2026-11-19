// T-3397 (owner 12 Nov 2026: use the new Kite reads smartly): the charges check on Trades > History, the hedged pair's
// margin from Kite's basket margin, and "Your Kite alerts" on the owner's Dashboard, each in plain words (the trades
// service's answers, core/trades/kite_calcs.py). Old behaviour: no charges card, no margin line on the pair, no alerts
// card. Fixed SIMULATED answers, a fixed clock, no network, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {ChargesCheckBody} from '../components/trades/history/ChargesCheck';
import {historyCards} from '../components/trades/history/history-cards';
import {HedgeGroup} from '../components/trades/TradesList';
import {KiteAlertsBody} from '../components/dashboard/KiteAlerts';
import {buildView, dashboardCards} from '../components/dashboard/Dashboard.jsx';
import {configContext} from './support/config-context.js';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

const CHARGES = {state: 'ok', day: '2026-11-12', headline: 'Kite charged ₹180.10 on 2 orders; our model said ₹191.60, ₹11.50 more than Kite',
  biggest: {name: 'SELL 35 BANKNIFTY26JANFUT', diff: 11.5, line: 'Biggest difference: SELL 35 BANKNIFTY26JANFUT: Kite ₹120.00, ours ₹131.50 (+₹11.50, mostly STT)'},
  notes: ['1 order our model cannot price (Kite priced it); left out of the totals'],
  rows: [{name: 'BUY 75 NIFTY26JAN25000PE', status: 'OK', kite: 60.1, ours: 60.1, diff: 0, word: 'matches'},
    {name: 'BUY 1 CRUDEOIL26JANFUT', status: 'UNMODELLED', kite: 55, ours: null, diff: null, word: 'our model cannot price it'}],
  basis: "Kite's charges calculation of today's fills (its contract note) against our charges model; Kite checks today's fills only"};

describe('Trades > History: the charges check', () => {
  it('says Kite against ours, the biggest difference and the left-out orders plainly', () => {
    const words = text(render(<ChargesCheckBody data={CHARGES} />));
    expect(words).toMatch(/Kite charged ₹180\.10 on 2 orders; our model said ₹191\.60/);
    expect(words).toMatch(/Biggest difference: SELL 35 BANKNIFTY26JANFUT/);
    expect(words).toMatch(/our model cannot price/);
    expect(words).not.toMatch(CODE);   // UNMODELLED / UNMATCHED never on screen
    expect(text(render(<ChargesCheckBody data={{state: 'not_read', reason: 'Kite is not logged in'}} />)))
      .toMatch(/Charges check not read: Kite is not logged in/);
  });
  it('is one of History\'s cards', () => {
    const cards = historyCards({history: {period: 'month', data: null, error: '', setPeriod: () => {}, retry: () => {}}});
    expect(cards.find(c => c.id === 'charges')?.title).toBe('Charges check · today');
  });
});

const GROUP = {id: 'hedge:BANKNIFTY:LONG', label: 'BANKNIFTY protective put', what: 'long BANKNIFTY JAN FUT protected by BANKNIFTY JAN 60000 PE',
  pnl: 48068, legs: ['bf', 'bpe'], base_ids: ['bf']};

describe('Trades: the hedged pair\'s margin', () => {
  it('shows Kite\'s margin for the pair and what the hedge saves', () => {
    const margin = {state: 'ok', margin: 112500.5, without_hedge: 245000, benefit: 132499.5,
      line: 'Margin for the pair ₹1,12,500.50; the legs alone ₹2,45,000.00, so the hedge saves ₹1,32,499.50'};
    const words = text(render(<HedgeGroup group={{...GROUP, margin}} />));
    expect(words).toMatch(/Margin for the pair ₹1,12,500\.50; the legs alone ₹2,45,000\.00, so the hedge saves ₹1,32,499\.50/);
  });
  it('says not read with the reason when Kite cannot answer', () => {
    const html = render(<HedgeGroup group={{...GROUP, margin: {state: 'not_read', word: 'not read', reason: 'Kite did not answer'}}} />);
    expect(html).toContain('data-testid="hedge-margin"');
    expect(text(html)).toMatch(/Margin not read: Kite did not answer/);
    expect(text(html)).not.toMatch(CODE);
  });
});

const ALERTS = {state: 'ok', headline: '2 alerts on Kite, 1 on', basis: 'your alerts as Kite lists them (read only: set or change them on Kite)',
  rows: [{id: 'a', name: 'SIM NIFTY above', condition: 'NIFTY 50 last price at or above 26,000.00', status: 'on', times: 2,
    last_triggered: '2026-11-12T09:31:44+05:30', kind: null},
  {id: 'b', name: 'SIM SBIN below', condition: 'SBIN last price at or below 780.50', status: 'off', why_off: 'expired', times: 0, last_triggered: null}]};

describe('Dashboard: your Kite alerts', () => {
  it('lists name, condition, on or off and the last trigger', () => {
    const now = Date.parse('2026-11-12T15:00:00+05:30');
    const words = text(render(<KiteAlertsBody data={ALERTS} now={now} />));
    // UI WP-2 (spec H8): the status is a word of its own (Active / Off), never a bare "on" that reads like a cut name
    expect(words).toMatch(/2 alerts on Kite · 1 active/);
    expect(words).toMatch(/SIM NIFTY above Triggered, still on NIFTY 50 last price at or above 26,000\.00 Last triggered 09:31/);
    expect(words).toMatch(/SIM SBIN below Off SBIN last price at or below 780\.50 Not triggered yet/);
    expect(text(render(<KiteAlertsBody data={{state: 'not_read', reason: 'Kite is not logged in'}} />)))
      .toMatch(/Your Kite alerts not read: Kite is not logged in/);
  });
  it('is a card on the owner\'s Dashboard only', () => {
    const {schedule, calendar, staleSeconds, rules} = configContext();
    const now = Date.parse('2026-10-08T11:42:07+05:30');
    const wait = {data: null, error: ''};
    const universe = {name: 'NIFTY 50', status: 'OK', error: '', source: 'NSE', items: []};
    const ui = {selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', research: ''};
    const noop = () => {};
    const set = {selected: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};
    const base = {...buildView({config: {schedule, calendar, staleSeconds, rules}, now, insight: wait, universe, catalogue: {rows: []},
      monitor: {data: {events: []}, error: ''}, plan: wait, news: {data: null, error: ''}, ui}), sectorOf: () => ''};
    const ids = view => dashboardCards({view, ui, set, universe, now}).map(c => c.id);
    expect(ids({...base, ownerKite: false})).not.toContain('kite-alerts');
    expect(ids({...base, ownerKite: true})).toContain('kite-alerts');
    const card = dashboardCards({view: {...base, ownerKite: true}, ui, set, universe, now}).find(c => c.id === 'kite-alerts');
    const client = new QueryClient();
    expect(text(render(<QueryClientProvider client={client}>{card.body}</QueryClientProvider>))).toMatch(/Reading your Kite alerts/);
  });
});
