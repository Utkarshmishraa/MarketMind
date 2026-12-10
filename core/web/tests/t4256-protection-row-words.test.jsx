// T-4256 (owner 20 Nov 2026): a protection leg's row printed 'Stop 24,810.00' (an index level) and a premium 'Target' beside a
// premium that had fallen. Now the row says 'Pair stop ... on the future, not this option' and prints no premium target; an ordinary
// row keeps its Stop and Target. SIMULATED rows, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {OpenRow} from '../components/trades/TradesList';
import {TargetsCard} from '../components/trades/OpenFacts';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const base = {id: 'x', chips: [], keep: null, file: {time: {}}, entry: 483.6, now: {price: 261.8}, pnl: -1};

describe('Trades: a protection row never mixes the future\'s level into the option\'s row', () => {
  it('says Pair stop on the future and prints no premium target', () => {
    const words = text(render(<OpenRow row={{...base, name: 'NIFTY JAN 25000 PE', word: 'protection', stop: 24810, stop_of: 'pair', target: 630.5}} now={0} selected={false} onSelect={() => {}} />));
    expect(words).toMatch(/Pair stop 24,810\.00 on the future, not this option/);
    expect(words).not.toMatch(/Target 630/);
  });

  it('an ordinary row keeps its Stop and Target', () => {
    const words = text(render(<OpenRow row={{...base, name: 'NIFTY NOV 25200 CE', word: 'hold', stop: 125.25, stop_of: null, target: 168.6}} now={0} selected={false} onSelect={() => {}} />));
    expect(words).toMatch(/Stop 125\.25/);
    expect(words).toMatch(/Target 168\.60/);
    expect(words).not.toMatch(/Pair stop/);
  });
});

describe('Trades: the protection leg\'s Targets and stop card', () => {
  it('shows the pair stop level and no target or milestone on the option price', () => {
    const words = text(render(<TargetsCard now={0} row={{...base, side: 'BUY', qty: 65, stop: 25675, stop_of: 'pair',
      file: {lot_size: 65, targets: [{n: 1, price: 551.4}], profit_steps: {steps: [{label: 'L1', premium: 600}]}}}} />));
    expect(words).toMatch(/Pair stop on the future 25,675\.00/);
    expect(words).not.toMatch(/Target \d|551|milestones/);
  });
});
