// T-4185 (live 19 Nov 2026: Ideas said 'Take now 5' while the bell said 4): the bell and the panel count what the Ideas page
// lists under Take now (the served `needs_you` list of the compact /monitor answer), so a lost-data alert the Take now
// list holds is counted by the bell too, and a news-source notice (silent, T-3738) the list does not hold is not.
// Old code: a service / capture / backup-drive row was never act now in the bell, whatever the served list said.
// SIMULATED payloads, no clock but the fixed one.
import {describe, expect, it} from 'vitest';
import {alertBox} from '../components/alerts-global/alert-box';

const NOW = Date.parse('2026-11-19T05:30:00Z');
const iso = (secAgo) => new Date(NOW - secAgo * 1000).toISOString();
const capture = {symbols: ['SIMA'], minutes: 12, whole_day: [], repair_tonight: true, repair: 'Can be repaired tonight.'};
const lost = {event_id: 'cap-1', alert_key: 'A-CAP', event_type: 'CAPTURE_LOSS', tier: 'action', category: 'DATA', event_at: iso(60),
  title: 'Live data lost: SIMA, 12 minutes', capture};
const feed = {event_id: 'ns-1', alert_key: 'A-NS', event_type: 'NEWS_SOURCE_SILENT', tier: 'action', category: 'DATA', event_at: iso(60),
  title: 'SEBI updates: no good read yet', feed: {source: 'sebi-updates', name: 'SEBI updates', what: 'Information about the news feed only.'}};
const monitor = (needsYou) => ({view: 'alerts', alerts: [lost, feed], active: [], alerts_derived: [], queue: {items: []},
  ...(needsYou ? {needs_you: needsYou} : {})});
const listed = (...alertIds) => ({count: alertIds.length, items: alertIds.map((id) => ({key: `alert:${id}`, kind: 'alert', alert_id: id, idea_id: null}))});

describe('T-4185 the bell counts the alerts the Take now list holds', () => {
  it('a lost-data alert in the served Take now list is counted; a silent news-source notice is not', () => {
    const box = alertBox({monitor: monitor(listed('A-CAP')), now: NOW});
    expect(box.items.find((i) => i.id === 'A-CAP')).toMatchObject({kind: 'system', actNow: true});
    expect(box.items.find((i) => i.id === 'A-NS')).toMatchObject({kind: 'system', actNow: false});
    expect(box.actNow.count).toBe(1);
  });
  it('an alert the served list does not hold is not counted, and with no served list nothing changes', () => {
    expect(alertBox({monitor: monitor(listed()), now: NOW}).actNow.count).toBe(0);
    expect(alertBox({monitor: monitor(null), now: NOW}).actNow.count).toBe(0);
  });
});

describe('T-4185 the panel does not call an idea ready that the lifecycle says is no longer takeable', () => {
  const idea = (state) => ({event_id: 'E-I', alert_key: 'A-I', event_type: 'READY_TO_TAKE', category: 'OPTION_IDEA', tier: 'action',
    event_at: iso(120), idea_id: 'I-BN', symbol: 'BANKNIFTY', tradingsymbol: 'BANKNIFTY26DEC62400CE', title: 'Ready, verified',
    verification: {ready: true, text: 'Ready, verified'}, ...(state ? {lifecycle: {state}} : {})});
  const of = (state) => alertBox({monitor: {view: 'alerts', alerts: [idea(state)], active: [], alerts_derived: [], queue: {items: []}}, now: NOW});
  it('a verified alert whose idea is no longer takeable reads NO LONGER READY and is not counted', () => {
    const box = of('NO_LONGER_TAKEABLE');
    expect(box.items.find((i) => i.id === 'A-I')).toMatchObject({word: 'NO LONGER READY', lapsed: true});
    expect(box.needYou).toBe(0);
  });
  it('the same alert while its idea is still takeable stays Ready, verified', () => {
    const item = of('READY').items.find((i) => i.id === 'A-I');
    expect(item).toMatchObject({word: 'READY, VERIFIED', lapsed: false});
  });
});
