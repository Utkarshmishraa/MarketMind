import {test, expect} from './support/test';
import {T0, startDeskFixture, openNew, readyNew, selectNew, caseCard, type DeskFixture} from './support/react-desk';

let fx: DeskFixture;
test.beforeAll(async () => { fx = await startDeskFixture(); });
test.afterAll(async () => { await fx.close(); });
test.use({viewport: {width: 1366, height: 768}, timezoneId: 'Asia/Kolkata'});

test('T-976: a THIN card names every exit fact and shows missing monitor facts', async ({page}) => {
  const monitor = JSON.parse(JSON.stringify(fx.snapshot)) as Record<string, any>;
  const base = monitor.queue.items[1];
  const thin = {...base, event_id: 't976-thin', title: 'SIMULATED THIN', event_at: new Date(T0 - 4 * 60_000).toISOString(),
    payload: {...base.payload, idea_id: 'i-t976-thin', contract: {...base.payload.contract, tradingsymbol: 'NIFTY26OCT24900CE', display_name: 'NIFTY OCT 24900 CE'}},
    hard_to_exit: {code: 'LIQUIDITY_THIN', verdict: 'THIN', line: 'hard to exit: volume 2 lots below minimum 100', entry_alert: true},
    liquidity: {verdict: 'THIN', bid: 99.5, ask: 100.5, spread_pct: 1, volume_lots: 2, oi_lots: 900, lot_size: 65,
      reasons: ['volume 2 lots below minimum 100'], facts: [
        {key: 'bid', label: 'Best bid', state: 'OK', value: 99.5, as_of: new Date(T0 - 2 * 60_000).toISOString()},
        {key: 'ask', label: 'Best ask', state: 'OK', value: 100.5, as_of: new Date(T0 - 2 * 60_000).toISOString()},
        {key: 'spread_pct', label: 'Spread % of premium', state: 'OK', value: 1, as_of: new Date(T0 - 2 * 60_000).toISOString()},
        {key: 'volume_lots', label: 'Day volume', state: 'OK', value: 2, as_of: new Date(T0 - 2 * 60_000).toISOString()},
        {key: 'oi_lots', label: 'Open interest', state: 'OK', value: 900, as_of: new Date(T0 - 2 * 60_000).toISOString()},
        {key: 'minutes_since_last_trade', label: 'Minutes since last trade', state: 'UNAVAILABLE', value: null, reason: 'last trade time was not supplied'},
      ]}};
  monitor.queue.items = [...monitor.queue.items, thin];
  monitor.queue.hard_to_exit = [thin];
  await openNew(page, fx, {override: u => u.pathname.endsWith('/monitor') && u.searchParams.get('view') === 'desk' ? monitor : undefined});
  await readyNew(page);
  await selectNew(page, 'q:t976-thin');
  const card = await caseCard(page, 'exit-liquidity');
  const facts = card.getByTestId('thin-exit-facts');
  await expect(facts).toContainText('Bid');
  await expect(facts).toContainText('₹99.5');
  await expect(facts).toContainText('Ask');
  await expect(facts).toContainText('₹100.5');
  await expect(facts).toContainText('Spread');
  await expect(facts).toContainText('1%');
  await expect(facts).toContainText('Volume');
  await expect(facts).toContainText('2 lots');
  await expect(facts).toContainText('Open interest');
  await expect(facts).toContainText('900 lots');
  await expect(facts).toContainText('Last trade');
  await expect(facts).toContainText('UNAVAILABLE: last trade time was not supplied');
});
