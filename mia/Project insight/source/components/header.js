/**
 * Top Navigation & Telemetry Header Component
 * FLICKER-FREE: skeleton built once; only dynamic values patched on each call.
 */
import { store } from '../state.js';

let _headerBuilt = false;
let _lastActivePair = null;
let _lastViewMode   = null;
let _lastFyersToken = null; // last provider/session label key

export function renderHeader(container, onPairChange, onSingleSymbolChange, onAuthClick, onRefreshClick) {
  const state     = store.getState();
  const session   = state.session || {};
  const fyers     = state.fyersStatus || {};
  const isLive    = session.is_market_open;
  const activePair = state.activePair;
  const viewMode  = state.viewMode;

  // ── Build skeleton only once (or if pair/mode changed) ──────────────────
  const pairChanged = activePair !== _lastActivePair || viewMode !== _lastViewMode;
  if (!_headerBuilt || pairChanged || !container.querySelector('header.top-header')) {
    _headerBuilt    = true;
    _lastActivePair = activePair;
    _lastViewMode   = viewMode;

    const nb = viewMode === 'PAIR' && activePair === 'NIFTY_BANKNIFTY'      ? 'active' : '';
    const fm = viewMode === 'PAIR' && activePair === 'FINNIFTY_MIDCPNIFTY'  ? 'active' : '';

    container.innerHTML = [
      '<header class="top-header">',
      '  <div class="logo-section">',
      '    <div class="logo-icon">⚡</div>',
      '    <div class="logo-text">',
      '      <span>mybullandbear</span>',
      '      <span class="logo-badge">PRO</span>',
      '    </div>',
      '  </div>',
      '  <div class="header-center">',
      '    <div class="symbol-selector" id="pair-selector-group">',
      `      <button class="pair-btn ${nb}" data-pair="NIFTY_BANKNIFTY">`,
      '        <span>⚡</span><span>NIFTY &amp; BANKNIFTY</span>',
      '      </button>',
      `      <button class="pair-btn ${fm}" data-pair="FINNIFTY_MIDCPNIFTY">`,
      '        <span>⚡</span><span>FINNIFTY &amp; MIDCAP</span>',
      '      </button>',
      '    </div>',
      '  </div>',
      '  <div class="header-actions">',
      '    <div id="hdr-session-badge" class="session-badge session-closed">',
      '      <span class="pulse-dot"></span>',
      '      <span id="hdr-session-state">OFF-MARKET</span>',
      '      <span id="hdr-session-time" style="opacity:0.6;margin-left:4px;"></span>',
      '    </div>',
      '    <div id="hdr-datasource" class="logo-badge" style="color:#f59e0b;">\u25cf LOADING</div>',
      '    <button class="btn-fyers" id="btn-open-fyers">',
      '      <span id="hdr-fyers-dot" class="fyers-dot"></span>',
      '      <span id="hdr-fyers-label">KITE …</span>',
      '    </button>',
      '    <button class="btn-fyers" id="btn-manual-refresh" title="Force Refresh">',
      '      <span>\uD83D\uDD04</span>',
      '    </button>',
      '  </div>',
      '</header>',
    ].join('\n');

    // Attach listeners (only needed after full rebuild)
    container.querySelectorAll('.pair-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const pair = btn.getAttribute('data-pair');
        if (onPairChange) onPairChange(pair);
      });
    });
    const fyersBtn = container.querySelector('#btn-open-fyers');
    if (fyersBtn && onAuthClick) fyersBtn.addEventListener('click', onAuthClick);
    const refreshBtn = container.querySelector('#btn-manual-refresh');
    if (refreshBtn && onRefreshClick) refreshBtn.addEventListener('click', onRefreshClick);

    _lastFyersToken = null; // force update after rebuild
  }

  // ── Patch dynamic values in-place every call ────────────────────────────
  const sessionBadge = container.querySelector('#hdr-session-badge');
  if (sessionBadge) {
    sessionBadge.className = `session-badge ${isLive ? 'session-live' : 'session-closed'}`;
  }
  _setText(container.querySelector('#hdr-session-state'), session.session_state || 'OFF-MARKET');
  _setText(container.querySelector('#hdr-session-time'),  (session.current_time_ist || '') + ' IST');

  const dsEl = container.querySelector('#hdr-datasource');
  if (dsEl) {
    const src = state.dataSource || 'REAL_MARKET';
    const col = (src === 'KITE_LIVE' || src === 'FYERS_LIVE') ? '#10b981' : (src === 'NSE_LIVE' ? '#38bdf8' : '#f59e0b');
    dsEl.style.color = col;
    _setText(dsEl, '\u25cf ' + src);
  }

  // T-161: this Insight copy reads Kite (insight_data /api/fyers/status returns provider "KITE",
  // has_token, token_valid, last_error); the label names the provider and its session state.
  const brokerKey = providerSessionLabel(fyers).join('|');
  if (brokerKey !== _lastFyersToken) {
    _lastFyersToken = brokerKey;
    const [label, connected] = providerSessionLabel(fyers);
    const dotEl   = container.querySelector('#hdr-fyers-dot');
    const labelEl = container.querySelector('#hdr-fyers-label');
    if (dotEl)   dotEl.className   = `fyers-dot ${connected ? 'connected' : ''}`;
    if (labelEl) labelEl.textContent = label;
  }
}

/**
 * Provider + session state text for the header button, from the status payload the app already stores.
 * Returns [label, connected]. token_valid: true = checked, false = expired, null/undefined = not checked.
 */
export function providerSessionLabel(status) {
  const s = status || {};
  const provider = String(s.provider || 'KITE').toUpperCase();
  if (!s.has_token) {
    return [s.is_configured === false ? `${provider} NOT CONFIGURED` : `${provider} LOGGED OUT`, false];
  }
  if (s.token_valid === false) return [`${provider} SESSION EXPIRED`, false];
  if (s.last_error) return [`${provider} ERROR`, false];
  if (s.token_valid === true) return [`${provider} ACTIVE`, true];
  return [`${provider} CONNECTED`, true];
}

function _setText(el, text) {
  if (el && el.textContent !== text) el.textContent = text;
}
