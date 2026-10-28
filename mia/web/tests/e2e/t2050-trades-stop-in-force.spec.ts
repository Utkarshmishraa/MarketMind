import {test, expect} from './support/test';
import {NOW, OPEN_A, POSITIONS, mockTrades} from './support/trades-fixtures';

// T-2050 (live 29 Oct 03:20, 776ac4f2): RELIANCE NOV 1200 CE (anonymised STKB, SIMULATED figures of the live shape):
// bought 1,000 at 32.15, MIA's rule stop 33.90 trailed to 38.15 and in force (no GTT, no own plan). Trades showed
// "MIA's rule stop ₹33.90" beside "Stop 38.15 (MIA rule)" (Desk and Chart: 38.15) and "If the price falls to MIA rule
// stop ₹38.15, the loss is not known" while its ladder showed +6,000 at that stop. Fixed clock, mocked Tracker.
const STKB = {...OPEN_A, id: 'O9', tradingsymbol: 'STKB26NOV1200CESIM', display_name: 'STKB NOV 1200 CE (SIMULATED)', underlying: 'STKB',
  option_type: 'CE', quantity: 1000, lots: 2, lot_size: 500, max_quantity: 1000, avg_price: 32.15, entry_price: 32.15, anchor_entry: 39.35,
  ltp: 22.4, pnl: -9750, unrealised: -9750, gross_since_entry: -9750,
  levels: {status: 'AVAILABLE', stop: 33.9, targets: [43.05, 46.4, 49.9], trailing_stop: 38.15, current_stop: 38.15, method: 'atr', config_version: 'levels-v3'},
  level_sources: {in_force: {stop: 38.15, source: 'MIA_RULE', label: 'MIA rule stop'},
    mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 38.15, initial_stop: 33.9, trailed: true, targets: [43.05, 46.4, 49.9]},
    yours: {source: 'BROKER_GTT', gtt_status: 'NO_MATCHING_ACTIVE_EXIT', gtt_stop: null, own_stop: null}},
  risk_now: {stop: 38.15, stop_source: 'MIA_RULE', risk_at_stop: null, gross_at_stop: 6000, r_multiple_now: -5.57,
    reason: 'entry charges unknown on STKB NOV 1200 CE (fills or costs.yaml unavailable)'},
  broker_gtt: {status: 'NO_MATCHING_ACTIVE_EXIT', triggers: []}};

test('T-2050 Trades shows the one stop in force and the result at it (+6,000 before charges), never 33.90 as the rule stop', async ({page}) => {
  await mockTrades(page, {positions: {...POSITIONS, items: [STKB, ...POSITIONS.items.slice(1)]}});
  await page.clock.setFixedTime(NOW);
  await page.setViewportSize({width: 1366, height: 768});
  await page.goto('/personal-trades');
  await page.getByTestId('lane-open').getByTestId('trade-row').filter({hasText: 'STKB'}).click();
  const lead = page.locator('[data-card="targets"]').getByTestId('levels-lead');
  await expect(lead).toContainText('Stop in force ₹38.15 (MIA rule)', {timeout: 40_000});
  await expect(lead).not.toContainText('33.90');
  const risk = page.locator('[data-card="stop"]').getByTestId('risk-sentence');
  await expect(risk).toContainText('you keep about ₹6,000.00 before charges');
  await expect(risk).not.toContainText('the loss is not known');
});
