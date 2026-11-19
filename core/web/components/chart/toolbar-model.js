// T-2340 (owner 29 Oct 23:05: "the options to show hide trends and all others are sitting under one menu, it should be
// displayed as independent buttons so user can click and close and open them from one place"): the ONE toolbar of the
// Charts page. Every line, pane and level the chart can draw is its own on / off button, in labelled groups of one row
// set; the old More menu (and its duplicate quick switches) is gone. The switches are display choices kept per viewer
// (lib/ui-core/viewer-prefs.ts, storage passed in); they never reach a service, an idea or a trade. Pure: no DOM.
import {LEVEL_GROUPS, LEVEL_GROUPS_DEFAULT} from '@/lib/chart-history';
import {TOGGLE_KEY} from '@/lib/ui-core/viewer-prefs';
import {CHART_INDICATORS, CHART_INDICATORS_DEFAULT} from './catalogue';
import {SHOW_DEFAULT, SHOW_GROUPS} from './display';
import {OI_DEFAULT, OI_TOGGLES, oiReason} from '@/lib/chart-oi-levels';

export const TOGGLE_SCOPE = 'chart';

const ind = id => {
  const def = CHART_INDICATORS.find(i => i.id === id);
  return {kind: 'ind', id, label: def.label.replace('Supertrend 7,3', 'Supertrend').replace('Bollinger 20,2', 'Bollinger'), title: def.label};
};
const SHORT_GROUP = {prev: 'Prev day H/L/C', day: 'Day H/L', orb: 'Opening range', swing: 'Swings', trend: 'Trend lines',
  long: '20D / 52W H/L', range: 'Visible range'};
const group = id => ({kind: 'group', id, label: SHORT_GROUP[id], title: LEVEL_GROUPS.find(g => g.id === id).label});
const show = (id, label, title) => ({kind: 'show', id, label, title});
const showGroup = id => {
  const g = SHOW_GROUPS.find(x => x.id === id);
  return show(id, g.label, g.title);
};

/** The toolbar: three menus in reading order (T-2507, design 8.2: Lines, Indicators, Options lines), each a set of
 *  independent switches: Lines = your and MIA's trade levels, the market level groups and the display choices;
 *  Indicators = the lines and panes computed from the candles; Options lines = the option chain's levels (T-2320). */
export const TOOLBAR_GROUPS = Object.freeze([
  {id: 'lines', label: 'Lines', items: [
    show('ideas', 'Rule levels', 'Idea levels and the rule stop / targets of your trade'),
    show('mine', 'Your levels', 'Your fills, your own stop and your broker GTT'),
    ...LEVEL_GROUPS.filter(g => g.id !== 'idea').map(g => group(g.id)),
    showGroup('labels'), showGroup('sessions')]},
  {id: 'indicators', label: 'Indicators', items: ['vwap', 'ema9', 'ema20', 'ema50', 'ema200', 'supertrend', 'bb', 'volume', 'rsi14', 'atr14', 'adx14'].map(ind)},
  // T-2320: the option chain's OI levels, max pain and PCR (lib/chart-oi-levels.js); context, off until the viewer turns one on
  {id: 'oi', label: 'Options lines', items: OI_TOGGLES},
]);

export const toggleKey = b => `${b.kind}:${b.id}`;
const ALL = TOOLBAR_GROUPS.flatMap(g => g.items);

/** The page's switch maps at their defaults (the chart's own shapes: indicators, level groups, show; T-2320 the OI levels). */
export function chartToggleDefaults() {
  return {indOn: {...CHART_INDICATORS_DEFAULT}, groupsOn: {...LEVEL_GROUPS_DEFAULT, mine: true}, show: {...SHOW_DEFAULT}, oiOn: {...OI_DEFAULT}};
}

const MAP = {ind: 'indOn', group: 'groupsOn', show: 'show', oi: 'oiOn'};
const CHART_DEFAULTS_MARKER = '__chart_defaults_v2';

function readToggleStore(storage) {
  try {
    const raw = storage?.getItem(TOGGLE_KEY);
    const map = raw ? JSON.parse(raw) : null;
    return map && typeof map === 'object' && !Array.isArray(map) ? map : {};
  } catch {
    return {};
  }
}

function saveToggleStore(storage, map) {
  try {
    if (!storage) return false;
    storage.setItem(TOGGLE_KEY, JSON.stringify(map));
    return true;
  } catch {
    return false;
  }
}

function savedChartOverrides(storage, defaults) {
  const store = readToggleStore(storage);
  const saved = store.chart;
  if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return {};
  if (store[CHART_DEFAULTS_MARKER] === 2) return saved;

  // T-1637 changed these three defaults. Preserve genuine choices from a full-state v1 blob,
  // while removing values that only recorded the old defaults. Other scopes stay untouched.
  const oldDefaults = {...defaults, 'ind:ema9': true, 'ind:ema50': true, 'ind:volume': true};
  const overrides = Object.fromEntries(Object.entries(saved).filter(([key, value]) =>
    Object.hasOwn(defaults, key) && typeof value === 'boolean' && value !== oldDefaults[key] && value !== defaults[key]));
  store.chart = overrides;
  store[CHART_DEFAULTS_MARKER] = 2;
  saveToggleStore(storage, store);
  return overrides;
}

