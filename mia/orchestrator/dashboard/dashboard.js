// Market Inteli Assist — Dashboard v2
'use strict';

const REFRESH_INTERVAL = 30;   // seconds between auto-refreshes
const API_BASE = '';            // same origin

let countdownTimer = null;
let secondsLeft = REFRESH_INTERVAL;
let isRefreshing = false;

// ── Clock ────────────────────────────────────────────────────────────────────
// R-101: the ONE clock of the page, "12:23 · 6 Oct 2026" (IST), and "refreshed 15 s ago" beside the single refresh control.
let lastRefreshedAt = 0;
function tickClock() {
  const now = new Date();
  const hm = now.toLocaleTimeString('en-GB', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false });
  const day = now.toLocaleDateString('en-GB', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric' });
  const text = `${hm} · ${day}`;
  const clock = document.getElementById('ist-clock');
  if (clock.textContent !== text) clock.textContent = text;
  const ago = document.getElementById('refreshed-ago');
  if (ago) {
    const s = lastRefreshedAt ? Math.max(0, Math.round((Date.now() - lastRefreshedAt) / 1000)) : null;
    const label = s == null ? 'not refreshed yet' : s < 60 ? `refreshed ${s} s ago` : `refreshed ${Math.floor(s / 60)} min ago`;
    if (ago.textContent !== label) ago.textContent = label;
    ago.dataset.stale = String(s != null && s > 90);
  }
}
// BANKNIFTY level for the header (Kite via MIA Insight data); an unavailable feed shows a dash, never a guess.
function renderBankNifty(body) {
  const row = (body?.indices || []).find(r => r && r.symbol === 'BANKNIFTY');
  const price = document.getElementById('bn-price'), change = document.getElementById('bn-change');
  if (!price || !change) return;
  const real = v => typeof v === 'number' && Number.isFinite(v);
  price.textContent = real(row?.last) ? row.last.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : '—';
  if (real(row?.change) && real(row?.percent_change)) {
    change.textContent = `${row.change >= 0 ? '+' : '−'}${Math.abs(row.change).toFixed(2)}`;   // same form as NIFTY; % in the tooltip
    change.title = `${row.percent_change >= 0 ? '+' : '−'}${Math.abs(row.percent_change).toFixed(2)}% on the previous close`;
    change.className = `price-change ${row.change >= 0 ? 'up' : 'down'}`;
  } else { change.textContent = '—'; change.className = 'price-change'; }
  const verdict = body?.orchestrator || {};
  const box = document.getElementById('bn-quote');
  // An unavailable provider answers 200 with status UNAVAILABLE and no rows: the dashes above stand, the reason goes in the tooltip.
  if (box) box.title = `BANK NIFTY · ${verdict.label || 'Kite via MIA Insight data'}${verdict.note ? ' · ' + verdict.note : ''}${row?.timestamp ? ` · as of ${window.MIA_FMT.stamp(row.timestamp)} IST` : ''}`;
}
// Rehearsal 9 Oct 2026: NIFTY showed "—" while BANKNIFTY showed a price. NIFTY came only from the pipeline candle or a
// verified live observation (none at night / before the first run); BANKNIFTY from the Kite index quote. With neither,
// NIFTY now uses the SAME Kite index quote (MIA Insight data), labelled as such; with that missing too it stays a dash
// and the tooltip says "unavailable: <reason>". Never a guess.
function renderNiftyFromIndices(body) {
  const row = (body?.indices || []).find(r => r && r.symbol === 'NIFTY');
  const price = document.getElementById('nifty-price'), change = document.getElementById('nifty-change');
  if (!price || !change) return;
  const real = v => typeof v === 'number' && Number.isFinite(v);
  const verdict = body?.orchestrator || {};
  if (!real(row?.last)) {
    price.textContent = '—';
    change.textContent = '';
    change.className = 'price-change';
    price.title = `NIFTY unavailable: no pipeline candle yet and no Kite index quote (${verdict.note || verdict.label || (body ? 'NIFTY not in the index read' : 'MIA Insight data not answering')})`;
    return;
  }
  price.textContent = row.last.toLocaleString('en-IN', { maximumFractionDigits: 2 });
  if (real(row.change)) {
    change.textContent = `${row.change >= 0 ? '+' : '−'}${Math.abs(row.change).toFixed(2)}`;
    change.className = `price-change ${row.change >= 0 ? 'up' : 'down'}`;
  } else { change.textContent = ''; change.className = 'price-change'; }
  price.title = `NIFTY · last price from Kite via MIA Insight data (no pipeline candle yet)${row.timestamp ? ` · as of ${window.MIA_FMT.stamp(row.timestamp)} IST` : ''}`;
}
// T-585: with desk v2 on, the old layout (#app) is hidden: its clock, countdown and status reads do not run (desk v2 has
// its own feeds). The helpers this file exports (MIA_IST, MIA_OVERLAYS, ...) stay; the health bar is read only while
// Review > Operations shows its copy (see the boot at the end of the main section).
const LEGACY_LAYOUT = !window.MIA_DESK_V2_ON;
if (LEGACY_LAYOUT) { setInterval(tickClock, 1000); tickClock(); }

// ── Countdown ────────────────────────────────────────────────────────────────
function startCountdown() {
  clearInterval(countdownTimer);
  secondsLeft = REFRESH_INTERVAL;
  countdownTimer = setInterval(() => {
    secondsLeft -= 1;
    const el = document.getElementById('countdown');
    if (secondsLeft <= 0) {
      el.textContent = '…';
      clearInterval(countdownTimer);
      autoRefresh();
    } else {
      el.textContent = `in ${secondsLeft}s`;
    }
  }, 1000);
}

// ── Safe fetch with timeout ───────────────────────────────────────────────────
async function safeFetch(url, options = {}, timeoutMs = 6000) {
  const ctrl = new AbortController();
  const tid = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const r = await fetch(url, { ...options, signal: ctrl.signal });
    clearTimeout(tid);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return await r.json();
  } catch (e) {
    clearTimeout(tid);
    throw e;
  }
}

// Server-side aggregation is authoritative for service reachability. Browsers
// must not probe disabled runtimes or mistake cross-origin restrictions for outages.
const SERVICES = [
  { name: 'Orchestrator', key: 'orchestrator' },
  { name: 'MarketMind server', key: 'athena' },
  { name: 'Insight', key: 'insight' },
  { name: 'Tracker', key: 'tracker' },
  { name: 'Telegram', key: 'notifier' },
];

