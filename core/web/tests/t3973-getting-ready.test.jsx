// T-3973 (17 Nov channel study: a watchlist heads-up about 6 minutes before each idea): the scanner's nearest names were one
// dim 'Next up' line. They are now a quiet 'Getting ready' part: each name, its side in plain words, the distance to its
// level and what has to happen (the server's words, ideas/desk_view.py scanner_line.ready), no sound, never an alert.
// An older server with no `ready` keeps the one line. Fails on the old code: no such part. SIMULATED body, fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {DeskScreen} from '../components/desk/DeskView';
import {gettingReady} from '../components/desk/getting-ready';

const NOW = Date.parse('2026-11-12T10:18:00+05:30');
const SCANNER = {text: 'Next up: INFY CE 0.8% from level · SBIN PE at level', scanned: 212, at: '2026-11-12T10:15:00+05:30',
  ready: [{symbol: 'INFY', side: 'Up', distance_pct: 0.8, level: '1,500.50', needs: "a 5-minute close above 1,500.50 (the evening list's level)"},
    {symbol: 'SBIN', side: 'Down', distance_pct: 0, level: '812.00', needs: "a 5-minute close below 812.00 (the previous day's low)"}]};
const BODY = {view: 'desk', version: 'v1', rows: [], parts: {}, day: null, kpis: [], scanner: SCANNER};
const page = body => render(<QueryClientProvider client={new QueryClient()}><DeskScreen now={NOW} body={body} /></QueryClientProvider>);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');

describe('T-3973: the Getting ready part of Ideas', () => {
  it('names each close name with its side, distance and what has to happen, and says there is no sound', () => {
    const ready = gettingReady(BODY, NOW);
    expect(ready.rows.map(r => `${r.name} ${r.side} ${r.distance}`)).toEqual(['INFY Up 0.8 % from its level', 'SBIN Down at its level']);
    const drawn = text(page(BODY));
    expect(drawn).toContain('Getting ready · No sound: a name near its level, not an alert. 212 scanned, 3 min ago');
    expect(drawn).toContain("INFY · Up · 0.8 % from its level · needs a 5-minute close above 1,500.50 (the evening list's level)");
    expect(drawn).toContain("SBIN · Down · at its level · needs a 5-minute close below 812.00 (the previous day's low)");
    expect(page(BODY)).toContain('data-testid="desk-getting-ready"');
    expect(page(BODY)).not.toContain('data-testid="desk-scanner"');   // the part replaces the one line
  });
  it('says no side as an option code and no ticket number', () => {
    const drawn = text(page(BODY));
    expect(drawn).not.toMatch(/\b(CE|PE)\b[^.]*needs/);
    expect(drawn).not.toMatch(/\bT-\d{3,}/);
  });
  it('an older server (no ready list) or nothing near a level keeps the one Next up line', () => {
    const {ready, ...old} = SCANNER;
    expect(gettingReady({...BODY, scanner: old}, NOW)).toBeNull();
    expect(page({...BODY, scanner: old})).toContain('data-testid="desk-scanner"');
    expect(gettingReady({...BODY, scanner: {...SCANNER, ready: []}}, NOW)).toBeNull();
    expect(gettingReady({...BODY, scanner: null}, NOW)).toBeNull();
  });
});
