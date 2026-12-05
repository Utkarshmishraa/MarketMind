// T-397 / T-2507: the Kite connection (System › Kite and accounts) and the security fixes of the Kite login: the request
// token is consumed and stripped from the address bar; the enforcement chips of Every setting (System › Storage and
// settings) that say whether an override is possible; anchored times, the release rule and plain words. The Kite tab's
// account facts, key-rule table and section list are gone (T-2507: cash is the Ideas Size card's, every setting is one list).
// Every figure below is a FIXTURE (SIMULATED), not live data.
import { readFileSync } from 'node:fs';
import { kiteValidUntil } from '../lib/kite-state';
import { servedItem } from './support/served-readiness.js';
import { join } from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';
import { consumeRequestToken, stripKiteParams } from '../app/kite-callback/consume.js';
import { CallbackView } from '../app/kite-callback/CallbackView.jsx';
import { KiteConnection, KiteHelp, RedirectUrl } from '../components/settings/KiteSection.jsx';
import {
  anchoredTime, enforcementChip, gateBlock, keyHintText, kiteTabView, plainWords, probeCause,
} from '../components/settings/model.js';
import { CHIP_GLOSSARY, glossaryItems, releaseRule } from '../components/settings/teaching.js';
import { kiteRedirect, runtimeKiteRedirect, validRedirect } from '../components/settings/server-config.js';
import { SettingsList, SettingsWords } from '../components/system/EverySetting.jsx';
import { settingsGroups } from '../components/system/model.js';
const listOf = settings => renderToStaticMarkup(<SettingsList overview={{ data: { settings }, isError: false, isPending: false }} />);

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
const TIMES = { preopen: [540, 555], open: 555, cmClose: 915, foCont: [555, 940], indexFrozen: [915, 935] };
const STATUS_OK = { connected: true, hasApiKey: true, hasAccessToken: true, tokenExpired: false, apiKeyHint: KEY_HINT };
const STATUS_EXPIRED = { connected: false, hasApiKey: true, hasAccessToken: true, tokenExpired: true, apiKeyHint: KEY_HINT };
// T-2514: the Kite tab words the server's kite item (the one Kite reading); the broker body adds only its details
const LIVE = servedItem('kite');
const EXPIRED = servedItem('kite', { state: 'expired', level: 'act', words: 'Kite login needed: the token has expired' });
const DEV = servedItem('kite', { state: 'dev', machine: 'dev', words: 'Dev PC: no Kite login, by design' });
const CONFIG = { lan: false, machine: { role: 'live', source: 'MARKETMIND_ROLE (environment)' }, kiteRedirect: { url: 'http://localhost:3000/kite-callback', key: 'MARKETMIND_KITE_REDIRECT_URL', source: 'MARKETMIND_KITE_REDIRECT_URL (environment)' }, schedule: null, calendar: null };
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
        expect(html).toContain('href="/api/kite/login"');
      }
    }
  });
  it('no paste fallback and no token display remain in either page (source guard)', () => {
    const callback = read('app/kite-callback/page.jsx') + read('app/kite-callback/CallbackView.jsx');
    expect(callback).not.toMatch(/clipboard|setToken|\{token\}|Paste it into Settings/);
    expect(callback).toMatch(/consumeRequestToken\(window\)/);
    expect(read('app/kite-callback/layout.jsx')).toMatch(/referrer: 'no-referrer'/);
    // T-1198: System › Accounts (was the v1 Settings page) handles no Kite login at all; the Kite tab does.
    const accounts = ['AccountsCard.jsx', 'AccountItem.jsx', 'AddAccountForm.jsx', 'broker-meta.js'].map(f => read(`components/system/accounts/${f}`)).join('\n');
    expect(accounts).not.toMatch(/request_token|consumeRequestToken|kite-request-token|Paste request_token|paste and click promptly/);
    expect(accounts).not.toMatch(/http:\/\/localhost:3000\/kite-callback/);   // redirect URL comes from configuration
  });
});

