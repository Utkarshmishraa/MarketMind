import {describe, expect, it} from 'vitest';
import {plainBasis, plainText} from '../components/personal/plain-basis';

// T-1433: the Trade Tracker's internal basis labels become one plain sentence; the raw label survives only as a tooltip.
const CODE = /[A-Z_]{6,}_V\d|risk_inputs\./;

describe('plainBasis', () => {
  it('turns the since-entry gross basis into a sentence and keeps the raw label as the tooltip', () => {
    const raw = 'SINCE_ENTRY_FILLS_FIFO_V1: realised (FIFO from fills) + open quantity x (LTP - open average); before charges';
    const out = plainBasis(raw);
    expect(out.text).toBe('Counted from your own fills since entry, first in first out; before charges');
    expect(out.title).toBe(raw);
  });
  it('covers every code the tracker sends today', () => {
    for (const raw of ['TODAY_OPENED_TODAY_FILLS_FIFO_V1', 'TODAY_CARRY_AT_PREV_CLOSE_FILLS_FIFO_V1', 'FILLS_FIFO_V1',
      'MIA_ESTIMATE_COSTS_YAML: config/costs.yaml rates (zerodha.com/charges) on the leg orders',
      'net_since_entry = gross_since_entry - charges_since_entry (closed leg)',
      'leg still open: its charges are final only when it closes (charges paid so far: risk_inputs.entry_charges / partial_exit_charges)']) {
      expect(plainText(raw), raw).not.toMatch(CODE);
      expect(plainBasis(raw).title, raw).toBe(raw);
    }
    expect(plainText('leg still open: its charges are final only when it closes (charges paid so far: risk_inputs.entry_charges / partial_exit_charges)'))
      .toContain('entry and part-exit charges');
  });
  it('leaves plain text and empty values alone (no tooltip)', () => {
    expect(plainBasis('Kite mark × quantity')).toEqual({text: 'Kite mark × quantity', title: undefined});
    expect(plainBasis(null)).toEqual({text: '', title: undefined});
  });
});
