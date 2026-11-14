import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {describe, expect, it, vi} from 'vitest';
import PageHeader from '../components/ui/PageHeader';

vi.mock('next/navigation', () => ({usePathname: () => '/dashboard', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));
vi.mock('../lib/get-json.js', () => ({getJson: () => new Promise(() => {})}));
vi.mock('@/lib/use-shell-status', () => ({useShellStatus: () => ({session: undefined, at: 0, busy: false, reload: () => {}, machine: {access: 'owner'}, operations: null})}));

describe('T-2087 hidden accessible duplicates are distinct from visible text', () => {
  it('retains the page heading for assistive technology without creating a second visible title', () => {
    const html = renderToStaticMarkup(<PageHeader title="Desk" />);
    expect(html).toMatch(/<h1[^>]*class="[^"]*srTitle[^"]*"[^>]*>Desk<\/h1>/);
  });
  it('marks the one-shot critical announcement as a screen-reader live region, drawn once by the shell', async () => {
    // T-2116: the shell owns it (outside the alerts rail, so a closed rail never mutes a new critical). T-3380: checked
    // on the rendered shell (it was a regex over Shell.jsx).
    const {default: Shell} = await import('../components/shell/Shell.jsx');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><Shell pathname="/dashboard" local>page</Shell></QueryClientProvider>);
    const live = html.match(/<div[^>]*data-testid="global-alert-announcer"[^>]*>/g) || [];
    expect(live).toHaveLength(1);
    expect(live[0]).toMatch(/class="[^"]*sr[^"]*"/);
    expect(live[0]).toContain('role="alert"');
    expect(live[0]).toContain('aria-live="assertive"');
  });
});
