// T-2101 (owner 28 Oct 2026): the Trades position card's Targets & stop drawer lists, per lot, the premium at which each
// profit step is reached (T1-T3, +₹1,000 / +₹2,500 per lot) and the approximate underlying level, labelled
// "approx., changes with IV and time". Numbers are the Tracker's (profit_steps, option_guide.profit_steps); the page
// only renders them. Fails on the old code: the card had no profit steps. Mocked Tracker data (SIMULATED), fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {configContext} from './support/config-context.js';
import {tradeCards} from '../components/personal/TradeFile.jsx';

const NOW = Date.parse('2026-10-28T11:00:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const STEPS = {underlying_label: 'approx., changes with IV and time', delta: 0.52, unavailable: {}, steps: [
  {label: 'T1', kind: 'TARGET', premium: 470, net_per_lot: 3190.12, underlying_approx: 25085.4},
  {label: '+₹1,000 / lot', kind: 'RUPEES', rupees_per_lot: 1000, premium: 436.2, net_per_lot: 1003.4, underlying_approx: 25019.6},
]};
const P = {id: 'P1', status: 'OPEN', kind: 'OPTION', side: 'BUY', product: 'NRML', tradingsymbol: 'NIFTY26NOV25000CE',
  display_name: 'NIFTY NOV 25000 CE (SIMULATED)', underlying: 'NIFTY', option_type: 'CE', expiry: '2026-11-24', quantity: 65,
  lots: 1, lot_size: 65, avg_price: 420, ltp: 431, levels: {stop: 380, targets: [470]}, risk_now: {stop: 380}, events: [],
  profit_steps: STEPS};
const drawer = p => text(renderToStaticMarkup(<>{tradeCards({id: 'P1', kind: 'open', p},
  {config: configContext(), now: NOW, phone: false, day: {}, learn: false, strip: {}}).filter(c => c.id === 'targets').map(c =>
  <article key={c.id}>{c.detail}</article>)}</>));

describe('T-2101 profit steps per lot on the Trades card', () => {
  it('shows each step premium, its net per lot and the approximate underlying level with the label', () => {
    const html = drawer(P);
    expect(html).toContain('approx., changes with IV and time');
    expect(html).toContain('T1: premium ₹470.00');
    expect(html).toContain('+₹1,000 / lot: premium ₹436.20');
    expect(html).toContain('NIFTY ≈ 25,019.6');
  });
  it('shows nothing when the Tracker sent no steps', () => {
    expect(drawer({...P, profit_steps: null})).not.toContain('Profit steps per lot');
  });
});
