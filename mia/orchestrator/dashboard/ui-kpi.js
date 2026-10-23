// T-1398 (T-1394 sections 3.2 and 5): the Desk's vanilla twin of mia/web/components/ui/KpiStrip.tsx, on the same shared
// core (/ui-core: ageOf, kpiState, changeTone; /ui-layout.js) and the same class names, attributes and text, so the two
// render identically (parity: mia/web/tests/e2e/t1394-ui-parity.spec.ts). The strip shows var(--kpis) KPIs (from the
// generated tokens); the rest wrap into a clipped second row and are inert, one click away in the last visible KPI's
// drawer. Plain browser ES module; P1 wires it into the Desk. Also on window.MMUI.
import {LAYOUT} from '/ui-layout.js';
import {ageOf, ageChip} from '/ui-core/age.js';
import {changeTone, kpiState} from '/ui-core/kpi-state.js';
import {h} from '/ui-drawer.js';
import {kpiBasisFacts} from '/ui-core/fact-format.js';

const present = (v) => v !== null && v !== undefined && v !== '';
const asOfFor = (kpi, now) => (kpi.asOf !== undefined && kpi.asOf !== null ? kpi.asOf
  : Number.isFinite(kpi.ageS) ? now - Number(kpi.ageS) * 1000 : null);

/** The view of one KPI at `now`: the same rules as kpiView() in KpiStrip.tsx. */
export function kpiView(kpi, now) {
  const age = now === null ? {state: 'pending', seconds: null, text: '', tone: 'info'}
    : ageOf({asOf: asOfFor(kpi, now), now, staleAfterS: kpi.staleAfterS, closed: kpi.closed});
  if (kpi.loading) return {age, ageState: 'pending', state: 'info', word: 'Loading', value: '…', ageText: '', exact: '', tone: 'info'};
  const missing = !present(kpi.value);
  const chip = now === null ? {chip: '', exact: ''} : ageChip({asOf: asOfFor(kpi, now), now, staleAfterS: kpi.staleAfterS, closed: kpi.closed});
  const ageState = missing ? 'unavailable' : age.state;
  const st = missing ? {state: 'info', word: 'Not available'}
    : kpi.state && age.state !== 'stale' ? {state: kpi.state, word: ''}
      : kpiState({value: kpi.numeric ?? undefined, age: age.state === 'pending' ? undefined : age, rules: kpi.rules || []});
  return {
    age, ageState, state: st.state, word: st.word,
    value: missing ? 'Not available' : kpi.value,
    // T-1445: a fresh figure shows no age (exact time in the tooltip and drawer); stale / closed show a coarse chip
    ageText: missing ? (kpi.lastGood ? `last ${kpi.lastGood}` : '') : age.state === 'unavailable' ? '' : chip.chip,
    exact: chip.exact,
    tone: Number.isFinite(kpi.changeValue) ? changeTone(kpi.changeValue, kpi.changeKind || 'price') : 'info',
  };
}

const valueNode = (kpi, v) => h('span', {class: 'ui-kpi-value'}, v.value, kpi.unit && kpi.value ? h('span', {class: 'ui-kpi-unit'}, kpi.unit) : null);

function basis(kpi, v) {
  return h('div', {'data-kpi-basis': kpi.id},
    h('div', {class: 'ui-kpi-value'}, v.value, kpi.unit && kpi.value ? h('span', {class: 'ui-kpi-unit'}, kpi.unit) : null),
    // T-1512: the same fact rows as the web drawer (/ui-core/fact-format.js kpiBasisFacts), never one '·' line
    h('dl', {class: 'ui-facts', 'aria-label': `${kpi.label}: basis`}, ...kpiBasisFacts(kpi, v).map((r) => h('div', {class: 'ui-fact', 'data-fact': r.key},
      h('dt', {}, r.label), h('dd', {class: 'ui-tone', 'data-tone': r.tone || 'calm', ...(r.hint ? {title: r.hint} : {})}, r.value)))),
    kpi.detail || null);
}