async function updateHealthBar() {
  let health = null;
  // T-585: under the proxied prefix (the client on :3300 proxies /api/orchestrator/* but not /health: a 404 = every chip red)
  try { health = await safeFetch(`${API_BASE}/api/orchestrator/health`, {}, 8000); } catch { /* explicitly unavailable below */ }
  const container = document.getElementById('health-services');
  container.replaceChildren();
  SERVICES.forEach(svc => {
    const status = health?.[svc.key] || 'unavailable';
    const deferred = ['disabled', 'deferred', 'unconfigured'].includes(status);
    const chip = document.createElement('div');
    chip.className = 'svc-chip';
    const dot = document.createElement('span');
    dot.className = `dot ${status === 'healthy' ? 'dot-green' : deferred ? 'dot-grey' : 'dot-red'}`;
    const name = document.createElement('span'); name.className = 'svc-name'; name.textContent = svc.name;
    const state = document.createElement('span'); state.className = 'svc-port'; state.textContent = status;
    chip.title = `${svc.name}: ${status}. Service availability is separate from market-data validity.`;
    chip.append(dot, name, state);
    container.appendChild(chip);
  });
}

// ── IST time labels for every lightweight chart (T-174): the library shows UTC on the axis by default ──
window.MIA_IST = {
  tick(time, type) {
    const d = new Date(Number(time) * 1000), z = { timeZone: 'Asia/Kolkata' };
    if (type === 0) return d.toLocaleString('en-IN', { ...z, year: 'numeric' });
    if (type === 1) return d.toLocaleString('en-IN', { ...z, month: 'short' });
    if (type === 2) return d.toLocaleString('en-IN', { ...z, day: 'numeric', month: 'short' });
    return d.toLocaleString('en-IN', { ...z, hour: '2-digit', minute: '2-digit', hour12: false });
  },
  time(time) { return new Date(Number(time) * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) + ' IST'; },
};

// ── Number formatter ──────────────────────────────────────────────────────────
const FMT2 = n => (n != null && n !== '' ? Number(n).toFixed(2) : '—');
const FMT0 = n => (n != null && n !== '' ? Math.round(Number(n)).toLocaleString('en-IN') : '—');

// ── Regime → display ─────────────────────────────────────────────────────────
function regimeClass(regime) {
  if (!regime) return 'text-muted';
  const r = regime.toUpperCase();
  if (r.includes('BULL')) return 'text-green';
  if (r.includes('BEAR')) return 'text-red';
  if (r.includes('RANGE') || r.includes('NEUTRAL')) return 'text-amber';
  return 'text-muted';
}

function directionClass(bias) {
  if (!bias) return 'text-muted';
  const b = bias.toUpperCase();
  if (b.includes('CE')) return 'text-green';
  if (b.includes('PE')) return 'text-red';
  return 'text-amber';
}

// T-409 / U1 (user 8 Oct 2026): the NIFTY engine records CONTEXT, never an entry. Shown in words, never as a trade state.
const CONTEXT_DECISION = 'CONTEXT';
const CONTEXT_DECISION_TEXT = 'Context only — the NIFTY engine does not alert (user decision 8 Oct)';
function decisionLabel(token) {
  const t = String(token || 'NO_TRADE').toUpperCase();
  if (t === CONTEXT_DECISION) return {text: 'CONTEXT ONLY', title: `${CONTEXT_DECISION_TEXT}. The staged NIFTY ideas are the alert source.`};
  return {text: t.replace(/_/g, ' '), title: ''};
}

function decisionPillClass(token) {
  if (!token) return 'dec-no-trade';
  const t = token.toUpperCase();
  if (t.includes('CE')) return 'dec-ce';
  if (t.includes('PE')) return 'dec-pe';
  if (t.includes('WATCH')) return 'dec-watch';
  if (t.includes('ARMED')) return 'dec-armed';
  return 'dec-no-trade';
}

function confClass(conf) {
  if (!conf) return '';
  const c = conf.toUpperCase();
  if (c === 'HIGH') return 'conf-high';
  if (c === 'MEDIUM') return 'conf-med';
  if (c === 'LOW') return 'conf-low';
  if (c === 'PARTIAL') return 'conf-part';
  return '';
}

function stateClass(state) {
  if (!state) return 'state-no-setup';
  const s = state.toUpperCase().replace(/_/g, '-').toLowerCase();
  const map = {
    'no-setup': 'state-no-setup',
    'watching': 'state-watching',
    'watch-ce': 'state-watch-ce',
    'watch-pe': 'state-watch-pe',
    'armed': 'state-armed',
    'entry-triggered': 'state-entry',
    'tracking': 'state-tracking',
    'invalidated': 'state-invalid',
    'expired': 'state-expired',
    'cancelled': 'state-cancelled',
    'chase-blocked': 'state-invalid',
    'closed': 'state-closed',
  };
  return map[s] || 'state-no-setup';
}

// ── Populate regime card ──────────────────────────────────────────────────────
function renderRegime(regime) {
  if (!regime) {
    document.getElementById('regime-name').textContent = 'UNAVAILABLE';
    return;
  }
  const r = regime.regime || '—';
  const nameEl = document.getElementById('regime-name');
  nameEl.textContent = r.replace(/_/g, ' ');
  nameEl.className = `card-big ${regimeClass(r)}`;
  document.getElementById('regime-conf').textContent = `Confidence ${regime.confidence || '—'}`;
  const volEl = document.getElementById('regime-volatility');
  if (volEl) {
    const vol = regime.volatility_category || '—';
    volEl.textContent = vol;
    volEl.className = `tech-val ${vol === 'HIGH' ? 'bear' : vol === 'LOW' ? 'bull' : ''}`;
  }
  document.getElementById('regime-ema').textContent = regime.ema_alignment || '—';
  const stEl = document.getElementById('regime-st');
  stEl.textContent = regime.supertrend_signal || '—';
  stEl.className = `tech-val ${regime.supertrend_signal === 'BULLISH' ? 'bull' : regime.supertrend_signal === 'BEARISH' ? 'bear' : ''}`;
  document.getElementById('regime-pvwap').textContent = regime.price_vs_vwap || '—';
  document.getElementById('regime-rsi-zone').textContent = regime.rsi_zone || '—';
  const reasons = (regime.reasons || []).slice(0, 2).join(' · ');
  document.getElementById('regime-note').textContent = reasons || '';
}

// F7-09: NIFTY-50 constituent breadth from the last stored decision cycle (never a "stub": missing data is said plainly).
function renderBreadth(b) {
  const sig = document.getElementById('breadth-sig'), ad = document.getElementById('breadth-ad');
  const vw = document.getElementById('breadth-vwap'), note = document.getElementById('breadth-note');
  if (!sig || !ad || !vw || !note) return;
  if (!b || b.advancers == null) {
    sig.textContent = 'UNAVAILABLE'; ad.textContent = '—'; vw.textContent = '—';
    note.textContent = 'No breadth snapshot yet. One is stored with each decision cycle during market hours; the signal stays NEUTRAL until constituent quotes are available.';
    return;
  }
  sig.textContent = String(b.breadth_signal || 'NEUTRAL').replace(/_/g, ' ');
  ad.textContent = `${b.advancers}▲ ${b.decliners}▼${b.advance_decline_ratio != null ? ` · ${Number(b.advance_decline_ratio).toFixed(2)}` : ''}`;
  vw.textContent = b.pct_above_vwap != null ? `${Number(b.pct_above_vwap).toFixed(0)}%` : '—';
  note.textContent = `Last stored decision cycle · ${b.total ?? '—'} constituents · coverage ${b.data_coverage != null ? Math.round(Number(b.data_coverage) * 100) + '%' : '—'}. Not a live tick.`;
}

