// @vitest-environment node
// T-3957 (live 17 and 19 Nov 2026): Research › Simulations kept its own title but drew the Results tab. Root cause:
// the server page (app/research/page.jsx) looked the tab up in a list exported from a 'use client' file; on the server
// such an export is a reference, not the object, so the look-up found nothing and the page fell through to Results.
// The list now lives in a plain module. Fails on the old code: the page read the list from BeingBuilt.jsx (a client
// file). Behaviour: each Research tab renders its own page.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

vi.mock('next/navigation', () => ({redirect: (to) => { throw new Error(`REDIRECT ${to}`); }}));

const source = rel => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const isClientFile = text => /^\s*(?:\/\/[^\n]*\n|\/\*[\s\S]*?\*\/\s*)*['"]use client['"]/.test(text);
const pageOf = async params => (await import('../app/research/page.jsx')).default({searchParams: Promise.resolve(params)});

describe('T-3957 each Research tab draws its own page', () => {
  it('the server page reads the list of tabs being built from a module the server can read', () => {
    const page = source('../app/research/page.jsx');
    expect(isClientFile(page)).toBe(false);   // the page decides on the server
    const from = /import\s*\{[^}]*\bBEING_BUILT\b[^}]*\}\s*from\s*'@\/([^']+)'/.exec(page)?.[1];
    expect(from).toBeTruthy();
    expect(isClientFile(source(`../${from}.js`))).toBe(false);
    expect(isClientFile(source('../components/ui/BeingBuilt.jsx'))).toBe(true);   // the check tells the two apart
  });

  it('Simulations is the Being built page, never Results', async () => {
    const {default: BeingBuilt} = await import('../components/ui/BeingBuilt');
    const el = await pageOf({tab: 'simulations'});
    expect(el.type).toBe(BeingBuilt);
    expect(el.props.tab).toBe('simulations');
  });

  it('Jump risk, Companies, Test and Results each get their own', async () => {
    const [{default: JumpRiskTab}, {default: CompaniesTab}, {default: BacktestPage}] = await Promise.all([
      import('../components/research/JumpRiskTab'), import('../components/research/CompaniesTab'), import('../components/backtesting/BacktestPage')]);
    expect((await pageOf({tab: 'jump-risk'})).type).toBe(JumpRiskTab);
    expect((await pageOf({tab: 'companies'})).type).toBe(CompaniesTab);
    const test = await pageOf({tab: 'test'});
    expect([test.type, test.props.tab]).toEqual([BacktestPage, 'test']);
    const results = await pageOf({});
    expect([results.type, results.props.tab]).toEqual([BacktestPage, null]);
  });

  it('one list: the Being built component and the page read the same tabs', async () => {
    const [{BEING_BUILT: fromComponent}, {BEING_BUILT: plain}] = await Promise.all([import('../components/ui/BeingBuilt'), import('../components/ui/being-built-tabs')]);
    expect(fromComponent).toBe(plain);
  });
});
