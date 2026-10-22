import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import DevelopmentBoard from '../components/DevelopmentBoard.jsx';

describe('development board page', () => {
  it('renders through the development-board query hook', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><DevelopmentBoard /></QueryClientProvider>);
    expect(html).toContain('data-development-board');
    expect(html).toContain('Loading development board');
    client.clear();
  });
});