// ── 2. enforcement chips ────────────────────────────────────────────────────────────────────────────────────────────
describe('T-397 must-fix 6: chips say whether an override is possible', () => {
  const gate = gateBlock(SETTINGS);
  const chip = (id) => enforcementChip(SETTINGS.find(r => r.id === id), gate);
  it('never overridable vs override with a written reason, read from risk.yaml idea_gate', () => {
    expect(chip('rules.min_days_to_expiry_option')).toMatchObject({ code: 'NEVER', label: 'Blocks · no override' });
    expect(chip('rules.approval_quote').code).toBe('NEVER');
    expect(chip('rules.max_premium_chase_pct')).toMatchObject({ code: 'OVERRIDE', label: 'Blocks · unless you write a reason (10+ characters)' });
    expect(chip('rules.max_spread_pct').code).toBe('OVERRIDE');
  });
  it('advisory, advisory off, not blocking, not enforced, broker fact, environment only, fail closed', () => {
    expect(chip('limits.capital_base')).toMatchObject({ code: 'ADVISORY', label: 'Warns only' });
    expect(chip('limits.guardrails_enabled')).toMatchObject({ code: 'ADVISORY_OFF', label: 'Warns only · off' });
    expect(chip('rules.min_risk_reward').code).toBe('NOT_BLOCKING');
    expect(chip('rules.stock_options')).toMatchObject({ code: 'NOT_ENFORCED', label: 'No effect' });
    expect(chip('limits.broker_rules').label).toBe('Broker fact');
    expect(chip('rules.risk_gate_mode').label).toBe('Blocks when unsure');
    expect(enforcementChip({ id: 'x.y' }, gate).code).toBe('UNKNOWN');
  });
  it('the override rule is never assumed when risk.yaml idea_gate is unreadable', () => {
    expect(enforcementChip(SETTINGS.find(r => r.id === 'rules.max_spread_pct'), null).label).toMatch(/override rule not known/);
  });
  it('Every setting shows each row with its chip (one list; T-2507 the Kite tab table is gone)', () => {
    const html = listOf(SETTINGS);
    expect(html).toContain('data-chip="NEVER"');
    expect(html).toContain('data-chip="OVERRIDE"');
    expect(html).toContain('data-chip="BROKER"');
    expect(settingsGroups(SETTINGS).flatMap(g => g.rows)).toHaveLength(SETTINGS.length);
  });
});

describe('T-1080: Accounts and imports leaves Kite details to the Kite tab', () => {
  it('removes the duplicate Kite connection copy and keeps the documented 06:00 expiry on the Kite tab', () => {
    const accounts = ['AccountsCard.jsx', 'AccountItem.jsx', 'AddAccountForm.jsx', 'broker-meta.js'].map(f => read(`components/system/accounts/${f}`)).join('\n');
    const kiteTab = read('components/settings/KiteSection.jsx') + read('components/settings/teaching.js');
    expect(accounts).not.toContain('Zerodha Direct API');
    expect(accounts).not.toContain('midnight IST');
    expect(kiteTab).toContain('Session expiry:');
    expect(kiteTab).not.toContain('midnight IST');
  });
});

