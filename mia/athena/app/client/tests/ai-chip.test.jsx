import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import AiChip, { AI_LABEL, AI_TOOLTIP } from '../components/ui/AiChip.jsx';
import DaySummary from '../components/DaySummary.jsx';
import NewsCard from '../components/NewsCard.jsx';

// User 8 Oct 2026: AI-written text carries a chip that says just "AI" (tooltip "AI-written — please verify."); computed
// values never do. SIMULATED fixtures only.
describe('AI chip', () => {
  it('says just AI, with the short tooltip, and is focusable', () => {
    const html = renderToStaticMarkup(<AiChip />);
    expect(AI_LABEL).toBe('AI');
    expect(AI_TOOLTIP).toBe('AI-written — please verify.');
    expect(html).toMatch(/>AI<\/span>$/);
    expect(html).toContain('title="AI-written — please verify."');
    expect(html).toContain('tabindex="0"');
    expect(html).not.toMatch(/qwen|claude|codex|model/i);
  });

  it('computed blocks do not carry it (Tracker day summary; news card built by rules, aiPreview model NOT_RUN)', () => {
    const day = { date: '2026-10-05', trades: 2, open_legs: 0, entries_today: 2, wins: 1, losses: 1, realised: 10, unrealised: 0, total: 10 };
    expect(renderToStaticMarkup(<DaySummary day={day} />)).not.toContain('data-ai-chip');
    const item = { id: 'n1', title: 'SIMULATED headline', signal: 'HOLD', confidence: 0.4,
      aiPreview: { model: 'NOT_RUN', keyTakeaways: ['Key drivers: rates'] } };
    expect(renderToStaticMarkup(<NewsCard item={item} />)).not.toContain('data-ai-chip');
  });
});
