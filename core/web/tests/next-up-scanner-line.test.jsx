// Owner 12 Nov 2026: the scanner's shortlist is ONE compact line on the Desk ("Next up: X CE 2.1% from level · ..."),
// with the scanner's own count of scanned names and the age of the close it scanned. The server builds the text
// (core/ideas/desk_view.py scanner_line); the page adds the count and the age only. Fixed SIMULATED body, fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen} from '../components/desk/DeskView';
import {scannerLine, screenStrings} from '../components/desk/desk-view-model';

const NOW = Date.parse('2026-11-12T10:18:00+05:30');
const SCANNER = {text: 'Next up: TATASTEEL CE 2.1% from level · SBIN PE at level', scanned: 212, at: '2026-11-12T10:15:00+05:30'};
const BODY = {view: 'desk', version: 'v1', rows: [], parts: {}, day: null, kpis: [], scanner: SCANNER};
const page = body => render(<QueryClientProvider client={new QueryClient()}><DeskScreen now={NOW} body={body} /></QueryClientProvider>);

describe('the Desk Next up line', () => {
  it('is the served text, the scanned count and the age of the scanned close', () => {
    expect(scannerLine(BODY, NOW)).toBe('Next up: TATASTEEL CE 2.1% from level · SBIN PE at level · 212 scanned, 3 min ago');
    expect(screenStrings(BODY, NOW)).toContain(scannerLine(BODY, NOW));
  });

  it('draws one line, and nothing before the first scan', () => {
    expect(page(BODY)).toContain('data-testid="desk-scanner"');
    expect(page(BODY)).toContain('212 scanned, 3 min ago');
    expect(scannerLine({...BODY, scanner: null}, NOW)).toBeNull();
    expect(page({...BODY, scanner: null})).not.toContain('desk-scanner');
  });
});
