import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';

vi.mock('next/navigation', () => ({ usePathname: () => '/dashboard' }));
vi.mock('../components/CardGuide', () => ({ default: () => null }));

import AppShell from '../components/AppShell.jsx';

// UI committee (6 Oct): the sidebar showed an "AI" group header with no links when the only link is local-only.
describe('sidebar groups', () => {
  it('omits a group whose links are all hidden (the local-only AI group before/without local access)', () => {
    const html = renderToStaticMarkup(<AppShell>content</AppShell>);   // effects do not run: local is still unknown
    expect(html).toContain('Workspace');
    expect(html).toContain('Platform');
    expect(html).not.toContain('>AI<');
    expect(html).not.toContain('AI &amp; Data');
  });
});
