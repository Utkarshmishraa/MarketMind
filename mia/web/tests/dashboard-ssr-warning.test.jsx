// @vitest-environment node
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import {DashboardView} from '../components/dashboard/Dashboard.jsx';

describe('Dashboard server rendering', () => {
  afterEach(() => vi.restoreAllMocks());

  it('does not emit React layout-effect warnings', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const view = {phase: {id: 'SESSION'}, cardsPending: true, indexLoading: true, breadth: null, nifty: null,
      sectors: [], yourDay: {loading: true}, news: {loading: true}, gap: {text: 'not known'}, staleSeconds: 120};
    renderToString(<DashboardView view={view} ui={{}} set={{}} universe={{items: []}} now={Date.parse('2026-10-08T11:41:00+05:30')} />);
    expect(error.mock.calls.flat().join(' ')).not.toContain('useLayoutEffect does nothing on the server');
  });
});
