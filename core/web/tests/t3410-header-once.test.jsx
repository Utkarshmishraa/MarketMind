// @vitest-environment node
// T-3410 (owner 12 Nov 2026, 21:00: "remove more from the header, fit all tabs in one header row, show Kite information
// once for both accounts, nothing duplicated"; on a phone the tabs ran together, "My strategiesRules"). Behaviour:
//  - one row of tabs: the pages and the open page's tabs are ONE swiping row that never wraps (below the one-row width it
//    is the header's first row, the status its second); on a phone every tab keeps its own room;
//  - one Kite item naming both accounts ("Kite A ✓ B ✓ until 06:00"), each account's login in its popover;
//  - no item twice: Data, Ready and Open risk live only in the Status details (System › Health and Trades keep their
//    own pages), the alert signs left the price strip (blocked sound is a mark on the bell), the RESEARCH chip is a word.
// Fails on the old code: no shell-navs row, two Kite reads (chip + "Log in to Kite ›"), one Kite reading for one key, the
// Data / Ready / Open risk chips in the row, the signs over the strip. SIMULATED bodies, a fixed clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {servedData, servedReadiness} from './support/served-readiness.js';
import {shellHealth} from '../lib/shell-health';
import {accountName, kiteAccountRows, kiteChip, marketPanelView, statusSummary} from '../components/shell/market-panel.js';
import {KiteDetails} from '../components/shell/StatusChips.jsx';

vi.mock('next/navigation', () => ({usePathname: () => '/research', useRouter: () => ({push: () => {}}), useSearchParams: () => new URLSearchParams('')}));
vi.mock('next/link', () => ({default: ({href, prefetch: _prefetch, children, ...rest}) => <a href={href} {...rest}>{children}</a>}));
vi.mock('../components/CardGuide', () => ({default: () => null, PageAbout: () => null}));
vi.mock('../lib/get-json', () => ({getJson: () => new Promise(() => {})}));

const NOW = Date.parse('2026-11-12T21:10:00+05:30');
const IN_SESSION = Date.parse('2026-11-12T11:00:00+05:30');
const ago = s => new Date(NOW - s * 1000).toISOString();
// the live answer of GET /api/broker/kite/accounts on 12 Nov 2026 (no key or token in it)
const BOTH_IN = {multiple: true, accounts: [
  {account: 'primary', label: 'Account A', primary: true, role: 'tracked', connected: true, tokenExpired: false, tokenUnverified: false, connectedSince: '2026-11-12T01:36:07+00:00'},
  {account: 'second', label: 'Account B (main)', primary: false, role: 'book', connected: true, tokenExpired: false, tokenUnverified: false, connectedSince: '2026-11-12T13:42:40+00:00'}]};
const B_OUT = {...BOTH_IN, accounts: [BOTH_IN.accounts[0], {...BOTH_IN.accounts[1], connected: false, tokenExpired: true}]};
const health = (data = servedData({market_open: false, capture: 'OK'})) => shellHealth({schema: 'mm.operations_board.v1', computed_at: ago(5),
  header: {readiness: servedReadiness(), data}});
const STATUS = {session: undefined, at: NOW, busy: false, reload: () => {}, machine: {access: 'owner'}, operations: health(), kiteAccounts: BOTH_IN};
const css = readFileSync(new URL('../components/shell/Shell.module.css', import.meta.url), 'utf8');
const count = (s, re) => (s.match(re) || []).length;

async function renderShell(status, pathname = '/research') {
  vi.doMock('@/lib/use-shell-status', () => ({useShellStatus: () => status}));
  const {default: Shell} = await import('../components/shell/Shell.jsx');
  const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><Shell pathname={pathname} local>page</Shell></QueryClientProvider>);
  vi.doUnmock('@/lib/use-shell-status');
  return {html, header: html.slice(html.indexOf('<header'), html.indexOf('</header>')),
    strip: html.slice(html.indexOf('data-testid="market-panel"'), html.indexOf('id="shell-content"'))};
}

