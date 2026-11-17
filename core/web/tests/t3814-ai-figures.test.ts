// T-3814 (owner 17 Nov 2026: "verify content on ui ... data seems incorrect"): the AI page's figures agree or say why
// they differ. Live 17 Nov 08:29: "Answers with sources, 7 days 75 %" (the answer checker's 360 of 480) beside "Idea
// answers 208 · 144 with sources" (69 %) and "253 calls · 45 withheld"; "Loaded" while only the library's search model
// was in memory; "Library searches 1 calls"; "News briefing —"; "53,669 chunks" under "passages". Fails on the old code.
// The fixture is the live ops-board AI slice's shape and counts (17 Nov), SIMULATED otherwise; no clock.
import {describe, expect, it} from 'vitest';
import {loadedModel, modelStatus, pastCard, readCard, sourcesCard, systemAiCards, systemAiKpis} from '../components/ai/ai-screens';

const AI = {state: 'OK', fetched_at: '2026-11-17T02:59:00Z',
  runtime: {state: 'READY', runtime_reachable: true, text_ready: true, loaded: ['nomic-embed-text:latest'],
    gpus: [{name: 'NVIDIA GeForce RTX 5070 Ti Laptop GPU', vram_total: 12820938752, vram_free: 10475274240, utilization_percent: 12}]},
  usefulness: {validation: {window_days: 7, judged: 480, passed: 360, pass_rate: 0.75, by_task: [
    {task: 'news_briefing', runs: 544, validated_pass: 0, validated_fail: 0, pass_rate: null},
    {task: 'text-generation', runs: 480, validated_pass: 360, validated_fail: 120, pass_rate: 0.75}]}},
  retrieval: {window_days: 7, answers: 208, with_sources: 144, latest: []},
  requests: {window_days: 7, by_task: [
    {task: 'market/answer_question', count: 253, by_status: {unavailable: 45, ok: 208}, by_reason: {answer_withheld: 45}},
    {task: 'knowledge/search', count: 1, by_status: {ok: 1}, by_reason: {}}]},
  errors: {requests: 352, errors: 15, error_rate: 0.0426},
  knowledge: {documents: 45241, chunks: 53669, source_types: [{sourceType: 'news', count: 26743}]},
} as never;

describe('the answer figures agree or say which answers each counts', () => {
  it('the checker\'s share is "Checked answers" with its counts, never "with sources"', () => {
    const pass = systemAiKpis(AI).find((k) => k.id === 'pass')!;
    expect(pass).toMatchObject({label: 'Checked answers, 7 days', value: '75', change: '360 of 480'});
    expect(pass.help).toMatch(/Not the share that used the library/);
    expect(pastCard(AI).rows!.find((r) => r.label === 'Checked answers, 7 days')!.value).toBe('75 % (360 of 480)');
  });
  it('idea answers: asked, answered, and how many of those used the library', () => {
    const row = sourcesCard(AI).rows![0];
    expect(row.value).toBe('208 · 144 used the library (69%)');
    expect(row.sentence).toMatch(/253 asked, 208 answered/);
  });
  it('a task the checker never checks says so; one call is "1 call"; passages is the one word', () => {
    const cards = Object.fromEntries(systemAiCards(AI).map((c) => [c.id, c]));
    expect(cards.checked.rows!.map((r) => r.value)).toEqual(['not checked · 544 runs', '75% pass (360 of 480)']);
    expect(cards.tasks.rows!.find((r) => /search/i.test(r.label))!.value).toBe('1 call · 0 failed');
    expect(readCard(AI).footer).toBe('53,669 passages');
  });
});

describe('the model now', () => {
  it('the library\'s search model is not "the model loaded"', () => {
    expect(loadedModel(AI)).toBeNull();
    expect(modelStatus('READY', ['nomic-embed-text:latest'])).toBe('Ready · loads on first question');
    expect(systemAiKpis(AI).find((k) => k.id === 'ai')).toMatchObject({value: 'Ready', change: 'on need'});
    const model = Object.fromEntries(systemAiCards(AI).find((c) => c.id === 'model')!.rows!.map((r) => [r.label, r]));
    expect(model.Model.sentence).toMatch(/search model; it writes no answer/);
    expect(model['GPU in use now']).toMatchObject({value: '12 %'});
    expect(model['GPU in use now'].sentence).toMatch(/^RTX 5070 Ti Laptop GPU: 12 % in use/);
  });
});
