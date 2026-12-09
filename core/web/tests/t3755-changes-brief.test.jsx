// T-3755 / T-3750: the "What changed" card and the briefs on Home (and the position lines on Trades), drawn from fixed
// answers of the ideas service: plain words only, the last session said so, the record on every line, the owner's cards
// only. No network, no pixels, a fixed clock. Old behaviour: no such card.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {WhatChangedBody, changesPath} from '../components/changes/WhatChanged';
import {BriefBody, briefPath, briefTitle} from '../components/changes/Brief';
import {buildView, dashboardCards} from '../components/dashboard/Dashboard.jsx';
import {tradesCards} from '../components/trades/TradesPage.jsx';
import {configContext} from './support/config-context.js';
import ORDER from '../../config/ui/order.json';

const CODE = /\bT-\d|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|\b[a-z0-9]+_[a-z0-9_]+\b/;
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const NOW = Date.parse('2026-11-19T10:30:00+05:30');

const line = (over = {}) => ({id: 'a', at: '2026-11-19T10:02:00+05:30', tier: 'market', headline: 'NIFTY 50 broke above yesterday\'s high',
  why_ranked: 'The market (weight 1) x size 1 x its record 1 (no record yet)', record: {n: 0, label: 'Not enough history yet'}, ...over});
const FEED = {status: 'OK', label: 'UNCALIBRATED', session: '2026-11-19', last_session: false, count: 3, note: 'What moved for your positions, then the names you watch, then the market.',
  pinned: [line({id: 'p', tier: 'position', headline: 'Reliance 2900 call changed from hold to exit'}), line()], folded: [line({id: 'f', headline: 'India VIX jumped 7.1% in 15 minutes'})]};

describe('What changed', () => {
  it('draws the pinned lines with their tier in words, the time and each line\'s record, the rest folded', () => {
    const graded = {...FEED, pinned: [line({id: 'p', tier: 'position', headline: 'Reliance 2900 call changed from hold to exit', record: {n: 12, label: 'Followed through 8 of 12 times'}}), line()]};
    const html = render(<WhatChangedBody data={graded} now={NOW} />);
    const words = text(html);
    expect(words).toMatch(/Reliance 2900 call changed from hold to exit Your position 10:02 · Followed through 8 of 12 times/);
    expect(words).toMatch(/NIFTY 50 broke above yesterday's high The market/);
    expect(html).toContain('data-testid="changes-folded"');
    expect(words).toMatch(/1 more/);
    expect(words).not.toMatch(CODE);
    expect(html).not.toMatch(/weight 1|its record 1/);   // the ranking sum is not shown to the trader
  });

  it('with no line graded yet, "not enough history" is said once, not under every line', () => {
    const words = text(render(<WhatChangedBody data={FEED} now={NOW} />));
    expect(words).not.toMatch(/10:02 · Not enough history yet/);
    expect(words.match(/enough history/g)).toHaveLength(1);
  });
  it('says the last session when off-market and the empty and failed states plainly', () => {
    expect(text(render(<WhatChangedBody data={{...FEED, last_session: true, session: '2026-11-19'}} now={NOW} />))).toMatch(/Last session, Thu 19 Nov/);
    expect(text(render(<WhatChangedBody data={{status: 'EMPTY', note: 'Nothing has moved enough to list yet.', pinned: [], folded: []}} now={NOW} />)))
      .toBe(' Nothing has moved enough to list yet. ');
    expect(text(render(<WhatChangedBody data={{status: 'EMPTY', pinned: [], folded: []}} tier="position" now={NOW} />))).toMatch(/Nothing has changed for your positions yet\./);
    expect(text(render(<WhatChangedBody error="no answer" />))).toMatch(/What changed is not read: no answer/);
  });
  it('Trades asks for the position lines only', () => {
    expect(changesPath('position')).toBe('/api/ideas/changes?tier=position');
    expect(changesPath(null)).toBe('/api/ideas/changes');
  });
});

const BRIEF = {kind: 'premarket', title: 'Before the open', status: 'OK', session: '2026-11-19', last_session: false, stored: true,
  record: {judged: 2, reached: 1, label: '1 of 2 plan levels were reached'}, note: null,
  lines: [{id: 'l1', text: 'NIFTY 50: the first test up is yesterday\'s high 24,800, then the call wall 25,000', verdict: true},
    {id: 'l2', text: 'NIFTY 50: the first test down is yesterday\'s low 24,500', verdict: false}, {id: 'l3', text: 'India VIX is 13.4', verdict: null}]};

describe('The briefs', () => {
  it('draws each line, a verdict chip only where the close judged it, and the record', () => {
    const words = text(render(<BriefBody data={BRIEF} />));
    expect(words).toMatch(/yesterday's high 24,800, then the call wall 25,000 Reached/);
    expect(words).toMatch(/yesterday's low 24,500 Not reached/);
    expect(words).toMatch(/India VIX is 13\.4 1 of 2 plan levels were reached/);   // no chip on the unjudged line
    expect(words).not.toMatch(CODE);
  });
  it('waits plainly before the close and says an unreadable brief', () => {
    expect(text(render(<BriefBody data={{status: 'NOT_YET', note: 'The after-close brief appears once the market has closed.'}} />))).toMatch(/appears once the market has closed/);
    expect(text(render(<BriefBody error="no answer" />))).toMatch(/The brief is not read: no answer/);
  });
  it('names the brief of the hour', () => {
    expect([briefTitle('premarket'), briefTitle('aftermarket')]).toEqual(['Before the open', 'After the close']);
    expect(briefPath('aftermarket')).toBe('/api/ideas/brief?kind=aftermarket');
  });
});

describe('Where the cards sit', () => {
  const base = () => buildView({config: configContext(), now: NOW, insight: null, universe: {items: []}, catalogue: [], monitor: null, plan: null, news: null, ui: {index: 'NIFTY'}, ideasPrivate: false});
  const ids = (view, pagePhase = 'session') => dashboardCards({view, ui: {index: 'NIFTY'}, set: {}, pagePhase, now: NOW}).map(c => c.id);
  it('are the owner\'s cards on Home, after the Now card in the order of every phase', () => {
    expect(ids({...base(), ownerKite: true})).toEqual(expect.arrayContaining(['changes', 'brief']));
    expect(ids({...base(), ownerKite: false})).not.toContain('changes');
    expect(ids({...base(), ownerKite: false})).not.toContain('brief');
    for (const phase of ['preopen', 'session', 'closed']) {
      const order = ORDER.dashboard[phase];
      expect(order.indexOf('changes')).toBe(order.indexOf('now') + 1);
      expect(order.indexOf('brief')).toBe(order.indexOf('now') + 2);
    }
  });
  it('is the brief of the hour: after the close once the market has closed, else before the open', () => {
    const card = (pagePhase) => dashboardCards({view: {...base(), ownerKite: true}, ui: {index: 'NIFTY'}, set: {}, pagePhase, now: NOW}).find(c => c.id === 'brief').title;
    expect(card('closed')).toBe('After the close');
    expect(card('session')).toBe('Before the open');
  });
  it('is one card under the alerts on the owner\'s Trades, and none on another screen', () => {
    const view = {parts: {open: {state: 'ok', rows: []}, closed: {state: 'ok', rows: []}, quiet: {state: 'ok', rows: []}}};
    const owner = tradesCards({view, selected: null, now: NOW, canTrack: true}).map(c => c.id);
    expect(owner.indexOf('what-changed')).toBe(owner.indexOf('alerts') + 1);
    expect(tradesCards({view, selected: null, now: NOW, canTrack: false}).map(c => c.id)).not.toContain('what-changed');
  });
});
