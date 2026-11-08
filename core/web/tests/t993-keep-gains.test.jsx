import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { gaveBackRows, keptTodayLine } from '../lib/keep-gains.js';
import GaveBackRecord from '../components/personal/GaveBackRecord.jsx';
import Performance from '../components/personal/Performance.jsx';
import { buildLanes, stripFigures } from '../components/personal/model.js';
import { tradesKpis } from '../components/personal/trades-kpis.jsx';

// T-993 (owner 17 Oct 2026; finding T-981 on his own trades: gains peak around 10:40 and are then given back, quick
// re-entries lose): the Kept today line beside Net today and
// the per-session gave-back card on Trades › History › Performance. Mocked trades-service bodies (SIMULATED), fixed
// clock. Facts about his own trades only: no buy or sell words, nothing blocked (D-006). Before this round there was no
// lib/keep-gains.js, no Desk card and no Performance card; the Trades drawer read a realised-only peak.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const ADVICE = /\b(buy|sell|should|don['’]t|avoid|stop trading)\b/i;
const KEPT = {session: '2026-10-23', state: 'OK', best: 8200, best_at: '2026-10-23T05:11:00+00:00', now: 5084, kept_pct: 62,
  given_back: 3116, trades_since: 3, basis: 'the day net every screen shows'};

describe('Kept today (beside Net today)', () => {
  it('words the served best point, the share kept and the trades since', () => {
    expect(keptTodayLine(KEPT)).toMatchObject({state: 'OK', line: 'Best today ₹8,200 at 10:41 · kept 62% · 3 trades since', value: '₹3,116'});
    expect(keptTodayLine({...KEPT, trades_since: 1}).line).toBe('Best today ₹8,200 at 10:41 · kept 62% · 1 trade since');
  });
  it('says why there is no line, never a zero', () => {
    expect(keptTodayLine({state: 'NOT_RECORDED', reason: 'no best point recorded for the 2026-10-23 session yet'}))
      .toMatchObject({value: null, line: '', reason: expect.stringMatching(/^Best point not recorded yet: no best point recorded/)});
    expect(keptTodayLine({state: 'NO_GAIN', best: -200, given_back: 700, trades_since: 2}).line).toBe('No gain to keep yet today · 2 trades since');
    expect(keptTodayLine(undefined)).toMatchObject({state: 'NOT_SERVED', value: null});
  });
  it('is the Profit given back KPI next to Net today on Trades › Today', () => {
    const now = Date.parse('2026-10-23T12:00:00+05:30');
    const day = {trades: 2, entries_today: 4, kept_today: KEPT};
    const strip = stripFigures({day, riskDay: null, phone: false, now});
    const kpis = tradesKpis({day, strip, lanes: buildLanes({positions: {items: []}, trades: {items: []}, now}), ctx: {now}});
    expect(kpis.map(k => k.id).slice(0, 4)).toEqual(['net', 'openpnl', 'wonlost', 'giveback']);
    const tile = kpis.find(k => k.id === 'giveback');
    expect(tile).toMatchObject({value: '₹3,116', change: 'Best today ₹8,200 at 10:41 · kept 62% · 3 trades since'});
    const detail = text(renderToStaticMarkup(tile.detail));
    expect(detail).toContain('Best today ₹8,200 at 10:41 · kept 62% · 3 trades since');
    expect(detail).not.toMatch(ADVICE);
  });
});

describe('gave back by session (Trades › History › Performance)', () => {
  const RECORD = {basis: 'per session: best, close, best minus close', rows: [
    {session: '2026-10-23', best: 8200, best_at: '2026-10-23T05:11:00+00:00', close: 3100, given_back: 5100, recorded: true},
    {session: '2026-10-22', best: null, best_at: null, close: -450.5, given_back: null, recorded: false}]};
  it('one compact card: date, best, close, gave back; earlier days say not recorded', () => {
    expect(gaveBackRows(RECORD).rows).toEqual([
      {key: '2026-10-23', date: '23 Oct', best: '₹8,200', close: '+₹3,100', gaveBack: '₹5,100'},
      {key: '2026-10-22', date: '22 Oct', best: 'not recorded', close: '−₹451', gaveBack: '—'}]);
    const html = text(renderToStaticMarkup(<GaveBackRecord record={RECORD} />));
    expect(html).toContain('Gave back by session');
    expect(html).toMatch(/Date Best Close Gave back 23 Oct ₹8,200 \+₹3,100 ₹5,100 22 Oct not recorded −₹451 —/);
    expect(html).not.toMatch(ADVICE);
  });
  it('an honest empty state', () => {
    expect(text(renderToStaticMarkup(<GaveBackRecord record={{rows: [], basis: ''}} />))).toContain('No finished session recorded yet.');
    expect(text(renderToStaticMarkup(<GaveBackRecord record={undefined} />))).toContain('did not send the per-session record');
  });
  it('sits on Performance, read from the day block', () => {
    const data = {overview: {}, equity: [], calendar: [], by_idea_type: null, period: {from: '2026-10-01', to: '2026-10-23'}, coverage: {}};
    const html = renderToStaticMarkup(<Performance data={data} period="month" trades={[]} ctx={{day: {gave_back_sessions: RECORD}}} initialCharts={{equity: false}} noCharts />);
    expect(html).toContain('data-testid="gave-back-record"');
    expect(text(html)).toContain('23 Oct ₹8,200 +₹3,100 ₹5,100');
  });
});
