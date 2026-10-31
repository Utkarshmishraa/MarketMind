import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import AiLabel, { aiLabelText, NOT_ADVICE } from '../components/ui/AiLabel.jsx';
import DaySummary from '../components/DaySummary.jsx';

// T-1403 (T-1394 section 6.9): every AI answer carries its provider and "not advice"; AI off is said plainly; computed
// values never carry the label. SIMULATED values only.
describe('AiLabel', () => {
  it('names the model and where it runs, and says not advice', () => {
    expect(aiLabelText({model: 'qwen3:8b', local: true})).toBe('AI · qwen3:8b · local');
    expect(aiLabelText({model: 'claude', provider: 'Claude CLI'})).toBe('AI · claude · Claude CLI');
    expect(aiLabelText({})).toBe('AI');   // never invents a provider
    const html = renderToStaticMarkup(<AiLabel model="qwen3:8b" local />);
    expect(html).toContain('AI · qwen3:8b · local · not advice');
    expect(html).toContain('data-ai-label="on"');
    expect(html).toContain('never approves, sizes or places a trade');
    expect(NOT_ADVICE).toBe('not advice');
  });
  it('says AI is off plainly', () => {
    const html = renderToStaticMarkup(<AiLabel off reason="AIAD is not running" />);
    expect(html).toContain('AI is off (on demand)');
    expect(html).toContain('data-ai-label="off"');
  });
  it('computed blocks do not carry it (Tracker day summary)', () => {
    const day = { date: '2026-10-05', trades: 2, open_legs: 0, entries_today: 2, wins: 1, losses: 1, realised: 10, unrealised: 0, total: 10 };
    expect(renderToStaticMarkup(<DaySummary day={day} />)).not.toContain('data-ai-label');
  });
});
