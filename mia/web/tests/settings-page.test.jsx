// T-397 Settings and the security fixes that apply to both Settings pages: the request token is
// consumed and stripped from the address bar; enforcement chips that say whether an
// override is possible; the risk % effect panel (UNAVAILABLE without a margins read, never a default figure); the switch.
// Every figure below is a FIXTURE (SIMULATED), not live data.
import { readFileSync } from 'node:fs';
import { kiteValidUntil } from '../lib/kite-state.js';
import { join } from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';
import { consumeRequestToken, stripKiteParams } from '../app/kite-callback/consume.js';
import { CallbackView } from '../app/kite-callback/CallbackView.jsx';
import AfterMount from '../components/ui/AfterMount.jsx';
import Settings, { SettingsView } from '../components/settings/Settings.jsx';
import { KiteConnection, RedirectUrl } from '../components/settings/KiteSection.jsx';
import { AccountFactsPanel, RulesRegistry } from '../components/settings/RulesSection.jsx';
import {
  anchoredTime, baseLine, enforcementChip, gateBlock, keyHintText, keyRows, kiteTabView, liveCashLine, plainWords, probeCause,
} from '../components/settings/model.js';
import { GLOSSARY, glossaryItems, releaseRule } from '../components/settings/teaching.js';
import { FACTS_TEXT, registryValue } from '../components/settings/RulesSection.jsx';
import { kiteRedirect, runtimeKiteRedirect, validRedirect } from '../components/settings/server-config.js';
// T-1227: the containers read through React Query hooks, so a render needs a client (no request leaves a server render).
const withQuery = el => <QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>;

const ROOT = join(__dirname, '..');
const read = (p) => readFileSync(join(ROOT, p), 'utf8');
const TOKEN = 'fixtureReqTok9Q';
const KEY_HINT = 'abcd…';

// ── fixtures (SIMULATED) ───────────────────────────────────────────────────────────────────────────────────────────
const GATE = {
  mode: 'enforce', min_override_chars: 10, equity_entry_cutoff_minutes_before_close: 15,
  checks: { OPTION: ['fo_ban', 'market_session', 'expiry', 'last_entry_time', 'opening_window', 'bid_ask_spread', 'option_volume', 'option_oi', 'quote_vs_levels', 'premium_chase', 'risk_reward'] },
  non_overridable_checks: ['fo_ban', 'quote_vs_levels', 'expiry', 'market_session'],
  non_blocking_checks: ['historical_expectancy', 'risk_reward'],
  ban_exempt_underlyings: ['NIFTY', 'BANKNIFTY'],
};
const row = (id, value, enforcement, extra = {}) => ({ id, value, display: typeof value === 'object' ? JSON.stringify(value) : String(value), enforcement, group: id.split('.')[0], label: id, where: `fixture : ${id}`, ...extra });
const SETTINGS = [
  row('limits.capital_base', { collateral_in_opening_balance: 'UNVERIFIED' }, 'ADVISORY'),
  row('limits.guardrails_enabled', false, 'ADVISORY'),
  row('limits.last_entry_time', '14:45', 'ENFORCED'), row('rules.risk_gate_mode', 'enforce', 'ENFORCED'),
  row('rules.risk_gate_details', GATE, 'ENFORCED'), row('rules.min_days_to_expiry_option', 1, 'ENFORCED'),
  row('rules.approval_quote', { max_entry_drift_percent: 10, max_quote_age_seconds: 60 }, 'ENFORCED'),
  row('rules.max_premium_chase_pct', 10, 'ENFORCED', { status: 'UNVALIDATED' }), row('rules.max_spread_pct', 2, 'ENFORCED'),
  row('rules.min_option_volume', 100, 'ENFORCED'), row('rules.min_option_oi', 500, 'ENFORCED'),
  row('rules.min_risk_reward', 1.5, 'ADVISORY'), row('rules.rr_basis', 't2', 'ADVISORY'),
  row('rules.backtest_gate_mode', 'shadow', 'ADVISORY'), row('alerts.quote_stale', 120, 'ADVISORY'),
  row('alerts.early_exit.time_stop', { enabled: true, last_exit_ist: '15:15', minutes_before: 20 }, 'ADVISORY'),
  row('limits.broker_rules', { verified_on: '2026-10-08', mis_square_off_ist: { fo: '15:26' } }, 'ADVISORY'),
  row('engine.mode', 'observe', 'ENFORCED'),
  row('rules.stock_options', {}, 'NOT_ENFORCED'),
];
const OVERVIEW = { generated_at: '2026-10-08T18:00:00+05:30', settings: SETTINGS };
const TIMES = { preopen: [540, 555], open: 555, cmClose: 915, foCont: [555, 940], indexFrozen: [915, 935] };
// T-882 GET /risk-budget shape: risk_pct / one_r / daily budget / capital cap null with the removed reason; Kite facts stay.
const REMOVED = 'removed (T-882): no personal rule';
const BUDGET_NO_CASH = {
  equity: null, live_cash: null, risk_pct: null, daily_limit_r: null, max_capital_per_trade_pct: null, one_r: null, daily_budget_rupees: null,
  capital: { base: null, opening_balance: null, collateral: null, collateral_relation: 'UNVERIFIED', cap_rupees: null, cap_binds: false },
  recommended: {}, your_setting: {}, confirmed: false,
  unavailable: { base: 'Kite margins unavailable: Kite session not valid on this machine today', live_cash: 'Kite live cash unknown',
    risk_pct: REMOVED, one_r: REMOVED, daily_limit_r: REMOVED, daily_budget_rupees: REMOVED },
};
const BUDGET = {
  ...BUDGET_NO_CASH, equity: 250000, live_cash: 54773.05,
  unavailable: { risk_pct: REMOVED, one_r: REMOVED, daily_limit_r: REMOVED, daily_budget_rupees: REMOVED },
  capital: { base: 250000, opening_balance: 260000, collateral: 10000, collateral_relation: 'UNVERIFIED', cap_rupees: null, cap_binds: false, as_of: '2026-10-08T03:32:00Z',
    live_cash: 54773.05, live_cash_as_of: '2026-10-08T03:59:00Z' },
};
const STATUS_OK = { connected: true, hasApiKey: true, hasAccessToken: true, tokenExpired: false, apiKeyHint: KEY_HINT };
const STATUS_EXPIRED = { connected: false, hasApiKey: true, hasAccessToken: true, tokenExpired: true, apiKeyHint: KEY_HINT };
const CONFIG = { lan: false, machine: { role: 'live', source: 'MARKETMIND_ROLE (environment)' }, kiteRedirect: { url: 'http://localhost:3000/kite-callback', key: 'MIA_KITE_REDIRECT_URL', source: 'MIA_KITE_REDIRECT_URL (environment)' }, schedule: null, calendar: null };
// 8 Oct 2026 (a Thursday) at given IST times
const ist = (hhmm) => Date.parse(`2026-10-08T${hhmm}:00+05:30`);

