// T-2516 / T-2307 (moved from the Playwright spec t2516-desk-states.spec.ts): the Desk items of the T-1394 feature
// inventory that show only in their own state (DESK-09, 10, 13, 21, 28, 31). Each is checked here on the Desk's own model
// (desk-model.js / desk-view.js, the functions DeskApp draws its state lines from) and on the rendered components, in the
// state that shows it and, where the item is a warning, the normal state that hides it. SIMULATED payloads, fixed clock
// 11:30 IST. No browser behaviour was in the old spec (text, tone and title of lines; which buttons exist).
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import DeskCase from '../components/desk/DeskCase';
import {AlertLine, TestBanner, TestSwitch} from '../components/desk/DeskTools';

vi.mock('../components/desk/DeskChart', async () => ({...await vi.importActual('../components/desk/DeskChart'), hasChart: () => false, useDeskChartOpen: () => () => {}}));

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const V = require('../lib/desk-logic/desk-view.js');
const here = path.dirname(fileURLToPath(import.meta.url));
const DESK_APP = readFileSync(path.join(here, '../components/desk/DeskApp.jsx'), 'utf8');

const NOW = Date.parse('2026-10-26T06:00:00Z');   // 11:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const takeItem = {event_id: 'E1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(2),
  payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: 'i2', contract: {tradingsymbol: 'NIFTY26O2725200CE', option_type: 'CE', lot_size: 65},
    detail: {stop: 80, targets: [130]}}, risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'TAKE'};
const src = {session: {mode: 'LIVE', calendar_verified: true}, monitor: {config: {}, active: [], alerts: [], waiting: [], queue: {items: [takeItem]}}};
const head = {name: 'SIMULATED NIFTY 25200 CE', age: {state: 'ok'}, status: {text: 'Ready'}, warnings: [], more: [], cells: []};

describe('the Desk state lines are the ones DeskApp draws', () => {
  it('DeskApp draws the alert-load, entries and loss lines over the case, each with its tone and title', () => {
    expect(DESK_APP).toMatch(/V\.alertLoadLine\(reads\.monitor\)/);
    expect(DESK_APP).toMatch(/V\.entriesLine\(M\.stripFacts\(src, now, desk\.phase\)\)/);
    expect(DESK_APP).toMatch(/data-tone=\{ln\.tone\}[^>]*title=\{ln\.title\}/);
    expect(DESK_APP).toMatch(/data-testid=\{ln\.key === 'loss' \? 'loss-warning' : `desk-state-\$\{ln\.key\}`\}/);
  });
});

describe('DESK-10 alert load', () => {
  it('amber is one warning line with the window and the flood threshold', () => {
    const line = V.alertLoadLine({alert_stats: {level: 'amber', current_window: 7, window_minutes: 10, flood_threshold: 12}});
    expect(line).toEqual({key: 'load', tone: 'warn', text: 'Alerts AMBER 7/10m',
      title: 'Alert load: 7 alerts in the last 10 minutes (amber); flood mode groups ACTION alerts by type above 12'});
  });
  it('green (and no stats) says nothing', () => {
    expect(V.alertLoadLine({alert_stats: {level: 'green', current_window: 1, window_minutes: 10}})).toBeNull();
    expect(V.alertLoadLine({})).toBeNull();
  });
});

describe('DESK-09 advisory entries', () => {
  const day = reached => ({entries_today: 13, entries_advisory: {limit: 10, reached,
    text: 'SIMULATED: 13 entries today, your advisory limit is 10', source: 'guardrails.yaml trades_per_day'}});
  const lineOf = reached => V.entriesLine(M.stripFacts({monitor: {closed_today: {day: day(reached)}}}, NOW, {id: 'live'}));
  it('once the advisory count is reached: one warning line "Entries n/limit !", nothing blocked', () => {
    const line = lineOf(true);
    expect(line.key).toBe('entries');
    expect(line.text).toBe('Entries 13/10 !');
    expect(line.tone).toBe('warn');
    expect(line.title).toMatch(/^SIMULATED: 13 entries today, your advisory limit is 10 .*nothing is blocked/);
  });
  it('before it, no line', () => expect(lineOf(false)).toBeNull());
});