// ── Populate direction card ───────────────────────────────────────────────────
function renderDirection(dir) {
  if (!dir) {
    document.getElementById('signal-value').textContent = 'UNAVAILABLE';
    return;
  }
  const bias = dir.bias || '—';
  const sigEl = document.getElementById('signal-value');
  sigEl.textContent = bias.replace(/_/g, ' ');
  sigEl.className = `card-big ${directionClass(bias)}`;
  document.getElementById('signal-strength').textContent = `Strength ${dir.strength || '—'}`;
  const confEl = document.getElementById('signal-conf');
  confEl.textContent = dir.data_confidence || '—';
  confEl.className = `tech-val ${confClass(dir.data_confidence)}`;
  // provider_agreement lives at the analysis level, not inside direction; skip if absent
  const agreeEl = document.getElementById('signal-agree');
  if ('provider_agreement' in dir) {
    agreeEl.textContent = dir.provider_agreement ? 'YES' : 'NO';
  } else {
    agreeEl.textContent = '—';
  }
  const factors = (dir.contributing_factors || []).join(', ') || '—';
  const opposing = (dir.opposing_factors || []).join(', ') || 'None';
  document.getElementById('signal-factors').textContent = factors;
  document.getElementById('signal-opposing').textContent = opposing;
}

// ── Populate technical card ───────────────────────────────────────────────────
// niftyQuote: {price, high, low, change, change_pct} from nifty sub-object (demo/live)
function renderTechnical(tech, price, niftyQuote) {
  const close = tech?.close ?? niftyQuote?.price ?? price;
  if (close == null && !tech) return;
  document.getElementById('nifty-price').textContent = close != null ? FMT2(close) : '—';
  document.getElementById('nifty-vwap').textContent = FMT2(tech?.vwap);

  // Show session H/L from nifty quote; fall back to bollinger bands with label
  const sessionHigh = niftyQuote?.high ?? tech?.session_high ?? null;
  const sessionLow  = niftyQuote?.low  ?? tech?.session_low  ?? null;
    document.getElementById('nifty-high').textContent = FMT2(sessionHigh);
    document.getElementById('nifty-low').textContent  = FMT2(sessionLow);

  const changeVal = niftyQuote?.change ?? null;
  const changeEl = document.getElementById('nifty-change');
  if (changeVal != null) {
    const sign = changeVal >= 0 ? '+' : '';
    changeEl.textContent = `${sign}${FMT2(changeVal)}`;
    changeEl.className = `price-change ${changeVal >= 0 ? 'up' : 'down'}`;
  }

  const setTechRow = (id, val, colorFn) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.textContent = FMT2(val);
    if (colorFn) el.className = `tech-val ${colorFn(val, close)}`;
  };
  const aboveBelow = (v, c) => v != null && c != null ? (c > v ? 'bull' : 'bear') : '';

  setTechRow('tech-vwap',   tech?.vwap,    aboveBelow);
  setTechRow('tech-ema20',  tech?.ema_20,  aboveBelow);
  setTechRow('tech-ema50',  tech?.ema_50,  aboveBelow);   // T-875
  setTechRow('tech-ema200', tech?.ema_200, aboveBelow);

  const stEl = document.getElementById('tech-st');
  if (tech?.supertrend_value != null) {
    const dir = tech.supertrend_direction;
    const up = dir === 1 || dir === 'UP' || dir === 'BULLISH';
    const down = dir === -1 || dir === 'DOWN' || dir === 'BEARISH';
    const label = up ? 'Up' : down ? 'Down' : 'direction unavailable';
    stEl.textContent = `${FMT2(tech.supertrend_value)} · ${label}`;
    stEl.className = `tech-val ${up ? 'bull' : down ? 'bear' : ''}`;
  } else {
    stEl.textContent = '—';
  }

  const rsiEl = document.getElementById('tech-rsi');
  rsiEl.textContent = FMT2(tech?.rsi);
  const rsi = tech?.rsi;
  rsiEl.className = `tech-val ${rsi != null ? (rsi > 60 ? 'bull' : rsi < 40 ? 'bear' : '') : ''}`;

  document.getElementById('tech-atr').textContent =
    tech?.atr != null ? `${FMT2(tech.atr)} / ${FMT2(tech.atr_pct)}%` : '—';
  document.getElementById('tech-candles').textContent =
    tech?.candle_count != null ? `${tech.candle_count}` : '—';
}

// ── Populate setup panel ──────────────────────────────────────────────────────
function renderSetup(setup, decision) {
  if (!setup) {
    document.getElementById('setup-state-badge').textContent = 'NO SETUP';
    document.getElementById('setup-state-badge').className = 'state-badge state-no-setup';
    return;
  }
  const state = setup.state || decision || 'NO_SETUP';
  const badge = document.getElementById('setup-state-badge');
  const contextOnly = String(decision || '').toUpperCase() === CONTEXT_DECISION;
  // T-409 / U1: a CONTEXT cycle has no entry; its forecast state is context words, not WATCH / ARMED trade states
  badge.textContent = contextOnly ? 'CONTEXT ONLY' : state.replace(/_/g, ' ');
  badge.className = `state-badge ${contextOnly ? 'state-no-setup' : stateClass(state)}`;
  badge.title = contextOnly ? `${CONTEXT_DECISION_TEXT}. Forecast state (context): ${String(state).replace(/_/g, ' ')}.` : '';

  const qEl = document.getElementById('setup-quality');
  if (setup.quality) {
    qEl.textContent = setup.quality;
    qEl.style.display = '';
  } else {
    qEl.style.display = 'none';
  }

  document.getElementById('setup-watch').textContent = FMT2(setup.watch_level);
  document.getElementById('setup-entry').textContent = FMT2(setup.entry_trigger);
  document.getElementById('setup-inv').textContent   = FMT2(setup.invalidation);

  const warningsEl = document.getElementById('setup-warnings');
  warningsEl.innerHTML = '';
  (setup.warnings || []).forEach(w => {
    const chip = document.createElement('span');
    chip.className = 'warn-chip';
    chip.textContent = w;
    warningsEl.appendChild(chip);
  });

  document.getElementById('setup-note').textContent = contextOnly
    ? `${CONTEXT_DECISION_TEXT}. The levels are context; the staged NIFTY ideas are the alert source.` : '';
}

