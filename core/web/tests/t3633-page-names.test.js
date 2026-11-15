// T-3633 (owner 15 Nov 2026: rename pages everywhere): the guard that keeps the old page names and routes gone.
// Home, Ideas, Trades, Option chain, Charts, News, Research, AI and System; Trades › Open and System › Settings. The old
// routes (/dashboard, /orchestrator, /personal-trades, /portfolio, /market-insight, /insight, /chart, /backtesting,
// /paper-ledger) are deleted, never redirected: no link, page label or app folder may bring one back. The services' deep
// links and the deploy checks: tests/ops/test_t3633_page_routes.py.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {PAGES, PAGE_TABS, SHORTCUTS, pageNameFor, testerPageAllowed} from '../components/shell/nav';
import {PAGE_NAMES} from '../lib/page-names';

const WEB = path.resolve(__dirname, '..');
const OLD_ROUTES = ['dashboard', 'orchestrator', 'personal-trades', 'portfolio', 'market-insight', 'insight', 'chart', 'backtesting', 'paper-ledger'];
// a string that starts with an old page route: '/chart', "/orchestrator?x", `/backtesting#a`, href="/portfolio"
const OLD_HREF = new RegExp(`['"\`](?:https?://[^/'"\`]+)?/(?:${OLD_ROUTES.join('|')})(?=['"\`?#$])`);
// an old page name used as a page label (the header, a page's own label, a tab title, a shortcut line)
const OLD_LABEL = /label=\s*["'`](?:Desk|Dashboard|Backtest|Options)["'`]|["'`](?:Backtest|Options|Desk|Dashboard) · |System · Setup|Trades · Today|ui-sr">(?:Desk|Dashboard|Backtest)</;

function sources(dir, out = []) {
  for (const e of fs.readdirSync(dir, {withFileTypes: true})) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { if (!['node_modules', '.next', 'tests'].includes(e.name)) sources(p, out); }
    else if (/\.(jsx?|tsx?|mjs|cjs)$/.test(e.name) && !/\.test\./.test(e.name)) out.push(p);
  }
  return out;
}
const codeLines = (file) => fs.readFileSync(file, 'utf8').split('\n')
  .map((line, i) => ({line, n: i + 1}))
  .filter(({line}) => !/^\s*(\/\/|\*|\/\*|\{\/\*)/.test(line));

describe('T-3633 page names', () => {
  it('names the nine pages Home, Ideas, Trades, Option chain, Charts, News, Research, AI and System', () => {
    expect(PAGES.map((p) => [p.href, p.label])).toEqual([['/home', 'Home'], ['/ideas', 'Ideas'], ['/trades', 'Trades'],
      ['/option-chain', 'Option chain'], ['/charts', 'Charts'], ['/news', 'News'], ['/research', 'Research'], ['/ai', 'AI'], ['/system', 'System']]);
    for (const old of ['Desk', 'Dashboard', 'Backtest', 'Options']) expect(Object.values(PAGE_NAMES)).not.toContain(old);
  });

  it('keys: g h Home, g i Ideas, g o Option chain, g r Research', () => {
    expect(SHORTCUTS).toMatchObject({h: '/home', i: '/ideas', o: '/option-chain', r: '/research', t: '/trades', c: '/charts'});
    expect(new Set(PAGES.map((p) => p.key)).size).toBe(PAGES.length);
  });

  it('tab and document titles: Trades · Open is the first tab, System · Settings, Research · Paper, Trades · Holdings', () => {
    expect(PAGE_TABS.trades[0]).toMatchObject({href: '/trades', label: 'Open'});
    expect(pageNameFor('/trades')).toBe('Trades');
    expect(pageNameFor('/system', '?view=setup')).toBe('System · Settings');
    expect(pageNameFor('/research', '?tab=paper')).toBe('Research · Paper');
    expect(pageNameFor('/trades', '?tab=holdings')).toBe('Trades · Holdings');
    expect(pageNameFor('/ideas')).toBe('Ideas');
    expect(pageNameFor('/option-chain')).toBe('Option chain');
  });

  it('a tester never opens Ideas, Holdings or Strategies', () => {
    expect(testerPageAllowed('/ideas')).toBe(false);
    expect(testerPageAllowed('/trades', '?tab=holdings')).toBe(false);
    expect(testerPageAllowed('/trades', '?tab=strategies')).toBe(false);
    expect(testerPageAllowed('/trades')).toBe(true);
    expect(testerPageAllowed('/research', '?tab=paper')).toBe(true);
  });

  it('the old app folders are deleted (no redirect page, no alias)', () => {
    for (const old of OLD_ROUTES) expect(fs.existsSync(path.join(WEB, 'app', old)), old).toBe(false);
    for (const now of ['home', 'ideas', 'trades', 'option-chain', 'charts', 'research']) expect(fs.existsSync(path.join(WEB, 'app', now, 'page.jsx')), now).toBe(true);
  });

  it('no web source links an old route or labels a page with an old name', () => {
    const hits = [];
    for (const file of sources(WEB)) {
      for (const {line, n} of codeLines(file)) {
        if (OLD_HREF.test(line) || OLD_LABEL.test(line)) hits.push(`${path.relative(WEB, file)}:${n}: ${line.trim().slice(0, 120)}`);
      }
    }
    expect(hits).toEqual([]);
  });
});
