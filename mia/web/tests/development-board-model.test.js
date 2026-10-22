import {describe, expect, it} from 'vitest';
import {BOARD_STAGES, mapDevelopmentBoard} from '../components/development/board-model.js';

const row = (id, state, extra = {}) => ({id, state, category: 'TASK', title: `${id} item`, reported_status: state, ...extra});

describe('development board view model', () => {
  it('maps historical states to five readable columns and drops retired rows', () => {
    const view = mapDevelopmentBoard({items: [
      row('T-1', 'UNKNOWN'), row('T-2', 'READY TO DEPLOY'), row('T-3', 'DONE'), row('T-4', 'SUPERSEDED'),
      row('T-5', 'TODO', {reported_status: 'DROPPED by owner'}), row('T-6', 'BLOCKED'),
    ]});
    expect(Object.keys(view.columns)).toEqual(BOARD_STAGES);
    expect(view.columns.TODO.items.map(item => item.id)).toEqual(['T-1']);
    expect(view.columns['IN REVIEW'].items.map(item => item.id)).toEqual(['T-2']);
    expect(view.columns['DONE TODAY'].items.map(item => item.id)).toEqual(['T-3']);
    expect(view.columns.BLOCKED.items.map(item => item.id)).toEqual(['T-6']);
    expect(view.matchingCount).toBe(4);
  });

  it('shows the ten newest ticket IDs in each column while retaining the full count', () => {
    const items = Array.from({length: 14}, (_, index) => row(`T-${100 + index}`, 'IN PROGRESS'));
    const view = mapDevelopmentBoard({items});
    expect(view.columns['IN PROGRESS'].count).toBe(14);
    expect(view.columns['IN PROGRESS'].items.map(item => item.id)).toEqual(Array.from({length: 10}, (_, index) => `T-${113 - index}`));
  });

  it('applies owner, category and search filters before stage counts', () => {
    const view = mapDevelopmentBoard({items: [
      row('T-1', 'TODO', {owner: 'Codex', title: 'Chart sync', category: 'TASK'}),
      row('T-2', 'TODO', {owner: 'Claude', title: 'Chart audit', category: 'FINDING'}),
    ]}, {owner: 'Codex', category: 'Tasks', query: 'sync'});
    expect(view.matchingCount).toBe(1);
    expect(view.columns.TODO.items[0].id).toBe('T-1');
  });
});
