// @vitest-environment node
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import Strip from '../components/shell/Strip';

describe('shell Strip server rendering', () => {
  afterEach(() => vi.restoreAllMocks());

  it('does not emit React layout-effect warnings', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    renderToString(<Strip pages={[{href: '/dashboard', label: 'Dashboard', active: true}]} tabs={[]}
      now={Date.parse('2026-10-08T11:41:00+05:30')} refreshedAt={null} statusAt={null} pollMs={60_000}
      busy={false} onRefresh={() => {}} learn={false} onLearn={() => {}} density="comfort" onDensity={() => {}}
      onHelp={() => {}} onTour={() => {}} version="test" pageMenuOpen={false} onPageMenu={() => {}} />);
    expect(error.mock.calls.flat().join(' ')).not.toContain('useLayoutEffect does nothing on the server');
  });
});
