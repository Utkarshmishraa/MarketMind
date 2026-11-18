'use client';
// T-2458: a page's "Ask about <symbol>" button: opens the one Ask MarketMind panel (mounted by the shell) with that
// subject through the mm:ask event (lib/ask-open.ts openAsk). Nothing when the subject is not a symbol.
import {SYMBOL, openAsk} from '@/lib/ask-open';

/** The subject an "Ask about" button asks about: upper-cased, or null when it is not a symbol. */
export function askSubject(value) {
  const s = String(value || '').trim().toUpperCase();
  return SYMBOL.test(s) ? s : null;
}

export default function AskAbout({symbol, className = 'ui-btn'}) {
  const subject = askSubject(symbol);
  if (!subject) return null;
  return (
    <button type="button" className={className} data-testid="ask-about" data-subject={subject}
      onClick={() => openAsk(subject)} title={`Ask MarketMind about ${subject} (facts and stored news; never advice)`}>
      Ask about {subject}
    </button>
  );
}