// ── Populate audit table ──────────────────────────────────────────────────────
function renderAudit(decisions) {
  const tbody = document.getElementById('audit-tbody');
  const countEl = document.getElementById('audit-count');
  if (!decisions || !decisions.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty-cell">No decisions yet — trigger a Refresh.</td></tr>';
    countEl.textContent = '0 decisions';
    return;
  }
  countEl.textContent = `${decisions.length} decision${decisions.length !== 1 ? 's' : ''}`;
  tbody.innerHTML = '';
  const toShow = decisions.slice(0, 50);
  toShow.forEach(d => {
    const tr = document.createElement('tr');
    const ts = d.created_at ? new Date(d.created_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false }) : '—';
    const tok = d.decision || 'NO_TRADE';
    const pillClass = decisionPillClass(tok);
    const label = decisionLabel(tok);
    const conf = d.data_confidence || '—';
    const hasConflict = d.data_conflict;
    const reasons = (d.reasons || []).join(' · ').slice(0, 120);
    const ver = d.methodology_version || '—';
    tr.innerHTML = `
      <td>${ts}</td>
      <td><span class="dec-pill ${pillClass}"${label.title ? ` title="${label.title}"` : ''}>${label.text}</span></td>
      <td class="${confClass(conf)}">${conf}</td>
      <td class="${hasConflict ? 'conflict-yes' : 'conflict-no'}">${hasConflict ? 'YES' : 'NO'}</td>
      <td class="reasons-cell">${reasons || '—'}</td>
      <td class="text-muted" style="font-size:10px">${ver}</td>`;
    tbody.appendChild(tr);
  });
}

// ── Mode badge ────────────────────────────────────────────────────────────────
function renderMode(mode) {
  const badge = document.getElementById('mode-badge');
  const m = (mode || 'SHADOW').toUpperCase();
  badge.textContent = m;
  badge.className = `mode-badge mode-${m.toLowerCase()}`;
}

// ── Provider dots ─────────────────────────────────────────────────────────────
function renderProviders(providerResults) {
  const map = {};
  (providerResults || []).forEach(p => { map[(p.source || '').toUpperCase()] = p; });
  ['ZERODHA', 'FYERS'].forEach(name => {
    const p = map[name];
    const dotEl = document.getElementById(`dot-${name.toLowerCase()}`);
    const stEl = document.getElementById(`pstatus-${name.toLowerCase()}`);
    const badge = document.getElementById(`provider-${name.toLowerCase()}`);
    if (!p) { dotEl.className = 'dot dot-grey'; stEl.textContent = 'NO DATA YET'; badge.title = `${name}: no market-data check has run yet. Checks run with each decision during market hours (09:15–15:30 IST); this is not a login problem.`; return; }
    // F7-02: a rejected Kite token reads the same here as on the charts and quote errors (same wording as the API).
    const rejected = name === 'ZERODHA' && /authentication failed|session expired|not logged in/i.test(p.error || p.last_error || '');
    const ok = p.status === 'VALID';
    const err = p.status === 'ERROR' || p.status === 'TIMEOUT' || rejected;
    dotEl.className = `dot ${ok ? 'dot-green' : err ? 'dot-red' : 'dot-amber'}`;
    stEl.textContent = ok ? '' : rejected ? 'LOGIN NEEDED' : p.status;
    badge.title = [`${name}: ${rejected ? 'Kite session expired or not logged in today. Log in from MIA Settings → Connect Zerodha.' : p.status}`, p.latency_ms != null ? `${p.latency_ms}ms` : '', rejected ? '' : p.error || p.last_error || ''].filter(Boolean).join(' · ');
  });
}

// ── Main fetch ────────────────────────────────────────────────────────────────
async function fetchAll() {
  let status = null;

  const reads = await Promise.allSettled([
    safeFetch(`${API_BASE}/api/orchestrator/status`),
    safeFetch(`${API_BASE}/api/orchestrator/history?limit=20`),
    safeFetch(`${API_BASE}/api/orchestrator/signals`),
    safeFetch(`${API_BASE}/api/orchestrator/market/nifty`),
    safeFetch(`${API_BASE}/api/market/indices`),
  ]);
  lastRefreshedAt = Date.now();
  try { renderBankNifty(reads[4].status === 'fulfilled' ? reads[4].value : null); } catch { /* header convenience */ }
  tickClock();
  status = reads[0].status === 'fulfilled' ? reads[0].value : null;
  const decisions = reads[1].status === 'fulfilled' ? reads[1].value?.items ?? [] : [];
  const signals = reads[2].status === 'fulfilled' ? reads[2].value : null;
  const market = reads[3].status === 'fulfilled' ? reads[3].value : null;
  if (status && signals?.technical) status.technical = signals.technical;

  const latest = decisions[0] ?? null;
  renderMode(status?.mode);
  try { window.MIA_POLISH?.risk(status?.risk_today); } catch { /* the meter is a convenience */ }

  // A stored LIVE observation from an earlier session is not a current price; require VALID and recent.
  const quote = market?.observations?.find(observation => observation.mode === 'LIVE' && observation.status === 'VALID'
    && Date.now() - Date.parse(observation.observed_at) < 120_000) || null;
  renderTechnical(status?.technical ?? null, quote?.price ?? null, quote);
  // Without a verified live observation the figure is a candle close, never a current price.
  const priceEl = document.getElementById('nifty-price');
  priceEl.dataset.stale = quote ? 'false' : 'true';
  priceEl.title = quote ? 'Verified live quote' : 'No verified live quote — last candle close, not a current price';
  if (!quote && status?.technical?.close == null) {
    try { renderNiftyFromIndices(reads[4].status === 'fulfilled' ? reads[4].value : null); } catch { /* header convenience */ }
  }
  renderRegime(latest?.regime);
  renderBreadth(signals?.breadth);
  renderDirection(latest?.direction);
  renderSetup(latest?.setup, latest?.decision);

  // A decision with no provider results (e.g. before the first market-hours run) falls back to provider health.
  renderProviders((latest?.provider_results?.length ? latest.provider_results : null) ?? status?.providers ?? []);

  if (latest?.created_at) {
    const ts = new Date(latest.created_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false });
    document.getElementById('last-updated').textContent = `Updated ${ts} IST`;
  }

  renderAudit(decisions);
  updateHealthBar().catch(() => {});
}

// ── Refresh logic ─────────────────────────────────────────────────────────────
async function triggerRefresh() {
  await safeFetch(`${API_BASE}/api/orchestrator/refresh`, { method: 'POST' }).catch(() => {});
}

async function autoRefresh() {
  if (isRefreshing) return;
  isRefreshing = true;
  try {
    // T-250 ADR-1: the server runs the decision cycle on its own schedule; the timer only reads. No POST here.
    await fetchAll();
  } finally {
    isRefreshing = false;
    startCountdown();
  }
}

async function manualRefresh() {
  if (isRefreshing) return;
  const btn = document.getElementById('refresh-btn');
  btn.disabled = true;
  btn.classList.add('refreshing');
  clearInterval(countdownTimer);
  document.getElementById('countdown').textContent = '…';
  isRefreshing = true;
  try {
    await triggerRefresh();
    await fetchAll();
  } finally {
    isRefreshing = false;
    btn.disabled = false;
    btn.classList.remove('refreshing');
    startCountdown();
  }
}

