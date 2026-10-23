// T-1612 (owner 24 Oct 2026: the Development board means something to a trader, not a Jira table): the view logic in
// lib/dev-board-view.js. Fixed clock; board rows shaped like GET /development/board items.
import {describe, expect, it} from 'vitest';
import {boardView, latestDate, daysSince, plainTitle, areaOf, goalOf, recommendation, viewRow, ageText} from '../lib/dev-board-view.js';
import {internalTokens} from '../lib/ui-core/plain-words.js';

const NOW = Date.parse('2026-10-24T12:00:00+05:30');
const row = (id, state, title, extra = {}) => ({id, state, title, category: 'TASK', owner: 'Claude', reviewer: 'Codex',
  reported_status: state, scope: '', section: 'Fixture', ...extra});

describe('dates and ages', () => {
  it('takes the latest day the ticket mentions, never a future one', () => {
    const day = latestDate('Owner 21 Oct: asked. DONE; verified 23 Oct. Paused until 15 Nov 2026. Retrieved 2026-10-22', NOW);
    expect(new Date(day).toISOString().slice(0, 10)).toBe('2026-10-23');
    expect(daysSince(day, NOW)).toBe(1);
    expect(latestDate('no date here', NOW)).toBeNull();
    expect(ageText(null)).toBe('no date');
    expect(ageText(0)).toBe('today');
    expect(ageText(5)).toBe('5 days');
  });
});

describe('plain words', () => {
  it('drops ticket codes, commit ids, code names and the who/when prefix', () => {
    const title = plainTitle('Owner 24 Oct: Desk cards shuffle (T-1426, R-108) after a7e29874: fix MARKET_DATA_MODE in risk.yaml');
    expect(title).not.toMatch(/T-1426|R-108|a7e29874|Owner 24 Oct/);
    expect(internalTokens(title)).toEqual([]);
    expect(title.startsWith('Desk cards shuffle')).toBe(true);
  });
  it('reads the lead\'s recommendation or the options', () => {
    expect(recommendation({title: 'Kite renewal. Recommend: renew now; without it evidence stops', scope: ''})).toBe('Renew now');
    expect(recommendation({title: 'Decide: move the tag', scope: 'Asked 21 Oct. Options: move tag to the fixed commit, or leave as historical.'}))
      .toBe('Options: Move tag to the fixed commit, or leave as historical');
    expect(recommendation({title: 'Decide: something', scope: 'No guidance'})).toBe('');
  });
});

describe('area and goal come from the ticket words (title first)', () => {
  it('groups by area of the app', () => {
    expect(areaOf(row('T-1', 'TODO', 'Desk Ideas list re-ordered on every quote'))).toBe('Desk');
    expect(areaOf(row('T-2', 'TODO', 'Chart libraries load only where a chart is shown'))).toBe('Charts');
    expect(areaOf(row('T-3', 'TODO', 'Backtest sample wording on the paper ledger'))).toBe('Backtest');
    expect(areaOf(row('T-4', 'TODO', 'Docker cleanup keeps nothing stale'))).toBe('System');
  });
  it('groups by goal', () => {
    expect(goalOf(row('T-1', 'TODO', 'Approvable alerts need an eligible evidence verdict'))).toBe('Approvable alerts');
    expect(goalOf(row('T-2', 'TODO', 'Desk refresh is slow: endpoint budgets'))).toBe('Faster pages');
    expect(goalOf(row('T-3', 'TODO', 'One market-data layer for every page'))).toBe('One market-data owner');
    expect(goalOf(row('T-4', 'TODO', 'Retire the framed Desk'))).toBe('One application');
    expect(goalOf(row('T-5', 'TODO', 'Delete the 594 duplicate news copies'))).toBe('Clean-up');
    expect(goalOf(row('T-6', 'TODO', 'Something', {scope: 'mm deploy rolls back'}))).toBe('Safe releases');
    expect(goalOf(row('T-7', 'TODO', 'Mystery'))).toBe('Other work');
  });
});

