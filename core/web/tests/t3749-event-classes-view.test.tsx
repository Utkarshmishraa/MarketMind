// T-3749 (slice): News › Insights › "What past filings did". ai's view in its shape (SIMULATED figures); the words are
// checked, not the layout. Fails on the old code: no such module or card.
// @vitest-environment node
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import {EVENT_CLASS_LABEL, eventClassNote, eventClassState, kindRows, type EventClassBody} from '../components/ai/news/event-classes-view';
import {filingKindsCard} from '../components/mood/InsightsView';

const stat = (n: number, mean: number | null, placebo: number | null, verdict: string) => ({
  n, mean, median: mean, hit_rate: null, up_share: 0.5, verdict, placebo: {n: placebo === null ? 0 : n, mean: placebo, median: placebo, hit_rate: null}});
const BODY: EventClassBody = {
  store_status: 'OK', status: 'OK', window_days: 90, min_sample: 30, filings: 71, reasons: [],
  by_kind: [
    {kind: 'RESULTS', words: 'Results', filings: 40, newest_at: '2026-11-19T09:00:00+00:00', next_1: stat(34, 0.0123, 0.0004, 'ABOVE_PLACEBO'), next_3: stat(33, 0.02, null, 'ABOVE_PLACEBO')},
    {kind: 'ORDER_WIN', words: 'Order win', filings: 3, newest_at: null, next_1: stat(2, -0.01, null, 'TOO_FEW'), next_3: stat(0, null, null, 'TOO_FEW')},
  ],
};

describe('the filing kinds in plain words', () => {
  it('one row per kind with its sample, the move against the market and the verdict', () => {
    const [results, order] = kindRows(BODY);
    expect(results).toMatchObject({words: 'Results', filings: 40, scored: 34, verdict: 'Higher than random days', tone: 'up'});
    expect(results.next1).toContain('1.23%');
    expect(order).toMatchObject({scored: 2, verdict: 'Too few to judge', next3: 'not scored yet', random: 'none'});
    expect(JSON.stringify(kindRows(BODY).map(({kind, ...shown}) => shown))).not.toMatch(/ABOVE_PLACEBO|TOO_FEW|RESULTS|ORDER_WIN/);   // no code on screen
  });
  it('says why there is nothing to show', () => {
    expect(eventClassState(null)).toMatchObject({id: 'unavailable'});
    expect(eventClassState({store_status: 'UNAVAILABLE', reason: 'AI is off: start it on System'}).text).toContain('AI is off');
    expect(eventClassState({status: 'EMPTY'}).id).toBe('empty');
    expect(eventClassState(BODY).id).toBe('ok');
  });
  it('the note names the sample rule and says it is measured, not a forecast', () => {
    const note = eventClassNote(BODY);
    expect(note).toContain('from 30 scored filings');
    expect(note).toContain(EVENT_CLASS_LABEL);
  });
});

describe('the Insights card', () => {
  it('shows the rows, and is "na" with the reason while nothing can be shown', () => {
    const card = filingKindsCard({isLoading: false, data: BODY});
    expect(card).toMatchObject({id: 'filing-kinds', title: 'What past filings did'});
    expect(card.state).toBeUndefined();
    const html = renderToStaticMarkup(card.body);
    expect(html).toContain('Results') ;
    expect(html).toContain('40 filings, 34 scored');
    expect(html).toContain('Higher than random days');
    const down = filingKindsCard({isLoading: false, data: {store_status: 'UNAVAILABLE', reason: 'the AI service did not answer'}});
    expect(down).toMatchObject({state: 'na'});
    expect(down.reason).toContain('did not answer');
    expect(filingKindsCard({isLoading: true, data: undefined}).reason).toBe('Reading the filings…');
  });
});