// ── Boot ──────────────────────────────────────────────────────────────────────
if (LEGACY_LAYOUT) fetchAll().then(() => startCountdown()).catch(() => startCountdown());
else {
  // desk v2: Review > Operations copies .health-bar (desk-review.js .dv-rcopy, re-copied every 5 s); keep it current while
  // that copy is on screen, as operations.js does for its panel. Nothing else of the old status read runs.
  const reviewShown = () => !document.hidden && Boolean(document.querySelector('.dv-rcopy')?.isConnected);
  let healthAt = 0;   // checked every 5 s (opening Review shows it within one copy cycle), read at most every REFRESH_INTERVAL
  setInterval(() => {
    if (!reviewShown() || Date.now() - healthAt < REFRESH_INTERVAL * 1000) return;
    healthAt = Date.now();
    updateHealthBar().catch(() => {});
  }, 5000);
}


// ── Chart overlays for every Orchestrator chart (T-179): EMA 7/9/20/50/100 + Supertrend (7,3), the same
//    definitions as the server's option charts (orchestrator/option_charts.py). A clickable legend toggles each
//    line; the choice is shared by all charts on this page (display preference only).
window.MIA_OVERLAYS = (function () {
  const LIST = [
    { id: 'ema7', label: 'EMA 7', period: 7, color: '#e879f9' },
    { id: 'ema9', label: 'EMA 9', period: 9, color: '#f472b6' },
    { id: 'ema20', label: 'EMA 20', period: 20, color: '#f39c12' },
    { id: 'ema50', label: 'EMA 50', period: 50, color: '#3498db' },
    { id: 'ema100', label: 'EMA 100', period: 100, color: '#a3e635' },
    { id: 'st', label: 'Supertrend 7,3', period: 7, mult: 3, color: '#94a3b8' },
  ];
  let on = {};
  try { on = JSON.parse(localStorage.getItem('orch-overlays') || '{}'); } catch {}
  const isOn = id => on[id] !== false;
  const registry = new Set();
  function ema(c, n) {
    if (c.length < n) return [];
    const k = 2 / (n + 1); let v = c.slice(0, n).reduce((s, x) => s + x.close, 0) / n;
    const out = [{ time: c[n - 1].time, value: v }];
    for (let i = n; i < c.length; i += 1) { v = c[i].close * k + v * (1 - k); out.push({ time: c[i].time, value: v }); }
    return out;
  }
  // T-954: ONE Supertrend formula, the server's (orchestrator/indicators.py supertrend_series, T-875). A chart whose
  // endpoint already serves it (ideas/{id}/chart, watch/chart: option_charts.chart_projection) draws the served line;
  // only the Replay chart, which aggregates its own bars in the browser, computes it here with this exact port
  // (parity-tested against mia/tests/fixtures/supertrend_parity.json): Wilder ATR seeded with the SMA of TR[0..n-1];
  // bands hl2 +/- m x ATR seeded at bar n-1; the upper band only narrows while the previous close stays at or under it,
  // the lower band only rises while the previous close stays at or above it; the direction flips when the close crosses
  // the CURRENT final band; points from bar 2n. Returns [{time, value, dir}] (dir 1 = line under price).
  const ST_UP = '#22c55e', ST_DOWN = '#ef4444';
  function supertrend(c, n, m) {
    const len = c.length, first = n - 1, valid = n * 2, out = [];
    if (len <= valid) return out;
    const tr = c.map((x, i) => i === 0 ? x.high - x.low : Math.max(x.high - x.low, Math.abs(x.high - c[i - 1].close), Math.abs(x.low - c[i - 1].close)));
    const hl2 = i => (c[i].high + c[i].low) / 2;
    let atr = tr.slice(0, n).reduce((s, v) => s + v, 0) / n;
    let fu = hl2(first) + m * atr, fl = hl2(first) - m * atr, dir = c[first].close >= fl ? 1 : -1;
    for (let i = n; i < len; i += 1) {
      atr = (atr * (n - 1) + tr[i]) / n;
      const bu = hl2(i) + m * atr, bl = hl2(i) - m * atr, pc = c[i - 1].close;
      const nu = pc <= fu ? Math.min(bu, fu) : bu, nl = pc >= fl ? Math.max(bl, fl) : bl;
      fu = nu; fl = nl;
      if (dir === -1 && c[i].close > fu) dir = 1;
      else if (dir === 1 && c[i].close < fl) dir = -1;
      if (i >= valid) out.push({ time: c[i].time, value: dir === 1 ? fl : fu, dir });
    }
    return out;
  }
  // The served line (chart_projection: supertrend [{time, value}] + signals [{time, supertrend_direction}]), or null
  // when the payload carries none (Replay bars, an older server).
  function served(data) {
    if (!data || !Array.isArray(data.supertrend) || !Array.isArray(data.signals)) return null;
    const dirs = new Map(data.signals.map(s => [s.time, s.supertrend_direction]));
    return data.supertrend.filter(p => Number.isFinite(p.value) && (dirs.get(p.time) === 1 || dirs.get(p.time) === -1))
      .map(p => ({ time: p.time, value: p.value, dir: dirs.get(p.time) }));
  }
  function stLine(candles, o, data) {
    return (served(data) || supertrend(candles, o.period, o.mult))
      .map(p => ({ time: p.time, value: p.value, color: p.dir === 1 ? ST_UP : ST_DOWN }));
  }
  function add(chart, candles, legendHost) {
    const clean = (candles || []).filter(x => [x.open, x.high, x.low, x.close].every(Number.isFinite));
    const series = {};
    LIST.forEach(o => {
      const s = chart.addLineSeries({ color: o.color, lineWidth: o.mult ? 2 : 1, priceLineVisible: false,
        lastValueVisible: false, crosshairMarkerVisible: false, visible: isOn(o.id) });
      s.setData(o.mult ? stLine(clean, o) : ema(clean, o.period));
      series[o.id] = s;
    });
    const entry = { series, legend: null };
    if (legendHost) {
      const legend = document.createElement('div');
      legend.className = 'overlay-legend';
      LIST.forEach(o => {
        const b = document.createElement('button');
        b.type = 'button'; b.textContent = o.label; b.style.borderColor = o.color;
        b.title = `${o.label}: click to ${isOn(o.id) ? 'hide' : 'show'} on every chart (display only; no signal changes)`;
        b.setAttribute('aria-pressed', String(isOn(o.id)));
        b.addEventListener('click', () => toggle(o.id));
        legend.appendChild(b);
      });
      legendHost.appendChild(legend);
      entry.legend = legend;
    }
    registry.add(entry);
    return entry;
  }
  function toggle(id) {
    on[id] = !isOn(id);
    try { localStorage.setItem('orch-overlays', JSON.stringify(on)); } catch {}
    registry.forEach(e => {
      if (e.legend && !e.legend.isConnected) { registry.delete(e); return; }
      e.series[id]?.applyOptions({ visible: isOn(id) });
      e.legend?.querySelectorAll('button').forEach((b, i) => {
        const o = LIST[i]; b.setAttribute('aria-pressed', String(isOn(o.id)));
        b.title = `${o.label}: click to ${isOn(o.id) ? 'hide' : 'show'} on every chart (display only; no signal changes)`;
      });
    });
  }
  // Entry / exit markers for recorded idea events (green ▲ entry, red ▼ stop, teal ▼ target / exit).
  function markers(events) {
    return (events || []).filter(m => m && m.time).map(m => {
      const t = String(m.type || '');
      const entryLike = t === 'NEW_IDEA' || t === 'ENTRY' || t === 'ACTIVATED' || t === 'ENTRY_TRIGGERED';
      return { time: m.time, position: entryLike ? 'belowBar' : 'aboveBar', shape: entryLike ? 'arrowUp' : 'arrowDown',
        color: t.includes('STOP') ? '#ef4444' : entryLike ? '#22c55e' : t.includes('TARGET') ? '#14b8a6' : '#f59e0b',
        text: entryLike ? 'ENTRY' : t.replace('_HIT', '').replaceAll('_', ' ') };
    }).sort((a, b) => a.time - b.time);
  }
  // `data`: the chart endpoint's payload, when it serves the Supertrend (T-954); omitted for browser-built bars.
  function update(entry, candles, data) {
    const clean = (candles || []).filter(x => [x.open, x.high, x.low, x.close].every(Number.isFinite));
    LIST.forEach(o => entry.series[o.id]?.setData(o.mult ? stLine(clean, o, data) : ema(clean, o.period)));
  }
  return { add, update, markers, supertrend };
})();

