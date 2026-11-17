// T-3979..T-3985 (click audit of the Option chain page, 17 Nov 2026 in session): every card shows the page index's own
// read, or says quietly that this read is not recorded for it; a partial or untraded read is labelled, never stated as a
// fact. SIMULATED fixtures, fixed clock (market-insight-fixtures.js NOW).
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import AtmSignalsTable from '../components/market-insight/AtmSignalsTable.jsx';
import * as F from './market-insight-fixtures.js';

const base = {session: F.OPEN, now: F.NOW};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

describe('T-3979: the ATM ± 2 card shows the page index or says it is not recorded', () => {
  it('under BANKEX (not in the read) it says so and draws no NIFTY number', () => {
    const t = text(renderWithQuery(<AtmSignalsTable data={F.ATM} loading={false} initialSymbol="BANKEX" {...base} />));
    expect(t).toContain('ATM ± 2 signals are not recorded for BANKEX');
    // old code: entries.find(...) || entries[0] drew NIFTY's spot, ATM and lot under BANKEX
    expect(t).not.toContain('25,010.5');
    expect(t).not.toContain('lot 75');
    expect(t).not.toMatch(/NIFTY spot/);
  });
  it('under NIFTY it draws NIFTY own read', () => {
    const t = text(renderWithQuery(<AtmSignalsTable data={F.ATM} loading={false} initialSymbol="NIFTY" {...base} />));
    expect(t).toContain('NIFTY spot & ATM');
    expect(t).toContain('lot 75');
    expect(t).not.toContain('not recorded');
  });
});