function fakeWindow(href) {
  const url = new URL(href);
  const win = {
    location: { pathname: url.pathname, search: url.search, hash: url.hash, href },
    history: { state: null, replaceState: vi.fn((state, _t, next) => {
      const u = new URL(next, 'http://127.0.0.1:3000');
      Object.assign(win.location, { pathname: u.pathname, search: u.search, hash: u.hash, href: u.href });
    }) },
  };
  return win;
}

// ── 1. request token: consumed, stripped from the URL, never in the DOM ─────────────────────────────────────────────
describe('T-397 must-fix 2: the request token never stays in the URL or the page', () => {
  it('reads the token once and strips it (and only the Kite params) from the address bar', () => {
    const win = fakeWindow(`http://127.0.0.1:3000/kite-callback?request_token=${TOKEN}&action=login&status=success&view=accounts`);
    const out = consumeRequestToken(win);
    expect(out).toMatchObject({ token: TOKEN, status: 'success', stripped: true });
    expect(win.history.replaceState).toHaveBeenCalledTimes(1);
    expect(win.location.href).not.toContain(TOKEN);
    expect(win.location.search).toBe('?view=accounts');
    expect(win.location.pathname).toBe('/kite-callback');
  });
  it('handles the hash form and /settings?request_token=', () => {
    const a = fakeWindow(`http://127.0.0.1:3000/kite-callback#request_token=${TOKEN}&status=success`);
    expect(consumeRequestToken(a).token).toBe(TOKEN);
    expect(a.location.href).not.toContain(TOKEN);
    const b = fakeWindow(`http://127.0.0.1:3000/settings?request_token=${TOKEN}`);
    expect(consumeRequestToken(b).token).toBe(TOKEN);
    expect(b.location.href).toBe('http://127.0.0.1:3000/settings');
    const c = fakeWindow('http://127.0.0.1:3000/settings?view=accounts');
    consumeRequestToken(c);
    expect(c.history.replaceState).not.toHaveBeenCalled();
    expect(stripKiteParams(`?request_token=${TOKEN}&x=1`, '?')).toBe('?x=1');
  });
  it('the callback view has no token to render, and offers "Open Kite login again" on failure', () => {
    for (const phase of ['reading', 'connecting', 'success', 'failed', 'none']) {
      const html = renderToStaticMarkup(<CallbackView phase={phase} message="Kite did not accept the login." redirectCount={3} />);
      expect(html).not.toContain(TOKEN);
      expect(html).not.toMatch(/request.?token<|REQUEST TOKEN|Copy/i);
      if (phase === 'failed') {
        expect(html).toContain('Open Kite login again');
        expect(html).toContain('href="/api/broker/kite/login"');
      }
    }
  });
  it('no paste fallback and no token display remain in either page (source guard)', () => {
    const callback = read('app/kite-callback/page.jsx') + read('app/kite-callback/CallbackView.jsx');
    expect(callback).not.toMatch(/clipboard|setToken|\{token\}|Paste it into Settings/);
    expect(callback).toMatch(/consumeRequestToken\(window\)/);
    expect(read('app/kite-callback/layout.jsx')).toMatch(/referrer: 'no-referrer'/);
    // T-1198: System › Accounts (was the v1 Settings page) handles no Kite login at all; the Kite tab does.
    const accounts = read('components/system/AccountsView.jsx');
    expect(accounts).not.toMatch(/request_token|consumeRequestToken|kite-request-token|Paste request_token|paste and click promptly/);
    expect(accounts).not.toMatch(/http:\/\/localhost:3000\/kite-callback/);   // redirect URL comes from configuration
  });
});

