// T-2037 (owner 26 Oct 2026): the Alert box's Snooze (5 / 15 min, until the session close), Dismiss and per-section
// "Clear all". A CRITICAL alert on a position is never snoozed or dismissed (Seen only; Clear all acknowledges it).
// SIMULATED monitor payloads, fixed clock; behaviour only (which controls exist, what a click sends), never pixels.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const NOW = Date.parse('2026-10-26T05:00:00Z');   // Mon 26 Oct 10:30 IST, fixed
vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}})}));
vi.mock('../components/ui/use-now', () => ({useNow: () => NOW, useMinuteNow: () => NOW}));
// the server render reads the feed's server snapshot (empty); the box is given the shell's published feed directly
const feed = vi.hoisted(() => ({current: {data: null, error: '', at: null, acks: null, acksError: ''}}));
vi.mock('../components/alerts-global/monitor-feed', () => ({useMonitorFeed: () => feed.current}));

const {default: AlertBox, AlertRow, ClearAll} = await import('../components/alerts-global/AlertBox.jsx');
const publishMonitor = ({data, at, acks}) => { feed.current = {data, error: '', at, acks, acksError: ''}; };
const resetMonitorFeed = () => { feed.current = {data: null, error: '', at: null, acks: null, acksError: ''}; };
const {activeSnoozes, canDismiss, canSnooze, clearAllPlan, dismissBody, SESSION_END, snoozeBody, snoozeChoices} =
  await import('../components/alerts-global/model.js');

const iso = (secAgo) => new Date(NOW - secAgo * 1000).toISOString();
const held = {position_id: 'P1', key: 'P1', tradingsymbol: 'NIFTY26OCT24500CE', name: 'NIFTY 24500 CE', side: 'BUY', avg_price: 200,
  current_stop: 150, ltp: 210, targets: [240]};
const stopHit = {event_id: 'E-STOP', alert_key: 'A-STOP', event_type: 'STOP_HIT', position_id: 'P1', tradingsymbol: 'NIFTY26OCT24500CE',
  category: 'PERSONAL_TRADE', event_at: iso(30)};
const target = {...stopHit, event_id: 'E-T1', alert_key: 'A-T1', event_type: 'TARGET_HIT', event_at: iso(20)};
const early = {...stopHit, event_id: 'E-EE', alert_key: 'A-EE', event_type: 'EARLY_EXIT_WARNING', event_at: iso(10)};
const monitor = {view: 'alerts', alerts: [stopHit, target, early], active: [held], alerts_derived: [], queue: {items: []}};
const SESSION = '2026-10-26T10:10:00+00:00';   // the server's session end (15:40 IST), from market_schedule

/** Walk a React element tree (function components rendered as plain functions; ItemView / ClearAll use no hooks). */
function find(node, pred, out = []) {
  if (!node || typeof node !== 'object') return out;
  if (Array.isArray(node)) { node.forEach((n) => find(n, pred, out)); return out; }
  if (typeof node.type === 'function') return find(node.type(node.props), pred, out);
  if (node.type && typeof node.type === 'object' && typeof node.type.type === 'function') return find(node.type.type(node.props), pred, out);
  if (pred(node)) out.push(node);
  find(node.props?.children, pred, out);
  return out;
}
const controls = (tree, name) => find(tree, (n) => n.props?.['data-control'] === name);
const row = (item, extra = {}) => AlertRow.type({item, now: NOW, readOnly: false, onSeen: () => {}, ...extra});

afterEach(() => resetMonitorFeed());

describe('T-2037 rules (model.js, imported by the Alert box and the Desk)', () => {
  const crit = {id: 'A-STOP', source: 'alert', severity: 'critical', tier: 'crit', quick: {positionId: 'P1'}};
  const info = {id: 'A-EE', source: 'alert', severity: 'warn', tier: 'act', quick: {positionId: 'P1'}};
  it('critical on a position: no snooze, no dismiss; others both; read-only and browser-only checks neither', () => {
    expect([canSnooze(crit, false), canDismiss(crit, false)]).toEqual([false, false]);
    expect([canSnooze(info, false), canDismiss(info, false)]).toEqual([true, true]);
    expect([canSnooze(info, true), canDismiss(info, true), canDismiss(info, undefined)]).toEqual([false, false, false]);
    expect(canDismiss({...info, id: 'd:P1:STALE', source: 'derived'}, false)).toBe(false);
    expect(canDismiss({...info, id: 'A-DERIVED', source: 'derived'}, false)).toBe(true);
    expect(canDismiss({...crit, quick: {positionId: null}}, false)).toBe(true);   // critical with no position
  });
  it('Clear all dismisses the rest and acknowledges a critical alert on a position', () => {
    const plan = clearAllPlan([crit, info, {id: 'data:feed', source: 'data'}], false);
    expect(plan.dismiss).toEqual(['A-EE']);
    expect(plan.ack.map((i) => i.id)).toEqual(['A-STOP']);
    expect(clearAllPlan([crit, info], true)).toEqual({dismiss: [], ack: []});
    expect(dismissBody(['A-EE', 'A-EE'])).toEqual({alert_ids: ['A-EE'], source: 'web-shell'});
  });
  it('snooze choices: the server minutes, plus "until close" only while the session end is ahead', () => {
    expect(snoozeChoices({snooze_minutes: [5, 15], snooze_session_end: SESSION}, NOW).map((c) => c.minutes)).toEqual([5, 15, SESSION_END]);
    expect(snoozeChoices({snooze_minutes: [5, 15], snooze_session_end: null}, NOW).map((c) => c.minutes)).toEqual([5, 15]);
    expect(snoozeChoices({snooze_session_end: '2026-10-26T04:00:00Z'}, NOW).map((c) => c.minutes)).toEqual([5, 15]);
    expect(snoozeBody({id: 'A-EE', event: 'EARLY_EXIT_WARNING', severity: 'warn', symbol: 'X'}, SESSION_END))
      .toMatchObject({key: 'A-EE', kind: 'EARLY_EXIT_WARNING', minutes: 'session_end', source: 'web-shell'});
    const snoozes = activeSnoozes({acks: [{key: 'a', snoozed: true, snooze_until: SESSION}, {key: 'b', snooze_until: iso(1)}]}, NOW);
    expect([...snoozes.keys()]).toEqual(['a']);
  });
});