describe('T-3410 one row of tabs', () => {
  it('the pages and the open page\'s tabs are drawn in ONE row element, pages first', async () => {
    const {header} = await renderShell(STATUS);
    expect(count(header, /data-testid="shell-navs"/g)).toBe(1);
    const row = header.slice(header.indexOf('data-testid="shell-navs"'), header.indexOf('data-testid="status-chips"'));
    expect(row.indexOf('aria-label="Pages"')).toBeGreaterThan(-1);
    expect(row.indexOf('data-testid="page-tabs"')).toBeGreaterThan(row.indexOf('aria-label="Pages"'));
    expect(row).toMatch(/class="ui-tab"[^>]*aria-current="page"[^>]*>Strategies</);
  });

  it('from the one-row width the row never wraps and swipes instead; below it pages and tabs are the first row', () => {
    const bar = /\n\.bar \{([^}]*)\}/.exec(css)[1];
    expect(bar).toMatch(/flex-wrap: nowrap/);
    const navs = /\n\.navs \{([^}]*)\}/.exec(css)[1];
    expect(navs).toMatch(/flex: 1 1 auto/);
    expect(navs).toMatch(/min-width: 0/);
    expect(navs).toMatch(/overflow-x: auto/);
    expect(/\n\.tail \{([^}]*)\}/.exec(css)[1]).toMatch(/flex: none/);   // the chips and clock are never pushed out
    const narrow = css.slice(css.indexOf('@media (max-width: 1023px)'));
    expect(narrow).toMatch(/\.navs \{ grid-column: 1; grid-row: 1;/);
    expect(narrow).toMatch(/\.chips \{ grid-column: 1; grid-row: 2;/);
  });

  it('on a phone every tab keeps its own room and touch height, so two tabs never run together', () => {
    const narrow = css.slice(css.indexOf('@media (max-width: 1023px)'));
    expect(narrow).toMatch(/\.navs > :global\(\.ui-tabs\) \{[^}]*gap: (?:4px|var\(--sp2\))/);   // --sp2 is 4 px (the spacing scale)
    expect(narrow).toMatch(/\.navs :global\(\.ui-tab\) \{[^}]*min-height: var\(--touch-target\); padding: 0 10px;/);
  });
});

describe('T-3410 one Kite item naming both accounts', () => {
  it('names each account with its mark and the login\'s end; short words keep the marks', () => {
    const k = kiteChip({operations: health()}, NOW, null, BOTH_IN);
    expect(k).toMatchObject({text: 'Kite A ✓ B ✓ until 06:00', short: 'Kite A✓ B✓', tone: 'ok'});
    expect(k.accounts.map((r) => [r.name, r.role, r.state])).toEqual([['A', 'tracked', 'in'], ['B', 'book', 'in']]);
  });

  it('an account logged out is marked, red while the market trades and amber when it is closed', () => {
    const phase = (id) => ({id});
    expect(kiteChip({operations: health()}, IN_SESSION, phase('SESSION'), B_OUT)).toMatchObject({text: 'Kite A ✓ B ✗ until 06:00', tone: 'crit', loggedOut: true});
    expect(kiteChip({operations: health()}, NOW, phase('CLOSED'), B_OUT).tone).toBe('act');
    const none = kiteChip({operations: health()}, NOW, phase('CLOSED'), {accounts: B_OUT.accounts.map((a) => ({...a, connected: false}))});
    expect(none.text).toBe('Kite A ✗ B ✗');
    expect(none.until).toBe('No account is logged in.');
  });

  it('one account, a dev PC or the list not read: the server\'s one reading, as before', () => {
    expect(kiteChip({operations: health()}, NOW, null, null).text).toBe('Kite OK until 06:00');
    expect(kiteChip({operations: health()}, NOW, null, {accounts: [BOTH_IN.accounts[0]]}).text).toBe('Kite OK until 06:00');
    const dev = shellHealth({schema: 'mm.operations_board.v1', computed_at: ago(5), header: {readiness: servedReadiness({kite: {state: 'dev', level: 'info', words: 'Dev PC'}}), data: servedData()}});
    expect(kiteChip({operations: dev}, NOW, null, BOTH_IN).text).toBe('Dev PC');
  });

  it('a plain name from each label', () => {
    expect(accountName('Account A')).toBe('A');
    expect(accountName('Account B (main)')).toBe('B');
    expect(accountName('Family')).toBe('Family');
    expect(accountName('', 'second')).toBe('second');
    expect(kiteAccountRows(null)).toEqual([]);
  });

  it('the header draws ONE Kite item; its popover lists both accounts and where to log in', async () => {
    const {header, html} = await renderShell(STATUS);
    expect(count(html, /data-chip="kite"/g)).toBe(1);
    expect(header).toMatch(/data-chip="kite"[^>]*>Kite A ✓ B ✓ until 06:00<\/button>/);
    expect(html).not.toContain('Log in to Kite ›');   // old code: a second Kite item beside the chip
    const k = kiteChip({operations: health()}, NOW, null, B_OUT);
    const pop = renderToStaticMarkup(<KiteDetails kite={k} />);
    expect(pop).toMatch(/data-account="primary" data-state="in"[\s\S]*Account A: logged in since 07:06 · tracking/);
    expect(pop).toMatch(/data-account="second" data-state="out"[\s\S]*Account B \(main\): login expired · your book/);
    expect(pop).toMatch(/<a href="\/system\?view=kite"[^>]*data-testid="kite-warn"[^>]*>Log in: System › Kite and accounts ›<\/a>/);
  });
});