// ── 2. enforcement chips ────────────────────────────────────────────────────────────────────────────────────────────
describe('T-397 must-fix 6: chips say whether an override is possible', () => {
  const gate = gateBlock(SETTINGS);
  const chip = (id) => enforcementChip(SETTINGS.find(r => r.id === id), gate);
  it('never overridable vs override with a written reason, read from risk.yaml idea_gate', () => {
    expect(chip('rules.min_days_to_expiry_option')).toMatchObject({ code: 'NEVER', label: 'ENFORCED · never overridable' });
    expect(chip('rules.approval_quote').code).toBe('NEVER');
    expect(chip('rules.max_premium_chase_pct')).toMatchObject({ code: 'OVERRIDE', label: 'ENFORCED · override with written reason (10+ characters)' });
    expect(chip('rules.max_spread_pct').code).toBe('OVERRIDE');
  });
  it('advisory, advisory off, not blocking, not enforced, broker fact, environment only, fail closed', () => {
    expect(chip('limits.capital_base')).toMatchObject({ code: 'ADVISORY', label: 'ADVISORY' });
    expect(chip('limits.guardrails_enabled')).toMatchObject({ code: 'ADVISORY_OFF', label: 'ADVISORY · OFF' });
    expect(chip('rules.min_risk_reward').code).toBe('NOT_BLOCKING');
    expect(chip('rules.stock_options')).toMatchObject({ code: 'NOT_ENFORCED', label: 'NOT ENFORCED' });
    expect(chip('limits.broker_rules').label).toBe('BROKER FACT');
    expect(chip('rules.risk_gate_mode').label).toBe('ENFORCED · fail closed');
    expect(enforcementChip({ id: 'x.y' }, gate).code).toBe('UNKNOWN');
  });
  it('the override rule is never assumed when risk.yaml idea_gate is unreadable', () => {
    expect(enforcementChip(SETTINGS.find(r => r.id === 'rules.max_spread_pct'), null).label).toMatch(/override rule not available/);
  });
  it('the key rows include the gates the review found missing, with values from the data', () => {
    const rows = keyRows(SETTINGS, { times: TIMES, eraId: 'NSE-CAS-2026-08' });
    const by = Object.fromEntries(rows.map(r => [r.key, r]));
    expect(by.fo_ban.chip.code).toBe('NEVER');
    expect(by.fo_ban.value).toContain('NIFTY, BANKNIFTY');
    expect(by.market_session).toMatchObject({ value: 'F&O 09:15-15:40' });
    expect(by.market_session.chip.code).toBe('NEVER');
    expect(by['rules.min_days_to_expiry_option'].value).toBe('1 day minimum');
    // T-1450 (left from T-878): the check counts calendar days, and the label says so (old: 'Days to expiry')
    expect(by['rules.min_days_to_expiry_option'].label).toBe('Calendar days to expiry (minimum)');
    expect(by['rules.min_option_volume'].value).toBe('100 contracts');
    expect(by['rules.min_option_oi'].value).toBe('500 contracts');
    expect(by['rules.risk_gate_mode'].value).toBe('enforce');
    // 15:15 is the end of CONTINUOUS cash trading (CM_CAS), not the cash close: the closing auction follows (owner 17 Oct)
    expect(by.equity_cutoff.value).toBe('15:00 (15 min before continuous cash trading ends at 15:15)');
    expect(by.equity_cutoff.chip.code).toBe('OVERRIDE');
    expect(by['alerts.early_exit.time_stop'].value).toBe('15:15');
    expect(by.mis_fo).toMatchObject({ value: '15:26' });
    expect(by.mis_fo.chip.label).toBe('BROKER FACT');
    // T-885: one facts-only sizing row; no risk percent, daily budget, capital cap or guardrail rows
    expect(by.sizing_facts).toMatchObject({ value: 'facts only', group: 'Risk and sizing' });
    for (const gone of ['limits.risk_pct', 'limits.daily_limit_r', 'max_capital_per_trade_pct', 'trading_capital_cap_rupees', 'limits.guardrails_enabled']) expect(by[gone]).toBeUndefined();
    expect(rows.map(r => `${r.label} ${r.value} ${r.meaning} ${r.rec}`).join(' ')).not.toMatch(/1R|[Dd]aily (loss )?budget|[Cc]apital cap|trades per day|cooldown|[Gg]uardrail/);
    expect(by['alerts.quote_stale'].meaning).toContain('A pause is itself a risk');
  });
  it('a missing registry row reads not available (T-1801: in words); the count comes from the data', () => {
    const rows = keyRows([], { times: null });
    expect(rows.find(r => r.key === 'rules.min_option_oi').value).toMatch(/^not available/);
    expect(rows.find(r => r.key === 'market_session').value).toMatch(/not available/);
    const html = renderToStaticMarkup(<RulesRegistry overview={OVERVIEW} rows={keyRows(SETTINGS, { times: TIMES })} learn={false} />);
    expect(html).toContain(`data-testid="rules-count">${keyRows(SETTINGS, { times: TIMES }).length}<`);
    expect(html).toContain(`${SETTINGS.length} registry settings in all`);
    expect(html).toContain('data-chip="NEVER"');
    expect(html).toContain('data-chip="OVERRIDE"');
  });
});