describe('T-2037 Alert box buttons', () => {
  const choices = snoozeChoices({snooze_minutes: [5, 15], snooze_session_end: SESSION}, NOW);
  it('a non-critical row offers Snooze 5 / 15 / to close and Dismiss; each click sends that alert', () => {
    const onSnooze = vi.fn(), onDismiss = vi.fn();
    const item = {id: 'A-EE', source: 'alert', severity: 'warn', tier: 'act', quick: {positionId: 'P1'}, word: 'WARNING', line: 'x', at: NOW};
    const tree = row(item, {onSnooze, onDismiss, choices});
    const snoozes = controls(tree, 'snooze');
    expect(snoozes.map((b) => b.props['data-minutes'])).toEqual(['5', '15', 'session_end']);
    snoozes[2].props.onClick();
    expect(onSnooze).toHaveBeenCalledWith(item, SESSION_END);
    controls(tree, 'dismiss')[0].props.onClick();
    expect(onDismiss).toHaveBeenCalledWith([item]);
    expect(controls(tree, 'seen')).toHaveLength(1);
  });
  it('a critical row on a position has Seen only; a read-only session has no control at all', () => {
    const crit = {id: 'A-STOP', source: 'alert', severity: 'critical', tier: 'crit', quick: {positionId: 'P1'}, word: 'YOUR STOP', line: 'x', at: NOW};
    const tree = row(crit, {onSnooze: () => {}, onDismiss: () => {}, choices});
    expect([controls(tree, 'snooze').length, controls(tree, 'dismiss').length, controls(tree, 'seen').length]).toEqual([0, 0, 1]);
    const ro = row({...crit, severity: 'warn', tier: 'act'}, {readOnly: true, onSnooze: () => {}, onDismiss: () => {}, choices});
    expect([controls(ro, 'snooze').length, controls(ro, 'dismiss').length, controls(ro, 'seen').length]).toEqual([0, 0, 0]);
  });
  it('Clear all sends the whole section; it is absent when nothing in it can be cleared', () => {
    const onDismiss = vi.fn();
    const items = [{id: 'A-EE', source: 'alert', severity: 'warn'}, {id: 'A-T1', source: 'alert', severity: 'good'}];
    const btn = controls(ClearAll({items, readOnly: false, onDismiss, section: 'live'}), 'clear-all');
    expect(btn).toHaveLength(1);
    btn[0].props.onClick();
    expect(onDismiss).toHaveBeenCalledWith(items);
    expect(ClearAll({items: [{id: 'data:feed', source: 'data'}], readOnly: false, onDismiss, section: 'live'})).toBeNull();
    expect(ClearAll({items, readOnly: true, onDismiss, section: 'live'})).toBeNull();
  });
});

describe('T-2037 Alert box states (the shell feed)', () => {
  const render = () => renderToStaticMarkup(<AlertBox readOnly={false} onAck={() => {}} onSnooze={() => {}} onDismiss={() => {}} />);
  it('lists every alert with Clear all; a snoozed alert waits in Snoozed; a dismissed one is gone', () => {
    publishMonitor({data: monitor, at: NOW, acks: {acks: [], snooze_minutes: [5, 15], snooze_session_end: SESSION}});
    const all = render();
    expect(all.match(/data-alert="/g)).toHaveLength(3);
    expect(all).toContain('data-control="clear-all" data-section="live"');
    expect(all).toContain('data-minutes="session_end"');
    publishMonitor({data: monitor, at: NOW, acks: {acks: [{key: 'A-T1', snoozed: true, snooze_until: SESSION}], dismissed: ['A-EE'],
      snooze_minutes: [5, 15], snooze_session_end: SESSION}});
    const html = render();
    const list = html.slice(html.indexOf('data-testid="alert-list"'), html.indexOf('data-fold="seen"'));
    expect(list).toContain('data-alert="A-STOP"');
    expect(list).not.toContain('data-alert="A-T1"');
    expect(html).not.toContain('data-alert="A-EE"');
    expect(html).toContain('Snoozed (1)');
    expect(html).toMatch(/data-testid="alert-count"[^>]*>1</);   // only the stop needs you now
  });
  it('a snooze on a critical alert is ignored (it stays in the list)', () => {
    publishMonitor({data: monitor, at: NOW, acks: {acks: [{key: 'A-STOP', snoozed: true, snooze_until: SESSION}]}});
    const html = render();
    expect(html.slice(html.indexOf('data-testid="alert-list"'), html.indexOf('data-fold="seen"'))).toContain('data-alert="A-STOP"');
    expect(html).not.toContain('Snoozed (');
  });
});