describe('T-3410 no item twice', () => {
  it('the row keeps Session, Kite and the Status button; Data, Ready and Open risk are only in the Status details', async () => {
    const {header, strip} = await renderShell(STATUS);
    expect(header).not.toMatch(/data-chip="(data|ready|risk)"/);
    expect(header).toMatch(/data-control="status-why"[^>]*>All OK<\/button>/);
    expect(header).not.toContain('>MarketMind<');
    // the alert signs left the price strip; the strip is prices only, its estimate's label a plain word
    expect(strip).not.toMatch(/data-testid="(shell-signs|chrome-sign|alerts-sound-blocked)"|Allow sound/);
    expect(css).not.toMatch(/\.signs\b/);
  });

  it('every control the header draws is drawn once', async () => {
    const {header} = await renderShell(STATUS, '/system');
    for (const id of ['data-chip="phase"', 'data-chip="kite"', 'data-control="status-why"', 'data-chip="clock"', 'data-control="refresh"',
      'data-testid="alerts-button"', 'data-control="menu"', 'data-testid="page-tabs"', 'aria-label="Pages"']) expect(count(header, new RegExp(id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'g')), id).toBe(1);
    const labels = [...header.matchAll(/class="(?:_link_[^"]*|ui-tab)"[^>]*>(?:<svg[\s\S]*?<\/svg>)?(?:<span>)?([^<]+)</g)].map((m) => m[1]);
    expect(new Set(labels).size).toBe(labels.length);
  });

  it('the Status button counts what needs a look; money at the stops is a fact, not a fault', () => {
    const quiet = marketPanelView({operations: health(), session: undefined}, NOW, {data: {open_risk: 1000, legs: [{current_stop: 1}]}});
    expect(statusSummary(quiet)).toMatchObject({text: 'All OK', tone: 'ok', look: []});
    const gap = marketPanelView({operations: health(servedData({market_open: false, capture: 'GAP', capture_reason: 'ticks: far fewer symbols'}))}, NOW,
      {data: {open_risk: null, legs: [{}], unavailable: {used: 'no stop'}}});
    const s = statusSummary(gap, {chrome: {tone: 'crit'}});
    expect(s.look).toEqual(['data', 'risk', 'chrome']);
    // T-4164: the count is the app's checks alone (this browser's Chrome alerts colour the button and keep their line)
    expect(s).toMatchObject({text: '2 to check', tone: 'crit'});
    expect(statusSummary(marketPanelView({operationsPending: true}, NOW, null)).text).toBe('…');
  });
});
