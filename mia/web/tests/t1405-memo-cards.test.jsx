// T-1405 slice c: KPI cards and alert rows are memoised on their data. A poll that changes nothing they show (the parent
// re-renders and rebuilds every KPI / alert object with equal content) repaints none of them; one changed KPI repaints
// only that card. Counted with React's Profiler (the commit happened) and a render counter inside each card / row
// (KpiCard calls useDrawer once per render; an alert row renders its desk Link once per render). Mocked data, fixed clock.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {Profiler, act} from 'react';
import {installMiniDom} from './support/mini-dom.js';

const count = vi.hoisted(() => ({kpi: 0, row: 0}));
vi.mock('../components/ui/Drawer', () => ({useDrawer: () => { count.kpi += 1; return {open() {}}; }}));
vi.mock('next/link', () => ({default: ({children}) => { count.row += 1; return <a>{children}</a>; }}));

const NOW = Date.parse('2026-10-26T05:00:00Z');   // Mon 26 Oct 10:30 IST, fixed
let createRoot, KpiStrip, AlertRow;

beforeAll(async () => {
  vi.useFakeTimers({now: NOW, toFake: ['Date', 'setInterval', 'clearInterval', 'setTimeout', 'clearTimeout']});
  installMiniDom();
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
  ({default: KpiStrip} = await import('../components/ui/KpiStrip'));
  ({AlertRow} = await import('../components/alerts-global/AlertBox.jsx'));
});
afterAll(() => { vi.useRealTimers(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

function mount(element) {
  const root = createRoot(document.createElement('div'));
  act(() => root.render(element));
  return {update: (next) => act(() => root.render(next)), unmount: () => act(() => root.unmount())};
}

describe('T-1405 c: memoised cards and rows', () => {
  it('an unrelated poll repaints no KPI card; one changed KPI repaints only its card', () => {
    const commits = [];
    // every poll rebuilds the KPI objects (and the detail element) like the pages do
    const kpis = (values, poll) => values.map((v, i) => ({id: `k${i}`, label: `KPI ${i}`, value: v, reason: '', detail: <p>poll {poll}</p>}));
    const page = (values, poll) => (
      <Profiler id="kpis" onRender={(_id, phase) => commits.push(phase)}><KpiStrip kpis={kpis(values, poll)} /></Profiler>);
    const view = mount(page(['1', '2', '3', '4'], 0));
    expect(count.kpi).toBe(4);
    count.kpi = 0;
    view.update(page(['1', '2', '3', '4'], 1));        // unrelated poll: same values
    expect(commits.at(-1)).toBe('update');            // the strip did commit...
    expect(count.kpi).toBe(0);                        // ...but no card repainted (old code: 4)
    view.update(page(['1', '2', '9', '4'], 2));        // one KPI changed
    expect(count.kpi).toBe(1);
    view.unmount();
  });

  it('an unrelated poll and a clock tick that keeps the age text repaint no alert row; a changed row repaints alone', () => {
    const onSeen = () => {};
    const items = (lines) => lines.map((line, i) => ({id: `a${i}`, tier: 'watch', word: 'WATCH', line, at: NOW - 5 * 60_000, desk: true}));
    const list = (lines, now) => <ol>{items(lines).map((item) => <AlertRow key={item.id} item={item} now={now} readOnly={false} onSeen={onSeen} />)}</ol>;
    count.row = 0;
    const view = mount(list(['x', 'y', 'z'], NOW));
    expect(count.row).toBe(3);
    count.row = 0;
    view.update(list(['x', 'y', 'z'], NOW + 1000));   // new objects, clock +1 s: still '5 min' ago
    expect(count.row).toBe(0);                        // old code: 3
    view.update(list(['x', 'y2', 'z'], NOW + 2000));
    expect(count.row).toBe(1);
    view.unmount();
  });
});