// ── 4. Kite state, key hint, probes, redirect URL ───────────────────────────────────────────────────────────────────
describe('T-397 must-fix 3 and 4: Kite expiry, mid-day loss, redirect URL from configuration', () => {
  const phase = (id) => ({ id, times: TIMES });
  it('connected: valid until 06:00 tomorrow (Kite docs)', () => {
    const s = kiteTabView({ item: LIVE, status: STATUS_OK, phase: phase('SESSION'), now: ist('10:00') });
    expect(s.code).toBe('CONNECTED');
    expect(s.validUntil).toBe('06:00 tomorrow');
    expect(s.line).toContain('valid until 06:00 tomorrow (Kite Connect docs, read 8 Oct 2026)');
    expect(kiteValidUntil(ist('05:00'))).toBe('06:00 today');
  });
  it("T-2142: the login time comes from the server's connectedSince, never 'not reported' while it is sent", () => {
    const s = kiteTabView({ item: LIVE, status: { ...STATUS_OK, connectedSince: '2026-10-08T02:17:47+00:00' }, phase: phase('SESSION'), now: ist('10:00') });
    expect(s.line).toContain('logged in 8 Oct 2026, 07:47');
    expect(s.line).not.toContain('not reported');
    expect(kiteTabView({ item: LIVE, status: STATUS_OK, phase: phase('SESSION'), now: ist('10:00') }).line)
      .toContain('login time not recorded by the MarketMind server');
  });
  it('a session that dies mid-day says "log in again now" (T-2507: no cash words on the Kite tab)', () => {
    const s = kiteTabView({ item: EXPIRED, status: STATUS_EXPIRED, phase: phase('SESSION'), now: ist('11:02') });
    expect(s.code).toBe('ENDED_IN_SESSION');
    expect(s.banner).toBe('Kite session ended 11:02 · quotes, fills, positions stopped · log in (step 2, live PC)');
    expect(s.login).toBe('Log in again now');
    expect(s.banner).not.toMatch(/tomorrow/);
  });
  it('06:00 to the pre-open: log in before 09:00 (from the schedule)', () => {
    const s = kiteTabView({ item: EXPIRED, status: STATUS_EXPIRED, phase: phase('EARLY'), now: ist('07:30') });
    expect(s.banner).toBe("Log in before 09:00 so today's start-of-day cash can be read.");
  });
  it('dev PC hides step 2; unreadable status is not "disconnected"', () => {
    expect(kiteTabView({ item: DEV, status: null })).toMatchObject({ code: 'DEV_PC', step2: false });
    expect(kiteTabView({ item: null, error: 'HTTP 503' }).line).toMatch(/not the same as disconnected/);
  });
  it('key hint has one labelled form; probe failures name a likely cause', () => {
    expect(keyHintText(KEY_HINT)).toBe('saved on this machine (no characters shown)');
    expect(keyHintText(KEY_HINT)).not.toContain('abcd');   // T-4315: no key character is shown
    expect(keyHintText('')).toBe('none saved');
    expect(probeCause({ name: 'historical', ok: false, httpStatus: 403, message: 'Insufficient permission for that call.' })).toMatch(/the plan may not include it \(not checked\)/);
    expect(probeCause({ name: 'profile', ok: false, httpStatus: 403, message: 'Incorrect `api_key` or `access_token`.' })).toMatch(/log in again/);
  });
  it('the redirect URL is read from configuration (env first, then mia.conf); not set is NOT CONFIGURED', () => {
    expect(kiteRedirect({ env: { MARKETMIND_KITE_REDIRECT_URL: 'http://localhost:3000/kite-callback' } })).toMatchObject({ url: 'http://localhost:3000/kite-callback', source: 'MARKETMIND_KITE_REDIRECT_URL (environment)' });
    expect(kiteRedirect({ env: {}, miaConf: 'MARKETMIND_ROLE=live\nMARKETMIND_KITE_REDIRECT_URL="http://127.0.0.1:3000/kite-callback"\n' }).url).toBe('http://127.0.0.1:3000/kite-callback');
    expect(kiteRedirect({ env: {}, miaConf: '' })).toMatchObject({ url: null, source: 'not set' });
    expect(kiteRedirect({ env: { MARKETMIND_KITE_REDIRECT_URL: 'javascript:alert(1)' } }).url).toBeNull();
    expect(validRedirect('http://localhost:3000/settings')).toBeNull();
    expect(validRedirect('http://u:p@localhost:3000/kite-callback')).toBeNull();
    const html = renderToStaticMarkup(<RedirectUrl redirect={{ url: null, key: 'MARKETMIND_KITE_REDIRECT_URL', source: 'not set' }} />);
    expect(html).toContain('NOT CONFIGURED');
    expect(html).not.toContain('localhost:3000');
    expect(renderToStaticMarkup(<RedirectUrl redirect={CONFIG.kiteRedirect} />)).toContain('>Copy<');
  });
  it('uses the callback value explicitly passed from the live server process', () => {
    expect(runtimeKiteRedirect({ redirectUrl: 'http://localhost:3000/kite-callback' }))
      .toMatchObject({ url: 'http://localhost:3000/kite-callback', source: 'MARKETMIND_KITE_REDIRECT_URL (environment)' });
    expect(read('components/settings/server-config.js')).toMatch(/redirectUrl = process\.env\.MARKETMIND_KITE_REDIRECT_URL/);
  });
});