/** One KPI card (a button); a click opens `drawer` (from createDrawer) with its basis and the hidden extras. */
export function kpiCard(kpi, {now, hidden = false, extra = [], drawer = null} = {}) {
  const v = kpiView(kpi, now);
  const title = [kpi.label, v.value, kpi.change, v.word, kpi.reason, v.exact, kpi.source ? `source: ${kpi.source}` : ''].filter(Boolean).join(' · ');
  const open = () => drawer && drawer.open({id: `kpi:${kpi.id}`, title: kpi.label,
    state: v.ageText ? h('span', {class: 'ui-age', 'data-state': v.ageState}, v.ageText) : null,
    body: [basis(kpi, v), ...extra.map((k) => h('section', {'data-kpi-extra': k.id}, h('h3', {}, k.label), basis(k, kpiView(k, now))))]});
  return h('button', {type: 'button', class: 'ui-kpi', 'data-kpi': kpi.id, 'data-state': v.state, 'data-age': v.ageState, 'data-age-tone': v.age.tone,
    'data-kpi-hidden': hidden ? 'true' : undefined, tabindex: hidden ? '-1' : undefined, 'aria-hidden': hidden ? 'true' : undefined,
    title, 'aria-label': title, onClick: open},
  h('span', {class: 'ui-kpi-l1'},
    h('span', {class: 'ui-kpi-label'}, kpi.label, kpi.help ? h('span', {class: 'ui-q', 'aria-hidden': 'true'}, '?') : null),
    h('span', {class: 'ui-kpi-age'}, v.ageText)),
  h('span', {class: 'ui-kpi-l2'},
    valueNode(kpi, v),
    h('span', {class: 'ui-kpi-change ui-tone', 'data-tone': v.tone}, kpi.value ? kpi.change || '' : '')));
}

/** How many KPIs the strip shows at this width: its own column count (var(--kpis)); all of them on a phone. */
export function visibleKpiCount(el, n, win = window) {
  const cols = parseInt(win.getComputedStyle(el).getPropertyValue('--kpis'), 10);
  const phone = win.matchMedia(`(max-width: ${LAYOUT.bp.phone.maxWidth}px)`).matches;
  return !phone && Number.isFinite(cols) && cols > 0 ? Math.min(cols, n) : n;
}

/**
 * Render (or re-render) the strip into `el` (it becomes div.ui-kpis). Returns {update(kpis, now)}. `now` = epoch ms of
 * the page clock (the Desk passes its own; tests fix it). Re-reads the visible count on resize.
 */
export function renderKpiStrip(el, kpis, {now = Date.now(), drawer = null, label = 'Key figures'} = {}) {
  let list = [], at = now;
  el.className = 'ui-kpis';
  el.setAttribute('role', 'group');
  el.setAttribute('aria-label', label);
  const paint = () => {
    const visible = visibleKpiCount(el, list.length);
    const last = Math.min(visible, list.length) - 1;
    const ready = at !== null && list.every((k) => !k.loading && (present(k.value) || Boolean(k.reason)));
    el.setAttribute('data-kpi-count', String(list.length));
    el.setAttribute('data-kpi-visible', String(visible));
    if (ready) el.setAttribute('data-kpi-ready', 'true'); else el.removeAttribute('data-kpi-ready');
    el.replaceChildren(...list.map((k, i) => kpiCard(k, {now: at, hidden: i >= visible, extra: i === last ? list.slice(visible) : [], drawer})));
  };
  const api = {update(next, nextNow = Date.now()) { list = (next || []).slice(0, LAYOUT.kpiMax); at = nextNow; paint(); }, element: el};
  window.addEventListener('resize', paint);
  api.update(kpis, now);
  return api;
}

if (typeof window !== 'undefined') window.MMUI = Object.assign(window.MMUI || {}, {renderKpiStrip, kpiCard, kpiView});
