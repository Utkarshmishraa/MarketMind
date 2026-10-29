import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

const fixture = vi.hoisted(() => ({
  status: {
    operationsErrorInfo: {status: 503, message: 'The decisions service is not answering (it may be restarting). Retrying in 5 s.'},
    operationsPending: false, operations: null, session: null, sessionAt: null, pollMs: 1000,
    kite: null, stream: null, today: null, at: null, stamps: {}, indices: null, indicesAt: null,
    indicesError: '', indicesErrorAt: null, context: null, machine: null, busy: false, reload: () => {},
  },
}));

vi.mock('next/navigation', () => ({
  usePathname: () => '/system',
  useRouter: () => ({push: () => {}, replace: () => {}}),
  useSearchParams: () => null,
}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));
vi.mock('@/lib/use-shell-status', () => ({useShellStatus: () => fixture.status}));

import Shell from '../components/shell/Shell.jsx';

function renderShell() {
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  return renderToStaticMarkup(<QueryClientProvider client={client}><Shell pathname="/system" local>{'content'}</Shell></QueryClientProvider>);
}

describe('T-2132 shell notice rendering', () => {
  it('announces the decisions outage as a status line', () => {
    const html = renderShell();
    expect(html).toMatch(/<p[^>]*role="status"[^>]*data-testid="decisions-down"/);
    expect(html).toContain('The decisions service is not answering');
    expect(html).toContain('ideas, alerts and the Desk are not updating until it answers again');
  });
});
