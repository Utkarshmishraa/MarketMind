import {describe, expect, it} from 'vitest';
import {readFileSync} from 'node:fs';
import * as XLSX from 'xlsx';
import {parseXLSX} from '../components/portfolio/PortfolioPage.jsx';

// SIMULATED Zerodha-format workbook: report metadata, numeric cells, totals and an MF to skip.
describe('holdings spreadsheet import', () => {
  it('uses the patched vendor release pinned with a tarball integrity hash', () => {
    expect(XLSX.version).toMatch(/^0\.20\./);
    const pkg = JSON.parse(readFileSync(new URL('../package.json', import.meta.url), 'utf8'));
    const lock = JSON.parse(readFileSync(new URL('../package-lock.json', import.meta.url), 'utf8'));
    expect(pkg.dependencies.xlsx).toBe('https://cdn.sheetjs.com/xlsx-0.20.3/xlsx-0.20.3.tgz');
    expect(lock.packages['node_modules/xlsx'].resolved).toBe(pkg.dependencies.xlsx);
    expect(lock.packages['node_modules/xlsx'].integrity).toMatch(/^sha512-/);
  });
  it('imports the Zerodha fixture without treating metadata, totals or mutual funds as holdings', async () => {
    const bytes = readFileSync(new URL('./fixtures/zerodha-holdings-simulated.xlsx', import.meta.url));
    const {rows, skippedMF} = await parseXLSX(new Uint8Array(bytes));
    expect(rows.map(({instrument, qty, avgCost, ltp, invested, curVal, pnl}) => ({instrument, qty, avgCost, ltp, invested, curVal, pnl}))).toEqual([
      {instrument: 'SIMEQA', qty: 3, avgCost: 100, ltp: 125, invested: 300, curVal: 375, pnl: 75},
      {instrument: 'SIMEQB', qty: 2, avgCost: 200, ltp: 210, invested: 400, curVal: 420, pnl: 20},
    ]);
    expect(skippedMF).toEqual(['SIMULATED MF']);
  });
});
