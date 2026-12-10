// T-2124 (owner 28 Oct 2026): System › Health "Data collection" card. The service (core/orchestrator/data_collection.py)
// decides every verdict, gap and word; the card shows them: one row per dataset with its verdict and newest session, the
// datasets that need a look on their own line with the sessions held and the gaps, and today's ticks with the reasons.
// Before there was no such card (System showed nothing about which sessions each dataset holds). Fixed data and clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {backfillLine, captureLine, coverageLines, dataCollectionCard, datasetRow, dayText, ticksLine} from '../components/system/data-collection.js';
import DataCollectionBody, {DataCollectionDetail} from '../components/system/DataCollection.jsx';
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
    // T-2532: each row's level is its glance dot (act now / watch / fine)
    expect(card.rows.map(r => [r.id, r.level, r.word, r.text])).toEqual([
      ['ticks', 'watch', '1 gap', '1 gap · to Wed 28 Oct'], ['stock_day', 'info', 'Healthy', 'Healthy · to Wed 28 Oct'], ['vix_day', 'act', 'Stale', 'Stale · to Tue 27 Oct']]);
    expect(card.lines).toEqual(['Market closed: the last good data', 'Act now: INDIA VIX (daily)',
      'Gaps are checked over the last 20 trading sessions, Tue 29 Sep to Wed 28 Oct.']);
  });

  it('says the sessions held, the span basis and the gap in plain words', () => {
    expect(datasetRow(VIEW.datasets[0]).detail).toBe('10 sessions, Thu 15 Oct to Wed 28 Oct. Missing Wed 21 Oct in the last 10 sessions.');
    expect(datasetRow(VIEW.datasets[1]).detail).toBe('2,470 sessions in the span, Tue 18 Oct 2016 to Wed 28 Oct. Every one of the last 20 sessions held.');
    expect(dayText('2026-10-28')).toBe('Wed 28 Oct');
  });

  it('shows the ticks accepted and rejected with the reasons, labelled for the day', () => {
    expect(ticksLine(VIEW.ticks)).toEqual({level: 'watch', label: 'Ticks today', value: '8,12,345 accepted · 7 rejected',
      text: 'Ticks today: 8,12,345 accepted, 7 rejected (price missing or not above zero 5, no instrument number 2)'});
    expect(ticksLine({state: 'unavailable', text: 'the signal engine did not answer (ConnectError)'}).text)
      .toBe('Ticks: the signal engine did not answer (ConnectError)');
  });

  it("shows the last session's Kite backfill as a line of its own, without changing the card's level", () => {
    const backfill = {session: '2026-10-28', state: 'COMPLETE', tone: 'ok', label: 'Kite minute backfill', word: 'Done', text: 'Wed 28 Oct minute backfill from Kite: 575 Kite reads.'};
    const card = dataCollectionCard({...VIEW, backfill});
    expect(card.backfill).toEqual({level: 'info', label: 'Kite minute backfill', value: 'Done · Wed 28 Oct', text: backfill.text});
    expect(card.word).toBe(dataCollectionCard(VIEW).word);
    expect(backfillLine({...backfill, tone: 'check', word: 'Waiting'}).level).toBe('watch');
    expect(backfillLine(null)).toBeNull();
    expect(renderToStaticMarkup(<DataCollectionDetail card={card} />)).toContain('575 Kite reads');
    expect(renderToStaticMarkup(<DataCollectionBody card={card} />)).toContain('Kite minute backfill');
  });

  it("shows the last session's data quality as a row, each index's sentence in the drawer", () => {
    const quality = {session: '2026-10-28', tone: 'ok', label: 'Data quality by index', word: 'No bad bars', lines: ['NIFTY: index 375/375 minutes']};
    const card = dataCollectionCard({...VIEW, quality});
    expect(card.word).toBe(dataCollectionCard(VIEW).word);
    expect(renderToStaticMarkup(<DataCollectionBody card={card} />)).toContain('Data quality by index');
    expect(renderToStaticMarkup(<DataCollectionDetail card={card} />)).toContain('375/375 minutes');
    expect(dataCollectionCard(VIEW).quality).toBeNull();
  });

  // MVP-008 (owner 11 Nov 2026): the collector's raw capture verdict is a row of its own; a data failure is act now
  it('shows the raw capture verdict as its own row, a data failure at act now level', () => {
    const raw = {label: 'Raw market capture', word: 'Data failure', tone: 'act', text: 'no Kite connection is open.'};
    const card = dataCollectionCard({...VIEW, raw_capture: raw});
    expect(card.capture).toEqual({level: 'act', label: 'Raw market capture', value: 'Data failure', text: 'Raw market capture: no Kite connection is open.'});
    expect(captureLine({...raw, tone: 'ok', word: 'Capturing'}).level).toBe('info');
    expect(captureLine(null)).toBeNull();
    expect(renderToStaticMarkup(<DataCollectionBody card={card} />)).toContain('Raw market capture');
    expect(renderToStaticMarkup(<DataCollectionDetail card={card} />)).toContain('no Kite connection is open');
  });

  // T-3515 (owner 14 Nov 2026): captured vs not captured per exchange and strike band, in the service's words
  it('shows each exchange and strike band as captured and not captured, never as complete', () => {
    const rows = [{key: 'NFO-near', label: 'NSE F&O near the money', value: '1,800 of 9,000 captured', level: 'watch',
      text: 'NSE F&O near the money: 1,800 of 9,000 contracts captured now, 1,750 updated today; 7,200 not captured.'},
    {key: 'BFO-near', label: 'BSE F&O near the money', value: '200 of 248 captured', level: 'bogus',
      text: 'BSE F&O near the money: 200 of 248 contracts captured now, 150 updated today; 48 not captured.'}];
    const card = dataCollectionCard({...VIEW, raw_capture: {label: 'Raw market capture', word: 'Capturing', tone: 'ok', text: 'ok', coverage_rows: rows}});
    expect(coverageLines({coverage_rows: rows}).map(r => r.level)).toEqual(['watch', 'watch']);
    const html = renderToStaticMarkup(<DataCollectionBody card={card} />);
    expect(html).toContain('NSE F&amp;O near the money');
    expect(html).toContain('200 of 248 captured');
    const detail = renderToStaticMarkup(<DataCollectionDetail card={card} />);
    expect(detail).toContain('7,200 not captured');
    expect((html + detail).toLowerCase()).not.toContain('complete');
    expect(dataCollectionCard(VIEW).coverage).toEqual([]);
  });

  it('a failed or missing read is never shown as healthy', () => {
    expect(dataCollectionCard(null, {failed: true})).toMatchObject({state: 'na', word: 'Unavailable'});
    expect(dataCollectionCard(null, {loading: true})).toMatchObject({state: 'loading', word: null});
  });

  // T-2532: the face is one glance row per dataset (its verdict word) and the ticks; each sentence is the row's tooltip and
  // drawer, and the card's drawer holds the phase, the headline, the gap window and every sentence
  it('renders every dataset and the ticks as glance rows; the sentences and the attention lines are in the drawer; no raw codes', () => {
    const card = dataCollectionCard(VIEW);
    const html = renderToStaticMarkup(<DataCollectionBody card={card} />);
    for (const text of ['Ticks (tick tape)', 'Stock daily bars', 'INDIA VIX (daily)', '>Stale</b>', '8,12,345 accepted · 7 rejected']) {
      expect(html).toContain(text);
    }
    expect(html).toContain('title="INDIA VIX (daily): Stale · to Tue 27 Oct. 2,469 sessions in the span');
    expect(html).not.toMatch(/>[^<]*Gaps are checked[^<]*</);
    const detail = renderToStaticMarkup(<DataCollectionDetail card={card} />);
    expect(detail).toContain('Gaps are checked over the last 20 trading sessions');
    expect(detail).toContain('data-attention="vix_day"');
    expect(detail).toContain('data-attention="ticks"');
    expect(detail).not.toContain('data-attention="stock_day"');
    expect(html + detail).not.toMatch(/bad_|STALE|last_good|count_basis/);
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
      const services = order.filter(id => id === 'services' || id.startsWith('svc-'));
      expect(services).toEqual(['services']);   // spec row S4: one Services table card
      for (const id of services) expect(order.indexOf('data'), `${phase}: data after ${id}`).toBeGreaterThan(order.indexOf(id));
    }
  });
});