describe('T-1080: Accounts and imports leaves Kite details to the Kite tab', () => {
  it('removes the duplicate Kite connection copy and keeps the documented 06:00 expiry on the Kite tab', () => {
    const accounts = read('components/system/AccountsView.jsx');
    const kiteTab = read('components/settings/KiteSection.jsx') + read('components/settings/teaching.js');
    expect(accounts).not.toContain('Zerodha Direct API');
    expect(accounts).not.toContain('midnight IST');
    expect(kiteTab).toContain('expires at 06:00 the next day');
    expect(kiteTab).toContain('Session expiry:');
    expect(kiteTab).not.toContain('midnight IST');
  });
});

// ── 3. account facts (T-885: replaces the T-397 risk % change panel; no 1R, daily budget or capital cap) ───────────
describe('T-885: Rules and limits shows account facts only', () => {
  it('base and Kite cash with their read times; no risk percent input, no 1R / budget / cap figures', () => {
    expect(baseLine(BUDGET)).toBe('Base ₹2,50,000 · Kite opening balance ₹2,60,000 − collateral ₹10,000 (collateral relation not verified)');
    expect(liveCashLine(BUDGET)).toBe('Kite cash ₹54,773 · read 09:29');
    const html = renderToStaticMarkup(<AccountFactsPanel budget={BUDGET} learn={false} />);
    const t = html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
    expect(t).toContain('Account facts');
    expect(t).toContain('Kite cash ₹54,773 · read 09:29');
    expect(t).toMatch(/lots the Kite cash allows/);
    expect(html).not.toMatch(/<input|<button/);
    expect(t).not.toMatch(/1R|[Dd]aily budget|[Cc]apital cap|your cap|binding|[Rr]isk per trade|streak|recommended|%/);
  });
  it('no margins read: base and cash are UNAVAILABLE with the reason, never a default figure', () => {
    expect(baseLine(BUDGET_NO_CASH)).toMatch(/^Base not available \(Kite margins unavailable/);
    expect(liveCashLine(BUDGET_NO_CASH)).toBe('Kite cash not available: Kite live cash unknown');
    expect(liveCashLine(null)).toBe('Kite cash not available: risk-budget unreadable');
    const html = renderToStaticMarkup(<AccountFactsPanel budget={null} budgetError="HTTP 502" learn={false} />);
    expect(html).toContain('Account facts unreadable: HTTP 502');
  });
});

// ── 4. Kite state, key hint, probes, redirect URL ───────────────────────────────────────────────────────────────────
describe('T-397 must-fix 3 and 4: Kite expiry, mid-day loss, redirect URL from configuration', () => {
  const phase = (id) => ({ id, times: TIMES });
  it('connected: valid until 06:00 tomorrow (Kite docs)', () => {
    const s = kiteTabView({ status: STATUS_OK, phase: phase('SESSION'), machineRole: 'live', now: ist('10:00') });
    expect(s.code).toBe('CONNECTED');
    expect(s.line).toContain('valid until 06:00 tomorrow (Kite Connect docs, read 8 Oct 2026)');
    expect(kiteValidUntil(ist('05:00'))).toBe('06:00 today');
  });
  it("T-2142: the login time comes from the server's connectedSince, never 'not reported' while it is sent", () => {
    const s = kiteTabView({ status: { ...STATUS_OK, connectedSince: '2026-10-08T02:17:47+00:00' }, phase: phase('SESSION'), machineRole: 'live', now: ist('10:00') });
    expect(s.line).toContain('logged in 8 Oct 2026, 07:47');
    expect(s.line).not.toContain('not reported');
    expect(kiteTabView({ status: STATUS_OK, phase: phase('SESSION'), machineRole: 'live', now: ist('10:00') }).line)
      .toContain('login time not recorded by the MarketMind server');
  });
  it('a session that dies mid-day says "log in again now" and that the capital base stays as read', () => {
    const s = kiteTabView({ status: STATUS_EXPIRED, phase: phase('SESSION'), machineRole: 'live', now: ist('11:02'), frozenAt: '09:02' });
    expect(s.code).toBe('ENDED_IN_SESSION');
    expect(s.banner).toBe("Kite session ended (noticed 11:02) · quotes, fills and positions stopped · today's capital base stays as read from 09:02 · log in again now (step 2, live PC).");
    expect(s.login).toBe('Log in again now');
    expect(s.banner).not.toMatch(/tomorrow/);
  });
  it('06:00 to the pre-open: log in before 09:00 (from the schedule)', () => {
    const s = kiteTabView({ status: STATUS_EXPIRED, phase: phase('EARLY'), machineRole: 'live', now: ist('07:30') });
    expect(s.banner).toBe("Log in before 09:00 so today's start-of-day cash can be read.");
  });
  it('dev PC hides step 2; unreadable status is not "disconnected"', () => {
    expect(kiteTabView({ status: STATUS_OK, machineRole: 'dev' })).toMatchObject({ code: 'DEV_PC', step2: false });
    expect(kiteTabView({ status: null, statusError: 'HTTP 503' }).line).toMatch(/not the same as disconnected/);
  });
  it('key hint has one labelled form; probe failures name a likely cause', () => {
    expect(keyHintText(KEY_HINT)).toBe('abcd···· (first 4 characters shown)');
    expect(keyHintText('')).toBe('none saved');
    expect(probeCause({ name: 'historical', ok: false, httpStatus: 403, message: 'Insufficient permission for that call.' })).toMatch(/plan contents UNVERIFIED/);
    expect(probeCause({ name: 'profile', ok: false, httpStatus: 403, message: 'Incorrect `api_key` or `access_token`.' })).toMatch(/log in again/);
  });
  it('the redirect URL is read from configuration (env first, then mia.conf); not set is NOT CONFIGURED', () => {
    expect(kiteRedirect({ env: { MIA_KITE_REDIRECT_URL: 'http://localhost:3000/kite-callback' } })).toMatchObject({ url: 'http://localhost:3000/kite-callback', source: 'MIA_KITE_REDIRECT_URL (environment)' });
    expect(kiteRedirect({ env: {}, miaConf: 'MIA_ROLE=live\nMIA_KITE_REDIRECT_URL="http://127.0.0.1:3000/kite-callback"\n' }).url).toBe('http://127.0.0.1:3000/kite-callback');
    expect(kiteRedirect({ env: {}, miaConf: '' })).toMatchObject({ url: null, source: 'not set' });
    expect(kiteRedirect({ env: { MIA_KITE_REDIRECT_URL: 'javascript:alert(1)' } }).url).toBeNull();
    expect(validRedirect('http://localhost:3000/settings')).toBeNull();
    expect(validRedirect('http://u:p@localhost:3000/kite-callback')).toBeNull();
    const html = renderToStaticMarkup(<RedirectUrl redirect={{ url: null, key: 'MIA_KITE_REDIRECT_URL', source: 'not set' }} />);
    expect(html).toContain('NOT CONFIGURED');
    expect(html).not.toContain('localhost:3000');
    expect(renderToStaticMarkup(<RedirectUrl redirect={CONFIG.kiteRedirect} />)).toContain('>Copy<');
  });
  it('uses the callback value explicitly passed from the live server process', () => {
    expect(runtimeKiteRedirect({ redirectUrl: 'http://localhost:3000/kite-callback' }))
      .toMatchObject({ url: 'http://localhost:3000/kite-callback', source: 'MIA_KITE_REDIRECT_URL (environment)' });
    expect(read('components/settings/server-config.js')).toMatch(/redirectUrl = process\.env\.MIA_KITE_REDIRECT_URL/);
  });
});

// ── 5. owner UI over localhost and Tailscale ─────────────────────────────────────────────────────────────────────
describe('Tailscale uses the full owner settings view', () => {
  it('renders the complete Settings and Kite credential flow for the private app entry point', () => {
    const html = renderToStaticMarkup(<SettingsView config={CONFIG} now={ist('10:00')}
      kite={{ data: STATUS_OK, error: '' }} budget={{ data: BUDGET, error: '' }} overview={{ data: OVERVIEW, error: '' }} />);
    expect(html).toContain('data-viewer="owner"');
    expect(html).toContain('CONNECTED');
    expect(html).toContain('Rules and limits');
    expect(html).not.toContain('Read-only (remote)');
  });
  it('server render is not a restricted remote placeholder', () => {
    const html = renderToStaticMarkup(withQuery(<Settings config={CONFIG} />));
    expect(html).toContain('data-viewer="owner"');
  });
  it('the PC view has the three steps, a password field and the configured redirect URL; dev PC hides step 2', () => {
    const html = renderToStaticMarkup(<SettingsView config={CONFIG} section="kite" now={ist('10:00')}
      kite={{ data: STATUS_OK, error: '' }} budget={{ data: BUDGET, error: '' }} overview={{ data: OVERVIEW, error: '' }} />);
    expect(html).toContain('type="password"');
    expect(html).toContain('http://localhost:3000/kite-callback');
    expect(html).toContain('abcd···· (first 4 characters shown)');
    expect(html).toContain('Saving a new key and secret ends the current session.');
    expect(html).toContain('Ends the API session and keeps the key and secret; prices and fills stop until step 2.');
    expect(html).toContain('href="/api/broker/kite/login"');
    expect(html).not.toMatch(/request_token|Paste/);
    const s = kiteTabView({ status: STATUS_OK, machineRole: 'dev' });
    const dev = renderToStaticMarkup(<KiteConnection state={s} status={STATUS_OK} redirect={CONFIG.kiteRedirect} cashLine="x" learn={false} />);
    expect(dev).not.toContain('href="/api/broker/kite/login"');
    expect(dev).toContain('Never log in here');
  });
});

// ── 6. the switch ───────────────────────────────────────────────────────────────────────────────────────────────────
describe('T-1198: one Settings layout (the v1 page and its ?settings= switch are retired)', () => {
  it('renders nothing until mounted, then Settings v2', () => {
    expect(renderToStaticMarkup(withQuery(<AfterMount><Settings config={CONFIG} /></AfterMount>))).toBe('');
    const v2 = renderToStaticMarkup(withQuery(<AfterMount initialMounted><Settings config={CONFIG} /></AfterMount>));
    expect(v2).toContain('data-viewer=');
    expect(v2).not.toContain('Try the new Settings layout');
  });
});

// ── 6. owner review 17 Oct (Saturday): anchors, the cash-close label, the release rule, plain words ────────────────
describe('owner 17 Oct: Settings shows times and plain words', () => {
  // the shape settings_overview.resolve_anchors returns on Sat 17 Oct (next session Mon 19 Oct, CAS era)
  const RES = (fields) => ({ session_date: '2026-10-19', session_is_today: false, era: 'NSE-CAS-2026-08', fields });
  const ANCHORED = [
    row('limits.last_entry_time', 'INDEX.close', 'ENFORCED', { resolved: RES({ '': { anchor: 'INDEX.close', time: '15:15' } }) }),
    row('alerts.early_exit.time_stop', { enabled: true, last_exit_ist: 'INDEX.close', minutes_before: 20 }, 'ADVISORY',
      { resolved: RES({ last_exit_ist: { anchor: 'INDEX.close', time: '15:15' } }) }),
    row('rules.risk_gate_details', { ...GATE, equity_entry_cutoff_minutes_before_close: 0 }, 'ENFORCED'),
    row('ops.freeze_start', '08:15', 'ENFORCED'), row('ops.freeze_end', '15:45', 'ENFORCED'),
  ];
  const CAS = { ...TIMES, auction: [915, 935] };
  it('an anchor value shows its resolved time; the anchor name is only in the tooltip', () => {
    const by = Object.fromEntries(keyRows(ANCHORED, { times: CAS }).map(r => [r.key, r]));
    expect(by['limits.last_entry_time']).toMatchObject({ value: '15:15', rec: 'next session, Mon, 19 Oct' });
    expect(by['limits.last_entry_time'].title).toMatch(/session-schedule anchor INDEX\.close/);
    expect(by['alerts.early_exit.time_stop']).toMatchObject({ value: '15:15', rec: 'next session, Mon, 19 Oct' });
    expect(by['limits.last_entry_time'].chip.code).toBe('OVERRIDE');   // ENFORCED in the registry since T-905
    const html = renderToStaticMarkup(<RulesRegistry overview={{ settings: ANCHORED }} rows={keyRows(ANCHORED, { times: CAS })} learn={false} />);
    const visible = html.replace(/<[^>]+>/g, ' ');
    expect(visible).not.toMatch(/INDEX\.close|policy/);
    expect(html).toMatch(/title="[^"]*INDEX\.close/);
    // an anchor the server did not resolve is UNAVAILABLE, never the raw anchor
    expect(anchoredTime(row('limits.last_entry_time', 'INDEX.close', 'ENFORCED')).text).toMatch(/^not available/);
    expect(anchoredTime(row('limits.last_entry_time', '14:45', 'ENFORCED')).text).toBe('14:45');
    expect(registryValue(ANCHORED[0])).toBe('15:15');
    expect(registryValue(ANCHORED[1])).toBe('enabled: true, last_exit_ist: 15:15, minutes_before: 20');
  });
  it('the equity cut-off names the end of continuous cash trading and the closing auction, never "cash close"', () => {
    const by = Object.fromEntries(keyRows(ANCHORED, { times: CAS }).map(r => [r.key, r]));
    expect(by.equity_cutoff.value).toBe('15:15 (continuous cash trading ends at 15:15; closing auction 15:15-15:35)');
    expect(by.equity_cutoff.value).not.toMatch(/cash close|0 min/);
  });
  it('the release rule is one text, built from deploy/ops.conf through the registry (HH:MM or G9 schedule anchors)', () => {
    expect(releaseRule(ANCHORED).plain).toBe('No changes from 08:15 IST to 15:45 IST on trading days; releases any other time, after the release checks pass.');
    const anchors = [{id: 'ops.freeze_start', value: 'CM_CAS.open-60m'}, {id: 'ops.freeze_end', value: 'FO.close+5m'}];
    expect(releaseRule(anchors).plain).toBe('No changes from 60 min before the cash open to 5 min after the F&O close on trading days; releases any other time, after the release checks pass.');
    // T-1819 (live 29 Oct): the window the server resolved is shown as clock times; a missing window never says 'unreadable'
    const TODAY = (time) => ({ session_date: '2026-10-29', session_is_today: true, era: 'NSE-CAS-2026-08', fields: { '': { anchor: 'x', time } } });
    const resolved = [{ ...anchors[0], resolved: TODAY('08:15') }, { ...anchors[1], resolved: TODAY('15:45') }];
    expect(releaseRule(resolved).plain).toBe('No changes from 60 min before the cash open to 5 min after the F&O close on trading days (today 08:15 to 15:45 IST); releases any other time, after the release checks pass.');
    for (const missing of [[], [{id: 'ops.freeze_start', value: 'XX.open-60m'}, anchors[1]], [{id: 'ops.freeze_start', value: null}, {id: 'ops.freeze_end', value: null}]]) {
      const rule = releaseRule(missing);
      expect(rule.plain).toMatch(/whole trading day counts as frozen/);
      expect(JSON.stringify(rule)).not.toMatch(/unreadable|not available|Update MarketMind/);
    }
    const items = glossaryItems(ANCHORED);
    expect(items.filter(([t]) => t === 'Release window')).toHaveLength(1);
    const all = JSON.stringify([GLOSSARY, items]);
    expect(all).not.toMatch(/15:45-20:00|08:30/);
    const html = renderToStaticMarkup(<SettingsView config={CONFIG} now={ist('10:00')} section="rules"
      kite={{ data: STATUS_OK, error: '' }} budget={{ data: BUDGET, error: '' }} overview={{ data: { settings: ANCHORED }, error: '' }} />);
    expect(html).not.toMatch(/15:45-20:00|08:30/);
    expect(html.match(/No changes from 08:15 IST to 15:45 IST on trading days/g)).toHaveLength(1);   // one place: the glossary
    expect(html).toContain('Settings are changed through the validated route outside the change freeze, not here.');
  });
  it('plainWords drops ticket and decision ids from visible text and keeps them as refs', () => {
    expect(plainWords('Removed (T-882): no personal limit.')).toEqual({ text: 'Removed: no personal limit.', refs: ['T-882'] });
    expect(plainWords('blocks without a reason (T-362, B-004).').text).toBe('blocks without a reason.');
    expect(plainWords('Retired settings are removed (T-400 section 10).').text).toBe('Retired settings are removed.');
    expect(plainWords('disabled until live evidence, T-345.').text).toBe('disabled until live evidence.');
    expect(plainWords('T-362 / D-006: the limits were removed').text).toBe('the limits were removed');
    expect(plainWords('Kite margins (read-only); T-882').text).toBe('Kite margins (read-only)');
    expect(plainWords('no new ideas inside E-4 (T-598)').text).toBe('no new ideas inside E-4');
    expect(plainWords('no ids here')).toEqual({ text: 'no ids here', refs: [] });
  });
  it('no ticket or decision id is visible anywhere on the Rules section, the glossary or the footer', () => {
    const ID = /(?:T|R|D|Q|S|L|B)-\d{3}/;
    const rows = [...SETTINGS, ...ANCHORED, row('limits.max_entries', null, 'NOT_ENFORCED',
      { label: 'Personal entry-count limit: removed (T-882)', meaning: 'Removed (T-882): no personal limit (D-006).' })];
    const html = renderToStaticMarkup(<SettingsView config={CONFIG} now={ist('10:00')} section="rules"
      kite={{ data: STATUS_OK, error: '' }} budget={{ data: BUDGET, error: '' }} overview={{ data: { settings: rows }, error: '' }} />);
    const visible = html.replace(/<[^>]+>/g, ' ');
    expect(visible).not.toMatch(ID);
    expect(Object.values(FACTS_TEXT).join(' ')).not.toMatch(ID);
    expect(html).toMatch(/title="References: T-882"/);   // kept for developers
  });
});

// T-1080 (RECURRING) root cause: while the Kite status loaded it read as UNREADABLE (attention), the page opened on
// Kite and jumped to Rules when the status arrived. Loading is its own state and picks no section.
describe('T-1080 settings section while the Kite status loads', () => {
  it('loading is LOADING (no attention), not UNREADABLE; an error is still UNREADABLE', () => {
    const loading = kiteTabView({ status: null, loading: true, phase: null, machineRole: 'live', now: ist('10:00') });
    expect([loading.code, loading.attention]).toEqual(['LOADING', false]);
    expect(kiteTabView({ status: null, statusError: 'timeout', loading: true, phase: null, machineRole: 'live', now: ist('10:00') }).code).toBe('UNREADABLE');
  });
  it('no section is selected or shown until the status is known; then the default appears', () => {
    const view = kite => renderToStaticMarkup(<SettingsView config={CONFIG} now={ist('10:00')} kite={kite}
      budget={{ data: BUDGET, error: '' }} overview={{ data: OVERVIEW, error: '' }} />);
    expect(view({ data: null, error: '', loading: true })).not.toContain('aria-current="true"');
    expect(view({ data: STATUS_OK, error: '' })).toContain('aria-current="true"');
  });
});
