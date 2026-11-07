// T-3217 (owner 7 Nov 2026: "not seeing any prediction based on GIFT Nifty on trades page"): the Trades page shows the
// Tracker's GIFT NIFTY read of the next open: for the book (likely direction, the GIFT quote's time, the held-back record,
// labelled a planning read) and for each open leg (with or against it); a stale or missing read says so and shows no
// direction. Every figure and every with / against is the server's (trades/gift_read.py). Fixed data, no network.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/personal-trades', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));

import {GiftReadLine} from '../components/personal/TradeFile.jsx';
import {giftBookText, giftLegText} from '../components/personal/gift-read.js';
import {openCardView} from '../components/personal/model.js';

const READ = {state: 'READ', label: 'PLANNING READ', side: 'DOWN', gap_pct: -0.42, target_session: '2026-11-09',
  as_of: '2026-11-09T09:05:00+05:30', live: false, slot: 'preopen',
  record_words: 'Right 91 of 98 times when the pre-open read pointed lower (215 of 249 pre-open reads), held-back sessions after 31 Oct 2025.',
  note: 'A planning read from GIFT NIFTY, not advice: by the pre-open, option prices already carry the expected gap.'};
const STALE = {state: 'NOT_AVAILABLE', label: 'PLANNING READ', target_session: '2026-11-08',
  reason: 'last GIFT NIFTY quote 21:30 IST is too old', last_quote_at: '2026-11-06T21:30:00+05:30', note: READ.note};
const LEG = {effect: 'AGAINST', words: 'Against this bought CE: NIFTY is read to open lower, and this bought CE loses when NIFTY opens lower.'};
const unescape = s => String(s || '').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&');

describe('the GIFT NIFTY read on the Trades page', () => {
  it('the book line names the open, the likely direction, the time and the held-back record, as a planning read', () => {
    const v = giftBookText(READ);
    expect(v.text).toBe('GIFT NIFTY read for the 9 Nov open: NIFTY likely opens lower (about −0.4%), as of 9 Nov 2026, 09:05 IST.');
    const html = unescape(renderToStaticMarkup(<GiftReadLine g={READ} testId="book-gift-read" />));
    expect(html).toContain('data-state="READ"');
    expect(html).toContain('Right 91 of 98 times when the pre-open read pointed lower');
    expect(html).toContain('PLANNING READ');
    expect(html).toContain('not advice');
  });

  it('a stale read says so plainly, with the last quote time, and shows no direction', () => {
    const v = giftBookText(STALE);
    expect(v.state).toBe('NOT_AVAILABLE');
    expect(v.text).toBe('GIFT NIFTY read for the 8 Nov open: not available (last GIFT NIFTY quote 21:30 IST is too old). '
      + 'No direction is shown. Last GIFT NIFTY quote 6 Nov 2026, 21:30 IST.');
    expect(v.text).not.toMatch(/higher|lower/);
    const html = renderToStaticMarkup(<GiftReadLine g={STALE} />);
    expect(html).toContain('data-state="NOT_AVAILABLE"');
    expect(html).not.toContain('gift-read-record');
  });

  it('each open leg says with or against it; the list card says it in few words with the sentence as the tooltip', () => {
    const html = unescape(renderToStaticMarkup(<GiftReadLine r={LEG} testId="leg-gift-read" />));
    expect(html).toContain('data-effect="AGAINST"');
    expect(html).toContain(LEG.words);
    expect(giftLegText(LEG)).toEqual({effect: 'AGAINST', short: 'GIFT: against you', text: LEG.words});
    expect(giftLegText({effect: 'NOT_AVAILABLE', words: 'No GIFT NIFTY read: stale.'}).short).toBe('GIFT: no read');
    const c = openCardView({id: 'x', status: 'OPEN', kind: 'OPTION', option_type: 'CE', side: 'BUY', quantity: 75, gift_read: LEG}, {});
    expect(c.gift).toEqual({effect: 'AGAINST', short: 'GIFT: against you', text: LEG.words});
  });

  it('no read sent: nothing is drawn', () => {
    expect(renderToStaticMarkup(<GiftReadLine g={null} />)).toBe('');
    expect(giftLegText(undefined)).toBeNull();
  });
});
