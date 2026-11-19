// T-3742 (roadmap phase 1, committee gap 4): the option card's money section said what one lot needs and risks, but not what
// the paper capital (config/paper_capital.yaml: 1 lakh, 0.5 % per trade) would make of it. The server serves the sentence
// (ideas/paper_capital.py card_sizing, the paper replay's own sizing functions: sizing.paper_capital); this card draws it
// next to 'Risks to the stop', labelled simulated and uncalibrated, and draws nothing when the server sent none (a card
// of a stock, a future or a short). Fails on the old code: no such row. SIMULATED bodies, no clock, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import SIZE from '../lib/desk-logic/size-view.js';
import {Drawn} from '../components/desk/case/SizeCard';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const OPTION = {cash_per_lot: 9100, loss_per_lot_all_in: 1500, loss_per_lot_at_stop: 1400, costs_per_lot: 56, break_even_premium: 121.3, lots_that_fit_by_cash: 4};
const FITS = {status: 'FITS', text: 'One lot risks ₹100 at the stop; at 1 lakh and 0.5 % risk that is 5 lots.'};
const NOT = {status: 'NOT_AFFORDABLE_RISK', text: 'One lot risks ₹1,700 at the stop; not affordable at 1 lakh: needs about ₹3,40,000.'};

describe('T-3742: the paper capital line in the money section', () => {
  it('sits right after the risk to the stop, in the server\'s words, labelled simulated and uncalibrated', () => {
    const v = SIZE.sizeView({...OPTION, paper_capital: FITS}, {});
    expect(v.rows.map(r => r.key)).toEqual(['need', 'risk', 'paper', 'charges', 'breakeven', 'covers', 'room']);
    const row = v.rows[2];
    expect(row.label).toBe('On paper capital (simulated, uncalibrated)');
    expect(row.value).toBe(FITS.text);
    expect(text(render(<Drawn v={v} />))).toContain('On paper capital (simulated, uncalibrated) One lot risks ₹100 at the stop; at 1 lakh');
  });
  it('a lot the capital cannot afford says what it needs, as a thing to notice', () => {
    const row = SIZE.sizeView({...OPTION, paper_capital: NOT}, {}).rows[2];
    expect(row.value).toMatch(/not affordable at 1 lakh: needs about ₹3,40,000\.$/);
    expect(row.tone).toBe('act');
  });
  it('a card with no paper capital block (a stock, a future, a short, an older server) has no such line', () => {
    expect(SIZE.sizeView(OPTION, {}).rows.map(r => r.key)).not.toContain('paper');
    expect(SIZE.sizeView({...OPTION, paper_capital: null}, {}).rows.map(r => r.key)).not.toContain('paper');
  });
  it('suggests nothing: no advice word in the line or its label', () => {
    const rows = SIZE.sizeView({...OPTION, paper_capital: FITS}, {}).rows;
    expect(rows.map(r => `${r.label} ${r.value}`).join(' ')).not.toMatch(/\b(should|recommend|take this|buy now)\b/i);
  });
});
