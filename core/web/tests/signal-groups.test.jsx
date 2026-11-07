// Owner 7 Nov 2026 ("have some mechanism in place to control the flow but dont block them all"): one alert per stock and side for the named setups. A row
// joining updates it with no new sound; loudness goes by what is new, not by how many rows agree. Every signal stays on the Desk. SIMULATED data, fixed
// clock. Fails on the old code: every row's signal rang and listed on its own, no weight on the card, no long and short line.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {alertBox} from '../components/alerts-global/alert-box';
import {bannerItems, evaluate, soundsToPlay} from '../components/alerts-global/model';
import {strategyLines} from '../components/backtesting/MyStrategyCards.jsx';

const require = createRequire(import.meta.url);
const FX = require('../lib/desk-logic/alerts-fx.js');
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-06T04:59:30Z');
const FIRED = '2026-11-06T04:59:10.000Z';
const row = (n, group, over = {}) => ({event_id: `e${n}`, alert_key: `a${n}`, event_type: 'NEW_IDEA', category: 'OPTION_IDEA', tier: 'action', event_at: FIRED, fired_at: FIRED,
  idea_id: `i${n}`, tradingsymbol: 'RELIANCE26NOV1400CE', symbol: 'RELIANCE', rank: 1, direction: 'bullish', my_strategy: `Row ${n}`,
  verification: {ready: false, text: `Not verified: row ${n}`}, ...(group ? {signal_group: group} : {}), ...over});
const monitor = (alerts) => ({alerts, active: [], alerts_derived: [], queue: {items: []}, alerts_policy: {enabled: true, idea_flow: {window_seconds: 300, rings_per_window: 6}}});
const HEAD = {id: 'g', joined: false, head: true, setups: [{name: 'EMA 45', weight: 'One month only'}, {name: 'Strong trend', weight: 'Fitted to your own sessions'}]};
const JOIN = {id: 'g', joined: true};

describe('one alert per stock and side', () => {
  it('only what is new rings: a joined row has no sound, no banner and no line of its own', () => {
    const {effects} = evaluate({monitor: monitor([row(1, HEAD), row(2, JOIN)]), now: NOW});
    expect(soundsToPlay(effects).map(e => e.id)).toEqual(['a1']);
    const joined = effects.find(e => e.id === 'a2');
    expect(joined).toMatchObject({flow: 'joined', sound: null});
    expect(joined.visual).not.toBe('flash');
    expect(FX.isBannerEffect(joined)).toBe(false);
    expect(bannerItems(effects, monitor([]), NOW).map(i => i.id)).toEqual(['a1']);
    const box = alertBox({monitor: monitor([row(1, HEAD), row(2, JOIN)]), now: NOW});
    expect(box.items.map(i => i.id)).toEqual(['a1']);
  });
  it('the one alert lists the setups with their weights, and a further row updates it with no new sound', () => {
    const first = evaluate({monitor: monitor([row(1, {...HEAD, setups: HEAD.setups.slice(0, 1)})]), now: NOW});
    expect(first.effects[0].detail).toBe('Not verified: row 1');
    const fired = new Set(['a1']);
    const later = evaluate({monitor: monitor([row(1, HEAD), row(2, JOIN)]), now: NOW, fired});
    expect(soundsToPlay(later.effects)).toEqual([]);
    expect(later.effects.find(e => e.id === 'a1').detail).toContain('2 setups on this stock and side: EMA 45 (One month only); Strong trend (Fitted to your own sessions)');
    expect(alertBox({monitor: monitor([row(1, HEAD), row(2, JOIN)]), now: NOW}).items[0].line).toContain('EMA 45 (One month only)');
  });
  it('a joined row takes no place in the window, so another stock still rings on its own', () => {
    const joined = Array.from({length: 8}, (_, i) => row(i + 2, JOIN));
    const others = Array.from({length: 5}, (_, i) => row(i + 20, {id: `h${i}`, joined: false, head: true, setups: [{name: 'x', weight: ''}]}, {tradingsymbol: `S${i}26NOV100CE`, symbol: `S${i}`}));
    const {effects} = evaluate({monitor: monitor([row(1, HEAD), ...joined, ...others]), now: NOW});
    const rings = soundsToPlay(effects).map(e => e.id);
    expect(rings).toHaveLength(6);
    expect(rings).not.toContain('a2');
    expect(effects.some(e => e.flow === 'group')).toBe(false);   // no shared notice: six stocks fit the window
  });
  it('with the first alert gone a joined row speaks for the group, listed but silent: it was never new', () => {
    const group = {id: 'g', joined: true, head: true, setups: [{name: 'Row 2', weight: ''}, {name: 'Row 3', weight: ''}]};
    const {effects} = evaluate({monitor: monitor([row(2, group), row(3, JOIN)]), now: NOW});
    expect(soundsToPlay(effects)).toEqual([]);
    expect(effects.find(e => e.id === 'a2').flow).toBeUndefined();
    expect(alertBox({monitor: monitor([row(2, group), row(3, JOIN)]), now: NOW}).items.map(i => i.id)).toEqual(['a2']);
  });
  it('an idea with no group and a policy that is off ring as before; a joined row stays silent even so', () => {
    expect(soundsToPlay(evaluate({monitor: monitor([row(1)]), now: NOW}).effects).map(e => e.id)).toEqual(['a1']);
    const off = {...monitor([row(1, HEAD), row(2, JOIN)]), alerts_policy: {enabled: false}};
    expect(soundsToPlay(evaluate({monitor: off, now: NOW}).effects).map(e => e.id)).toEqual(['a1']);
  });
});

describe('a plain weight and the day\'s two sides', () => {
  const base = {average: 'EMA', fast: 9, slow: 20, timeframe_minutes: 45, direction: 'breakout', universe: 'stock', watchlist: null, today: 0, evidence: 'x', forward: null};
  it('the card says the weight and the research figure after decay', () => {
    const lines = strategyLines({...base, weight: 'Lost after time decay', backtest: {net_r: 0.287, trades: 254, after_decay_r: -0.144}});
    expect(lines).toContain('Weight: Lost after time decay.');
    expect(lines.join(' ')).toContain('+0.287 R on 254 trades; after modelled time decay -0.144 R.');
  });
  it('the Desk says how many signals are long and short, and nothing with none', () => {
    expect(M.myStrategySides({long: 30, short: 12})).toBe('My strategy signals today: 30 long (calls), 12 short (puts)');
    expect(M.myStrategySides({long: 0, short: 0})).toBe('');
    expect(M.myStrategySides(null)).toBe('');
  });
});
