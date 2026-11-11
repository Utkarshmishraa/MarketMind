// @vitest-environment node
import {afterEach, describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import CardGrid from '../components/ui/CardGrid';
import {DrawerProvider} from '../components/ui/Drawer';

describe('CardGrid server rendering', () => {
  afterEach(() => vi.restoreAllMocks());

  it('does not emit React layout-effect warnings', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    renderToString(<DrawerProvider><CardGrid label="Test cards" cards={[{id: 'one', title: 'One', body: 'Ready'}]} /></DrawerProvider>);
    expect(error.mock.calls.flat().join(' ')).not.toContain('useLayoutEffect does nothing on the server');
  });

  // T-903: React 19 treats inert as a boolean; the old inert="" spread rendered NO attribute, so the closed drawer's
  // controls stayed focusable and clickable
  it('renders the closed drawer inert and without the empty-string warning', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    const html = renderToString(<DrawerProvider><CardGrid label="Test cards" cards={[{id: 'one', title: 'One', body: 'Ready'}]} /></DrawerProvider>);
    expect(html).toMatch(/<aside[^>]*data-open="false"[^>]*inert=""/);
    expect(error.mock.calls.flat().join(' ')).not.toContain('boolean attribute `inert`');
  });
});
