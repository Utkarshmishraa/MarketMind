// T-3768: the record chip on every idea alert. The ideas service serves, on the alert's card, how past alerts of the
// same kind did after the fact (core ideas/alert_record.py): a sent line and a paper line apart, or "no record yet". The
// alert face shows them as the shared chip behind its "more" control; the alert's word, tier and line are unchanged.
// Fails on the old code: no recordChips, the alert item had no record and the face drew no record chip.
// SIMULATED alerts, fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/home', useRouter: () => ({push: () => {}})}));
const {alertBox, recordChips} = await import('../components/alerts-global/alert-box');
const {AlertRow} = await import('../components/alerts-global/AlertBox.jsx');

const NOW = Date.parse('2026-11-18T05:00:00Z');   // 10:30 IST
const RECORD = [
  {text: 'Past sent alerts: target 1 first 14 of 40, −₹300 a lot, to 16 Nov', tone: 'mute',
    title: 'Past sent alerts: 14 of 40 reached target 1 before the stop; average −₹300 a lot after costs, to 16 Nov. As of 17 Nov 20:10 IST. Not a prediction.'},
  {text: 'Past paper alerts: not enough of this kind yet (3 of 30)', tone: 'mute', title: 'same'},
];
const IDEA = {event_id: 'E-1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: '2026-11-18T04:56:00Z',
  payload: {symbol: 'NIFTY', event_type: 'ACTIVATED', side: 'BUY', price: 121.5, idea_id: 'I-1',
    contract: {tradingsymbol: 'NIFTY26NOV24000CE', option_type: 'CE', lot_size: 75, underlying: 'NIFTY'}, detail: {stop: 100, targets: [150]}},
  desk_action: 'TAKE'};
const alert = (card) => ({event_id: 'E-1', alert_key: 'k-1', event_type: 'ACTIVATED', category: 'OPTION_IDEA', tier: 'action',
  event_at: '2026-11-18T04:56:00Z', idea_id: 'I-1', tradingsymbol: 'NIFTY26NOV24000CE', verification: {ready: true, text: 'Ready, verified'},
  ...(card ? {card} : {})});
const box = (card, item = IDEA) => alertBox({now: NOW, monitor: {alerts: [alert(card)], active: [], alerts_derived: [], queue: {items: item ? [item] : []}}});
const CARD = {event_id: 'E-1', payload: {event_type: 'ACTIVATED', price: 121.5, detail: {stop: 100}}};

describe('the record chips as served on the alert card', () => {
  it('keeps each served chip, a mute tone by default, and drops anything without words', () => {
    expect(recordChips({record: {chips: [{text: 'Past alerts of this kind: no record yet'}, {tone: 'ok'}, null, {text: ''}]}}))
      .toEqual([{text: 'Past alerts of this kind: no record yet', tone: 'mute', title: ''}]);
    expect(recordChips(null)).toEqual([]);
    expect(recordChips({record: 'x'})).toEqual([]);
    expect(recordChips({record: RECORD})).toEqual([]);   // only the served {chips} shape
  });

  it('an idea alert carries its card\'s record (its queue row, else the alert\'s own card); word, tier and line unchanged', () => {
    const plain = box(CARD).items[0];
    const withRecord = box(CARD, {...IDEA, record: {chips: RECORD, as_of: '2026-11-17T20:10:00+05:30'}}).items[0];
    const fromCard = box({...CARD, record: {chips: RECORD}}, null).items[0];
    expect(withRecord.record.map(c => c.text)).toEqual(RECORD.map(c => c.text));
    expect(fromCard.record.map(c => c.text)).toEqual(RECORD.map(c => c.text));
    expect(plain.record).toEqual([]);
    for (const k of ['word', 'tier', 'line', 'actNow', 'event']) expect(withRecord[k], k).toEqual(plain[k]);
  });
});

describe('the alert face', () => {
  it('draws each line as its own chip with its full sentence as the title; no record, no chip', () => {
    const item = box(CARD, {...IDEA, record: {chips: RECORD}}).items[0];
    const html = renderToStaticMarkup(<AlertRow item={item} now={NOW} readOnly />);
    expect(html).toContain('data-testid="alert-record"');
    expect((html.match(/class="ui-chip"/g) || []).length).toBe(2);
    expect(html).toContain('Past sent alerts: target 1 first 14 of 40, −₹300 a lot, to 16 Nov');
    expect(html).toContain('As of 17 Nov 20:10 IST');
    expect(html).not.toMatch(/…|line-clamp/);
    const bare = box(CARD).items[0];
    expect(renderToStaticMarkup(<AlertRow item={bare} now={NOW} readOnly />)).not.toContain('alert-record');
  });
});