// ── 5. the Kite connection card (System › Kite and accounts) ─────────────────────────────────────────────────────
describe('the Kite connection card', () => {
  it('has the three steps, a password field and the configured redirect URL; no cash line; dev PC hides step 2', () => {
    const state = kiteTabView({ item: LIVE, status: STATUS_OK, phase: { id: 'SESSION', times: TIMES }, now: ist('10:00') });
    const html = renderToStaticMarkup(<KiteConnection state={state} status={STATUS_OK} redirect={CONFIG.kiteRedirect} />);
    expect(html).toContain('type="password"');
    expect(html).toContain('http://localhost:3000/kite-callback');
    expect(html).toContain('saved on this machine (no characters of it are shown)');
    expect(html).not.toContain('abcd');
    // T-2532: the steps' notes are the card's drawer (KiteHelp), not paragraphs on its face
    const help = renderToStaticMarkup(<KiteHelp redirect={CONFIG.kiteRedirect} />);
    expect(help).toContain('Saving a new key and secret ends the current session.');
    expect(help).toContain('Ends the API session and keeps the key and secret; prices and fills stop until step 2.');
    expect(html).not.toMatch(/>[^<]*Saving a new key and secret ends[^<]*</);
    expect(html).toContain('href="/api/kite/login"');
    expect(html).not.toMatch(/request_token|Paste|start-of-day cash|Kite cash/);
    const s = kiteTabView({ item: DEV, status: null });
    const dev = renderToStaticMarkup(<KiteConnection state={s} status={STATUS_OK} redirect={CONFIG.kiteRedirect} />);
    expect(dev).not.toContain('href="/api/kite/login"');
    expect(dev).toContain('Never log in here');
    expect(renderToStaticMarkup(<KiteHelp redirect={CONFIG.kiteRedirect} />)).toContain('A login there logs the live machine out.');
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
    const rows = settingsGroups(ANCHORED).flatMap(g => g.rows);
    const by = Object.fromEntries(rows.map(r => [r.key, r]));
    expect(by['limits.last_entry_time'].text).toBe('15:15 next session, Mon 19 Oct');
    expect(by['limits.last_entry_time'].hover).toMatch(/session-schedule anchor INDEX\.close/);
    expect(by['limits.last_entry_time'].chip.code).toBe('OVERRIDE');   // ENFORCED in the registry since T-905
    const html = listOf(ANCHORED);
    const visible = html.replace(/<[^>]+>/g, ' ');
    expect(visible).not.toMatch(/INDEX\.close|policy/);
    expect(html).toMatch(/title="[^"]*INDEX\.close/);
    // an anchor the server did not resolve is not available, never the raw anchor
    expect(anchoredTime(row('limits.last_entry_time', 'INDEX.close', 'ENFORCED')).text).toMatch(/^not available/);
    expect(anchoredTime(row('limits.last_entry_time', '14:45', 'ENFORCED')).text).toBe('14:45');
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
      expect(rule.plain).toMatch(/its times did not load, so the whole trading day counts/);
      expect(JSON.stringify(rule)).not.toMatch(/unreadable|not available|Update MarketMind/);
    }
    const items = glossaryItems(ANCHORED);
    expect(items.filter(([t]) => t === 'Release window')).toHaveLength(1);
    const all = JSON.stringify([CHIP_GLOSSARY, items]);
    expect(all).not.toMatch(/15:45-20:00|08:30/);
    // T-2507: the words of Every setting (its drawer): the chips and the release rule, once
    const html = renderToStaticMarkup(<SettingsWords rows={ANCHORED} />);
    expect(html.match(/No changes from 08:15 IST to 15:45 IST on trading days/g)).toHaveLength(1);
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
  it('no ticket or decision id is visible anywhere on Every setting or its words', () => {
    const ID = /\b(?:T|R|D|Q|S|L|B)-\d{3}/;
    const rows = [...SETTINGS, ...ANCHORED, row('limits.max_entries', null, 'NOT_ENFORCED',
      { label: 'Personal entry-count limit: removed (T-882)', meaning: 'Removed (T-882): no personal limit (D-006).' })];
    const html = listOf(rows) + renderToStaticMarkup(<SettingsWords rows={rows} />);
    const visible = html.replace(/<[^>]+>/g, ' ');
    expect(visible).not.toMatch(ID);
  });
});

// T-1080 (RECURRING) root cause: while the Kite status loaded it read as UNREADABLE (attention). Loading is its own state.
describe('T-1080 settings section while the Kite status loads', () => {
  it('loading is LOADING (no attention), not UNREADABLE; an error is still UNREADABLE', () => {
    const loading = kiteTabView({ item: null, loading: true, phase: null, now: ist('10:00') });
    expect([loading.code, loading.attention]).toEqual(['LOADING', false]);
    expect(kiteTabView({ item: null, error: 'timeout', loading: true, phase: null, now: ist('10:00') }).code).toBe('UNREADABLE');
  });
});
