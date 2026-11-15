// T-3611 step 5 (market intelligence): a sent idea alert carries its news context (what the news store knew when it was
// sent): the alert box shows it as a news warning beside the alert, apart from its own line and status, with its
// evidence links; the Desk case shows the same with the note that news never changes the setup. Old code: no news field
// was read, so nothing was shown. SIMULATED payload, fixed clock; behaviour only.
import {describe, expect, it} from 'vitest';
import {alertBox} from '../components/alerts-global/alert-box';
import {newsView, screenStrings} from '../components/desk/desk-view-model';

const NOW = Date.parse('2026-11-16T04:35:00Z');   // 10:05 IST
const NEWS = {label: 'CONFLICTING_CATALYST', text: 'News against this side', tone: 'act',
  links: [{title: 'SBI Q2 profit misses estimates', url: 'https://wire.test/e-miss'}, {title: 'bad', url: 'javascript:alert(1)'}],
  later: ['News after this alert is against this side: SBI Q2 profit misses estimates. News warning, not a change to the setup.']};
const row = {event_id: 'idea-1', alert_key: 'A-1', event_type: 'IDEA', category: 'OPTION_IDEA', tier: 'action', idea_id: 'i-1',
  event_at: '2026-11-16T04:32:12Z', fired_at: '2026-11-16T04:32:12Z', symbol: 'SBIN', tradingsymbol: 'SBIN26NOV800CE', rank: 1, direction: 'bullish',
  verification: {ready: true, text: 'Ready, verified at 10:02'}, news: NEWS};
const monitor = {view: 'alerts', alerts: [row], active: [], alerts_derived: [], queue: {items: []},
  alerts_policy: {enabled: true, idea_flow: {window_seconds: 300, rings_per_window: 3}}};

describe('T-3611 the news context on a sent alert', () => {
  it('the alert box shows it as a news warning apart from the alert line, with safe links only', () => {
    const item = alertBox({monitor, now: NOW}).items.find((i) => i.id === 'A-1');
    expect(item.news).toMatchObject({text: 'News against this side', tone: 'act'});
    expect(item.news.links).toEqual([{title: 'SBI Q2 profit misses estimates', url: 'https://wire.test/e-miss'}]);
    expect(item.news.later).toContain('not a change to the setup');
    expect(item.line).not.toContain('News against');            // the alert's own words are unchanged
    expect(item.word).not.toMatch(/NO LONGER/);                  // news never invalidates it
  });
  it('an alert without news context shows none', () => {
    const plain = {...row, news: undefined};
    const item = alertBox({monitor: {...monitor, alerts: [plain]}, now: NOW}).items.find((i) => i.id === 'A-1');
    expect(item.news).toBeNull();
  });
  it('the Desk case reads the served news block in plain words', () => {
    const desk = {key: 'idea:1', band: 'act', label: 'Buy SBIN 800 CE', status: 'Ready', news: {
      text: 'Big event before exit · News backs this side (RBI MPC policy decision on 2026-11-18)', tone: 'act',
      note: 'News is a warning beside the alert, never a change to the setup: the alert stands as it was sent.',
      links: [{title: 'SBI beats', url: 'https://wire.test/e-beat', official: false}, {title: 'x', url: 'ftp://x'}], later: []}};
    const v = newsView(desk);
    expect(v.links).toEqual([{title: 'SBI beats', url: 'https://wire.test/e-beat', official: false}]);
    expect(v.note).toContain('never a change to the setup');
    expect(screenStrings({rows: [desk]}, NOW)).toContain(v.text);
    expect(newsView({key: 'x'})).toBeNull();
  });
});
