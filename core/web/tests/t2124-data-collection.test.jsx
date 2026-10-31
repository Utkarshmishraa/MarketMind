// T-2124 (owner 28 Oct 2026): System › Health "Data collection" card. The service (core/orchestrator/data_collection.py)
// decides every verdict, gap and word; the card shows them: one row per dataset with its verdict and newest session, the
// datasets that need a look on their own line with the sessions held and the gaps, and today's ticks with the reasons.
// Before there was no such card (System showed nothing about which sessions each dataset holds). Fixed data and clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {dataCollectionCard, datasetRow, dayText, ticksLine} from '../components/system/data-collection.js';
import DataCollectionBody from '../components/system/DataCollection.jsx';
import ORDER from '../../config/ui/order.json';

const VIEW = {schema: 'mm.data_collection.v1', computed_at: '2026-10-28T14:30:00+00:00', phase: 'closed',
  phase_text: 'Market closed: the last good data', level: 'act', headline: 'Act now: INDIA VIX (daily)',
  window: {sessions: 20, from: '2026-09-29', to: '2026-10-28', history_to: '2026-10-28'},
  datasets: [
    {id: 'ticks', label: 'Ticks (tick tape)', kind: 'live', sessions: 10, count_basis: 'held', first_session: '2026-10-15',
      newest_session: '2026-10-28', gaps: ['2026-10-21'], word: '1 gap', tone: 'check', text: 'missing Wed 21 Oct in the last 10 sessions'},
    {id: 'stock_day', label: 'Stock daily bars', kind: 'history', sessions: 2470, count_basis: 'span', first_session: '2016-10-18',
      newest_session: '2026-10-28', gaps: [], word: 'Healthy', tone: 'ok', text: 'every one of the last 20 sessions held'},
    {id: 'vix_day', label: 'INDIA VIX (daily)', kind: 'history', sessions: 2469, count_basis: 'span', first_session: '2016-10-18',
      newest_session: '2026-10-27', gaps: [], word: 'Stale', tone: 'act', text: 'newest session Tue 27 Oct; 1 session not collected yet'},
  ],
  ticks: {state: 'last_good', session: '2026-10-28', label: 'today', accepted: 812345, rejected: 7,
    reasons: [{text: 'price missing or not above zero', count: 5}, {text: 'no instrument number', count: 2}]},
  record: {written_at: '2026-10-28T21:30:00+00:00', error: null}, read_only: true};

describe('T-2124 Data collection card', () => {
  it('maps the service level onto the card tones: a stale dataset is act now, a gap is watch', () => {
    const card = dataCollectionCard(VIEW);
    expect(card).toMatchObject({state: 'ok', tone: 'crit', word: 'Act now'});
    expect(card.rows.map(r => [r.id, r.tone, r.text])).toEqual([
      ['ticks', 'act', '1 gap · to Wed 28 Oct'], ['stock_day', 'ok', 'Healthy · to Wed 28 Oct'], ['vix_day', 'crit', 'Stale · to Tue 27 Oct']]);
    expect(card.lines).toEqual(['Market closed: the last good data', 'Act now: INDIA VIX (daily)',
      'Gaps are checked over the last 20 trading sessions, Tue 29 Sep to Wed 28 Oct.']);
  });

  it('says the sessions held, the span basis and the gap in plain words', () => {
    expect(datasetRow(VIEW.datasets[0]).detail).toBe('10 sessions, Thu 15 Oct to Wed 28 Oct. Missing Wed 21 Oct in the last 10 sessions.');
    expect(datasetRow(VIEW.datasets[1]).detail).toBe('2,470 sessions in the span, Tue 18 Oct 2016 to Wed 28 Oct. Every one of the last 20 sessions held.');
    expect(dayText('2026-10-28')).toBe('Wed 28 Oct');
  });

  it('shows the ticks accepted and rejected with the reasons, labelled for the day', () => {
    expect(ticksLine(VIEW.ticks)).toEqual({tone: 'act',
      text: 'Ticks today: 8,12,345 accepted, 7 rejected (price missing or not above zero 5, no instrument number 2)'});
    expect(ticksLine({state: 'unavailable', text: 'the signal engine did not answer (ConnectError)'}).text)
      .toBe('Ticks: the signal engine did not answer (ConnectError)');
  });

  it('a failed or missing read is never shown as healthy', () => {
    expect(dataCollectionCard(null, {failed: true})).toMatchObject({state: 'na', word: 'Unavailable'});
    expect(dataCollectionCard(null, {loading: true})).toMatchObject({state: 'loading', word: null});
  });

  it('renders every dataset, the attention lines and the ticks, with no raw codes', () => {
    const html = renderToStaticMarkup(<DataCollectionBody card={dataCollectionCard(VIEW)} />);
    for (const text of ['Ticks (tick tape)', 'Stock daily bars', 'INDIA VIX (daily)', 'Stale · to Tue 27 Oct', '8,12,345 accepted']) {
      expect(html).toContain(text);
    }
    expect(html).toContain('data-attention="vix_day"');
    expect(html).toContain('data-attention="ticks"');
    expect(html).not.toContain('data-attention="stock_day"');
    expect(html).not.toMatch(/bad_|STALE|last_good|count_basis/);
  });

  it('has its place on System in every market phase', () => {
    for (const phase of ['preopen', 'session', 'closed']) expect(ORDER.system[phase]).toContain('data');
  });

  // T-2153: placed before the service cards, a healthy (information) Data collection card sent the Trades service card
  // under More (t1286; T-2115 retired the More card, the order stays: services first). It comes after the seven service
  // cards; an act-now verdict still moves it ahead by urgency.
  it('comes after every service card, so a healthy Data collection never pushes a service card under More', () => {
    for (const phase of ['preopen', 'session', 'closed']) {
      const order = ORDER.system[phase];
      const services = order.filter(id => id.startsWith('svc-'));
      expect(services).toHaveLength(7);
      for (const id of services) expect(order.indexOf('data'), `${phase}: data after ${id}`).toBeGreaterThan(order.indexOf(id));
    }
  });
});
