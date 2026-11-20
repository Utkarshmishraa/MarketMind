// T-4312 (live review 20 Nov 2026, News > Insights, closed market): four rows read 'none: Bajaj Finserv Intelligence, ...' each
// followed by 'unknown', and 'Price today +0.70 % from the open' at 04:13 on a Friday before the open. Plain words: a record
// without a kind is its title alone, a record with no figures says so, and the price row does not claim 'today'.
// Fixed values (SIMULATED); no clock, no pixels. Fails on the old code: the label began 'none:' and the value was 'unknown'.
import {describe, expect, it} from 'vitest';
import {extractedRows} from '../components/mood/mood-model';
import {companyRows} from '../components/mood/insights-model';

describe('Insights rows in plain words', () => {
  it('a record with no kind or no figures has no code word beside it', () => {
    const rows = extractedRows({items: [
      {kind: 'none', title: 'Bajaj Finserv Intelligence, Pennant back AI startup', facts: {}, url: 'https://x.example/1'},
      {kind: 'ORDER_WIN', title: 'Order from X', facts: {order_value: 120}, url: null},
      {kind: 'ORDER_WIN', title: 'Order from Y', facts: {}, url: null}]});
    expect(rows[0]).toEqual({label: 'Bajaj Finserv Intelligence, Pennant back AI startup', value: 'no figures taken from it', url: 'https://x.example/1'});
    expect(rows[1].label).toBe('order win: Order from X');
    expect(rows[1].value).toBe('order value 120');
    expect(rows[2].value).toBe('no figures taken from it');
    expect(JSON.stringify(rows)).not.toMatch(/none:|unknown/);
  });
  it('the price row is the latest price, not "today"', () => {
    const rows = companyRows({stories: 0, price: '+0.70 % from the open', against: ''});
    expect(rows).toEqual([{key: 'price', label: 'Latest price', value: '+0.70 % from the open'}]);
  });
});
