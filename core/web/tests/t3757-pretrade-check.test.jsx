// T-3757: the check before you trade on a found contract (components/market-insight/PretradeCheck.jsx and
// pretrade-model.js). Mocked SIMULATED answer of GET /api/ideas/pretrade, rendered on the server: no read is made.
// Fails on the old code: neither the card nor its model existed.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';

import {PretradeCheckView} from '../components/market-insight/PretradeCheck';
import {pretradeRows, pretradeUrl, recordCheck} from '../components/market-insight/pretrade-model';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const BODY = {found: true, label: 'INFY 24 Nov 2026 1500 PE', lots: 2, quantity: 800,
  notice: 'Facts only. MarketMind gives no advice here and places no order.',
  lines: [
    {key: 'spread', label: 'Spread', state: 'READ', text: '4 ticks of ₹0.05 (₹0.20), 0.20% of the price; bid ₹101, ask ₹101.20',
      as_of: '2026-11-18T10:29:58+05:30', source: 'Kite quote through market-data'},
    {key: 'round_trip', label: 'Cost of the spread, in and out', state: 'READ', text: '₹160.00 for 2 lots (800 units) at this spread',
      as_of: '2026-11-18T10:29:58+05:30', source: 'Kite quote through market-data'},
    {key: 'risk_share', label: "Share of today's room", state: 'NOT_READ', text: 'not read: no stop price was given', as_of: null,
      source: 'your own daily-loss limit'},
    {key: 'ban', label: 'F&O ban list', state: 'READ', text: "INFY is not on today's list", as_of: '2026-11-18T07:45:00+05:30',
      source: 'NSE F&O ban list (stored daily)'},
  ]};

describe('the check before you trade', () => {
  it('shows every served line in words with its own time, the source as its hint, and the notice', () => {
    const html = render(<PretradeCheckView body={BODY} />);
    const words = text(html);
    expect(words).toContain('INFY 24 Nov 2026 1500 PE · 2 lots (800 units)');
    expect(words).toContain('Spread 4 ticks of ₹0.05 (₹0.20), 0.20% of the price; bid ₹101, ask ₹101.20 · as of 18 Nov, 10:29');
    expect(words).toContain("Share of today's room not read: no stop price was given");
    expect(words).toContain('Facts only. MarketMind gives no advice here and places no order.');
    expect(html).toContain('title="Source: Kite quote through market-data"');
    expect(html).toMatch(/data-fact="risk_share"[^>]*>.*?data-tone="muted"/s);
    expect(words).not.toMatch(/…|\.\.\./);                                   // nothing cut off on the card face
    expect(words).not.toMatch(/\b(buy|sell|recommend\w*|approve\w*)\b/i);   // no advice words
  });

  it('a line not read keeps its reason and has no time; a refused read says so', () => {
    const rows = pretradeRows(BODY);
    expect(rows.find(r => r.key === 'risk_share')).toMatchObject({value: 'not read: no stop price was given', tone: 'muted'});
    expect(text(render(<PretradeCheckView error="HTTP 403" />))).toBe('Not available: HTTP 403');
    expect(text(render(<PretradeCheckView loading />))).toBe('Reading the check…');
  });

  it('asks for the contract, a whole lot count and a positive stop only', () => {
    expect(pretradeUrl({contract: 'INFY26NOV1500PE', lots: '2', stop: '81.1'})).toMatch(/\/api\/ideas\/pretrade\?contract=INFY26NOV1500PE&lots=2&stop=81.1$/);
    expect(pretradeUrl({contract: 'INFY26NOV1500PE', lots: '0', stop: ''})).toMatch(/\/api\/ideas\/pretrade\?contract=INFY26NOV1500PE$/);
    expect(pretradeUrl({contract: 'X', lots: '1.5', stop: '-3'})).toMatch(/\?contract=X$/);
  });

  it('T-4087: a positive target and a hold of 1 to 60 days go in the address, nothing else', () => {
    expect(pretradeUrl({contract: 'X', lots: '1', stop: '80', target: '120', holdDays: '3'})).toMatch(/\?contract=X&lots=1&stop=80&target=120&hold_days=3$/);
    expect(pretradeUrl({contract: 'X', lots: '1', target: '-1', holdDays: '90'})).toMatch(/\?contract=X&lots=1$/);
  });

  it('T-4087: a found check is kept once through the record route; a check not found or a failed save sends nothing / says false', async () => {
    const sent = [];
    const send = async (url, init) => { sent.push([url, JSON.parse(init.body)]); return {ok: true}; };
    expect(await recordCheck({found: true, contract: 'X', lines: []}, send)).toBe(true);
    expect(sent).toHaveLength(1);
    expect(sent[0][0]).toMatch(/\/api\/ideas\/pretrade\/record$/);
    expect(sent[0][1].check.contract).toBe('X');
    expect(await recordCheck({found: false}, send)).toBe(false);
    expect(sent).toHaveLength(1);
    expect(await recordCheck({found: true}, async () => { throw new Error('read only'); })).toBe(false);
  });
});
