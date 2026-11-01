// @vitest-environment node
// T-1082 (owner 1 Nov 2026): one owner-only switch (the ideas service's runtime switch `ai_hidden`, default off) hides
// every AI element of the trader's pages for a client demo: the Desk's AI note card, the Dashboard research drawer's AI
// answer and AI library link, the News AI summaries (with their chip and label), and the AI links in the menu. Off, every
// page is as before. Fails on the old code: lib/ai-visibility.js, the switch row and the hiding did not exist.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams(''), useRouter: () => ({push() {}, replace() {}}), usePathname: () => '/'}));

const {aiHiddenFrom, withoutAiSummaries, AI_HIDDEN_SWITCH} = await import('../lib/ai-visibility.js');
const switches = value => ({switches: {[AI_HIDDEN_SWITCH]: {value, default: false, source: 'core/config/ideas.yaml'}}});

describe('T-1082 hide AI for a demo', () => {
  it('reads only the owner\'s value: on hides, off, unread or a failed read shows AI as usual', () => {
    expect(aiHiddenFrom(switches(true))).toBe(true);
    expect(aiHiddenFrom(switches(false))).toBe(false);
    expect(aiHiddenFrom(undefined)).toBe(false);
    expect(aiHiddenFrom({switches: {}})).toBe(false);
  });

  it('is an owner switch on Every setting, default off, on / off only', async () => {
    const {SWITCH_CONTROLS, switchBody, buildControls} = await import('../lib/session-controls.js');
    expect(SWITCH_CONTROLS.map(s => s.name)).toContain('ai_hidden');
    expect(switchBody('ai_hidden', 'on')).toEqual({value: true, source: 'web'});
    expect(() => switchBody('ai_hidden', 'maybe')).toThrow();
    const row = buildControls({switches: switches(false).switches}).find(r => r.switchName === 'ai_hidden');
    expect(row).toMatchObject({name: 'Hide AI for a demo', selected: 'off', writable: true, state: 'off'});
  });

  it('the Desk draws no AI note card while hidden, and draws it otherwise', async () => {
    const {caseCards} = await import('../components/desk/deskCards');
    const row = {key: 'fixture', kind: 'ended', alerts: [], src: {}, test: true};
    const base = {T: null, steps: [], test: true, isAcked: () => false, aiCore: null};
    expect(caseCards(row, base).some(c => c.id === 'ai')).toBe(true);
    expect(caseCards(row, {...base, aiHidden: true}).some(c => c.id === 'ai')).toBe(false);
  });

  it('the Dashboard research drawer drops a model\'s answer and the AI library link; fixed rule text stays', async () => {
    const {DrawerBody} = await import('../components/dashboard/ResearchDrawer.jsx');
    const model = {answer: 'A model wrote this.', answer_source: 'model', model: 'qwen3:8b', local: true, results: []};
    const shown = renderToStaticMarkup(<DrawerBody symbol="INFY" item={null} now={Date.now()} research={model} error="" />);
    expect(shown).toContain('A model wrote this.');
    expect(shown).toContain('AI library');
    const hidden = renderToStaticMarkup(<DrawerBody symbol="INFY" item={null} now={Date.now()} research={model} error="" aiHidden />);
    expect(hidden).not.toContain('A model wrote this.');
    expect(hidden).not.toMatch(/data-ai-label|AI library/);
    const rule = {answer: 'Fixed words.', answer_source: 'rule_text', results: []};
    expect(renderToStaticMarkup(<DrawerBody symbol="INFY" item={null} now={Date.now()} research={rule} error="" aiHidden />)).toContain('Fixed words.');
  });

  it('News keeps every story but none carries its AI summary', () => {
    const feed = {stories: [{id: 'a', title: 'x', ai: {text: 'summary', model: 'qwen3:8b'}}, {id: 'b', title: 'y', ai: null}], matching: 2};
    const out = withoutAiSummaries(feed);
    expect(out.stories.map(s => s.id)).toEqual(['a', 'b']);
    expect(out.stories.every(s => s.ai === null)).toBe(true);
    expect(out.matching).toBe(2);
  });

  it('the menu has no AI link while hidden: the tester\'s AI page and the System › AI tab', async () => {
    const {pagesFor, pageTabs} = await import('../components/shell/nav.js');
    expect(pagesFor('tester').some(p => p.id === 'ai')).toBe(true);
    expect(pagesFor('tester', true).some(p => p.id === 'ai')).toBe(false);
    expect(pageTabs('/system', '', true).some(t => t.href === '/system?tab=ai')).toBe(true);
    expect(pageTabs('/system', '', true, true).some(t => t.href === '/system?tab=ai')).toBe(false);
  });
});
