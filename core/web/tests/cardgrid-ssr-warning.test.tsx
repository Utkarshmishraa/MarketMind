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
});
