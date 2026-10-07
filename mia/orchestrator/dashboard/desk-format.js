"use strict";
// T-389.3: shared formatting helpers of the Orchestrator desk. Moved out of ideas-view.js WITHOUT behaviour change so the
// current layout (ideas-view.js) and the new desk (desk-model.js / desk-v2.js, T-389) use the same words and numbers.
// Pure functions only: no DOM, no fetch, no storage. Loaded before ideas-view.js (window.MIA_FMT); node tests require()
// it directly. Decision support only: nothing here sizes, approves or orders anything.
(function (root) {
  // T-389 performance: the formatters are built once (Intl objects are costly to create). Same locales and options as
  // the toLocale*String calls they replace, so the output is identical (ECMA-402: toLocaleString = Intl.*Format.format).
  const NF_MONEY = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 2});
  const NF_PRICE = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const NF_WHOLE = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 0});
  const DT_IST = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false});
  const DT_HHMM = new Intl.DateTimeFormat('en-IN', {timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false});
  const DT_DAY = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit'});
  const DT_DDMON = new Intl.DateTimeFormat('en-GB', {timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short'});
  const num = v => typeof v === 'number' && Number.isFinite(v);
  const money = v => num(v) ? `₹${NF_MONEY.format(v)}` : '—';
  const price = v => num(v) ? NF_PRICE.format(v) : '—';
  const signedMoney = v => num(v) ? `${v > 0 ? '+' : v < 0 ? '−' : ''}₹${NF_WHOLE.format(Math.abs(v))}` : '—';
  const ist = iso => DT_IST.format(new Date(iso));
  const hhmm = iso => (iso && !Number.isNaN(Date.parse(iso))) ? DT_HHMM.format(new Date(iso)) : '—';
  const words = s => String(s || '').replaceAll('_', ' ');
  // T-254: one date/time vocabulary (IST). HH:MM today, "05 Oct 11:35" on another day; never a bare time that could
  // belong to two sessions (FT-18).
  const istDay = iso => (iso && !Number.isNaN(Date.parse(iso))) ? DT_DAY.format(new Date(iso)) : '';
  const todayIst = () => DT_DAY.format(new Date());
  const stamp = iso => {
    if (!iso || Number.isNaN(Date.parse(iso))) return '—';
    return istDay(iso) === todayIst() ? hhmm(iso)
      : `${DT_DDMON.format(new Date(iso))} ${hhmm(iso)}`;
  };
  const tsOf = iso => Date.parse(iso) || 0;
  // User 5 Oct: names as Zerodha Kite shows them.
  const kiteName = c => (c && (c.display_name || c.label)) || '';
  const kiteExpiry = iso => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
    if (!m) return null;
    const day = Number(m[3]);
    const suffix = day % 100 >= 11 && day % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'}[day % 10] || 'th');
    return `${day}${suffix} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][Number(m[2]) - 1]}`;
  };
  // Queue classification (mirrors monitor.queue_kind on the server; the replay queue comes straight from /inbox).
  const LIFECYCLE_RE = /(TARGET(?:_\d+)?_HIT|STOP_HIT|TRAILING|TRAIL_|EXPIRED|INVALID|STOP_MOVED|STOP_TRAIL)/;
  const queueKind = item => {
    const type = String(item.payload?.event_type || '');
    if (item.category === 'INDEX_PLAN' || item.category === 'WATCHLIST' || type === 'WATCHLIST') return 'watch';
    return LIFECYCLE_RE.test(type) ? 'lifecycle' : 'entry';
  };
  const itemTimeIso = item => item.event_at || item.received_at;
  // Contract lot size straight from the payload (contract.lot_size / lot_size / the quote block's lot size); never assumed.
  const lotOf = (...cands) => { for (const v of cands) { const n = Number(v); if (Number.isFinite(n) && n > 0) return n; } return null; };
  // T-335: the idea / position `stop` is the CURRENT stop; the stop at entry is `initial_stop`.
  const initialStopText = o => (o && o.stop_trailed && num(o.initial_stop) ? `Initial stop ${price(o.initial_stop)}` : '');
  const levelsIssueText = o => (o && o.levels_valid === false && o.levels_issue
    ? (o.levels_issue === 'LEVELS_NOT_PRICED' ? 'Levels not priced yet' : `Invalid levels: ${words(o.levels_issue).toLowerCase()}`) : '');
  // T-181 / T-198 / T-363 (S-013): the REAL risk-gate verdict. PASS only when every check ran; any unavailable check makes
  // it UNAVAILABLE (incomplete), never green. BLOCKED when a check failed.
  function gateVerdict(g) {
    const checks = g.checks || [];
    const unavailable = checks.filter(c => c.status === 'UNAVAILABLE').length;
    const ran = checks.filter(c => c.status === 'PASS' || c.status === 'FAIL').length;
    if (g.verdict === 'BLOCK') return {text: 'BLOCKED', cls: 'block', unavailable, ran, total: checks.length};
    if (unavailable || g.verdict === 'UNAVAILABLE') return {text: 'UNAVAILABLE', cls: 'na', unavailable, ran, total: checks.length};
    if (g.verdict === 'PASS') return {text: 'PASS', cls: 'pass', unavailable, ran, total: checks.length};
    return {text: String(g.verdict || 'UNAVAILABLE'), cls: 'na', unavailable, ran, total: checks.length};
  }
  const gateValue = (v, unit) => v == null ? '—' : unit === 'rupees' ? money(v) : unit === 'percent' ? `${v}%`
    : unit === 'ratio' && typeof v === 'number' ? v.toFixed(2) : `${typeof v === 'number' ? v.toLocaleString('en-IN') : v}${unit && unit !== 'IST' ? ` ${unit}` : ''}`;
  // T-190 backtest wording helpers (REAL_OPTION and MODELLED numbers are never mixed).
  const BT_LAYER = {'REAL_OPTION|minute': 'Real option 1m', 'MODELLED|5minute': 'Modelled 5m', 'MODELLED|minute': 'Modelled 1m'};
  const btMonth = d => d ? new Date(`${d}T00:00:00`).toLocaleDateString('en-IN', {month: 'short', year: '2-digit'}) : '?';
  const btStats = s => s && s.n ? `n ${s.n} · T1 ${Math.round(s.t1_rate * 100)}% · ${money(s.expectancy_rupees)}/lot` : 'n 0';
  // T-278 / T-318 / T-335: server blockers (blocked_by LIQUIDITY_THIN / LIQUIDITY_NO_QUOTE / INVALID_LEVELS); no override.
  function approveBlockReason(item) {
    const codes = Array.isArray(item.blocked_by) ? item.blocked_by.filter(Boolean) : [];
    if (!codes.length) return '';
    return codes.map(code => {
      if (code === 'INVALID_LEVELS') return `Invalid levels${item.levels_issue ? `: ${words(item.levels_issue).toLowerCase()}` : ''} (stop below entry below Target 1 for a buy)`;
      if (code.startsWith('LIQUIDITY_')) {
        const why = (item.liquidity?.reasons || []).filter(Boolean).join('; ');
        return `${code === 'LIQUIDITY_NO_QUOTE' ? 'No usable live quote' : 'Quote too thin'}${why ? `: ${why}` : ''}`;
      }
      return words(code).toLowerCase();
    }).join(' · ');
  }
  const pctText = v => (num(v) ? `${v.toFixed(2)}%` : '—');
  const lotsText = v => (num(v) ? v.toLocaleString('en-IN', {maximumFractionDigits: 1}) : '—');
  const ageText = s => num(s) ? (s < 90 ? `${Math.round(s)}s` : `${Math.round(s / 60)}m`) : '';
  const leftText = iso => {
    const t = Date.parse(iso);
    if (Number.isNaN(t)) return 'no lapse time';
    const mins = Math.round((t - Date.now()) / 60000);
    return mins > 0 ? `lapses ${hhmm(iso)} · ${mins >= 60 ? `${Math.floor(mins / 60)}h ${mins % 60}m` : `${mins} min`} left` : `lapses ${hhmm(iso)} · due now`;
  };

  const MIA_FMT = Object.freeze({num, money, price, signedMoney, ist, hhmm, words, istDay, todayIst, stamp, tsOf, kiteName, kiteExpiry,
    LIFECYCLE_RE, queueKind, itemTimeIso, lotOf, initialStopText, levelsIssueText, gateVerdict, gateValue, BT_LAYER, btMonth, btStats,
    approveBlockReason, pctText, lotsText, ageText, leftText});
  if (typeof module !== 'undefined' && module.exports) module.exports = MIA_FMT;
  if (root) root.MIA_FMT = MIA_FMT;
})(typeof window !== 'undefined' ? window : null);
