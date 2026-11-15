// T-3327 (owner 12 Nov 2026, live 13 Nov RADICO Buy idea): the Ideas detail's AI note read 'Answer withheld: the model's
// answer contained a trade instruction ("buy"). ... Try asking what the data shows, e.g. ...' on an idea that is itself a
// Buy. The withheld note now says in plain words that the note (not the idea) is held back and why, with no chat hint.
// Old behaviour: the served reason verbatim. Fixed served bodies (the ai service's safety.withheld_reason wording).
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {AiNoteView, withheldText} from '../components/desk/case/AiNote';

const SERVED = 'Answer withheld: the model\'s answer contained a trade instruction ("buy"). MarketMind never gives trade '
  + 'advice. Try asking what the data shows, e.g. "What does the evidence show about this idea\'s entry, stop and status?"';
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();

describe('the withheld AI note on an idea', () => {
  it('says the note is not shown, why in plain words, and that the idea is unchanged, without the chat hint', () => {
    const out = text(render(<AiNoteView body={{available: false, withheld: true, reason: SERVED}} />));
    expect(out).toBe('The AI note for this idea is not shown: its wording read like a trade instruction (the word "buy"), '
      + 'and the AI may only describe what the data shows, never tell you to trade. The idea itself is unchanged; this '
      + 'is about the note’s wording only.');
    expect(out).not.toMatch(/Answer withheld|model's answer|Try asking/);
  });
  it('names advice and predictions the same way, and keeps an unrecognised reason as served', () => {
    expect(withheldText('Answer withheld: the model\'s answer contained a price prediction ("will rise"). x'))
      .toMatch(/^The AI note for this idea is not shown: its wording read like a price prediction \(the word "will rise"\)/);
    expect(withheldText('Answer withheld: the model\'s answer contained personal advice. x')).toMatch(/read like personal advice, and/);
    expect(withheldText('AI text withheld: it mentioned sizing wording.'))
      .toBe('The AI note for this idea is not shown: AI text withheld: it mentioned sizing wording.');
    expect(withheldText(null)).toBe('The AI note for this idea is not shown: the AI’s wording did not pass its rules.');
  });
});
