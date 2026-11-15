// T-3640 (owner 15 Nov 2026 live check, Sunday, Kite logged out): System › Logs. Identical consecutive lines fold into
// one row with a count and their time span; known codes read in plain words (SESSION_INVALID -> "Kite login needed") with
// the raw text kept in the opened row. Fails on the old code: no foldRepeats / plainMessage, every repeat its own row,
// "status=SESSION_INVALID" on screen. SIMULATED lines, fixed times, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/logs', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
const {foldRepeats, plainMessage, repeatWords, rowFacts, rowText} = await import('../components/logs/logs-model.js');
const {LogList} = await import('../components/logs/LogsPage.jsx');

const NOW = Date.parse('2026-11-15T10:00:00+05:30');
const line = (id, at, over = {}) => ({id, at, service: 'market-data', level: 'INFO', event: 'application_log', message: 'Market data upstream', ...over});
// newest first, as the server sends them
const ROWS = [line('a', '2026-11-15T09:59:03+05:30'), line('b', '2026-11-15T09:59:02+05:30'), line('c', '2026-11-15T09:59:01+05:30'),
  line('d', '2026-11-15T09:58:00+05:30', {service: 'broker', level: 'WARNING', message: 'kite_margins status=SESSION_INVALID'}),
  line('e', '2026-11-15T09:57:00+05:30')];

describe('T-3640 logs: repeats folded, codes in plain words', () => {
  it('folds identical consecutive lines with a count and a time span; lines further apart stay apart', () => {
    const groups = foldRepeats(ROWS);
    expect(groups.map(g => [g.row.id, g.count])).toEqual([['a', 3], ['d', 1], ['e', 1]]);
    expect(repeatWords(groups[0], NOW)).toBe('×3 · 09:59:01-09:59:03');
    expect(repeatWords(groups[1], NOW)).toBe('');
  });

  it('the list draws one row per run, its count on the row', () => {
    const out = renderToStaticMarkup(<LogList rows={ROWS} now={NOW} testId="logs-lines" empty="none" />);
    expect((out.match(/data-testid="log-row"/g) || []).length).toBe(3);
    expect(out).toContain('data-count="3"');
    expect(out).toContain('×3 · 09:59:01-09:59:03');
  });

  it('known codes read in plain words; the raw text is in the opened row', () => {
    expect(rowText(ROWS[3])).toBe('Kite margins Kite login needed');
    expect(plainMessage('KITE_MARGINS_UNAVAILABLE')).toBe('Kite margins not available');
    expect(plainMessage('Http request: GET /kite/margins answered 503')).toBe('Kite margins read refused (Kite login needed)');
    expect(plainMessage('Sse subscriber disconnected')).toBe('A page left live updates');
    expect(rowFacts(ROWS[3]).facts).toContainEqual(['As logged', 'kite_margins status=SESSION_INVALID']);
    const out = renderToStaticMarkup(<LogList rows={[ROWS[3]]} now={NOW} testId="logs-lines" empty="none" />);
    const face = out.slice(0, out.indexOf('data-testid="log-row-detail"'));
    expect(face).not.toContain('SESSION_INVALID');
  });
});
