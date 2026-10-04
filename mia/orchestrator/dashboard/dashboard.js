// Market Inteli Assist — Dashboard v2
'use strict';

const REFRESH_INTERVAL = 30;   // seconds between auto-refreshes
const API_BASE = '';            // same origin

let countdownTimer = null;
let secondsLeft = REFRESH_INTERVAL;
let isRefreshing = false;

// ── Clock ────────────────────────────────────────────────────────────────────
function tickClock() {
  const now = new Date();
  const ist = now.toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false });
  document.getElementById('ist-clock').textContent = ist;
}
setInterval(tickClock, 1000);
tickClock();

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
  { name: 'Athena', key: 'athena' },
  { name: 'Insight', key: 'insight' },
  { name: 'Tracker', key: 'tracker' },
  { name: 'Telegram', key: 'notifier' },
];

async function updateHealthBar() {
  let health = null;
  try { health = await safeFetch(`${API_BASE}/health`, {}, 8000); } catch { /* explicitly unavailable below */ }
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
  time(time) { return new Date(Number(time) * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST'; },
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
  setTechRow('tech-ema44',  tech?.ema_44,  aboveBelow);
  setTechRow('tech-ema200', tech?.ema_200, aboveBelow);

  const stEl = document.getElementById('tech-st');
  if (tech?.supertrend_value != null) {
    const dir = tech.supertrend_direction;
    stEl.textContent = `${FMT2(tech.supertrend_value)} ${dir || ''}`;
    stEl.className = `tech-val ${dir === 'UP' || dir === 'BULLISH' ? 'bull' : dir === 'DOWN' || dir === 'BEARISH' ? 'bear' : ''}`;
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
  badge.textContent = state.replace(/_/g, ' ');
  badge.className = `state-badge ${stateClass(state)}`;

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

  document.getElementById('setup-note').textContent = '';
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
    const conf = d.data_confidence || '—';
    const hasConflict = d.data_conflict;
    const reasons = (d.reasons || []).join(' · ').slice(0, 120);
    const ver = d.methodology_version || '—';
    tr.innerHTML = `
      <td>${ts}</td>
      <td><span class="dec-pill ${pillClass}">${tok.replace(/_/g, ' ')}</span></td>
      <td class="${confClass(conf)}">${conf}</td>
      <td class="${hasConflict ? 'conflict-yes' : 'conflict-no'}">${hasConflict ? 'YES' : 'NO'}</td>
      <td class="reasons-cell">${reasons || '—'}</td>
      <td class="text-muted" style="font-size:10px">${ver}</td>`;
    tbody.appendChild(tr);
  });
}

// ── Mode badge ────────────────────────────────────────────────────────────────
function renderMode(mode, isDemo) {
  const badge = document.getElementById('mode-badge');
  if (isDemo) {
    badge.textContent = 'DEMO / SIMULATED';
    badge.className = 'mode-badge mode-demo';
    document.getElementById('demo-banner').classList.add('visible');
    return;
  }
  document.getElementById('demo-banner').classList.remove('visible');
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
    const ok = p.status === 'VALID';
    const err = p.status === 'ERROR' || p.status === 'TIMEOUT';
    dotEl.className = `dot ${ok ? 'dot-green' : err ? 'dot-red' : 'dot-amber'}`;
    stEl.textContent = ok ? '' : p.status;
    badge.title = [`${name}: ${p.status}`, p.latency_ms != null ? `${p.latency_ms}ms` : '', p.error || p.last_error || ''].filter(Boolean).join(' · ');
  });
}

// ── Main fetch ────────────────────────────────────────────────────────────────
async function fetchAll() {
  let status = null;
  let isDemo = false;
  let analysis = null;

  const reads = await Promise.allSettled([
    safeFetch(`${API_BASE}/api/orchestrator/status`),
    safeFetch(`${API_BASE}/api/orchestrator/history?limit=20`),
    safeFetch(`${API_BASE}/api/orchestrator/signals`),
    safeFetch(`${API_BASE}/api/orchestrator/market/nifty`),
  ]);
  status = reads[0].status === 'fulfilled' ? reads[0].value : null;
  const decisions = reads[1].status === 'fulfilled' ? reads[1].value?.items ?? [] : [];
  const signals = reads[2].status === 'fulfilled' ? reads[2].value : null;
  const market = reads[3].status === 'fulfilled' ? reads[3].value : null;
  if (status && signals?.technical) status.technical = signals.technical;

  const latest = decisions[0] ?? null;
  renderMode(status?.mode, isDemo);

  if (isDemo && analysis) {
    renderTechnical(analysis.technical, analysis.nifty?.price, analysis.nifty);
    renderRegime(analysis.regime);
    renderDirection(analysis.direction);
    renderSetup(analysis.setup, analysis.setup?.state);
  } else {
    // A stored LIVE observation from an earlier session is not a current price; require VALID and recent.
    const quote = market?.observations?.find(observation => observation.mode === 'LIVE' && observation.status === 'VALID'
      && Date.now() - Date.parse(observation.observed_at) < 120_000) || null;
    renderTechnical(status?.technical ?? null, quote?.price ?? null, quote);
    // Without a verified live observation the figure is a candle close, never a current price.
    const priceEl = document.getElementById('nifty-price');
    priceEl.dataset.stale = quote ? 'false' : 'true';
    priceEl.title = quote ? 'Verified live quote' : 'No verified live quote — last candle close, not a current price';
    renderRegime(latest?.regime);
    renderDirection(latest?.direction);
    renderSetup(latest?.setup, latest?.decision);
  }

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
    await triggerRefresh();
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
fetchAll().then(() => startCountdown()).catch(() => startCountdown());


// ── Explain with local AI (T-178): AIAD's grounded answer about what the dashboard shows ─────────────────────
(function initExplainDashboard() {
  const btn = document.getElementById('explain-dash-btn');
  const input = document.getElementById('explain-dash-q');
  const out = document.getElementById('explain-dash-out');
  if (!btn || !out) return;
  async function run() {
    btn.disabled = true;
    out.textContent = 'Asking AIAD’s local model (it answers only from this dashboard’s data; up to ~2 min)…';
    try {
      const q = (input?.value || '').trim();
      const res = await fetch(`/api/orchestrator/explain/dashboard${q ? `?question=${encodeURIComponent(q)}` : ''}`);
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
      const failed = (body.checks || []).filter(c => !c.passed).map(c => c.name.replaceAll('_', ' '));
      out.textContent = `${body.answer || '(no answer)'}

— ${body.model || 'local model'} via AIAD · ${body.seconds ?? '?'} s · ` +
        (failed.length ? `checks failed: ${failed.join(', ')}` : 'checked: grounded in the dashboard data, no trade instructions') +
        '. Advisory only.';
    } catch (e) {
      out.textContent = `AI explanation unavailable: ${e.message}`;
    } finally {
      btn.disabled = false;
    }
  }
  btn.addEventListener('click', run);
  input?.addEventListener('keydown', e => { if (e.key === 'Enter') run(); });
})();
