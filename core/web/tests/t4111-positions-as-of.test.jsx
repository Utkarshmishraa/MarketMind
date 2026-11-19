// T-4111 (1): when the Ideas page's positions are the last good read of your trades (the fresh read was slow), the page says
// so in the served words ("positions as of 13:28, ...") with the other head lines; a view whose positions were just read says
// nothing. Fails on the old code: the page never drew the line. Fixed SIMULATED body, fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen} from '../components/desk/DeskView';
import {positionsLine, screenStrings} from '../components/desk/desk-view-model';

const NOW = Date.parse('2026-11-19T13:30:00+05:30');
const WORDS = 'positions as of 13:28, the trades service was slow to answer';
const BODY = {view: 'desk', version: 'v1', rows: [], parts: {}, day: null, kpis: [], scanner: null,
  positions: {state: 'LAST_GOOD', read_at: '2026-11-19T13:28:12+05:30', words: WORDS}};
const page = body => render(<QueryClientProvider client={new QueryClient()}><DeskScreen now={NOW} body={body} /></QueryClientProvider>);

describe('the Ideas page says when the positions are the last good read', () => {
  it('draws the served words once, and is part of the screen strings the plain-words guard reads', () => {
    expect(positionsLine(BODY)).toBe(WORDS);
    expect(screenStrings(BODY, NOW)).toContain(WORDS);
    const html = page(BODY);
    expect(html).toContain('data-testid="desk-positions-read"');
    expect(html).toContain(WORDS);
  });
  it('says nothing for positions just read', () => {
    expect(positionsLine({...BODY, positions: null})).toBeNull();
    expect(positionsLine({...BODY, positions: undefined})).toBeNull();
    expect(page({...BODY, positions: null})).not.toContain('desk-positions-read');
  });
});