describe('DESK-13 backtest freshness on the Past results chip', () => {
  it('a stale chip is drawn with data-stale and its "not current" words; a current one without', () => {
    const stale = render(<DeskCase row={{key: 'q:1'}} head={{...head, past: {text: 'Past results +₹120/lot · not current', tone: 'mute', tip: 'night run did not finish', label: 'Past results', stale: true}}} steps={[]} actions={{}} />);
    expect(stale).toMatch(/data-field="past-results"[^>]*data-stale="true"|data-stale="true"[^>]*data-field="past-results"/);
    expect(stale).toContain('· not current');
    const current = render(<DeskCase row={{key: 'q:1'}} head={{...head, past: {text: 'Past results +₹120/lot', tone: 'ok', tip: 'current', label: 'Past results', stale: false}}} steps={[]} actions={{}} />);
    expect(current).toContain('data-field="past-results"');
    expect(current).not.toContain('data-stale');
    expect(current).not.toContain('not current');
  });
});

describe('DESK-21 a read-only screen (phone or LAN)', () => {
  it('the case says READ-ONLY; a normal screen does not', () => {
    expect(render(<DeskCase row={{key: 'q:1'}} head={head} steps={[]} actions={{}} readOnly />)).toContain('READ-ONLY');
    expect(render(<DeskCase row={{key: 'q:1'}} head={head} steps={[]} actions={{}} />)).not.toContain('READ-ONLY');
  });
  it('no decision, acknowledge or snooze action is offered on a read-only screen', () => {
    const desk = M.buildDesk(src, {now: NOW});
    for (const row of desk.rows) {
      const acts = M.caseSteps(row, src, {now: NOW, readOnly: true}).flatMap(s => s.actions || []);
      expect(acts.map(a => a.label).filter(l => /^(Approve|Monitor this idea|Reject|Acknowledge|Snooze)/.test(l || '')), row.key).toEqual([]);
    }
  });
});

describe('DESK-28 flood mode', () => {
  const flood = {flood: {threshold: 10, windowMinutes: 10, groups: [{type: 'TARGET_1_HIT', events: 3, rows: 1, firstKey: 'pos:p1'}]}, looseOpen: []};
  it('one line "Flood mode · n alerts grouped · show" over the case; its list (the drawer) names Flood mode', () => {
    const view = V.alertLineOf(flood);
    expect(view.button).toMatch(/^Flood mode · \d+ alerts grouped · show$/);
    expect(view.flood.head).toBe('Flood mode');
    const html = render(<AlertLine desk={flood} isAcked={() => false} actions={{}} onSelect={() => {}} />);
    expect(html).toMatch(/data-testid="loose-alerts"[^>]*>Flood mode · 3 alerts grouped · show</);
  });
  it('no flood and no loose alert: no line', () => {
    expect(render(<AlertLine desk={{flood: null, looseOpen: []}} isAcked={() => false} actions={{}} onSelect={() => {}} />)).toBe('');
  });
});

describe('DESK-31 TEST data', () => {
  const mode = {enabled: true, label: 'TEST / HISTORICAL REPLAY (SIMULATED)', replay: {default_sessions: ['2026-10-05']}};
  it('a TEST DATA line while TEST is on; Live (off) draws none', () => {
    expect(render(<TestBanner test={{on: true, mode, run: null}} />)).toMatch(/data-testid="desk-test-banner"><p role="status">TEST DATA · /);
    expect(render(<TestBanner test={{on: false, mode}} />)).toBe('');
  });
  it('the switch offers Live and TEST data', () => {
    const html = render(<TestSwitch test={{on: true, mode, gate: {available: true}, set: () => {}}} />);
    expect(html).toMatch(/data-testid="desk-test-switch"/);
    expect(html).toMatch(/aria-pressed="false"[^>]*>Live</);
    expect(html).toMatch(/aria-pressed="true"[^>]*>TEST data</);
  });
  it('a TEST row is never verified nor approvable', () => {
    const desk = M.buildDesk(src, {now: NOW});
    const live = desk.rows.find(r => r.kind === 'idea');
    const liveDecision = M.caseSteps(live, src, {now: NOW}).find(s => s.id === 'decision');
    expect(liveDecision.chip.text).toBe('READY - VERIFIED');
    const decision = M.caseSteps({...live, test: true}, src, {now: NOW}).find(s => s.id === 'decision');
    expect(decision.chip.text).not.toBe('READY - VERIFIED');
    expect(decision.actions).toEqual([]);
  });
});
