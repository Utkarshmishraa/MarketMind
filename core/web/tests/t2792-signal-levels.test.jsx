// T-2792 (owner decision 5 Nov 2026 06:35: held trades follow the latest MarketMind signal levels): the trade file says
// where the levels come from ("Levels from the 10:42 signal.", or that they stay as set at entry) and the events list
// shows the Tracker's update line ("Targets updated 10:45 · T2 627.90 → 640.10"). Fixed clock; fails on the old code
// (no source line, the event read "Levels updated").
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const NOW = Date.parse('2026-11-05T10:50:00+05:30');
const UPDATE = {type: 'LEVELS_UPDATED', at: '2026-11-05T05:15:00Z', price: 610.0, traded: 610.0, level: null, retired: false,
  summary: 'Targets updated 10:45 · T2 627.90 → 640.10', message: 'fixture'};
const leg = source => ({
  id: 'P-T2792', tradingsymbol: 'NIFTY26NOV23450CE', display_name: 'NIFTY NOV 23450 CE', underlying: 'NIFTY', kind: 'OPTION',
  option_type: 'CE', exchange: 'NFO', product: 'NRML', side: 'BUY', quantity: 65, lot_size: 65, lots: 1, status: 'OPEN',
  expiry: '2026-11-23', avg_price: 519.6, anchor_entry: 519.6, ltp: 610.0, opened_at: '2026-11-05T04:00:00Z', events: [UPDATE],
  levels: {status: 'AVAILABLE', stop: 436.1, targets: [576.65, 640.1, 681.15], current_stop: 436.1, source},
  level_sources: {in_force: {stop: 436.1, source: 'MIA_RULE', label: 'the rule stop'},
    mia: {source: 'MIA_RULE', status: 'AVAILABLE', stop: 436.1, initial_stop: 436.1, trailed: false, targets: [576.65, 640.1, 681.15]}},
});

async function targetsHtml(p) {
  const {tradeCards} = await import('../components/personal/TradeFile.jsx');
  const card = tradeCards({id: p.id, kind: 'open', p}, {now: NOW, config: {}, strip: {}}).find(c => c.id === 'targets');
  return renderToStaticMarkup(card.body);
}

describe('T-2792: levels follow the latest signal', () => {
  it('the events list shows the update line the Tracker recorded', async () => {
    const {eventLine} = await import('../components/personal/TradeFile.jsx');
    expect(eventLine(UPDATE)).toBe('Targets updated 10:45 · T2 627.90 → 640.10');                  // old: "Levels updated · 610.00"
  });

  it('Targets & stop names the signal the levels come from', async () => {
    expect(await targetsHtml(leg({kind: 'SIGNAL', idea_id: 'I-1', text: 'from the 10:42 signal'}))).toContain('Levels from the 10:42 signal.');
  });

  it('a trade with no open signal says its levels stay as set at entry', async () => {
    const html = await targetsHtml(leg({kind: 'ENTRY', text: 'set at entry; no open MarketMind signal on this contract, so they stay as they are'}));
    expect(html).toContain('Levels set at entry; no open MarketMind signal on this contract, so they stay as they are.');
    expect(await targetsHtml(leg(null))).not.toContain('data-testid="levels-source"');
  });
});
