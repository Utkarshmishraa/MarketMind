// @vitest-environment node
// UI refinement foundations (review of 16 Nov 2026): X5 one off-market rule (STALE and endless loaders off-market),
// X12 no "+1" change chip on a count or a text KPI, X13 KPI labels never cut, X16 one provenance chip, X4 tables never
// scroll sideways (face columns + stacked phone rows). Fails on the old code: valueFreshness, showChange, kpiLabel,
// provenanceChip, ProvenanceChip and DataTable face did not exist, and a KPI off-market went STALE by the clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {CLOSED_CHIP, NOT_RECORDED, marketClosed, valueFreshness} from '../lib/data-freshness.js';
import {kpiLabel, kpiView, showChange} from '../components/ui/KpiStrip';
import {provenanceChip, PROVENANCE} from '../lib/ui-core/provenance.js';
import ProvenanceChip from '../components/ui/ProvenanceChip';
import DataTable, {splitColumns} from '../components/ui/DataTable';
import {LAYOUT} from '../lib/ui-layout.js';

const CLOSED = {mode: 'CLOSED'};
const LIVE = {mode: 'LIVE'};
const NOW = Date.parse('2026-11-16T14:00:00Z');   // 19:30 IST, market closed

describe('UI refinement X5: one off-market rule', () => {
  it('the session answer decides closed; no clock of its own', () => {
    expect(marketClosed(CLOSED)).toBe(true);
    expect(marketClosed({mode: 'HOLIDAY'})).toBe(true);
    expect(marketClosed(LIVE)).toBe(false);
    expect(marketClosed(null)).toBe(false);   // not read yet: never a guessed closed market
  });

  it('closed: the last good value with "Closed · as of close", never STALE and never loading', () => {
    const asOf = '2026-11-16T10:00:00Z';
    expect(valueFreshness({session: CLOSED, value: '25,210', asOf, now: NOW, staleAfterS: 60})).toMatchObject({state: 'closed', chip: CLOSED_CHIP, value: '25,210'});
    expect(valueFreshness({session: CLOSED, value: null, lastGood: '25,180', loading: true, asOf, now: NOW})).toMatchObject({state: 'closed', value: '25,180'});
    expect(valueFreshness({session: CLOSED, value: null, loading: true})).toMatchObject({state: 'none', value: NOT_RECORDED});
  });

  it('closed: older than the last session is measured against that session', () => {
    const v = valueFreshness({session: CLOSED, value: '3 trades', asOf: '2026-11-13T10:00:00Z', now: NOW, lastSession: '2026-11-16'});
    expect(v).toMatchObject({state: 'old', chip: 'From Fri 13 Nov'});
    expect(valueFreshness({session: CLOSED, value: '3', asOf: '2026-11-16T09:00:00Z', now: NOW, lastSession: '2026-11-16'}).state).toBe('closed');
  });

  it('in session the usual age rule applies', () => {
    expect(valueFreshness({session: LIVE, value: null, loading: true}).state).toBe('loading');
    expect(valueFreshness({session: LIVE, value: '1', asOf: NOW - 600_000, now: NOW, staleAfterS: 60})).toMatchObject({state: 'stale', chip: 'STALE · 10 min'});
    expect(valueFreshness({session: LIVE, value: '1', asOf: NOW - 5_000, now: NOW, staleAfterS: 60}).state).toBe('live');
  });

  it('a KPI off-market is never STALE by the clock', () => {
    const kpi = {id: 'k', label: 'Trade ideas', value: '0', asOf: NOW - 3 * 86400_000, staleAfterS: 60};
    expect(kpiView(kpi, NOW, false).ageText).toMatch(/^STALE/);
    expect(kpiView(kpi, NOW, true).ageText).not.toMatch(/STALE/);
    expect(kpiView({...kpi, closed: false}, NOW, true).ageText).toMatch(/^STALE/);   // the page's own word wins
  });
});

describe('UI refinement X12 / X13: KPI change and label', () => {
  it('no bare signed delta on a count or a text; context words stay', () => {
    expect(showChange({value: 'NIFTY weekly options', change: '+1'})).toBe(false);
    expect(showChange({value: '3', change: '+1', changeValue: 1})).toBe(false);
    expect(showChange({value: '788 MB', change: '+0 B', changeValue: 0})).toBe(false);
    expect(showChange({value: '₹12,400', change: '+₹300', changeValue: 300})).toBe(true);
    expect(showChange({value: '1.2 %', change: '+0.3 %', changeValue: 0.3})).toBe(true);
    expect(showChange({value: '4', change: 'today'})).toBe(true);
    expect(showChange({value: '4', change: '3 of 4'})).toBe(true);
    expect(showChange({value: null, change: 'today'})).toBe(false);
  });

  it('a label longer than text.kpiLabelMax keeps its head; a short one is unchanged', () => {
    const max = LAYOUT.text.kpiLabelMax;
    expect(max).toBeGreaterThan(10);
    expect(kpiLabel("Today's M2M (before charges)")).toBe("Today's M2M");
    expect(kpiLabel('Positions P&L from entry, less today\'s charges')).toBe('Positions P&L from entry');
    expect(kpiLabel('Errors, 24 h')).toBe('Errors, 24 h');
    for (const l of ["Today's M2M (before charges)", 'Last session · Mon 16 Nov · Account B (main)']) expect(kpiLabel(l).length).toBeLessThanOrEqual(max);
  });
});

describe('UI refinement X16: one provenance chip', () => {
  it('every stored label maps to one short sentence-case word; the long label is the tooltip', () => {
    expect(provenanceChip('MODELLED / SYNTHETIC').word).toBe('Modelled');
    expect(provenanceChip(PROVENANCE.PAPER_OUTCOME).word).toBe('Paper');
    expect(provenanceChip('REPLAY / SIMULATED').word).toBe('Replay');
    expect(provenanceChip('DEMO').word).toBe('Demo');
    expect(provenanceChip('LIVE', 'market').word).toBe('Live');
    expect(provenanceChip('something new').word).toBe('Modelled');   // never passed off as real
    const html = renderToStaticMarkup(<ProvenanceChip label={PROVENANCE.MODELLED} />);
    expect(html).toContain('>Modelled<');
    expect(html).toContain('title="MODELLED / SYNTHETIC"');
  });
});

describe('UI refinement X4: tables fit their card', () => {
  const columns = [{key: 'stock', header: 'Stock'}, {key: 'qty', header: 'Qty'}, {key: 'value', header: 'Value'}, {key: 'sector', header: 'Sector'}];
  const rows = [{stock: 'INFY', qty: 10, value: '₹15,000', sector: 'IT'}];

  it('face columns are drawn; the others open under the row', () => {
    expect(splitColumns(columns, ['stock', 'value']).more.map(c => c.key)).toEqual(['qty', 'sector']);
    expect(splitColumns(columns, []).more).toEqual([]);
    const html = renderToStaticMarkup(<DataTable columns={columns} rows={rows} rowKey={r => r.stock} label="Holdings" face={['stock', 'value']} />);
    expect(html).toContain('data-row-more="INFY"');
    expect(html).not.toContain('>Sector<');
    expect(html).toContain('data-label="Stock"');
  });

  it('every table carries the stacked phone mode', () => {
    const html = renderToStaticMarkup(<DataTable columns={columns} rows={rows} rowKey={r => r.stock} label="Holdings" />);
    expect(html).toContain('data-stack="phone"');
    expect(html).not.toContain('data-row-more');
  });
});
