// T-3964: the AI page's settings block listed 'Hide AI for a demo' twice (the live switch under Controls and its
// registry row under Jobs and machine), printed the switch value twice ('Off (AI shown) · Off (AI shown) - from the
// settings file'), showed 'the stated time limit for the AI 120' with no unit and 'not visible here (documented
// default: 30)'. Each setting once, the value once, values with units. SIMULATED registry rows; behaviour only.
import {describe, expect, it} from 'vitest';
import {buildControls} from '../lib/session-controls';
import {settingsGroups} from '../components/system/model';
import {splitAiSettings} from '../components/ai/ai-settings';

const ROWS = [
  {id: 'ops.ai_hidden', group: 'ops', label: 'Hide AI for a demo', value: false, display: 'no'},
  {id: 'rules.pullback_read_ai_limit_seconds', group: 'rules', label: 'Pullback read: the stated time limit for the AI', value: 120, display: '120', unit: 'seconds'},
  {id: 'ops.aiad_ask_messages_days', group: 'ops', label: 'Ask MarketMind history kept', value: null, display: 'not visible here (documented default: 30)', unit: 'days'},
];
const SWITCHES = {ai_hidden: {value: false}};

describe('AI settings rows', () => {
  const split = splitAiSettings(ROWS, buildControls({switches: SWITCHES})).ai;
  const groups = settingsGroups(split.rows, '', split.controls);
  const all = groups.flatMap((g) => g.rows);

  it('each setting once: the demo switch is the control, not a second registry row', () => {
    expect(all.filter((r) => r.label === 'Hide AI for a demo')).toHaveLength(1);
    expect(all.find((r) => r.label === 'Hide AI for a demo').control?.switchName).toBe('ai_hidden');
  });
  it('the switch value is said once (the select shows it)', () => {
    const sw = all.find((r) => r.label === 'Hide AI for a demo');
    expect(sw.text).not.toContain('Off (AI shown)');
    expect(sw.text).toContain('the standard setting');   // T-4314: no 'settings file' on screen
  });
  it('values carry their unit; an unread value says its default in words', () => {
    expect(all.find((r) => r.key === 'rules.pullback_read_ai_limit_seconds').text).toBe('120 seconds');
    const kept = all.find((r) => r.key === 'ops.aiad_ask_messages_days').text;
    expect(kept).toBe('30 days by default (the live value is not read here)');
    expect(kept).not.toMatch(/documented default|not visible here/);
  });
});
