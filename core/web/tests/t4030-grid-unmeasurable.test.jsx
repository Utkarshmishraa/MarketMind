// T-4030 follow-up (release gate 17 Nov 2026: tests/option-chain-section threw "grid.getBoundingClientRect is not a
// function" from CardGrid's measuring effect): the fluid grid measures its own node, and a node that cannot be measured
// (a test renderer's node with no layout methods, a zero box, no ResizeObserver) must keep the CSS flow and never throw.
// Fails on the old code: the flow branch called grid.getBoundingClientRect() on every node.
import {afterAll, beforeAll, describe, expect, it} from 'vitest';
import {act} from 'react';
import {installMiniDom} from './support/mini-dom.js';
import CardGrid, {canMeasure} from '../components/ui/CardGrid';
import {DrawerProvider} from '../components/ui/Drawer';

const CARDS = [{id: 'a', title: 'A', body: 'a'}, {id: 'b', title: 'B', body: 'b'}, {id: 'c', title: 'C', body: 'c'}];
const gridOf = box => {
  const find = n => (n.attributes?.class === 'ui-grid' ? n : n.childNodes.map(find).find(Boolean));
  return find(box);
};

describe('T-4030 a grid node that cannot be measured keeps the CSS flow', () => {
  let createRoot;
  const saved = {};
  beforeAll(async () => {
    saved.RO = globalThis.ResizeObserver;
    delete globalThis.ResizeObserver;
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    ({createRoot} = await import('react-dom/client'));
  });
  afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; if (saved.RO) globalThis.ResizeObserver = saved.RO; });

  const mount = () => {
    const box = document.createElement('div');
    const root = createRoot(box);
    expect(() => act(() => root.render(<DrawerProvider><CardGrid label="Research · Results: cards" cards={CARDS} /></DrawerProvider>))).not.toThrow();
    return {box, root};
  };

  it('a node with no layout methods: mounts, draws the CSS flow, no column count', () => {
    const {box, root} = mount();
    const grid = gridOf(box);
    expect(grid).toBeTruthy();
    expect(canMeasure(grid)).toBe(false);
    expect(grid.getAttribute('data-grid-flow')).toBe('css');
    expect(grid.getAttribute('data-grid-cols')).toBe('');
    act(() => root.unmount());
  });

  it('a node with a zero box and no ResizeObserver: mounts, keeps the flow, never throws', () => {
    const make = document.createElement;
    document.createElement = (tag) => {
      const el = make(tag);
      el.getBoundingClientRect = () => ({left: 0, top: 0, width: 0, height: 0});
      el.clientWidth = 0;
      return el;
    };
    try {
      const {box, root} = mount();
      const grid = gridOf(box);
      expect(canMeasure(grid)).toBe(true);
      expect(grid.getAttribute('data-grid-flow')).toBe('css');   // a zero width gives no column count
      act(() => root.unmount());
    } finally { document.createElement = make; }
  });
});