/** T-3219: why trend lines cannot draw for this chart: an option premium chart without its underlying pane. */
export function trendReasonFor(view, pair) {
  return view?.option && view?.basis === 'premium' && pair?.mode !== 'pair' ? 'trend lines are drawn on the underlying chart only; open the underlying to see them' : '';
}

/** The flat {"kind:id": on} map of every toolbar switch in `state`. */
function flatten(state) {
  return Object.fromEntries(ALL.map(b => [toggleKey(b), Boolean(state?.[MAP[b.kind]]?.[b.id])]));
}

/** The viewer's saved switches (defaults for anything never saved, blocked storage or a retired switch). */
export function readChartToggles(storage) {
  const base = chartToggleDefaults();
  const defaults = flatten(base);
  const saved = savedChartOverrides(storage, defaults);
  for (const b of ALL) {
    const value = saved[toggleKey(b)];
    if (typeof value === 'boolean') base[MAP[b.kind]][b.id] = value;
  }
  return base;
}

export function writeChartToggles(storage, state) {
  const store = readToggleStore(storage);
  const defaults = flatten(chartToggleDefaults());
  const values = flatten(state);
  store[TOGGLE_SCOPE] = Object.fromEntries(Object.entries(values).filter(([key, value]) => value !== defaults[key]));
  store[CHART_DEFAULTS_MARKER] = 2;
  return saveToggleStore(storage, store);
}

/** `state` with one switch flipped (a new object; the other maps are kept as they are). */
export function flipToggle(state, kind, id) {
  const key = MAP[kind];
  if (!key) return state;
  return {...state, [key]: {...state[key], [id]: !state[key]?.[id]}};
}

/** Why an indicator switch cannot draw on this chart, or '' (an index has no traded volume; too few closed candles). */
function unavailable(b, {rules, indexSeries, oiSymbol, trendReason}) {
  if (b.kind === 'group' && b.id === 'trend') return trendReason || '';
  if (b.kind === 'oi') return oiSymbol === undefined ? '' : oiReason(oiSymbol);
  if (b.kind !== 'ind') return '';
  if (indexSeries && (b.id === 'vwap' || b.id === 'volume')) return 'indices have no traded volume';
  if (!rules) return '';
  const r = b.id === 'volume' ? rules.volume : b.id === 'vwap' ? (rules.vwap?.ok ? rules.other : rules.vwap) : rules.other;
  return r && r.ok === false ? r.reason || 'not available on this chart' : '';
}

/**
 * The toolbar's groups with each switch's state: {key, kind, id, label, title, on, pressed, reason}. `on` is the
 * viewer's choice, `pressed` whether it draws (an unavailable switch is never pressed and says why).
 */
// T-3219: `trendReason`: why the Trend lines switch draws nothing on this chart (an option premium with no underlying pane;
// trend lines belong on the underlying, owner 7 Nov), or '' (a pair's switch drives its underlying pane).
export function toolbarButtons(state, {rules = null, indexSeries = false, oiSymbol = undefined, trendReason = ''} = {}) {
  return TOOLBAR_GROUPS.map(g => ({id: g.id, label: g.label, items: g.items.map(b => {
    const on = Boolean(state?.[MAP[b.kind]]?.[b.id]);
    const reason = unavailable(b, {rules, indexSeries, oiSymbol, trendReason});
    return {...b, key: toggleKey(b), on, pressed: on && !reason, reason,
      title: reason ? `${b.title}: ${reason}` : `${b.title}: ${on ? 'on, press to hide' : 'off, press to show'}`};
  })}));
}

const WHY_OF = {ema9: 'ema', ema20: 'ema', ema50: 'ema', ema200: 'ema', supertrend: 'supertrend', vwap: 'vwap', bb: 'bb', volume: 'volume',
  rsi14: 'rsi14', atr14: 'atr14', adx14: 'adx14'};

/**
 * The Learn notes (the shell's Learn mode) of the switches that draw: one note per teaching text (the four EMAs share
 * one), the level groups share the levels note, Your levels the open-average note. `why`: teaching.whyTexts().
 */
export function learnNotes(buttons, why = {}) {
  const out = [], seen = new Set();
  const add = (key, label, text) => { if (text && !seen.has(text)) { seen.add(text); out.push({key, label, text}); } };
  for (const b of (buttons || []).flatMap(g => g.items)) {
    if (!b.pressed) continue;
    if (b.kind === 'ind') add(b.key, b.id.startsWith('ema') ? 'EMA' : b.label, why[WHY_OF[b.id]]);
    else if (b.kind === 'group') add('group:levels', 'Levels', why.levels);
    else if (b.kind === 'show' && b.id === 'mine') add(b.key, 'Your levels', why.average);
    else if (b.learn) add(b.key, b.label, b.learn);
  }
  return out;
}
