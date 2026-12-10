import {describe, expect, it} from 'vitest';
import {pastCard, pullbackCard, readCard, loadedModel, plainTask, systemAiCards, systemAiKpis} from '../components/ai/ai-screens';
import {BOARD_AI_OFF, BOARD_AI_ON} from './e2e/support/ops-board-fixture';

// T-1403 (T-1394 section 6.9): System › AI and News › Knowledge KPIs and cards from the board's AI slice. SIMULATED.
const on = BOARD_AI_ON.ai as any, off = BOARD_AI_OFF.ai as any;
const byId = (list: {id: string}[]) => Object.fromEntries(list.map((k) => [k.id, k])) as Record<string, any>;

describe('System › AI', () => {
  // T-3623. Old code: the AI page had no pullback record. The AI's call and the verdict are each set against saying
  // 'fails' every time on the same reads; a worse AI is flagged, and the hallucination count is shown.
  it('the pullback read record: AI right N of M against fails every time, the verdict, and hallucinations', () => {
    const pullback = {versus_fails: {local: {n: 36, right: 17, fails_right: 19, unclear: 2}},
      verdict_record_line: "Verdict record: Numeric model right 20 of 30; saying 'fails' every time: 19 of 30, same day",
      record_line: "AI right 17 of 36; saying 'fails' every time: 19 of 36, same day", grounding: {answers: 40, hallucinations: 2, rate: 0.05}};
    const rows = pullbackCard({...on, pullback} as never).rows!;
    // UI refinement A1: the rate beside the simple guess; T-4295: below it is "not useful yet" (grey), never critical
    expect(rows[0]).toMatchObject({label: 'AI right', value: '47 % (17 of 36)'});
    expect(rows[0].tone).toBeUndefined();
    expect(rows[1]).toMatchObject({label: 'Always saying "fails"', value: '53 % (19 of 36)'});
    expect(rows[2].value).toContain('Numeric model right 20 of 30');
    expect(rows[3]).toMatchObject({label: 'Hallucinations', value: '2 of 40 · 5.0 %', tone: 'act'});
    expect(pullbackCard({...on} as never).rows![0].value).toBe('No record yet');
    expect(byId(systemAiCards(on)).pullback).toBeTruthy();
  });

  // T-3623. Old code: no prompt version or test-set score on the AI page. Each version's latest test-set run, the one in use
  // first; a version worse than saying 'fails' every time is flagged.
  it('the prompt versions: test-set calls against fails every time, Brier, hallucinations and p50/p90', () => {
    const prompts = [{version: 'v1', in_use: true, called: 70, right: 40, fails_right: 52, brier: 0.24, brier_base_rate: 0.2,
      hallucination_rate: 0.05, p50_seconds: 4.1, p90_seconds: 6.2, no_worse_than_base_rate: false, why: 'the version in use'},
    {version: 'v2', in_use: false, called: 0, why: 'it made no HOLDING or FAILING call'}];
    const rows = pullbackCard({...on, pullback: {prompts}} as never).rows!;
    expect(rows[3]).toMatchObject({label: 'Prompt v1 (in use)', value: 'test set: right 40 of 70 · "fails" every time 52 of 70', tone: 'act'});
    expect(rows[3].sentence).toBe('Brier 0.240 against 0.200 for the base rate · hallucinations 5.0 % · p50 4.1 s, p90 6.2 s · the version in use');
    expect(rows[4]).toMatchObject({label: 'Prompt v2', value: 'test set: no call made'});
    expect(pullbackCard({...on} as never).rows!).toHaveLength(3);
  });

  // T-3040 (live 6 Nov: Answer time 0.0 s and Errors 85% with no word why). Old code: "0.0" s; the count alone.
  it('a zero time says no answers measured; the error share names its main cause', () => {
    const failing = {...on, latency: {window_hours: 24, sample_size: 1766, p50_seconds: 0, p95_seconds: 0},
      errors: {requests: 2011, errors: 1713, error_rate: 0.8518},
      requests: {by_task: [{task: 'market/answer_question', count: 2765, by_status: {ok: 741, unavailable: 2024}, by_reason: {model_down: 1941, answer_too_long: 3}},
        {task: 'market/explain_decision', count: 319, by_status: {unavailable: 83}, by_reason: {model_down: 83}}]}};
    const v = byId(systemAiKpis(failing as never));
    expect(v.p50).toMatchObject({value: 'No answers', change: 'measured', reason: 'no answers measured in the last 24 h'});
    expect(v.p95).toMatchObject({value: 'No answers', change: 'measured'});
    expect(v.errors).toMatchObject({value: '85.2', change: 'model down', reason: '1,713 of 2,011 failed in 24 h. Main cause in the 7-day record: model not running.'});
    // a read that carries no reasons keeps the count; no cause is guessed
    const silent = byId(systemAiKpis({...failing, requests: {}} as never));
    expect(silent.errors.change).toBe('1,713 of 2,011');
    expect(silent.errors.reason).toBeUndefined();
  });
  // T-3040: requests made while the AI was off are said apart, never the main cause of a failure. Old code: ai_off_requests unread, model_off could be the cause.
  it('requests made while the AI was off are said apart from the failures', () => {
    const task = (by_reason: object) => ({requests: {by_task: [{task: 'market/answer_question', count: 900, by_status: {}, by_reason}]}});
    const both = byId(systemAiKpis({...on, errors: {requests: 40, errors: 2, error_rate: 0.05, ai_off_requests: 1500},
      ...task({model_off: 1500, answer_failed_checks: 2})} as never));
    expect(both.errors).toMatchObject({value: '5.0', reason: '2 of 40 failed in 24 h. Main cause in the 7-day record: answer failed checks. 1,500 more were asked while the AI was off.'});
    const offOnly = byId(systemAiKpis({...on, errors: {requests: 0, errors: 0, error_rate: null, ai_off_requests: 12}, ...task({model_off: 12})} as never));
    expect(offOnly.errors).toMatchObject({value: null, reason: '12 more were asked while the AI was off.'});
    const clean = byId(systemAiKpis({...on, errors: {requests: 40, errors: 0, error_rate: 0, ai_off_requests: 0}, ...task({})} as never));
    expect(clean.errors.reason).toBeUndefined();
  });
  // T-3578 (14 Nov app review: history read as current). Old code: 'AI', 'Answer time', ... 'GPU memory free', no period named.
  it('six KPIs, the ones of now first, each label naming its period, with values, units, ages and colour rules from real fields', () => {
    const k = systemAiKpis(on);
    expect(k.map((x) => x.label)).toEqual(['AI now', 'GPU memory free now', 'Answer time, 24 h', 'Slowest answers, 24 h', 'Errors, 24 h',
      'Checked answers, 7 days']);   // T-3814: the checker's pass share, never "with sources" (that is the library's count)
    expect(systemAiKpis(off).map((x) => x.label)).toEqual(k.map((x) => x.label));   // AI off: the same tiles, same order
    const v = byId(k);
    expect(v.ai).toMatchObject({value: 'Ready', change: 'qwen2.5 7b', state: 'ok', asOf: on.fetched_at});
    expect(v.p50).toMatchObject({value: '2.1', unit: 's'});
    expect(v.p95).toMatchObject({value: '6.4', numeric: 6.4});
    expect(v.errors).toMatchObject({value: '2.1', unit: '%', change: '2 of 96'});
    expect(v.pass).toMatchObject({value: '88', unit: '%'});
    expect(v.gpu).toMatchObject({value: '4.5', unit: 'GB', change: 'of 12.0 GB'});
    for (const x of k) expect(String(x.change ?? '').length, `${x.id} change`).toBeLessThanOrEqual(12);
    for (const x of k) expect(String(x.value).length, x.id).toBeLessThanOrEqual(10);   // KPI text budget
  });
  it('AI off: the AI KPI says Off (on demand), every other KPI says why, cards say what still works', () => {
    const k = byId(systemAiKpis(off));
    expect(k.ai).toMatchObject({value: 'Off', change: 'on demand'});
    for (const id of ['p50', 'p95', 'errors', 'pass', 'gpu']) expect(k[id]).toMatchObject({value: null, reason: off.message});
    const cards = systemAiCards(off);
    expect(cards.map((c) => c.id)).toEqual(['off', 'tasks']);
    expect(cards[1]).toMatchObject({state: 'na', reason: off.message});
  });
  it('T-1329: neither the activity report nor the model check answered: the AI KPI says why, never Off', () => {
    const k = byId(systemAiKpis(off, {state: 'unavailable', detail: 'ReadTimeout: SIMULATED'}));
    expect(k.ai).toMatchObject({value: null, reason: 'the AI status check did not answer'});
    expect(k.ai.value).not.toBe('Off');
  });
  it('board not read yet: no number is invented', () => {
    expect(systemAiKpis(undefined).every((k) => k.value === null && k.loading === true)).toBe(true);
  });
  it('cards: now (model and GPU, queue), the past record, what it did, checked answers, jobs, where each task runs', () => {
    const c = byId(systemAiCards(on));
    expect(Object.keys(c)).toEqual(['model', 'queue', 'past', 'tasks', 'library', 'read', 'sources', 'pullback', 'checked', 'jobs', 'admission']);
    expect(c.model.rows[0]).toMatchObject({label: 'Model', value: 'Loaded · Qwen 2.5 (7B)'});   // UI refinement A3: one status
    // T-2142: from AIAD's own 7-day request record, never the server's in-memory usage (empty after a restart)
    expect(c.tasks.rows).toEqual([{label: 'Idea answers and explanations', value: '41 calls · 2 failed'},
      {label: 'Reading ideas evidence into the library', value: '12 calls · 0 failed'}]);
    expect(c.tasks.footer).toBe("Last 7 days · AI's own record");
    expect(systemAiCards({...on, helped: {state: 'OK', by_task: [{task: 'x', calls: 9, ok: 9, failed: 0}]}, requests: {}}).find((x) => x.id === 'tasks')!.rows)
      .toEqual([]);
    expect(plainTask('market-explain-decision')).toBe('Explaining an idea');
    expect(loadedModel(on)).toBe('qwen2.5:7b-instruct');
    expect(loadedModel(off)).toBe(null);
  });
  it('T-2177: each task row says why its failed calls got no answer, in plain words, most common first', () => {
    const requests = {window_days: 7, by_task: [
      {task: 'market/explain_decision', count: 100, by_status: {ok: 72, unavailable: 28},
        by_reason: {answer_failed_checks: 8, answer_withheld: 17, model_busy: 1, answer_too_long: 1, model_timeout: 1}},
      {task: 'market/answer_question', count: 1111, by_status: {ok: 1097, unavailable: 14}, by_reason: {model_busy: 14}},
      {task: 'knowledge/intake', count: 690, by_status: {ok: 690}, by_reason: {}},
      {task: 'text/generate', count: 5, by_status: {ok: 4, error: 1}}]};     // an older ai without by_reason
    const rows = byId(systemAiCards({...on, requests})).tasks.rows;
    // T-2532: the row's value is the short count; the reasons are its sentence (tooltip and drawer)
    // T-3578: withheld (the output rules stopped the wording) is counted apart from errors where the record gives reasons
    expect(rows).toEqual([
      {label: 'Explaining a decision', value: '100 calls · 17 withheld · 11 errors',
        sentence: 'Explaining a decision: 100 calls, 72 answered — 17 answer withheld (it used trade words), 8 answer failed checks, 1 machine too busy for the model, 2 other.'},
      {label: 'Idea answers and explanations', value: '1,111 calls · 0 withheld · 14 errors',
        sentence: 'Idea answers and explanations: 1,111 calls, 1,097 answered — 14 machine too busy for the model.'},
      {label: 'Reading ideas evidence into the library', value: '690 calls · 0 failed'},
      {label: 'Writing text', value: '5 calls · 1 failed'}]);
    for (const r of rows) expect(`${r.value} ${r.sentence || ''}`).not.toMatch(/\b[a-z]+_[a-z_]+\b/);   // no internal reason code
  });
  // T-3578 (14 Nov app review). Old code: no Now / Past split (the model card had no runtime or last check), withheld
  // answers were "failed" like timeouts, and no card held the past figures apart from the state now.
  it('T-3578: now (runtime, model, GPU, last check) stands apart from the past 24 h / 7 days record', () => {
    const c = byId(systemAiCards(on));
    expect(c.model.title).toMatch(/^Now/);
    const now = Object.fromEntries(c.model.rows.map((r: any) => [r.label, r.value]));
    expect(now.Model).toBe('Loaded · Qwen 2.5 (7B)');   // UI refinement A3
    expect(now['Last check']).toMatch(/IST$/);
    expect(c.model.rows.map((r: any) => r.label)).not.toEqual(expect.arrayContaining(['Calls, 24 h', 'Errors, 24 h']));
    expect(c.past.title).toBe('Past 24 h and 7 days');
    const past = Object.fromEntries(c.past.rows.map((r: any) => [r.label, r.value]));
    // UI refinement A4: errors and answer time, 24 h, are the KPI tiles; the Calls row's sentence keeps them
    expect(past).toMatchObject({'Calls, 24 h': '96', 'Calls, 7 days': '53'});
    expect(past['Checked answers, 7 days']).toMatch(/^88 %/);
    expect(past['Errors, 24 h']).toBeUndefined();
    expect(c.past.rows.find((r: any) => r.label === 'Calls, 24 h').sentence).toMatch(/Errors in the last 24 h: 2 \(2\.1 %\); typical answer 2\.1 s/);
    // the fixture's record has no reasons: it cannot split withheld from errors, and says so
    expect(past['No answer, 7 days']).toBe('2');
    expect(c.past.rows.find((r: any) => r.label === 'No answer, 7 days').sentence).toMatch(/does not say which were withheld/);
  });
  it('T-3578: withheld answers are counted apart from errors (timeouts, unavailable) when the record gives reasons', () => {
    const requests = {window_days: 7, by_task: [
      {task: 'market/explain_decision', count: 100, by_status: {ok: 72, unavailable: 28}, by_reason: {answer_withheld: 17, model_timeout: 6, model_down: 5}},
      {task: 'market/answer_question', count: 50, by_status: {ok: 48, error: 2}, by_reason: {service_error: 2}}]};
    const rows = pastCard({...on, requests} as never).rows!;
    const by = Object.fromEntries(rows.map((r) => [r.label, r]));
    expect(by['Withheld, 7 days'].value).toBe('17');
    expect(by['Errors, 7 days'].value).toBe('13');
    expect(by['Withheld, 7 days'].sentence).toMatch(/Not errors/);
    expect(by['No answer, 7 days']).toBeUndefined();
    expect(by['Errors, 24 h']).toBeUndefined();   // UI refinement A4: the KPI strip's
  });
  it('T-2143: the knowledge index card shows documents, the newest document, the last refresh and the engine, with dates', () => {
    const c = byId(systemAiCards(on));
    const rows = Object.fromEntries(c.library.rows.map((r: any) => [r.label, r.value]));
    expect(rows.Documents).toBe('1,840 · 9,120 passages');
    expect(rows['Newest document']).toBe('22 Oct, 10:50 IST');
    expect(rows['Last index refresh']).toBe('21 Oct, 16:35 IST');   // a day old reads as a date, never as "16:35"
    // T-2532: the engine's technical name is off the card face: a row whose sentence (drawer) names it
    expect(c.library.footer).toBeUndefined();
    expect(c.library.rows.find((r: any) => r.label === 'Search engine')).toMatchObject({value: 'How it searches', sentence: expect.stringMatching(/^Search engine: FTS5 BM25/)});
    const never = byId(systemAiCards({...on, knowledge: {...on.knowledge, index: {last_refresh_status: 'NO_RUNS'}}}));
    expect(never.library.rows.find((r: any) => r.label === 'Last index refresh')).toMatchObject({value: 'Not yet',
      sentence: expect.stringMatching(/^Not refreshed yet: the index refresh runs after the close/)});
  });
  it('T-2143: answers and their sources: how many Idea answers used the library and what the newest ones read', () => {
    const c = byId(systemAiCards(on));
    // T-3814: asked, answered and used the library said apart, and the checker's share named as another count
    expect(c.sources.rows[0]).toMatchObject({label: 'Idea answers, 7 days', value: '12 · 5 used the library (42%)'});
    expect(c.sources.rows[0].sentence).toMatch(/41 asked, 12 answered .*5 of the 12 answers used the library \(42%\)\. Checked answers is another count/);
    // UI refinement A8: one row per answer, its sources in its sentence
    expect(c.sources.rows[1]).toMatchObject({value: '1 source', sentence: expect.stringContaining('SIMULATED Ltd wins order, 21 Oct (News)')});
    expect(byId(systemAiCards({...on, retrieval: null})).sources).toMatchObject({state: 'na', reason: 'the AI service sent no retrieval summary'});
  });
  it('T-2142: an AI job run on an earlier day shows its date, and a job that never ran says so', () => {
    const jobs = byId(systemAiCards({...on, jobs: [{name: 'Decision evidence intake', status: 'OK', last_run_at: '2026-10-20T05:28:00Z'},
      {name: 'Daily reference comparison', status: 'NOT_SCHEDULED', last_run_at: null}]})).jobs.rows;
    expect(jobs.map((j: any) => j.label)).toEqual(['Decision evidence intake · on demand', 'Daily reference comparison · on demand']);
    expect(jobs[0].value).toMatch(/^ok · 20 Oct, 10:58 IST$/i);
    expect(jobs[1].value).toMatch(/^not scheduled · never run$/i);   // T-2532: the status in words, never its code
  });
  // T-2868 (live 5 Nov: no cadence words on the AI jobs). Old code: the row ended at the last run.
  it('T-2868: each AI job says how often it runs, from the published interval', () => {
    const jobs = byId(systemAiCards({...on, jobs: [{name: 'Market news collection', status: 'OK', last_run_at: '2026-10-20T05:28:00Z', interval_seconds: 120},
      {name: 'Index', status: 'OK', last_run_at: null, interval_seconds: 21600}, {name: 'Once', status: 'OK', interval_seconds: null}]})).jobs.rows;
    expect(jobs.map((j: any) => j.label.split(' · ').pop())).toEqual(['every 2 min', 'every 6 h', 'on demand']);
    expect(jobs[2].sentence).toMatch(/no fixed interval: it runs when it is started\.$/);
    expect(jobs[0].sentence).toMatch(/runs every 2 min\.$/);
  });
});

describe('T-2448: the library figures moved from News › Knowledge to System › AI', () => {
  it('System › AI carries "What it has read" and the library; AI off says why', () => {
    expect(byId(systemAiCards(on)).read.rows.length).toBeGreaterThan(0);
    expect(byId(systemAiCards(on)).library.rows.map((r: any) => r.label)).toContain('Documents');
    expect(readCard(off)).toMatchObject({state: 'na'});
  });
});
