// T-3922, the remainder (17 Nov 2026 click audit, Trades > Open, NIFTY 17 Nov 25000 Call): the row said "Last alert
// Target 2 hit 11:17" while 'Alerts on your trades' listed only "Target 1 hit 10:18". The card reads the ideas service's
// alert feed, and the trades service keeps every target after the first quiet on purpose, so a later target never got
// there. The Trades view now serves those quiet target events (`parts.quiet`) and the card lists them with the feed's
// alerts, newest first, each marked "no sound". No new alert, nothing to acknowledge.
// Fixed SIMULATED feed and view part; behaviour, not layout. Fails on the old code: no quiet row on the card.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/trades', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {TradeAlertsView, alertsForPosition, quietRows, withQuiet} = await import('../components/trades/history/DayAndAlerts.jsx');

const NOW = Date.parse('2026-11-17T11:30:00+05:30');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const QUIET = {state: 'ok', rows: [
  {id: 'p1:TARGET_3_HIT', position_id: 'p1', name: 'NIFTY 17th w NOV 25000 CE', at: '2026-11-17T11:25:00+05:30', type: 'TARGET_3_HIT', n: 3, level: 504.5,
    why: 'No sound: the first target of the day rang, the later ones are listed here.'},
  {id: 'p1:TARGET_2_HIT', position_id: 'p1', name: 'NIFTY 17th w NOV 25000 CE', at: '2026-11-17T11:17:00+05:30', type: 'TARGET_2_HIT', n: 2, level: 452.45, why: 'x'}]};
// the shell's monitor feed with the one target alert that rang (a personal trade alert of today)
const FEED = {data: {alerts: [{event_id: 'e1', event_type: 'TARGET_1_HIT', event_at: '2026-11-17T10:18:00+05:30', category: 'PERSONAL_TRADE',
  source: 'PERSONAL', position_id: 'p1', tradingsymbol: 'NIFTY26N1725000CE', display_name: 'NIFTY 17th w NOV 25000 CE', tier: 'action'}]}};

describe('T-3922 the quiet targets are on the Alerts on your trades card', () => {
  it('each quiet target is a row: its time, its target and level, marked quiet', () => {
    expect(quietRows(QUIET).map(r => [r.time, r.what, r.quiet])).toEqual([['11:25', 'Target 3 reached at 504.50', true], ['11:17', 'Target 2 reached at 452.45', true]]);
    expect(quietRows(null)).toEqual([]);
    expect(quietRows({state: 'unreadable', reason: 'x'})).toEqual([]);
  });
  it('newest first, among the alerts that rang', () => {
    const merged = withQuiet([{id: 'a', time: '11:20', what: 'Stop near'}, {id: 'b', time: '10:18', what: 'Target 1 hit'}], quietRows(QUIET));
    expect(merged.map(r => r.time)).toEqual(['11:25', '11:20', '11:17', '10:18']);
  });
  it('the card lists Target 2 and Target 3 and says they made no sound', () => {
    const html = renderToStaticMarkup(<TradeAlertsView feed={FEED} now={NOW} quiet={QUIET} />);
    const words = text(html);
    expect(words).toMatch(/11:17 NIFTY 17 Nov 25000 Call Target 2 reached at 452\.45 · no sound/);   // old: only Target 1
    expect(words).toMatch(/11:25 NIFTY 17 Nov 25000 Call Target 3 reached at 504\.50 · no sound/);
    expect((html.match(/data-quiet="true"/g) || []).length).toBe(2);
    expect(words).toContain('Only the first target of the day rings');
  });
  it('with no feed alert the quiet targets still show; with neither the card says no alert', () => {
    const only = renderToStaticMarkup(<TradeAlertsView feed={{data: {alerts: []}}} now={NOW} quiet={QUIET} />);
    expect(only).not.toContain('pt-alerts-empty');
    expect(text(only)).toContain('Target 2 reached');
    const none = renderToStaticMarkup(<TradeAlertsView feed={{data: {alerts: []}}} now={NOW} quiet={{state: 'ok', rows: []}} />);
    expect(none).toContain('pt-alerts-empty');
    expect(none).not.toContain('pt-alerts-quiet-note');
  });
  it('a feed that could not be read still says so, never "no alert", and keeps the quiet rows', () => {
    const html = renderToStaticMarkup(<TradeAlertsView feed={{error: 'no answer'}} now={NOW} quiet={QUIET} />);
    expect(text(html)).toContain('could not be read just now');
    expect(text(html)).toContain('Target 3 reached');
  });
  it('Open filters both fired and quiet alerts by the selected position_id from the response', () => {
    const other = {...FEED.data.alerts[0], event_id: 'e2', position_id: 'p2', display_name: 'BANKNIFTY DEC FUT'};
    const feed = {...FEED, data: {...FEED.data, alerts: [...FEED.data.alerts, other]}};
    const quiet = {...QUIET, rows: [...QUIET.rows, {...QUIET.rows[0], id: 'p2:TARGET_2_HIT', position_id: 'p2', name: 'BANKNIFTY DEC FUT'}]};
    expect(alertsForPosition(feed, 'p1').data.alerts.map(a => a.event_id)).toEqual(['e1']);
    const html = renderToStaticMarkup(<TradeAlertsView feed={feed} now={NOW} quiet={quiet} positionId="p1" />);
    expect(html).toContain('NIFTY 17th w NOV 25000 CE');
    expect(html).not.toContain('BANKNIFTY DEC FUT');
    expect((html.match(/data-testid="pt-alert"/g) || []).length).toBe(3);
  });
});