// ── Orchestrator polish (6 Oct): day-risk meter, Learn menu, Trading discipline, first-run tour, panel help, changed-row
// highlight. Presentation and education only: it reads /api/orchestrator/status (via fetchAll) and /coach-content.json, never
// approves, blocks or changes anything. Kept in this file because the :3000 proxy already forwards it.
window.MIA_POLISH = (function () {
  const doc = document;
  const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const store = {
    get: k => { try { return localStorage.getItem(k); } catch { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* preference only */ } },
  };
  const money = n => '₹' + Math.round(n).toLocaleString('en-IN');
  const level = pct => (pct == null ? 'na' : pct >= 90 ? 'red' : pct >= 60 ? 'amber' : 'ok');

  // 1) top-bar meter: today's realised result and open risk as facts (T-882 / T-924: no daily budget), and the MIA card count
  let meter = null;
  function mountMeter() {
    if (meter) return meter;
    const host = doc.querySelector('.compact-topbar');
    if (!host) return null;
    meter = el('div', 'risk-meter');
    meter.id = 'risk-meter';
    meter.setAttribute('role', 'group');
    meter.setAttribute('aria-label', "Today's facts");
    // Compact labels so header row 2 fits at 1366 px; the full wording is in each item's tooltip (title + aria-label).
    for (const [id, label] of [['loss', 'Today'], ['trades', 'Trades']]) {
      const item = el('span', 'rm-item'); item.id = 'rm-' + id; item.dataset.level = 'na';
      const bar = el('i', 'rm-bar'); bar.appendChild(el('b'));
      item.append(el('span', 'rm-label', label), el('span', 'rm-value', '—'), bar);
      meter.appendChild(item);
    }
    // R-101: header row 2 starts with the risk meter (before the providers); falls back to the bar itself
    const providers = doc.querySelector('.provider-badges');
    (providers && providers.parentNode ? providers.parentNode : host).insertBefore(meter, providers && providers.parentNode ? providers : null);
    return meter;
  }
  // T-400.10 / T-924: the loss item shows today's facts from GET /api/orchestrator/risk-day (realised net after charges and
  // the open risk at the stops of your tracked trades). Read at most every 30 s; risk_today.daily_loss_rupees is only the fallback.
  let day = null, dayAt = 0, dayLoading = false, lastR = null;
  const fin = v => typeof v === 'number' && Number.isFinite(v);
  function readDay() {
    if (dayLoading || Date.now() - dayAt < 30000) return;
    dayLoading = true;
    safeFetch(`${API_BASE}/api/orchestrator/risk-day`).then(d => { day = d && typeof d === 'object' ? d : null; }, () => { day = null; })
      .finally(() => { dayAt = Date.now(); dayLoading = false; try { risk(lastR); } catch { /* the meter is a convenience */ } });
  }
  function risk(r) {
    if (!mountMeter()) return;
    lastR = r;
    readDay();
    // An unknown figure shows a compact "N/A" (muted, no bar); the tooltip and aria-label say UNAVAILABLE and why. Never zero.
    const set = (id, value, pct, title) => {
      const item = doc.getElementById('rm-' + id);
      const na = value === 'UNAVAILABLE';
      item.dataset.level = na ? 'na' : level(pct);
      item.querySelector('.rm-value').textContent = na ? 'N/A' : value;
      item.querySelector('.rm-bar b').style.width = (pct == null ? 0 : Math.max(2, Math.min(100, pct))) + '%';
      item.title = title;
      item.setAttribute('aria-label', title);
    };
    const have = r && r.available;
    const tradePct = have && r.trades_taken != null && r.max_trades_per_day ? r.trades_taken / r.max_trades_per_day * 100 : null;
    // T-882 / T-924 (owner 16 Oct: no personal rules): no daily budget and no "budget used"; the day is shown as facts
    const signed = v => (fin(v) ? `${v < 0 ? '−' : v > 0 ? '+' : ''}${money(Math.abs(v))}` : 'UNAVAILABLE');
    if (day && fin(day.realised_net)) {
      set('loss', signed(day.realised_net), null, `Today realised ${signed(day.realised_net)} after charges · open risk at the stops ${fin(day.open_risk) ? money(day.open_risk) : 'UNAVAILABLE'}. Facts only: nothing is blocked.`);
    } else if (day) {
      set('loss', 'UNAVAILABLE', null, `Today UNAVAILABLE: ${day.unavailable?.used || 'your tracked trades could not be read'}. Unknown is never shown as zero.`);
    } else if (have && fin(r.daily_loss_rupees)) {
      set('loss', signed(-Math.abs(r.daily_loss_rupees)), null,
        `Realised loss today of MIA-tracked cards ${money(Math.abs(r.daily_loss_rupees))} (the risk-day read failed, so your own trades are not counted here). Facts only: nothing is blocked.`);
    } else {
      set('loss', 'UNAVAILABLE', null, "Today's realised result UNAVAILABLE: the risk-day read failed and the Trade Tracker's day state is unknown. Unknown is never shown as zero.");
    }
    set('trades', tradePct == null ? (have && fin(r.trades_taken) ? `${r.trades_taken}` : 'UNAVAILABLE') : `${r.trades_taken}/${r.max_trades_per_day}`, tradePct,
      tradePct == null ? (have && fin(r.trades_taken) ? 'MIA idea cards counted today; no advisory trade count is set (config/guardrails.yaml is off).'
        : "Today's trade count is UNAVAILABLE: the Trade Tracker's day state has not been read.")
        : 'MIA idea cards counted today against the trade count in config/guardrails.yaml. Advisory only (D-006): nothing is blocked and this is not the number of trades you took. Amber from 60%, red from 90%.');
  }

  // 2) Learn menu + Trading discipline sheet + first-run tour (all text from coach-content.json)
  let content = null, loading = null;
  const load = () => loading || (loading = fetch('/coach-content.json').then(r => (r.ok ? r.json() : null)).then(j => { content = j; return j; }).catch(() => null));
  let menu = null, sheet = null, sheetFor = null;
  const closeMenu = () => { if (menu) { menu.hidden = true; } const c = doc.getElementById('lm-caret'); if (c) c.setAttribute('aria-expanded', 'false'); };
  const closeSheet = () => { if (sheet && !sheet.hidden) { sheet.hidden = true; if (sheetFor && sheetFor.isConnected) sheetFor.focus(); sheetFor = null; } };
  function openSheet(build, label, anchor) {
    if (!sheet) { sheet = el('div', 'lm-sheet'); sheet.id = 'lm-sheet'; sheet.setAttribute('role', 'dialog'); doc.body.appendChild(sheet); }
    sheet.setAttribute('aria-label', label);
    const close = el('button', 'lm-close', '×'); close.type = 'button'; close.setAttribute('aria-label', 'Close'); close.addEventListener('click', closeSheet);
    sheet.replaceChildren(close, ...build());
    sheet.hidden = false; sheetFor = anchor || null; close.focus({preventScroll: true});
  }
  const list = (items, ordered) => { const l = el(ordered ? 'ol' : 'ul', 'lm-list'); items.forEach(t => l.appendChild(el('li', null, t))); return l; };
  const disclaimer = () => el('p', 'lm-note', (content && content.disclaimer) || 'Education, not advice.');
  function openDiscipline(anchor) {
    load().then(() => {
      const d = content && content.discipline; if (!d) return;
      openSheet(() => {
        const mistakes = el('ol', 'lm-list');
        d.mistakes.forEach(m => { const li = el('li'); li.append(el('strong', null, m.mistake + ': '), doc.createTextNode(m.remedy)); mistakes.appendChild(li); });
        return [el('h2', null, d.title), el('p', 'lm-intro', d.intro), el('h3', null, d.pro_title), list(d.pro, true), el('h3', null, d.mistakes_title), mistakes, disclaimer()];
      }, d.title, anchor);
    });
  }
  function openBasics(anchor) {
    load().then(() => {
      const d = content && content.discipline; if (!d || !d.basics) return;
      openSheet(() => [el('h2', null, d.basics_title || 'Before your first trade'), list(d.basics), el('p', 'lm-note', d.basics_source || ''), disclaimer()], d.basics_title || 'Before your first trade', anchor);
    });
  }
  function mountMenu() {
    const toggle = doc.querySelector('.coach-toggle');
    if (!toggle || doc.getElementById('lm-caret')) return Boolean(toggle);
    const caret = el('button', 'lm-caret', '▾'); caret.id = 'lm-caret'; caret.type = 'button';
    caret.setAttribute('aria-haspopup', 'menu'); caret.setAttribute('aria-expanded', 'false'); caret.setAttribute('aria-label', 'Learn menu'); caret.title = 'Learn menu: before your first trade, trading discipline and the tour';
    toggle.after(caret);
    menu = el('div', 'lm-menu'); menu.id = 'lm-menu'; menu.setAttribute('role', 'menu'); menu.hidden = true;
    const item = (text, fn) => { const b = el('button', null, text); b.type = 'button'; b.setAttribute('role', 'menuitem'); b.addEventListener('click', () => { closeMenu(); fn(); }); return b; };
    menu.append(
      item('Before your first trade', () => openBasics(caret)),
      item('Trading discipline', () => openDiscipline(caret)),
      item('Take the 3-step tour', () => startTour(true)),
      item('Learn mode on / off', () => toggle.click()));
    doc.body.appendChild(menu);
    caret.addEventListener('click', () => {
      if (!menu.hidden) { closeMenu(); return; }
      const r = caret.getBoundingClientRect();
      menu.style.top = Math.round(r.bottom + 4) + 'px'; menu.style.right = Math.max(8, Math.round(doc.documentElement.clientWidth - r.right)) + 'px';
      menu.hidden = false; caret.setAttribute('aria-expanded', 'true'); menu.querySelector('button').focus({preventScroll: true});
    });
    return true;
  }
  doc.addEventListener('keydown', e => { if (e.key === 'Escape') { closeMenu(); closeSheet(); endTour(); } });
  doc.addEventListener('mousedown', e => {
    if (menu && !menu.hidden && !menu.contains(e.target) && e.target.id !== 'lm-caret') closeMenu();
  });

  // first-run tour: three steps, shown once (localStorage 'mia.tour.done'), re-openable from the Learn menu. Non-modal.
  let tour = null, tourStep = 0, tourTarget = null;
  function endTour() {
    if (!tour) return;
    tour.remove(); tour = null;
    if (tourTarget) tourTarget.classList.remove('tour-target');
    tourTarget = null;
    store.set('mia.tour.done', '1');
  }
  function showStep() {
    const steps = content.tour.steps, s = steps[tourStep], t = doc.querySelector(s.target);
    if (tourTarget) tourTarget.classList.remove('tour-target');
    tourTarget = t; if (t) { t.classList.add('tour-target'); t.scrollIntoView({block: 'nearest'}); }
    const ui = content.tour;
    const next = el('button', 'lm-primary', tourStep === steps.length - 1 ? ui.done : ui.next); next.type = 'button';
    next.addEventListener('click', () => { if (tourStep === steps.length - 1) endTour(); else { tourStep += 1; showStep(); } });
    const skip = el('button', 'lm-link', ui.skip); skip.type = 'button'; skip.addEventListener('click', endTour);
    const foot = el('div', 'lm-foot');
    foot.append(el('span', 'lm-step', `${tourStep + 1} of ${steps.length}`), skip, next);
    tour.replaceChildren(el('strong', 'lm-title', s.title), el('p', null, s.text), foot);
    const vw = doc.documentElement.clientWidth, vh = window.innerHeight, w = Math.min(300, vw - 16);
    tour.style.width = w + 'px';
    if (vw <= 700 || !t) { tour.style.left = '8px'; tour.style.right = '8px'; tour.style.width = 'auto'; tour.style.bottom = '8px'; tour.style.top = 'auto'; return; }
    placeTour();
  }
  // the panels fill in after the first fetch, so the card follows its target while it is open (cheap: one rect read)
  function placeTour() {
    if (!tour || !tourTarget || doc.documentElement.clientWidth <= 700) return;
    const vw = doc.documentElement.clientWidth, vh = window.innerHeight, w = tour.offsetWidth || 300;
    const r = tourTarget.getBoundingClientRect(), h = tour.offsetHeight || 120;
    tour.style.right = 'auto'; tour.style.bottom = 'auto';
    tour.style.left = Math.max(8, Math.min(vw - w - 8, r.left + 16)) + 'px';
    tour.style.top = Math.max(56, Math.min(vh - h - 8, r.bottom + 8 + h < vh ? r.bottom + 8 : r.top + 44)) + 'px';
  }
  setInterval(placeTour, 400);
  function startTour(force) {
    if (tour || (!force && store.get('mia.tour.done'))) return;
    load().then(() => {
      if (tour || !content || !content.tour || !content.tour.steps) return;
      tour = el('div', 'lm-tour'); tour.id = 'lm-tour'; tour.setAttribute('role', 'dialog'); tour.setAttribute('aria-label', 'Quick tour');
      doc.body.appendChild(tour); tourStep = 0; showStep();
    });
  }
  function waitThenTour() {
    if (store.get('mia.tour.done')) return;
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      if (doc.querySelector('.mon-active') && doc.querySelector('.mon-queue') && doc.querySelector('.coach-toggle')) { clearInterval(timer); setTimeout(() => startTour(false), 600); }
      else if (tries > 30) clearInterval(timer);
    }, 500);
  }

  // 3) panel help ("?") on Scanner and Observed signals, text from coach-content.json panels
  function mountPanelHelp() {
    const names = {'provider-zerodha': 'Zerodha (Kite): live market data', 'provider-fyers': 'Insight: reference data service'};
    for (const [id, text] of Object.entries(names)) { const n = doc.getElementById(id); if (n && !n.title) n.title = text; }
    for (const id of ['scanner-panel', 'observed-panel']) {
      const panel = doc.getElementById(id);
      if (!panel || panel.querySelector(':scope > .ph-btn')) continue;
      const b = el('span', 'ph-btn', '?'); b.setAttribute('role', 'button'); b.tabIndex = 0; b.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); b.click(); } }); b.setAttribute('aria-label', 'How to read this panel'); b.title = 'How to read this panel';
      b.addEventListener('click', e => {
        e.preventDefault(); e.stopPropagation();
        load().then(() => {
          const p = content && content.panels && content.panels[id]; if (!p) return;
          openSheet(() => [el('h2', null, p.title), el('p', 'lm-intro', p.what), el('h3', null, 'Look at'), list(p.look_at, true), el('h3', null, 'Be careful'), el('p', null, p.careful), disclaimer()], p.title, b);
        });
      });
      panel.appendChild(b);
    }
  }

  // 4) subtle highlight of the row whose content changed (a short soft fade; no flashing, off under reduced motion)
  const bornAt = Date.now();
  const ROW = 'tr.mon-row, .queue-row, .pk-row.pk-data, .ob-row.ob-data, .scan-row:not(.scan-headrow), .alert-row, .wait-row';
  const CLOCKY = /^\s*\d+\s*(s|m|h|sec|min)?\s*(ago)?\s*$/i;
  function watchChanges() {
    new MutationObserver(list => {
      if (Date.now() - bornAt < 5000) return;
      for (const m of list) {
        const texts = m.type === 'characterData' ? [m.target.data] : [...m.addedNodes].map(n => n.textContent || '');
        if (!texts.length || texts.every(t => CLOCKY.test(t))) continue;
        const node = m.target.nodeType === 3 ? m.target.parentElement : m.target;
        const row = node && node.closest ? node.closest(ROW) : null;
        if (!row || row.classList.contains('row-changed') || row.classList.contains('is-new')) continue;
        row.classList.add('row-changed');
        setTimeout(() => row.classList.remove('row-changed'), 1700);
      }
    }).observe(doc.body, {childList: true, characterData: true, subtree: true});
  }

  function boot() {
    mountMeter();
    watchChanges();
    let tries = 0;
    const timer = setInterval(() => { tries += 1; const ok = mountMenu(); mountPanelHelp(); if ((ok && tries > 6) || tries > 40) clearInterval(timer); }, 500);
    waitThenTour();
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', boot); else boot();
  return {risk, startTour: () => startTour(true), openDiscipline: () => openDiscipline(null)};
})();

