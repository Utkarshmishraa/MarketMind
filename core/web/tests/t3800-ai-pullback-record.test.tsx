// T-3800 (owner 17 Nov 2026: the AI page's "Pullback read record" read as run-together text, "AI right44 % (82 of 187)",
// "VerdictVerdict record: ..."): the record is a card of figures. Each read (the AI, each verdict source) shows its share
// right with the count apart, the always-"fails" share on the same reads beside it and a word saying which is better; the
// hallucinations are one labelled figure; the prompt versions a small table; the level is act now while the AI read is
// worse than always saying "fails". Old code: label and value glance rows only, no comparison word. SIMULATED counts.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {pullbackCard} from '../components/ai/ai-screens';
import PullbackRecord from '../components/ai/PullbackRecord';
import {aiCardUrgency} from '../components/ai/AiPage';

const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

const PULLBACK = {versus_fails: {local: {n: 187, right: 82, fails_right: 159, unclear: 3}},
  verdict: {base_rate: {n: 46, right: 46, fails_right: 46}},
  record_line: "AI right 82 of 187; saying 'fails' every time: 159 of 187, same day",
  verdict_record_line: "Verdict record: Base rate right 46 of 46; saying 'fails' every time: 46 of 46, same day",
  hallucination_line: 'Hallucinations: 11 of 202 AI answers stated a figure or fact not in the evidence',
  grounding: {answers: 202, hallucinations: 11, rate: 0.0545},
  prompts: [{version: 'v1', in_use: true, called: 150, right: 98, fails_right: 96, brier: 0.24, brier_base_rate: 0.2, no_worse_than_base_rate: false, why: 'Brier above the base rate'},
    {version: 'v2', in_use: false, called: 0}]};

describe('T-3800 the pullback read record card', () => {
  it('the AI read beside always saying "fails": 44 % against 85 % is worse, said in a word, and the record is "not useful yet", grey, not act now (T-4295)', () => {
    const card = pullbackCard({pullback: PULLBACK} as never);
    const r = card.record!;
    expect(r.lines[0]).toMatchObject({label: 'AI read', pct: 44, right: 82, n: 187, failsPct: 85, fails: 159, versus: 'worse'});
    expect(r.lines[1]).toMatchObject({label: 'Verdict · base rate', pct: 100, failsPct: 100, versus: 'same'});
    expect(r).toMatchObject({level: 'info', notUseful: true, levelWords: 'Worse than always saying "fails"'});
    expect(r.levelWhy).toContain('right 44 % of the time');
    expect(r.levelWhy).toContain('right 85 %');
    expect(r.hallucinations).toEqual({count: 11, answers: 202, pct: 5.5});
    expect(r.prompts[0]).toMatchObject({version: 'v1', inUse: true, called: 150, right: 98, fails: 96, flagged: true});
    expect(aiCardUrgency(card)).toBe('watch');   // the wrong-figure row, not the record, asks for a look
  });

  it('draws labelled figures: share and count apart, the comparison word, the prompts as a table; nothing runs together', () => {
    const html = renderToStaticMarkup(<PullbackRecord record={pullbackCard({pullback: PULLBACK} as never).record!} />);
    const words = text(html);
    expect(words).toMatch(/Not useful yet Worse than always saying "fails"/);
    expect(words).toMatch(/Read Right Always "fails" Against it/);
    expect(words).toMatch(/AI read 44 % 82 of 187 85 % 159 of 187 Worse/);
    expect(words).toMatch(/Verdict · base rate 100 % 46 of 46 100 % 46 of 46 Same/);
    expect(words).toMatch(/Wrong figure or fact 5\.5 % · 11 of 202 answers/);
    expect(words).toMatch(/v1 in use 65 % 98 of 150 64 % 96 of 150 0\.240 \(0\.200\) Worse/);
    expect(words).toMatch(/v2 no call made/);
    expect(html).not.toMatch(/AI right44|VerdictVerdict/);
    expect((html.match(/data-ui="data-table"/g) || []).length).toBe(2);
    expect(html).toContain('Verdict record: Base rate right 46 of 46');   // the service's full lines stay one hover away
  });

  it('a better AI read is info; no record says so', () => {
    const better = pullbackCard({pullback: {versus_fails: {local: {n: 10, right: 8, fails_right: 4}}, grounding: {answers: 5, hallucinations: 0, rate: 0}}} as never).record!;
    expect(better).toMatchObject({level: 'info', levelWords: 'Beats always saying "fails"'});
    expect(better.lines[0].versus).toBe('better');
    const none = pullbackCard({pullback: {}} as never).record!;
    expect(none).toMatchObject({level: 'info', levelWords: 'No record yet', lines: [], hallucinations: null});
    expect(text(renderToStaticMarkup(<PullbackRecord record={none} />))).toMatch(/No scored read yet.*No AI answer yet/);
  });
});