describe('the board view', () => {
  const items = [
    row('T-10', 'DONE', 'Desk cards stopped shuffling', {reported_status: 'DONE; verified 23 Oct live'}),
    row('T-11', 'DONE', 'Old chart fix', {reported_status: 'DONE; verified 2 Oct'}),
    row('T-12', 'IN REVIEW', 'Options strike list loads faster', {reported_status: 'IN REVIEW; merged 22 Oct (next release)'}),
    row('T-13', 'IN REVIEW', 'Trades journal import', {reported_status: 'IN REVIEW; deployed 23 Oct, live check pending'}),
    row('T-14', 'IN PROGRESS', 'Desk alert evidence', {reported_status: 'IN PROGRESS', scope: 'Owner 15 Oct'}),
    row('T-15', 'IN PROGRESS', 'Backtest replay speed', {reported_status: 'IN PROGRESS 24 Oct'}),
    row('T-16', 'BLOCKED', 'Kite token refresh', {reported_status: 'BLOCKED on the owner login 24 Oct'}),
    row('T-17', 'TODO', 'Decide: raise the paper-cost spread', {owner: 'User', scope: 'Raised 23 Oct. Recommend: raise it to the measured value'}),
    row('T-18', 'IN REVIEW', 'Release gate threshold', {reported_status: 'IN REVIEW; owner decides 20 Oct'}),
    {id: 'D-01', state: 'UNKNOWN', category: 'DECISION', title: 'Kite renewal. Recommend: renew now', owner: 'User', reported_status: 'PENDING 18 Oct', scope: ''},
    {id: 'D-02', state: 'UNKNOWN', category: 'DECISION', title: 'Freeze rule', owner: 'User', reported_status: 'DECIDED (user 8 Oct)', scope: ''},
    row('R-1', 'RULE', 'A standing rule', {category: 'REQUIREMENT'}),
  ];
  const view = boardView(items, NOW);

  it('waiting on you: open owner tickets, open decisions and "owner decides" items, decisions first, with recommendations', () => {
    expect(view.waiting.map(r => r.id)).toEqual(['D-01', 'T-18', 'T-17']);
    expect(view.waiting[0].recommendation).toBe('Renew now');
    expect(view.waiting.find(r => r.id === 'T-17')).toMatchObject({kind: 'Decision', title: 'Raise the paper-cost spread', recommendation: 'Raise it to the measured value'});
  });
  it('what changed: only recent live-checks, grouped by area', () => {
    expect(view.changedCount).toBe(1);
    expect(view.changed).toEqual([{name: 'Desk', items: [expect.objectContaining({id: 'T-10'})]}]);
  });
  it('next release: built items by area, the deployed ones flagged', () => {
    expect(view.releaseCount).toBe(3);
    expect(view.releaseLive).toBe(1);
    expect(view.rows.find(r => r.id === 'T-13').live).toBe(true);
    expect(view.rows.find(r => r.id === 'T-12').live).toBe(false);
  });
  it('being built: blocked and stuck first', () => {
    expect(view.building.map(r => r.id)).toEqual(['T-14', 'T-16', 'T-15']);
    expect(view.building[0]).toMatchObject({stuck: true, days: 9});
    expect(view.building[1]).toMatchObject({stuck: true, blocked: true});
    expect(view.building[2].stuck).toBe(false);
  });
  it('flow: four stages with counts, oldest age and stuck counts; rules and decisions are not in the flow', () => {
    expect(view.flow.map(s => [s.id, s.count, s.stuck])).toEqual([['idea', 1, 0], ['building', 3, 2], ['built', 3, 0], ['live', 2, 0]]);
    expect(view.flow.find(s => s.id === 'live').oldest).toBe(22);
    expect(view.tasks.some(r => r.id === 'R-1' || r.id === 'D-01')).toBe(false);
  });
  it('goals: every task in one goal, stuck goals first', () => {
    expect(view.goals.reduce((n, g) => n + g.total, 0)).toBe(view.tasks.length);
    expect(view.goals[0].stuck).toBeGreaterThan(0);
  });
  it('every shown title reads in plain words', () => {
    for (const r of view.rows) expect(internalTokens(r.title)).toEqual([]);
    expect(viewRow(row('T-1', 'TODO', 'Fix risk.yaml option_quality.min_option_oi (T-99)'), NOW).title).not.toMatch(/_|T-99/);
  });
});
