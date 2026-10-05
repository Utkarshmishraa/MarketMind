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
    renderBreadth(signals?.breadth);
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
fetchAll().then(() => startCountdown()).catch(() => startCountdown());


// ── Chart overlays for every Orchestrator chart (T-179): EMA 7/9/20/50/100 + Supertrend (7,3), the same
//    definitions as MIA's Live chart (athena client lib/chartIndicators.js). A clickable legend toggles each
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
  function supertrend(c, n, m) {
    if (c.length <= n) return [];
    const tr = c.map((x, i) => i === 0 ? x.high - x.low : Math.max(x.high - x.low, Math.abs(x.high - c[i - 1].close), Math.abs(x.low - c[i - 1].close)));
    let atr = tr.slice(1, n + 1).reduce((s, v) => s + v, 0) / n, up = 0, lo = 0, trendUp = true; const out = [];
    for (let i = n; i < c.length; i += 1) {
      if (i > n) atr = (atr * (n - 1) + tr[i]) / n;
      const mid = (c[i].high + c[i].low) / 2, bu = mid + m * atr, bl = mid - m * atr, pc = c[i - 1].close;
      up = i === n || bu < up || pc > up ? bu : up; lo = i === n || bl > lo || pc < lo ? bl : lo;
      if (trendUp && c[i].close < lo) trendUp = false; else if (!trendUp && c[i].close > up) trendUp = true;
      out.push({ time: c[i].time, value: trendUp ? lo : up, color: trendUp ? '#22c55e' : '#ef4444' });
    }
    return out;
  }
  function add(chart, candles, legendHost) {
    const clean = (candles || []).filter(x => [x.open, x.high, x.low, x.close].every(Number.isFinite));
    const series = {};
    LIST.forEach(o => {
      const s = chart.addLineSeries({ color: o.color, lineWidth: o.mult ? 2 : 1, priceLineVisible: false,
        lastValueVisible: false, crosshairMarkerVisible: false, visible: isOn(o.id) });
      s.setData(o.mult ? supertrend(clean, o.period, o.mult) : ema(clean, o.period));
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
  function update(entry, candles) {
    const clean = (candles || []).filter(x => [x.open, x.high, x.low, x.close].every(Number.isFinite));
    LIST.forEach(o => entry.series[o.id]?.setData(o.mult ? supertrend(clean, o.period, o.mult) : ema(clean, o.period)));
  }
  return { add, update, markers };
})();
