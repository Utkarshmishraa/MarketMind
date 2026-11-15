// T-3553 slice 2: Research › Test shows the multi-leg package block of the newest replayed day in plain words, labelled
// SIMULATED: filled / partly filled / incomplete-leg-data counts and the net after costs per package. Old code: the report's
// `packages` block was never shown (no model, no card). Mocked report rows; no layout values checked.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {packageModel} from '../components/backtesting/package-block.js';

const BLOCK = {
  state: 'OK', counts: {FILLED: 1, PARTIALLY_FILLED: 0, NO_FILL: 0, INCOMPLETE_LEG_DATA: 1},
  net_after_costs: 5480.5, net_basis: '1 packages exited with every charge priced (SIMULATED, paper)',
  packages: [
    {id: 'a1', label: 'Strategy idea bull call debit NIFTY', state: 'FILLED', units_filled: 1, units_wanted: 1,
      exit: {outcome: 'TARGET', exit_day: '2026-11-13', net: 5480.5, charges: 144.5, gross: 5625}},
    {id: 's1', label: 'Held strategy NIFTY', state: 'INCOMPLETE_LEG_DATA', reason: 'NFO:NIFTY26NOV24200CE not captured'},
  ],
};

describe('the multi-leg package block of a replayed day', () => {
  it('counts filled, partly filled and incomplete leg data, and gives each package its net after costs', () => {
    const v = packageModel(BLOCK);
    const by = Object.fromEntries(v.rows.map(r => [r.key, r]));
    expect(v.state).toBe('ok');
    expect([by.filled.value, by.partial.value, by.incomplete.value]).toEqual(['1', '0', '1']);
    expect(by.net.value).toContain('5,481');
    expect(by['pkg:a1'].value).toContain('5,481');
    expect(by['pkg:a1'].sentence).toMatch(/target hit on 2026-11-13, net after costs/);
    expect(by['pkg:s1'].value).toBe('Leg data incomplete');
    expect(by['pkg:s1'].sentence).toMatch(/Not priced: NFO:NIFTY26NOV24200CE not captured/);
    for (const r of v.rows.slice(4)) expect(r.sentence).toMatch(/SIMULATED.*never an order/);
  });

  it('a report without the block, a failed block and a day with no package each say so', () => {
    expect(packageModel(undefined).state).toBe('none');
    expect(packageModel({state: 'UNAVAILABLE', reason: 'the package block failed'})).toMatchObject({state: 'na', reason: 'the package block failed'});
    expect(packageModel({...BLOCK, packages: []}).state).toBe('empty');
  });

  it('the card is labelled SIMULATED and draws the rows', async () => {
    const {packagesCard} = await import('../components/backtesting/BacktestTestDayRuns.jsx');
    const card = packagesCard({data: {packages: BLOCK}}, {id: 'r1', label: '2026-11-12'}, 'TEST');
    const html = renderToStaticMarkup(<>{card.chip}{card.body}</>);
    expect(html).toContain('SIMULATED');
    expect(html).toContain('test-day-packages');
    expect(card.help).toMatch(/never an order/i);
  });
});
