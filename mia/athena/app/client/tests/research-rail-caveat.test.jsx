import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import ResearchRail from '../components/dashboard/ResearchRail.jsx';

// A-11: the full "TRIGGERED <date> · DO NOT CHASE" caveat must be reachable on hover/focus and by assistive tech,
// never only as the clipped row text. SIMULATED fixture.
const hover = { bind: () => ({}), hide: () => {} };
const ideas = { error: '', data: { as_of: '2026-10-05', buy: [{ symbol: 'DEMOCO', status: 'TRIGGERED', triggered_at: '2026-10-05T08:00:00Z', entry: 100, stop: 95, targets: [110] }], sell: [] } };

describe('research rail caveat', () => {
  const html = renderToStaticMarkup(<ResearchRail ideas={ideas} hover={hover} onScan={() => {}} scanning={false} />);
  it('exposes the whole caveat as title and accessible description', () => {
    expect(html).toContain('title="TRIGGERED 5 Oct 13:30 IST · DO NOT CHASE"');
    expect(html).toContain('aria-description="TRIGGERED 5 Oct 13:30 IST · DO NOT CHASE"');
  });
  it('does not clip the caveat to one line', () => {
    const css = require('node:fs').readFileSync(new URL('../components/dashboard/Dashboard.module.css', import.meta.url), 'utf8');
    const rule = css.split('\n').find(l => l.startsWith('.setupState {'));
    expect(rule).toContain('-webkit-line-clamp: 2');
    expect(rule).not.toContain('nowrap');
  });
});
