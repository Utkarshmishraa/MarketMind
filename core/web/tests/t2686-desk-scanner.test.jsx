// T-2686 (user review 2 Nov 2026): the Desk's scanner line. In session it counts the stocks the scanner picked and
// lists each one's reasons in plain words; outside the session it says "Closed - last scan 15:29" and the last list is
// muted, never shown as live; before any read there is no line. SIMULATED /desk/watch answers.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import ScannerLine from '../components/desk/ScannerLine';
import deskWatch from '../lib/desk-logic/desk-watch.js';

const PICKED = [{symbol: 'TATASTEEL', reasons: ['opened 2.2% higher', "above yesterday's high"], score: 5.1},
  {symbol: 'INFY', reasons: ['1.6% weaker than NIFTY'], score: 1.6}];

describe('Desk scanner line', () => {
  it('counts the picked stocks in session and lists each one with its reasons', () => {
    const html = render(<ScannerLine scanner={{state: 'LIVE', picked: PICKED, universe: 218, label: 'Scanner: 2 stocks picked'}} />);
    expect(html).toContain('data-testid="desk-scanner"');
    expect(html).toContain('Scanner: 2 stocks picked');
    expect(html).toContain("TATASTEEL</b> · opened 2.2% higher, above yesterday&#x27;s high");
    expect(html).toContain('INFY</b> · 1.6% weaker than NIFTY');
    expect(html).not.toContain('data-tone="mute"');
    expect(html).toContain('Picked from 218 F&amp;O stocks');
  });
  it('says closed with the last scan time outside the session, muted', () => {
    const html = render(<ScannerLine scanner={{state: 'CLOSED', picked: PICKED, label: 'Closed - last scan 15:29'}} />);
    expect(html).toContain('Scanner: Closed - last scan 15:29');
    expect(html).toContain('data-tone="mute"');
    expect(html).not.toContain('stocks picked');
  });
  it('draws nothing before the first read and words one stock in the singular', () => {
    expect(render(<ScannerLine scanner={undefined} />)).toBe('');
    expect(deskWatch.scannerView({state: 'LIVE', picked: [PICKED[0]]}).text).toBe('Scanner: 1 stock picked');
    expect(deskWatch.scannerView({state: 'NONE', picked: [], label: 'No scan yet today'}).text).toBe('Scanner: No scan yet today');
  });
  it('never shows an internal code on the line', () => {
    const v = deskWatch.scannerView({state: 'LIVE', picked: PICKED});
    expect(v.items.map(i => i.why).join(' ')).not.toMatch(/[A-Z]+_[A-Z]+/);
  });
});
