import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {expect, it, vi} from 'vitest';

vi.mock('@/components/shell/Shell', () => ({default: ({children}) => children}));
vi.mock('@/components/QueryProvider', () => ({default: ({children}) => children}));
import RootLayout from '../app/layout';

it('server first paint has the same default density as the shell initial render', () => {
  const html = renderToStaticMarkup(<RootLayout><main>SIMULATED page</main></RootLayout>);
  expect(html).toMatch(/<html[^>]*data-density="comfort"/);
});
