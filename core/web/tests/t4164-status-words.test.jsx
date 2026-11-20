// @vitest-environment node
// T-4164, the web parts (UI live check B, 19 Nov 2026):
//  - the header's Status button said 'All OK' on a phone while the PC said '1 to check' at the same minute: the one item
//    was this browser's Chrome alerts (a touch browser has none), counted with the app's own checks;
//  - the Status popover said 'Ready to trade: nothing needs fixing' while System › Health listed a failed backup;
//  - the Services tile said '6 of 7' while its popup said 'All services answering';
//  - the AI tile's popup named its source 'ai.runtime.state'.
// Behaviour on SIMULATED served bodies with a fixed clock. Fails on the old code: '1 to check' with only Chrome off, the
// 'nothing needs fixing' words, the popup's 'All services answering', a field path as a source.
import {describe, expect, it, vi} from 'vitest';
import {servedData, servedItem, servedReadiness} from './support/served-readiness.js';
import {shellHealth} from '../lib/shell-health';
import {readinessWords} from '../lib/readiness';
import {marketPanelView, statusSummary} from '../components/shell/market-panel.js';
import {chromeSign} from '../components/shell/StatusChips.jsx';
import {healthKpis, healthSummary, servicesFigure, servicesSentence} from '../components/system/health-summary';
import {AI_SOURCES, systemAiKpis} from '../components/ai/ai-screens';
import {BOARD_AI_OFF, BOARD_AI_ON} from './e2e/support/ops-board-fixture';

vi.mock('next/navigation', () => ({usePathname: () => '/home', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
vi.mock('next/link', () => ({default: ({href, prefetch: _prefetch, children, ...rest}) => <a href={href} {...rest}>{children}</a>}));

const NOW = Date.parse('2026-11-19T11:00:00+05:30');
const health = (data = servedData({market_open: false, capture: 'OK'}), readiness = servedReadiness()) => shellHealth({schema: 'mm.operations_board.v1',
  computed_at: new Date(NOW - 5000).toISOString(), header: {readiness, data}});
const RISK = {data: {open_risk: 1000, legs: [{current_stop: 1}]}};
const panel = operations => marketPanelView({operations, session: undefined}, NOW, RISK);

describe('the Status button counts the app\'s checks alone, the same on every screen', () => {
  const off = chromeSign('owner', 'off');   // a desktop browser with Chrome alerts off; a touch browser has no sign (null)
  it('with nothing else to check it names Chrome alerts in their own words, not as a count', () => {
    const quiet = panel(health());
    expect(statusSummary(quiet).text).toBe('All OK');                       // a phone
    expect(statusSummary(quiet, {chrome: off})).toMatchObject({text: 'Chrome off', tone: 'act', look: ['chrome']});   // old: '1 to check'
  });
  it('a check of the app that needs a look is the same count with and without this browser\'s sign', () => {
    const gap = panel(health(servedData({market_open: false, capture: 'GAP', capture_reason: 'ticks: far fewer symbols'})));
    const phone = statusSummary(gap), pc = statusSummary(gap, {chrome: off});
    expect(phone.text).toMatch(/^\d+ to check$/);
    expect(pc.text).toBe(phone.text);                                        // old: one more on the PC
    expect(pc.look).toEqual([...phone.look, 'chrome']);                      // its line stays in the popover
  });
  it('a viewer and a touch browser have no Chrome sign', () => {
    expect(chromeSign('viewer', 'off')).toBeNull();
    expect(chromeSign('owner', 'unsupported')).toBeNull();
  });
});

describe('the Ready line of the Status popover claims only its own checks', () => {
  it('ready with nothing to watch: the trading checks need no fix, and Health holds the rest', () => {
    const v = readinessWords(servedReadiness());
    expect(v.word).toBe('Ready');
    expect(v.title).not.toMatch(/nothing needs fixing/i);
    expect(v.title).toMatch(/^Data and tools ready: the trading checks need no fix\./);
    expect(v.title).toMatch(/Backups.*System › Health/);
  });
  it('T-4307 item 6: with something to watch it still says what it checks, never "trade" (the app places no orders)', () => {
    const served = servedReadiness();
    const v = readinessWords({...served, watch_count: 1, worst: {id: 'jobs', words: '1 job failed'}});
    expect(v.title).toMatch(/^Data and tools ready\. To watch: /);
    expect(v.title).not.toMatch(/trade/i);
  });
});

describe('the Services tile\'s popup says the tile\'s own count', () => {
  const cards = ['ideas', 'broker', 'trades', 'market-data', 'web', 'jobs'].map(id => ({id, label: id, health: 'OK'}));
  const board = {schema: 'mm.operations_board.v1', computed_at: new Date(NOW).toISOString(), header: {readiness: servedReadiness()},
    cards: [...cards, {id: 'collector', label: 'Collector', health: 'OK', resting: true}]};
  it('6 of 7 with one resting: the sentence names it; the served "All services answering" is not said beside it', () => {
    expect(servedItem('services').words).toBe('All services answering');
    expect(servicesFigure(board)).toEqual({value: '6 of 7', change: '1 resting'});
    const said = servicesSentence(board);
    expect(said).toBe('6 of 7 services are answering; resting, by design: Collector.');
    const tile = healthKpis(healthSummary({board, batch: null, storage: null}), true, null).find(k => k.id === 'services');
    expect(tile.value).toBe('6 of 7');
    expect(tile.help).toBe(said);                                             // old: 'All services answering'
  });
  it('every service answering keeps the served sentence', () => {
    const all = {...board, cards: [...cards, {id: 'collector', label: 'Collector', health: 'OK'}]};
    expect(servicesFigure(all)).toEqual({value: '7 of 7', change: 'all up'});
    expect(servicesSentence(all)).toBe('');
    expect(healthKpis(healthSummary({board: all, batch: null, storage: null}), true, null).find(k => k.id === 'services').help).toContain('All services answering');
  });
  it('a service that is down or starting is named with its reason', () => {
    const said = servicesSentence({cards: [...cards.slice(1), {id: 'ideas', label: 'Ideas', health: 'FAULT'}, {id: 'collector', label: 'Collector', health: 'OK', starting: true}]});
    expect(said).toBe('5 of 7 services are answering; not answering: Ideas; starting after a restart: Collector.');
  });
});

describe('the AI page\'s key figures name their source in plain words', () => {
  it('no tile\'s source is a field path or a route', () => {
    for (const ai of [BOARD_AI_ON.ai, BOARD_AI_OFF.ai, null]) {
      for (const k of [...systemAiKpis(ai), ...systemAiKpis(ai, {state: 'loaded', models: [{name: 'qwen3:8b'}]}), ...systemAiKpis(ai, {state: 'unavailable'})]) {
        expect(k.source, k.id).toMatch(/^The AI service’s /);
        expect(k.source, k.id).not.toMatch(/\w\.\w|\[|^GET |_/);
      }
    }
    expect(Object.values(AI_SOURCES).every(s => /^The AI service’s /.test(s))).toBe(true);
  });
});
