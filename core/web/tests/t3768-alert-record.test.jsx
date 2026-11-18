// T-3768: the record chip on every idea alert. The ideas service serves, on the alert's own card, how past alerts of the
// same kind did after the fact (core ideas/alert_record.py): a sent line and a paper line apart, each with the last
// session it covers, or an empty list for "no record yet". The alert face shows them as the shared chip behind its "more" control; the alert's
// word, tier and line are unchanged. Fails on the old code: no recordChips, the alert item had no record and the face
// drew no record chip. SIMULATED alerts, fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/home', useRouter: () => ({push: () => {}})}));
const {alertBox, recordChips} = await import('../components/alerts-global/alert-box');
const {AlertRow} = await import('../components/alerts-global/AlertBox.jsx');

const NOW = Date.parse('2026-11-18T05:00:00Z');   // 10:30 IST
const RECORD = ['Past sent alerts: target 1 first 14 of 40, −₹300 a lot, to 16 Nov',
  'Past paper alerts: not enough of this kind yet (3 of 30, to 16 Nov)'];
const IDEA = {event_id: 'E-1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: '2026-11-18T04:56:00Z',
  payload: {symbol: 'NIFTY', event_type: 'ACTIVATED', side: 'BUY', price: 121.5, idea_id: 'I-1',
    contract: {tradingsymbol: 'NIFTY26NOV24000CE', option_type: 'CE', lot_size: 75, underlying: 'NIFTY'}, detail: {stop: 100, targets: [150]}},
  desk_action: 'TAKE'};
const CARD = {event_id: 'E-1', payload: {event_type: 'ACTIVATED', price: 121.5, detail: {stop: 100}}};
const alert = (card) => ({event_id: 'E-1', alert_key: 'k-1', event_type: 'ACTIVATED', category: 'OPTION_IDEA', tier: 'action',
  event_at: '2026-11-18T04:56:00Z', idea_id: 'I-1', tradingsymbol: 'NIFTY26NOV24000CE', verification: {ready: true, text: 'Ready, verified'},
  card});
const box = (card) => alertBox({now: NOW, monitor: {alerts: [alert(card)], active: [], alerts_derived: [], queue: {items: [IDEA]}}});

describe('the record chips as served on the alert card', () => {
  it('one mute chip per served line; read with no record says so; not read, no chip', () => {
    expect(recordChips({record: RECORD})).toEqual(RECORD.map(text => ({text, tone: 'mute'})));
    expect(recordChips({record: []})).toEqual([{text: 'Past alerts of this kind: no record yet', tone: 'mute'}]);
    expect(recordChips({record: ['', null, RECORD[0]]})).toEqual([{text: RECORD[0], tone: 'mute'}]);
    expect(recordChips(null)).toEqual([]);
    expect(recordChips({record: 'x'})).toEqual([]);
  });

  it('an idea alert carries its own card\'s record, even beside its queue row; word, tier and line unchanged', () => {
    const plain = box(CARD).items[0];
    const withRecord = box({...CARD, record: RECORD}).items[0];
    expect(withRecord.record.map(c => c.text)).toEqual(RECORD);
    expect(plain.record).toEqual([]);
    for (const k of ['word', 'tier', 'line', 'actNow', 'event']) expect(withRecord[k], k).toEqual(plain[k]);
  });
});

describe('the alert face', () => {
  it('draws each line as its own shared chip, whole; no record, no chip', () => {
    const item = box({...CARD, record: RECORD}).items[0];
    const html = renderToStaticMarkup(<AlertRow item={item} now={NOW} readOnly />);
    expect(html).toContain('data-testid="alert-record"');
    expect((html.match(/class="ui-chip"/g) || []).length).toBe(2);
    expect(html).toContain('Past sent alerts: target 1 first 14 of 40, −₹300 a lot, to 16 Nov');
    expect(html).toContain('Past paper alerts: not enough of this kind yet (3 of 30, to 16 Nov)');
    expect(html).not.toMatch(/…|line-clamp/);
    expect(renderToStaticMarkup(<AlertRow item={box(CARD).items[0]} now={NOW} readOnly />)).not.toContain('alert-record');
    expect(renderToStaticMarkup(<AlertRow item={box({...CARD, record: []}).items[0]} now={NOW} readOnly />))
      .toContain('Past alerts of this kind: no record yet');
  });
});