// ── T-345: Comfort | Compact density (user 6 Oct). The root class is set before first paint by the inline script in index.html;
// this adds the top-bar switch, persists the choice (UI preference only: localStorage `mia.density`) and publishes the sticky
// bar height as --topbar-h so the chart dock sticks just below it even when the bar wraps into two rows.
window.MIA_DENSITY = (function () {
  const doc = document, root = doc.documentElement, KEY = 'mia.density';
  const get = () => (root.classList.contains('density-compact') ? 'compact' : 'comfort');
  function set(mode, save) {
    root.classList.toggle('density-compact', mode === 'compact');
    root.classList.toggle('density-comfort', mode !== 'compact');
    if (save) { try { localStorage.setItem(KEY, mode); } catch { /* preference only */ } }
    for (const b of doc.querySelectorAll('#density-ctl button')) b.setAttribute('aria-pressed', String(b.dataset.density === mode));
    syncBar();
  }
  function syncBar() {
    const bar = doc.querySelector('.compact-topbar');
    if (bar && getComputedStyle(bar).position === 'sticky') root.style.setProperty('--topbar-h', Math.ceil(bar.getBoundingClientRect().height) + 'px');
    else root.style.setProperty('--topbar-h', '0px');
  }
  function mount() {
    const host = doc.querySelector('.compact-topbar .topbar-right');
    if (!host || doc.getElementById('density-ctl')) return Boolean(host);
    const ctl = doc.createElement('span');
    ctl.id = 'density-ctl'; ctl.className = 'density-ctl'; ctl.setAttribute('role', 'group'); ctl.setAttribute('aria-label', 'Display density');
    ctl.title = 'Comfort: larger text and rows for market hours. Compact: more data per screen.';
    for (const [mode, label] of [['comfort', 'Comfort'], ['compact', 'Compact']]) {
      const b = doc.createElement('button');
      b.type = 'button'; b.dataset.density = mode; b.textContent = label;
      b.addEventListener('click', () => set(mode, true));
      ctl.appendChild(b);
    }
    host.prepend(ctl);
    return true;
  }
  function boot() {
    mount(); set(get(), false);
    const bar = doc.querySelector('.compact-topbar');
    if (bar && window.ResizeObserver) new ResizeObserver(syncBar).observe(bar);
    window.addEventListener('resize', syncBar);
  }
  if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', boot); else boot();
  return {get, set: mode => set(mode, true)};
})();
