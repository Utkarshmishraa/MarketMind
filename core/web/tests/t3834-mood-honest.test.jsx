// T-3834 (owner 17 Nov 2026 on his MIDCPNIFTY 14375 CE, the call falling: "still says bullish"). The card said
// "Strongly bullish ... Live, 09:30" from a 09:30 option read and the whole F&O market's breadth. Fails on the old code:
// the chip was green, the card had no read time per measure, no "stale", no dissent, no scope words and no line saying
// what the mood is not. Fixed served answers (shaped as GET /api/ideas/mood/indices serves them), no browser, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {MOOD_NOT_THIS, moodLine, partRows} from '../components/mood/mood-model';
import {moodView} from '../components/desk/desk-view-model.js';
import {MoodBadge} from '../components/mood/MoodLine';
import {insightsCards} from '../components/mood/insights-model';

const MIDCP = {symbol: 'MIDCPNIFTY', kind: 'index', label: 'Bullish', label_word: 'Bullish', score: 0.8, tone: 'ok',
  confidence: '4 of 5 parts', drivers: ['Option positioning', 'Breadth'], against: ['put-call ratio (in option positioning)'],
  status: 'UNCALIBRATED', information_only: true, market_closed: false, stale: true, stale_parts: ['Option positioning'],
  as_of_label: 'Read at 09:30, stale', as_of: '2026-11-17T09:30:04+05:30',
  not_this: "The market's day so far, not this contract. Not measured against outcomes yet.",
  parts: [
    {key: 'positioning', name: 'Option positioning', reading: 1, status: 'OK', reason: 'put-call ratio 0.9 leans down',
      read_label: 'read at 09:30', stale: true, refresh: 'at the fixed read times', facts: {votes: {pcr: -1, call_buildup: 1}}},
    {key: 'breadth', name: 'Breadth', reading: 2, status: 'OK', weight: 0.5, read_label: 'read at 10:15', stale: false,
      scope: 'whole F&O market (no member list for this index)',
      reason: 'whole F&O market (no member list for this index): 158 up, 59 down of 218'},
    {key: 'volatility', name: 'Volatility', reading: 0, status: 'OK', reason: 'India VIX 13.1', read_label: 'read at 10:39', stale: false},
  ],
  record: {point: '10:15', label: {text: 'Not measured yet: no stored session where the mood read Bullish at 10:15.'}, parts: {}}};

describe('T-3834: the market mood says when, about what, and what speaks against', () => {
  it('the chip is never louder than an idea: the plain tone whatever the word', () => {
    expect(moodLine(MIDCP).tone).toBe('info');
    expect(moodLine({...MIDCP, label: 'Strongly bearish', tone: 'dec'}).tone).toBe('info');
    expect(renderToStaticMarkup(<MoodBadge mood={MIDCP} />)).toContain('Market mood: Bullish · 4 of 5 parts');
  });

  it('says the read time and stale, never Live; each measure carries its own time', () => {
    const line = moodLine(MIDCP);
    expect(line.when).toBe('Read at 09:30, stale');
    expect(line.when).not.toMatch(/live/i);
    expect(moodLine({...MIDCP, as_of_label: 'Read at 09:30'}).when).toBe('Read at 09:30, stale');   // stale flag alone
    const rows = partRows(MIDCP);
    expect(rows[0].sentence).toContain('Read at 09:30, stale.');
    expect(rows[1].sentence).toContain('Read at 10:15.');
  });

  it('the Ideas mood card says what speaks against, whose breadth it read and what it is not', () => {
    const v = moodView(MIDCP);
    expect(v.against).toBe('Against: put-call ratio (in option positioning).');
    expect(v.scope).toBe('Breadth: whole F&O market (no member list for this index).');
    expect(v.notThis).toBe(MOOD_NOT_THIS);
    expect(v.stale).toBe(true);
    expect(v.chip.tone).toBe('mute');   // T-3828: the card's chip is muted
    for (const sentence of MOOD_NOT_THIS.split('. ')) expect(sentence.length).toBeLessThan(100);
  });

  it('the mood card draws those words under its head', async () => {
    const {MoodBody} = await import('../components/desk/DeskView.jsx');
    const html = renderToStaticMarkup(<MoodBody mood={MIDCP} symbol="MIDCPNIFTY" />);
    expect(html).toContain('Read at 09:30, stale.');
    expect(html).toContain("The market&#x27;s day so far, not this contract.");
    expect(html).toContain('Against: put-call ratio (in option positioning).');
    expect(html).toContain('Breadth: whole F&amp;O market (no member list for this index).');
  });

  it('an older answer without the served line still says what the mood is not; News › Insights says it too', () => {
    const old = {...MIDCP, not_this: undefined};
    expect(moodLine(old).notThis).toBe(MOOD_NOT_THIS);
    const card = insightsCards({indices: [MIDCP], stocks: [], extracted: []}).find(c => c.id === 'mood-MIDCPNIFTY');
    expect(card.foot).toContain('Read at 09:30, stale');
    expect(card.foot).toContain('not this contract');
  });
});
