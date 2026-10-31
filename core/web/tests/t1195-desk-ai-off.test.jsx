import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import AiNote from '../components/desk/AiNote.jsx';

const row = {ideaId: 'I-T1195', name: 'SIMULATED NIFTY idea'};
const htmlText = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const core = ({off = false, down = null, result = null} = {}) => ({
  opened() {},
  result() { return result; },
  unavailable() { return down; },
  aiOff() { return off; },
});

describe('T-1195 Desk AI stopped state', () => {
  it('shows the plain off reason and keeps it out of the unavailable block', () => {
    const html = renderToStaticMarkup(<AiNote core={core({off: true, down: 'AI is off: start it on System'})} row={row} />);
    expect(html).toContain('data-testid="ai-off"');
    expect(htmlText(html)).toContain('AI is off: start it on System');
    expect(htmlText(html)).not.toMatch(/unavailable|unreachable|ConnectError|error/i);
  });

  it('keeps a real AI failure in the unavailable block with its reason', () => {
    const html = renderToStaticMarkup(<AiNote core={core({result: {status: 'unavailable', reason: 'AIAD HTTP 401'}})} row={row} />);
    expect(html).toContain('data-testid="ai-block"');
    expect(html).not.toContain('data-testid="ai-off"');
    expect(htmlText(html)).toContain('AI assistant unavailable: AIAD HTTP 401');
  });
});
