// Owner 16 Nov 2026: a tester reads Ideas but starts no work on the local AI, and an idea's AI note is written on read,
// so the front door refuses a tester that read. The card then says in plain words where the note is: no error line, no
// read and no retry. Old behaviour: "AI assistant unavailable: Not available on this screen" from the refused read.
// SIMULATED role answers, rendered on the server: no read is made.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

import AiNote, {AiNoteView, OWNER_SCREEN_LINE, ownerScreenOnly} from '../components/desk/case/AiNote';
import {QUERY_KEYS} from '../hooks/query-core';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
function page(machine) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, staleTime: Infinity}}});
  if (machine) client.setQueryData(QUERY_KEYS.shellMachine, machine);
  try { return render(<QueryClientProvider client={client}><AiNote ideaId="E1" /></QueryClientProvider>); } finally { client.clear(); }
}

describe('the AI note on a tester screen', () => {
  it('says "AI note: on the owner’s screen only", with no error and no pending line', () => {
    const html = page({role: 'live', access: 'tester', readOnly: true});
    expect(OWNER_SCREEN_LINE).toBe('AI note: on the owner’s screen only');
    expect(text(html)).toBe(OWNER_SCREEN_LINE);
    expect(html).toContain('data-state="owner-screen"');
    expect(html).not.toMatch(/unavailable|writing this explanation|Retry/i);
  });
  it('a refused read (403) reads the same, never "AI assistant unavailable"', () => {
    const refused = Object.assign(new Error('Not available on this screen'), {status: 403});
    expect(ownerScreenOnly(null, refused)).toBe(true);   // the role had not arrived when the screen asked
    expect(ownerScreenOnly('tester', null)).toBe(true);
    expect(ownerScreenOnly('owner', null)).toBe(false);
    expect(ownerScreenOnly('owner', Object.assign(new Error('HTTP 502'), {status: 502}))).toBe(false);
    expect(text(render(<AiNoteView body={null} error="Not available on this screen" ownerScreen />))).toBe(OWNER_SCREEN_LINE);
  });
  it('the owner still gets the note states (pending here), and another failure still says unavailable', () => {
    const owner = page({role: 'live', access: 'owner', readOnly: false});
    expect(owner).toContain('data-state="pending"');
    expect(owner).not.toContain('owner-screen');
    expect(text(render(<AiNoteView body={null} error="HTTP 502" />))).toBe('AI assistant unavailable: HTTP 502');
  });
});
