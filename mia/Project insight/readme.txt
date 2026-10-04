/**
 * Continuous Live ATM +- 2 Signals & Strike Matrix Component
 * Displays real-time PineScript OTT & ADX indicators + Option Chain Pricing
 * Strictly monitors ATM +- 2 Options (ATM-2, ATM-1, ATM, ATM+1, ATM+2).
 * Features:
 * - Real-time auto-refresh every 2.5s with live spot & option pricing.
 * - Total OI, Change in OI, Strike PCR, Net Difference in OI (PE - CE, PE Chg - CE Chg).
 * - Action Signal Column: BUY CE, BUY PE, SELL CE, SELL PE, NEUTRAL.
 * - Filters: [🔥 Strike Matrix (ATM ± 2)] [🚀 Buying Signals] [🛡️ Selling Signals] [⭐ AI Top Picks]
 * - Symbol Switcher: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY.
 * - Interactive 5m Option Candlestick Chart link for each strike.
 */
import { ApiClient } from '../api.js';

let currentFilterMode = 'MATRIX'; // 'MATRIX' | 'BUYER' | 'SELLER' | 'TOP'
let currentSymbol = 'NIFTY';       // 'NIFTY' | 'BANKNIFTY' | 'FINNIFTY' | 'MIDCPNIFTY'
let refreshTimer = null;
let lastSignalsData = [];

let _lastAtmScrollLeft = null;
let _isUserTouchingAtm = false;

export function renderAtmSignalsTable(container, initialData = null) {
  if (initialData && initialData.length > 0) {
    lastSignalsData = initialData;
  }

  // Initial render
  container.innerHTML = buildTableHTML(lastSignalsData, currentFilterMode, currentSymbol);
  attachTableEventListeners(container);

  // Start continuous polling loop (every 2.5 seconds)
  if (refreshTimer) {
    clearInterval(refreshTimer);
  }

  const pollAtmSignals = async () => {
    // Only continue polling if container is still connected to the DOM
    if (!document.body.contains(container)) {
      clearInterval(refreshTimer);
      refreshTimer = null;
      return;
    }

    // If user is actively touching or scrolling on mobile, pause DOM update to prevent interruption
    if (_isUserTouchingAtm) return;

    try {
      const data = await ApiClient.fetchAtmSignals();
      if (data && data.length > 0) {
        lastSignalsData = data;
        const countSpan = container.querySelector('#signals-count-badge');
        if (countSpan) {
          countSpan.textContent = `● LIVE UPDATING (${lastSignalsData.length} INDICES)`;
        }

        const scrollWrapper = container.querySelector('#atm-matrix-scroll-wrapper');
        const existingTbody = container.querySelector('#atm-matrix-table-body');
        const summaryBanner = container.querySelector('#atm-corridor-summary-banner');

        // FLICKER-FREE & SCROLL-PRESERVING IN-PLACE UPDATE:
        // If not in TOP picks mode and the table elements exist, update ONLY the rows and summary!
        // This ensures the browser NEVER resets scrollLeft to 0 (Call data) during background polling!
        if (currentFilterMode !== 'TOP' && scrollWrapper && existingTbody) {
          if (scrollWrapper.scrollLeft > 0) {
            _lastAtmScrollLeft = scrollWrapper.scrollLeft;
          }

          const symData = lastSignalsData.find(s => s.symbol === currentSymbol) || lastSignalsData[0];
          if (symData) {
            const spot = symData.spot_price || 0;
            const atm = symData.atm_strike || 0;
            const matrix = symData.strikes_matrix || [];

            let displayStrikes = matrix;
            if (currentFilterMode === 'BUYER') {
              displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'BUYER');
            } else if (currentFilterMode === 'SELLER') {
              displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'SELLER');
            }

            existingTbody.innerHTML = displayStrikes.length > 0 
              ? displayStrikes.map(r => renderMatrixRow(symData.symbol, r, spot, atm)).join('') 
              : `<tr><td colspan="7" style="text-align: center; padding: 25px; color: var(--text-muted);">No strikes matched filter mode "${currentFilterMode}" for ${symData.symbol}.</td></tr>`;

            if (summaryBanner) {
              summaryBanner.innerHTML = buildCorridorSummaryBannerInner(symData);
            }

            attachChartClickListeners(container);
            return;
          }
        }

        // Full dynamic content render if switching modes or first load
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
          _setupAtmScrollListeners(container);
        }
      }
    } catch (err) {
      console.debug('ATM signals refresh error:', err);
    }
  };

  // Immediate first poll if no initial data
  if (!initialData || initialData.length === 0) {
    pollAtmSignals();
  }

  refreshTimer = setInterval(pollAtmSignals, 2500);
}

function attachTableEventListeners(container) {
  // Filter button clicks
  container.querySelectorAll('.signal-filter-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const mode = btn.getAttribute('data-mode');
      if (mode && mode !== currentFilterMode) {
        currentFilterMode = mode;
        container.querySelectorAll('.signal-filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
        }
      }
    });
  });

  // Symbol selector pills
  container.querySelectorAll('.atm-sym-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const sym = btn.getAttribute('data-sym');
      if (sym && sym !== currentSymbol) {
        currentSymbol = sym;
        container.querySelectorAll('.atm-sym-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
        }
      }
    });
  });

  attachChartClickListeners(container);
}

function attachChartClickListeners(container) {
  container.querySelectorAll('.view-opt-chart-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const sym = btn.getAttribute('data-sym');
      const stk = parseFloat(btn.getAttribute('data-stk'));
      const otype = btn.getAttribute('data-type');

      // Dispatch global event for option chart
      window.dispatchEvent(new CustomEvent('open-option-chart', {
        detail: { symbol: sym, strike: stk, optionType: otype }
      }));

      // Click option-chart tab
      const chartTabBtn = document.querySelector('.tab-btn[data-tab="option-chart"]');
      if (chartTabBtn) {
        chartTabBtn.click();
      }
    });
  });
}

function buildTableHTML(signals, filterMode, activeSym) {
  return `
    <div class="glass-panel atm-signals-panel" style="margin-bottom: 20px; padding: 18px; border: 1px solid rgba(56, 189, 248, 0.28); background: linear-gradient(180deg, rgba(15, 23, 42, 0.92) 0%, rgba(10, 15, 30, 0.98) 100%); border-radius: 12px; box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);">
      <!-- Header with Title, Mode Filters, and Symbol Pills -->
      <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px; margin-bottom: 16px; border-bottom: 1px solid rgba(255, 255, 255, 0.08); padding-bottom: 14px;">
        <div style="display: flex; align-items: center; gap: 12px;">
          <span style="font-size: 26px;">⚡</span>
          <div>
            <div style="display: flex; align-items: center; gap: 8px;">
              <h3 style="margin: 0; font-size: 16px; font-weight: 800; letter-spacing: 0.5px; color: #f8fafc;">
                CONTINUOUS LIVE ATM ± 2 SIGNALS & STRIKE MATRIX
              </h3>
              <span id="signals-count-badge" class="badge-active" style="font-size: 10px; padding: 2px 8px; border-radius: 9999px; background: rgba(16, 185, 129, 0.15); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.3);">
                ● LIVE UPDATING (4 INDICES)
              </span>
            </div>
            <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 3px;">
              Strictly monitors <strong>ATM ± 2 Strikes (ATM-2, ATM-1, ATM, ATM+1, ATM+2)</strong> | Total OI, &Delta;OI, Strike PCR, Net Difference in OI & PineScript OTT Action Engine
            </div>
          </div>
        </div>

        <!-- Controls: Symbol Selector & Filter Modes -->
        <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 10px;">
          <!-- Index Switcher Pills -->
          <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 3px 6px; border-radius: 8px; border: 1px solid rgba(56, 189, 248, 0.2);">
            <span style="font-size: 10px; font-weight: 800; color: #94a3b8; margin-right: 2px;">INDEX:</span>
            ${['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(s => `
              <button class="atm-sym-btn ${activeSym === s ? 'active' : ''}" data-sym="${s}" style="padding: 4px 10px; font-size: 11px; font-weight: 800; border-radius: 5px; border: none; cursor: pointer; transition: all 0.2s ease;">
                ${s}
              </button>
            `).join('')}
          </div>

          <!-- View Mode Filter Buttons -->
          <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 3px 6px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, 0.08);">
            <button class="signal-filter-btn ${filterMode === 'MATRIX' ? 'active' : ''}" data-mode="MATRIX" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🔥 STRIKE MATRIX (5)
            </button>
            <button class="signal-filter-btn ${filterMode === 'BUYER' ? 'active' : ''}" data-mode="BUYER" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🚀 BUY SIGNALS ONLY
            </button>
            <button class="signal-filter-btn ${filterMode === 'SELLER' ? 'active' : ''}" data-mode="SELLER" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🛡️ SELL SIGNALS ONLY
            </button>
            <button class="signal-filter-btn ${filterMode === 'TOP' ? 'active' : ''}" data-mode="TOP" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              ⭐ AI TOP PICKS (4 INDICES)
            </button>
          </div>
        </div>
      </div>

      <!-- Dynamic Content Mount: Corridor Summary Card + Strike Table -->
      <div id="atm-signals-dynamic-content">
        ${buildDynamicContentHTML(signals, filterMode, activeSym)}
      </div>
    </div>
  `;
}

function buildDynamicContentHTML(signals, filterMode, activeSym) {
  if (!signals || signals.length === 0) {
    return `
      <div style="text-align: center; padding: 40px; color: var(--text-muted);">
        <div style="display: flex; flex-direction: column; align-items: center; gap: 8px;">
          <span style="font-size: 28px;">⏳</span>
          <span style="font-size: 13px;">Streaming live ATM ± 2 option chain & PineScript indicators...</span>
        </div>
      </div>
    `;
  }

  // If in TOP picks mode, render the executive 4-index comparison view
  if (filterMode === 'TOP') {
    return buildExecutiveTopPicksHTML(signals);
  }

  // Find the selected symbol's dataset
  const symData = signals.find(s => s.symbol === activeSym) || signals[0];
  if (!symData) return '';

  const spot = symData.spot_price || 0;
  const atm = symData.atm_strike || 0;
  const tech = symData.technical_indicators || {};
  const ott = tech.ott_state || 'NEUTRAL';
  const adx = tech.adx || 20.0;
  const velocity = tech.velocity || 'MODERATE';
  const corridor = symData.atm_corridor_summary || {};
  const matrix = symData.strikes_matrix || [];

  // Filter rows if BUYER or SELLER mode is active
  let displayStrikes = matrix;
  if (filterMode === 'BUYER') {
    displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'BUYER');
  } else if (filterMode === 'SELLER') {
    displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'SELLER');
  }

  return `
    <!-- 1. Live Corridor Summary Glass Banner -->
    <div id="atm-corridor-summary-banner" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-bottom: 14px; background: rgba(0, 0, 0, 0.4); padding: 12px 16px; border-radius: 10px; border: 1px solid rgba(255, 255, 255, 0.06);">
      ${buildCorridorSummaryBannerInner(symData)}
    </div>

    <!-- Mobile Quick Jump Bar (For easy 1-tap navigation between Call, Strike, Put, and Action Signals) -->
    <div class="atm-quick-jump-bar" style="display: flex; gap: 6px; margin-bottom: 10px; overflow-x: auto; padding-bottom: 4px;">
      <span style="font-size: 10px; font-weight: 800; color: #94a3b8; align-self: center; margin-right: 4px;">QUICK VIEW:</span>
      <button class="atm-jump-btn" id="atm-jump-calls" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(16,185,129,0.4); background: rgba(16,185,129,0.15); color: #34d399; cursor: pointer; white-space: nowrap;">
        🟢 Calls (CE)
      </button>
      <button class="atm-jump-btn" id="atm-jump-strike" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(56,189,248,0.4); background: rgba(56,189,248,0.15); color: #38bdf8; cursor: pointer; white-space: nowrap;">
        ⚓ Strike (ATM)
      </button>
      <button class="atm-jump-btn" id="atm-jump-puts" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(239,68,68,0.4); background: rgba(239,68,68,0.15); color: #f87171; cursor: pointer; white-space: nowrap;">
        🔴 Puts (PE)
      </button>
      <button class="atm-jump-btn" id="atm-jump-signals" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(245,158,11,0.4); background: rgba(245,158,11,0.15); color: #fbbf24; cursor: pointer; white-space: nowrap;">
        ⚡ Action Signals
      </button>
    </div>

    <!-- 2. The Full ATM ± 2 Strike Matrix Table -->
    <div id="atm-matrix-scroll-wrapper" style="overflow-x: auto; -webkit-overflow-scrolling: touch; position: relative;">
      <table class="terminal-table atm-table" style="width: 100%; min-width: 900px; font-size: 12px; border-collapse: separate; border-spacing: 0 4px;">
        <thead>
          <tr style="background: rgba(255, 255, 255, 0.04); color: var(--text-muted); font-size: 10px; text-transform: uppercase; letter-spacing: 0.5px;">
            <th id="atm-th-strike" style="padding: 10px; text-align: left; position: sticky; left: 0; background: #0c1324; z-index: 10; border-right: 1px solid rgba(56,189,248,0.3);">STRIKE / TAG</th>
            <th id="atm-th-ce" style="padding: 10px; text-align: left; background: rgba(16, 185, 129, 0.04);">CALL (CE) CONTRACT & OI</th>
            <th id="atm-th-diff" style="padding: 10px; text-align: center; background: rgba(56, 189, 248, 0.04);">OI DIFFERENCE & PCR</th>
            <th id="atm-th-pe" style="padding: 10px; text-align: right; background: rgba(239, 68, 68, 0.04);">PUT (PE) CONTRACT & OI</th>
            <th id="atm-th-sig" style="padding: 10px; text-align: center; background: rgba(245, 158, 11, 0.08); border-left: 1px solid rgba(245, 158, 11, 0.3); border-right: 1px solid rgba(245, 158, 11, 0.3); color: #f8fafc; font-weight: 800;">
              ⚡ ACTION SIGNAL (BUY / SELL)
            </th>
            <th style="padding: 10px; text-align: center;">TQS SCORE</th>
            <th style="padding: 10px; text-align: center;">5m CHART</th>
          </tr>
        </thead>
        <tbody id="atm-matrix-table-body">
          ${displayStrikes.length > 0 ? displayStrikes.map(r => renderMatrixRow(symData.symbol, r, spot, atm)).join('') : `
            <tr>
              <td colspan="7" style="text-align: center; padding: 25px; color: var(--text-muted);">
                No strikes matched filter mode "${filterMode}" for ${symData.symbol}.
              </td>
            </tr>
          `}
        </tbody>
      </table>
    </div>
  `;
}

function buildCorridorSummaryBannerInner(symData) {
  const spot = symData.spot_price || 0;
  const atm = symData.atm_strike || 0;
  const tech = symData.technical_indicators || {};
  const ott = tech.ott_state || 'NEUTRAL';
  const adx = tech.adx || 20.0;
  const corridor = symData.atm_corridor_summary || {};

  return `
    <!-- Spot & ATM -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        ${symData.symbol} SPOT & ATM
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 16px; font-family: var(--font-mono); color: #f8fafc;">
          ${spot.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
        </strong>
        <span style="font-size: 11px; color: #38bdf8; font-weight: 700;">
          (ATM: ${intOrFloat(atm)})
        </span>
      </div>
    </div>

    <!-- Corridor Total OI -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        ATM ± 2 CORRIDOR TOTAL OI
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 15px; font-family: var(--font-mono); color: #cbd5e1;">
          ${corridor.total_corridor_oi_formatted || '--'}
        </strong>
        <span style="font-size: 10.5px; color: ${corridor.total_put_oi_chg >= 0 ? '#10b981' : '#ef4444'};">
          (${corridor.total_call_oi_chg_formatted || '0'} CE : ${corridor.total_put_oi_chg_formatted || '0'} PE)
        </span>
      </div>
    </div>

    <!-- Difference in OI (Net Lead) -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        DIFFERENCE IN OI (NET BIAS)
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 14px; font-family: var(--font-mono); color: ${corridor.corridor_oi_diff >= 0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_oi_diff_formatted || '--'}
        </strong>
      </div>
      <div style="font-size: 10px; color: var(--text-muted); margin-top: 1px;">
        &Delta;OI Diff: <span style="color: ${corridor.corridor_oi_chg_diff >= 0 ? '#10b981' : '#ef4444'}; font-weight: 700;">${corridor.corridor_oi_chg_diff_formatted || '0'}</span>
      </div>
    </div>

    <!-- Corridor PCR -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        CORRIDOR PCR
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 16px; font-family: var(--font-mono); color: ${corridor.corridor_pcr >= 1.0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_pcr || '--'}
        </strong>
        <span style="font-size: 10.5px; font-weight: 700; color: ${corridor.corridor_pcr >= 1.0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_pcr >= 1.15 ? 'BULLISH SUPPORT' : (corridor.corridor_pcr <= 0.85 ? 'BEARISH RESISTANCE' : 'BALANCED')}
        </span>
      </div>
    </div>

    <!-- Spot PineScript OTT & Momentum -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        SPOT PINESCRIPT OTT & ADX
      </div>
      <div style="display: flex; align-items: center; gap: 6px; margin-top: 3px;">
        <span style="font-size: 11px; padding: 2px 7px; border-radius: 4px; font-weight: 800; ${ott === 'BULLISH' ? 'background: rgba(16, 185, 129, 0.2); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.4);' : (ott === 'BEARISH' ? 'background: rgba(239, 68, 68, 0.2); color: #ef4444; border: 1px solid rgba(239, 68, 68, 0.4);' : 'background: rgba(245, 158, 11, 0.2); color: #f59e0b; border: 1px solid rgba(245, 158, 11, 0.4);')}">
          ${ott === 'BULLISH' ? '🐂 OTT BULLISH' : (ott === 'BEARISH' ? '🐻 OTT BEARISH' : '⚖️ OTT NEUTRAL')}
        </span>
        <span style="font-size: 10.5px; font-family: var(--font-mono); color: var(--text-secondary);">
          ADX: <strong>${adx.toFixed(1)}</strong>
        </span>
      </div>
    </div>
  `;
}

function _setupAtmScrollListeners(container) {
  const scrollWrapper = container.querySelector('#atm-matrix-scroll-wrapper');
  if (!scrollWrapper) return;

  scrollWrapper.addEventListener('touchstart', () => { _isUserTouchingAtm = true; }, { passive: true });
  scrollWrapper.addEventListener('touchend', () => { 
    _isUserTouchingAtm = false; 
    _lastAtmScrollLeft = scrollWrapper.scrollLeft;
  }, { passive: true });
  scrollWrapper.addEventListener('scroll', () => {
    _lastAtmScrollLeft = scrollWrapper.scrollLeft;
  }, { passive: true });

  if (_lastAtmScrollLeft !== null) {
    scrollWrapper.scrollLeft = _lastAtmScrollLeft;
    requestAnimationFrame(() => { scrollWrapper.scrollLeft = _lastAtmScrollLeft; });
    setTimeout(() => { scrollWrapper.scrollLeft = _lastAtmScrollLeft; }, 50);
  }

  // Quick jump listeners
  const btnJumpCalls = container.querySelector('#atm-jump-calls');
  const btnJumpStrike = container.querySelector('#atm-jump-strike');
  const btnJumpPuts = container.querySelector('#atm-jump-puts');
  const btnJumpSignals = container.querySelector('#atm-jump-signals');

  btnJumpCalls?.addEventListener('click', () => {
    scrollWrapper.scrollTo({ left: 0, behavior: 'smooth' });
  });
  btnJumpStrike?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-strike');
    if (el) scrollWrapper.scrollTo({ left: 0, behavior: 'smooth' });
  });
  btnJumpPuts?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-pe');
    if (el) scrollWrapper.scrollTo({ left: el.offsetLeft - 30, behavior: 'smooth' });
  });
  btnJumpSignals?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-sig');
    if (el) scrollWrapper.scrollTo({ left: el.offsetLeft - 30, behavior: 'smooth' });
  });
}

function renderMatrixRow(sym, row, spot, atm) {
  const stk = row.strike;
  const stepTag = row.step_tag;
  const isAtm = stepTag === 'ATM';
  const ce = row.call || {};
  const pe = row.put || {};
  const sig = row.signal || {};
  const oiDiff = row.oi_diff || 0;
  const strikePcr = row.strike_pcr || 1.0;

  // Moneyness / Step Tag styling
  let tagBg = 'rgba(255, 255, 255, 0.06)';
  let tagColor = '#94a3b8';
  if (isAtm) {
    tagBg = 'rgba(56, 189, 248, 0.2)';
    tagColor = '#38bdf8';
  } else if (stepTag.includes('1')) {
    tagBg = 'rgba(16, 185, 129, 0.15)';
    tagColor = '#34d399';
  } else if (stepTag.includes('2')) {
    tagBg = 'rgba(245, 158, 11, 0.15)';
    tagColor = '#fbbf24';
  }

  // Action Signal Badge & Detail
  let signalHtml = '';
  const act = sig.action || 'NEUTRAL';
  const tqs = sig.tqs_score || 50.0;
  const tqsColor = tqs >= 85 ? '#10b981' : (tqs >= 70 ? '#38bdf8' : '#f59e0b');

  if (act === 'BUY_CE' || act === 'BUY_PE') {
    const isCe = act === 'BUY_CE';
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
        <span style="display: inline-block; padding: 3px 9px; border-radius: 6px; font-size: 11px; font-weight: 800; letter-spacing: 0.3px; ${isCe ? 'background: linear-gradient(135deg, rgba(16, 185, 129, 0.25), rgba(5, 150, 105, 0.3)); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.5); box-shadow: 0 0 10px rgba(16, 185, 129, 0.2);' : 'background: linear-gradient(135deg, rgba(239, 68, 68, 0.25), rgba(220, 38, 38, 0.3)); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.5); box-shadow: 0 0 10px rgba(239, 68, 68, 0.2);'}">
          ${sig.action_label}
        </span>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); line-height: 1.2;">
          <span style="color: #10b981; font-weight: 700;">T1: ₹${sig.target_price}</span> | <span style="color: #ef4444;">SL: ₹${sig.stop_loss_price}</span>
        </div>
        <div style="font-size: 9.5px; color: #94a3b8; max-width: 190px; text-align: center; white-space: normal; line-height: 1.15; margin-top: 1px;">
          ${sig.reason || ''}
        </div>
      </div>
    `;
  } else if (act === 'SELL_CE' || act === 'SELL_PE') {
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
        <span style="display: inline-block; padding: 3px 9px; border-radius: 6px; font-size: 11px; font-weight: 800; letter-spacing: 0.3px; background: linear-gradient(135deg, rgba(56, 189, 248, 0.25), rgba(2, 132, 199, 0.3)); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.5); box-shadow: 0 0 10px rgba(56, 189, 248, 0.2);">
          ${sig.action_label}
        </span>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); line-height: 1.2;">
          <span style="color: #38bdf8; font-weight: 700;">Credit: ₹${sig.net_credit}</span> | <span style="color: #cbd5e1;">Tgt: ₹${sig.target_price}</span>
        </div>
        <div style="font-size: 9.5px; color: #94a3b8; max-width: 190px; text-align: center; white-space: normal; line-height: 1.15; margin-top: 1px;">
          ${sig.reason || ''}
        </div>
      </div>
    `;
  } else {
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 2px;">
        <span style="display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 10.5px; font-weight: 700; background: rgba(255, 255, 255, 0.05); color: #94a3b8; border: 1px solid rgba(255, 255, 255, 0.1);">
          ⚖️ NEUTRAL
        </span>
        <div style="font-size: 9.5px; color: #64748b; max-width: 160px; text-align: center; white-space: normal;">
          ${sig.reason || 'Monitoring corridor'}
        </div>
      </div>
    `;
  }

  return `
    <tr style="background: ${isAtm ? 'rgba(56, 189, 248, 0.03)' : 'rgba(255, 255, 255, 0.015)'}; border-bottom: 1px solid rgba(255, 255, 255, 0.04); transition: background 0.15s ease;" onmouseover="this.style.background='rgba(56, 189, 248, 0.06)'" onmouseout="this.style.background='${isAtm ? 'rgba(56, 189, 248, 0.03)' : 'rgba(255, 255, 255, 0.015)'}'">
      <!-- 1. STRIKE & TAG -->
      <td style="padding: 10px; white-space: nowrap;">
        <div style="display: flex; align-items: center; gap: 6px;">
          <strong style="font-size: 14px; font-family: var(--font-mono); color: #f8fafc;">
            ${intOrFloat(stk)}
          </strong>
          <span style="font-size: 10px; font-weight: 800; padding: 1px 6px; border-radius: 4px; background: ${tagBg}; color: ${tagColor}; border: 1px solid ${tagColor};">
            ${stepTag}
          </span>
        </div>
        <div style="font-size: 10px; color: var(--text-muted); font-family: var(--font-mono); margin-top: 2px;">
          ${row.dist_from_spot > 0 ? `+${row.dist_from_spot}` : row.dist_from_spot} pts from spot
        </div>
      </td>

      <!-- 2. CALL (CE) CONTRACT -->
      <td style="padding: 10px; background: rgba(16, 185, 129, 0.015);">
        <div style="display: flex; align-items: baseline; gap: 6px;">
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #38bdf8;">
            ₹${(ce.ltp || 0).toFixed(2)}
          </strong>
          <span style="font-size: 10.5px; font-family: var(--font-mono); color: ${ce.pchange >= 0 ? '#10b981' : '#ef4444'};">
            ${ce.pchange >= 0 ? '+' : ''}${(ce.pchange || 0).toFixed(1)}%
          </span>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${ce.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${ce.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${ce.oi_chg_formatted || '0'})</span>
        </div>
        <div style="display: flex; align-items: center; gap: 4px; margin-top: 2px;">
          <span class="badge ${ce.buildup_badge || 'badge-neutral'}" style="font-size: 8.5px; padding: 1px 4px; border-radius: 3px; font-weight: 800;">
            ${ce.buildup ? ce.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
          <span style="font-size: 9.5px; font-weight: 700; color: ${ce.opt_above_ott ? '#10b981' : '#f59e0b'};">
            ${ce.opt_above_ott ? `▲ Opt > OTT (+₹${ce.opt_distance})` : '▼ Under OTT'}
          </span>
        </div>
      </td>

      <!-- 3. OI DIFFERENCE & PCR -->
      <td style="padding: 10px; text-align: center; background: rgba(56, 189, 248, 0.015);">
        <div style="font-family: var(--font-mono); font-size: 12px; font-weight: 800; color: ${oiDiff >= 0 ? '#10b981' : '#ef4444'};">
          ${row.oi_diff_formatted || '--'}
        </div>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); margin-top: 1px;">
          &Delta;OI: <strong style="color: ${row.oi_chg_diff >= 0 ? '#10b981' : '#ef4444'};">${row.oi_chg_diff_formatted || '0'}</strong>
        </div>
        <div style="display: inline-flex; align-items: center; gap: 4px; margin-top: 2px;">
          <span style="font-size: 10px; font-family: var(--font-mono); color: #cbd5e1;">
            PCR: <strong style="color: ${strikePcr >= 1.0 ? '#10b981' : '#ef4444'};">${strikePcr.toFixed(2)}</strong>
          </span>
        </div>
        <div style="font-size: 8.5px; font-weight: 800; color: ${row.writer_bias === 'BULLISH_SUPPORT' ? '#10b981' : (row.writer_bias === 'BEARISH_RESISTANCE' ? '#ef4444' : '#94a3b8')}; margin-top: 1px;">
          ${row.dominant_writer || ''}
        </div>
      </td>

      <!-- 4. PUT (PE) CONTRACT -->
      <td style="padding: 10px; text-align: right; background: rgba(239, 68, 68, 0.015);">
        <div style="display: flex; align-items: baseline; justify-content: flex-end; gap: 6px;">
          <span style="font-size: 10.5px; font-family: var(--font-mono); color: ${pe.pchange >= 0 ? '#10b981' : '#ef4444'};">
            ${pe.pchange >= 0 ? '+' : ''}${(pe.pchange || 0).toFixed(1)}%
          </span>
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #38bdf8;">
            ₹${(pe.ltp || 0).toFixed(2)}
          </strong>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${pe.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${pe.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${pe.oi_chg_formatted || '0'})</span>
        </div>
        <div style="display: flex; align-items: center; justify-content: flex-end; gap: 4px; margin-top: 2px;">
          <span style="font-size: 9.5px; font-weight: 700; color: ${pe.opt_above_ott ? '#10b981' : '#f59e0b'};">
            ${pe.opt_above_ott ? `▲ Opt > OTT (+₹${pe.opt_distance})` : '▼ Under OTT'}
          </span>
          <span class="badge ${pe.buildup_badge || 'badge-neutral'}" style="font-size: 8.5px; padding: 1px 4px; border-radius: 3px; font-weight: 800;">
            ${pe.buildup ? pe.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
        </div>
      </td>

      <!-- 5. ACTION SIGNAL (BUY / SELL) -->
      <td style="padding: 10px; text-align: center; background: rgba(245, 158, 11, 0.03); border-left: 1px solid rgba(245, 158, 11, 0.15); border-right: 1px solid rgba(245, 158, 11, 0.15);">
        ${signalHtml}
      </td>

      <!-- 6. TQS SCORE -->
      <td style="padding: 10px; text-align: center;">
        <div style="font-size: 13px; font-family: var(--font-mono); font-weight: 800; color: ${tqsColor};">
          ${tqs.toFixed(0)} <span style="font-size: 9.5px; color: var(--text-muted);">/100</span>
        </div>
        <div style="font-size: 9px; font-weight: 700; color: ${tqsColor};">
          ${sig.conviction || 'NEUTRAL'}
        </div>
      </td>

      <!-- 7. 5m CHART BUTTONS -->
      <td style="padding: 10px; text-align: center; white-space: nowrap;">
        <div style="display: flex; flex-direction: column; gap: 4px; align-items: center;">
          <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${stk}" data-type="CE" style="padding: 2px 7px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35); cursor: pointer;">
            🕯️ CE 5m
          </button>
          <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${stk}" data-type="PE" style="padding: 2px 7px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(239, 68, 68, 0.15); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.35); cursor: pointer;">
            🕯️ PE 5m
          </button>
        </div>
      </td>
    </tr>
  `;
}

function buildExecutiveTopPicksHTML(signals) {
  return `
    <div style="overflow-x: auto;">
      <table class="terminal-table atm-table" style="width: 100%; font-size: 12px; border-collapse: separate; border-spacing: 0 4px;">
        <thead>
          <tr style="background: rgba(255, 255, 255, 0.04); color: var(--text-muted); font-size: 10.5px; text-transform: uppercase;">
            <th style="padding: 10px; text-align: left;">INDEX / SPOT</th>
            <th style="padding: 10px; text-align: center;">PINESCRIPT TREND</th>
            <th style="padding: 10px; text-align: center;">ROLE</th>
            <th style="padding: 10px; text-align: left;">TOP STRIKE (ATM ± 2)</th>
            <th style="padding: 10px; text-align: right;">LTP & SPREAD</th>
            <th style="padding: 10px; text-align: right;">TARGET / CREDIT</th>
            <th style="padding: 10px; text-align: center;">TQS SCORE</th>
            <th style="padding: 10px; text-align: left;">BOT STATUS</th>
          </tr>
        </thead>
        <tbody>
          ${signals.map(s => {
            const buyer = s.best_buyer_trade;
            const seller = s.best_seller_trade;
            const top = s.top_recommendation || {};
            let rows = [];
            if (buyer) rows.push(renderTopRow(s.symbol, s.spot_price, s.atm_strike, s.lot_size, s.technical_indicators, buyer, 'BUYER', top.role === 'BUYER', s.bot_status));
            if (seller) rows.push(renderTopRow(s.symbol, s.spot_price, s.atm_strike, s.lot_size, s.technical_indicators, seller, 'SELLER', top.role === 'SELLER', s.bot_status));
            return rows.join('');
          }).join('')}
        </tbody>
      </table>
    </div>
  `;
}

function renderTopRow(sym, spot, atm, lotSize, tech, trade, role, isTop, botStatus) {
  if (!trade) return '';
  const isBuyer = role === 'BUYER';
  const ott = tech?.ott_state || 'NEUTRAL';
  const adx = tech?.adx || 20.0;
  const isOttBull = ott === 'BULLISH';
  const isOttBear = ott === 'BEARISH';
  const tqs = trade.tqs_score || 80.0;
  const tqsColor = tqs >= 85 ? '#10b981' : (tqs >= 70 ? '#38bdf8' : '#f59e0b');

  return `
    <tr style="background: rgba(255, 255, 255, 0.02); transition: background 0.15s ease;" onmouseover="this.style.background='rgba(56, 189, 248, 0.05)'" onmouseout="this.style.background='rgba(255, 255, 255, 0.02)'">
      <td style="padding: 10px;">
        <div style="display: flex; align-items: center; gap: 8px;">
          <strong style="font-size: 13px; color: #f8fafc;">${sym}</strong>
          ${isTop ? `<span style="font-size: 9.5px; padding: 1px 5px; border-radius: 4px; background: rgba(239, 68, 68, 0.2); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.4); font-weight: 800;">★ TOP PICK</span>` : ''}
        </div>
        <div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted); margin-top: 2px;">
          Spot: <span style="color: var(--text-primary); font-weight: 600;">${spot.toLocaleString('en-IN', { minimumFractionDigits: 1 })}</span> | ATM: ${intOrFloat(atm)}
        </div>
      </td>
      <td style="padding: 10px; text-align: center;">
        <div style="display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 4px; font-weight: 800; font-size: 10.5px; ${isOttBull ? 'background: rgba(16, 185, 129, 0.15); color: #10b981;' : (isOttBear ? 'background: rgba(239, 68, 68, 0.15); color: #ef4444;' : 'background: rgba(245, 158, 11, 0.15); color: #f59e0b;')}">
          ${isOttBull ? '🐂' : (isOttBear ? '🐻' : '⚖️')} OTT ${ott}
        </div>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); margin-top: 2px;">
          ADX: ${adx.toFixed(1)}
        </div>
      </td>
      <td style="padding: 10px; text-align: center;">
        <span style="display: inline-block; padding: 3px 8px; border-radius: 5px; font-size: 10.5px; font-weight: 800; ${isBuyer ? 'background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4);' : 'background: rgba(56, 189, 248, 0.2); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4);'}">
          ${isBuyer ? '🚀 BUY MOMENTUM' : '🛡️ SELL DECAY'}
        </span>
      </td>
      <td style="padding: 10px;">
        <div style="display: flex; align-items: center; gap: 6px;">
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #f1f5f9;">
            ${trade.strike_label || trade.strike}
          </strong>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${trade.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${trade.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${trade.oi_chg_formatted || '0'})</span>
        </div>
        <div style="font-size: 9.5px; font-weight: 700; color: ${trade.option_ott_confirmed ? '#10b981' : '#f59e0b'}; margin-top: 1px;">
          ${trade.option_ott_confirmed ? '▲ Opt Confirmed with OTT' : '▼ Opt Testing OTT'}
        </div>
      </td>
      <td style="padding: 10px; text-align: right;">
        <div style="font-family: var(--font-mono); font-size: 13px; font-weight: 800; color: #38bdf8;">
          ₹${(trade.ltp || 0).toFixed(2)}
        </div>
      </td>
      <td style="padding: 10px; text-align: right;">
        ${isBuyer ? `
          <div style="font-family: var(--font-mono); font-size: 11px; color: #10b981; font-weight: 700;">
            T1: ₹${(trade.target1_price || 0).toFixed(1)}
          </div>
          <div style="font-family: var(--font-mono); font-size: 10px; color: #ef4444;">
            SL: ₹${(trade.stop_loss_price || 0).toFixed(1)}
          </div>
        ` : `
          <div style="font-family: var(--font-mono); font-size: 11px; color: #38bdf8; font-weight: 700;">
            Credit: ₹${(trade.net_credit_inr || 0).toLocaleString('en-IN')}
          </div>
          <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted);">
            Theta: ₹${trade.daily_theta_inr || 0}/d
          </div>
        `}
      </td>
      <td style="padding: 10px; text-align: center;">
        <div style="font-size: 13px; font-family: var(--font-mono); font-weight: 800; color: ${tqsColor};">
          ${tqs.toFixed(0)} <span style="font-size: 9.5px; color: var(--text-muted);">/100</span>
        </div>
      </td>
      <td style="padding: 10px;">
        <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${trade.strike}" data-type="${trade.option_type || (isBuyer ? 'CE' : 'PE')}" style="padding: 3px 8px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.35); cursor: pointer;">
          🕯️ View 5m Chart
        </button>
      </td>
    </tr>
  `;
}

function intOrFloat(val) {
  if (val === undefined || val === null) return '--';
  return Number.isInteger(val) ? val : Math.round(val);
}


/**
 * Continuous Live ATM +- 2 Signals & Strike Matrix Component
 * Displays real-time PineScript OTT & ADX indicators + Option Chain Pricing
 * Strictly monitors ATM +- 2 Options (ATM-2, ATM-1, ATM, ATM+1, ATM+2).
 * Features:
 * - Real-time auto-refresh every 2.5s with live spot & option pricing.
 * - Total OI, Change in OI, Strike PCR, Net Difference in OI (PE - CE, PE Chg - CE Chg).
 * - Action Signal Column: BUY CE, BUY PE, SELL CE, SELL PE, NEUTRAL.
 * - Filters: [🔥 Strike Matrix (ATM ± 2)] [🚀 Buying Signals] [🛡️ Selling Signals] [⭐ AI Top Picks]
 * - Symbol Switcher: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY.
 * - Interactive 5m Option Candlestick Chart link for each strike.
 */
import { ApiClient } from '../api.js';

let currentFilterMode = 'MATRIX'; // 'MATRIX' | 'BUYER' | 'SELLER' | 'TOP'
let currentSymbol = 'NIFTY';       // 'NIFTY' | 'BANKNIFTY' | 'FINNIFTY' | 'MIDCPNIFTY'
let refreshTimer = null;
let lastSignalsData = [];

let _lastAtmScrollLeft = null;
let _isUserTouchingAtm = false;

export function renderAtmSignalsTable(container, initialData = null) {
  if (initialData && initialData.length > 0) {
    lastSignalsData = initialData;
  }

  // Initial render
  container.innerHTML = buildTableHTML(lastSignalsData, currentFilterMode, currentSymbol);
  attachTableEventListeners(container);

  // Start continuous polling loop (every 2.5 seconds)
  if (refreshTimer) {
    clearInterval(refreshTimer);
  }

  const pollAtmSignals = async () => {
    // Only continue polling if container is still connected to the DOM
    if (!document.body.contains(container)) {
      clearInterval(refreshTimer);
      refreshTimer = null;
      return;
    }

    // If user is actively touching or scrolling on mobile, pause DOM update to prevent interruption
    if (_isUserTouchingAtm) return;

    try {
      const data = await ApiClient.fetchAtmSignals();
      if (data && data.length > 0) {
        lastSignalsData = data;
        const countSpan = container.querySelector('#signals-count-badge');
        if (countSpan) {
          countSpan.textContent = `● LIVE UPDATING (${lastSignalsData.length} INDICES)`;
        }

        const scrollWrapper = container.querySelector('#atm-matrix-scroll-wrapper');
        const existingTbody = container.querySelector('#atm-matrix-table-body');
        const summaryBanner = container.querySelector('#atm-corridor-summary-banner');

        // FLICKER-FREE & SCROLL-PRESERVING IN-PLACE UPDATE:
        // If not in TOP picks mode and the table elements exist, update ONLY the rows and summary!
        // This ensures the browser NEVER resets scrollLeft to 0 (Call data) during background polling!
        if (currentFilterMode !== 'TOP' && scrollWrapper && existingTbody) {
          if (scrollWrapper.scrollLeft > 0) {
            _lastAtmScrollLeft = scrollWrapper.scrollLeft;
          }

          const symData = lastSignalsData.find(s => s.symbol === currentSymbol) || lastSignalsData[0];
          if (symData) {
            const spot = symData.spot_price || 0;
            const atm = symData.atm_strike || 0;
            const matrix = symData.strikes_matrix || [];

            let displayStrikes = matrix;
            if (currentFilterMode === 'BUYER') {
              displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'BUYER');
            } else if (currentFilterMode === 'SELLER') {
              displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'SELLER');
            }

            existingTbody.innerHTML = displayStrikes.length > 0 
              ? displayStrikes.map(r => renderMatrixRow(symData.symbol, r, spot, atm)).join('') 
              : `<tr><td colspan="7" style="text-align: center; padding: 25px; color: var(--text-muted);">No strikes matched filter mode "${currentFilterMode}" for ${symData.symbol}.</td></tr>`;

            if (summaryBanner) {
              summaryBanner.innerHTML = buildCorridorSummaryBannerInner(symData);
            }

            attachChartClickListeners(container);
            return;
          }
        }

        // Full dynamic content render if switching modes or first load
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
          _setupAtmScrollListeners(container);
        }
      }
    } catch (err) {
      console.debug('ATM signals refresh error:', err);
    }
  };

  // Immediate first poll if no initial data
  if (!initialData || initialData.length === 0) {
    pollAtmSignals();
  }

  refreshTimer = setInterval(pollAtmSignals, 2500);
}

function attachTableEventListeners(container) {
  // Filter button clicks
  container.querySelectorAll('.signal-filter-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const mode = btn.getAttribute('data-mode');
      if (mode && mode !== currentFilterMode) {
        currentFilterMode = mode;
        container.querySelectorAll('.signal-filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
        }
      }
    });
  });

  // Symbol selector pills
  container.querySelectorAll('.atm-sym-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const sym = btn.getAttribute('data-sym');
      if (sym && sym !== currentSymbol) {
        currentSymbol = sym;
        container.querySelectorAll('.atm-sym-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
        }
      }
    });
  });

  attachChartClickListeners(container);
}

function attachChartClickListeners(container) {
  container.querySelectorAll('.view-opt-chart-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const sym = btn.getAttribute('data-sym');
      const stk = parseFloat(btn.getAttribute('data-stk'));
      const otype = btn.getAttribute('data-type');

      // Dispatch global event for option chart
      window.dispatchEvent(new CustomEvent('open-option-chart', {
        detail: { symbol: sym, strike: stk, optionType: otype }
      }));

      // Click option-chart tab
      const chartTabBtn = document.querySelector('.tab-btn[data-tab="option-chart"]');
      if (chartTabBtn) {
        chartTabBtn.click();
      }
    });
  });
}

function buildTableHTML(signals, filterMode, activeSym) {
  return `
    <div class="glass-panel atm-signals-panel" style="margin-bottom: 20px; padding: 18px; border: 1px solid rgba(56, 189, 248, 0.28); background: linear-gradient(180deg, rgba(15, 23, 42, 0.92) 0%, rgba(10, 15, 30, 0.98) 100%); border-radius: 12px; box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);">
      <!-- Header with Title, Mode Filters, and Symbol Pills -->
      <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px; margin-bottom: 16px; border-bottom: 1px solid rgba(255, 255, 255, 0.08); padding-bottom: 14px;">
        <div style="display: flex; align-items: center; gap: 12px;">
          <span style="font-size: 26px;">⚡</span>
          <div>
            <div style="display: flex; align-items: center; gap: 8px;">
              <h3 style="margin: 0; font-size: 16px; font-weight: 800; letter-spacing: 0.5px; color: #f8fafc;">
                CONTINUOUS LIVE ATM ± 2 SIGNALS & STRIKE MATRIX
              </h3>
              <span id="signals-count-badge" class="badge-active" style="font-size: 10px; padding: 2px 8px; border-radius: 9999px; background: rgba(16, 185, 129, 0.15); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.3);">
                ● LIVE UPDATING (4 INDICES)
              </span>
            </div>
            <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 3px;">
              Strictly monitors <strong>ATM ± 2 Strikes (ATM-2, ATM-1, ATM, ATM+1, ATM+2)</strong> | Total OI, &Delta;OI, Strike PCR, Net Difference in OI & PineScript OTT Action Engine
            </div>
          </div>
        </div>

        <!-- Controls: Symbol Selector & Filter Modes -->
        <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 10px;">
          <!-- Index Switcher Pills -->
          <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 3px 6px; border-radius: 8px; border: 1px solid rgba(56, 189, 248, 0.2);">
            <span style="font-size: 10px; font-weight: 800; color: #94a3b8; margin-right: 2px;">INDEX:</span>
            ${['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(s => `
              <button class="atm-sym-btn ${activeSym === s ? 'active' : ''}" data-sym="${s}" style="padding: 4px 10px; font-size: 11px; font-weight: 800; border-radius: 5px; border: none; cursor: pointer; transition: all 0.2s ease;">
                ${s}
              </button>
            `).join('')}
          </div>

          <!-- View Mode Filter Buttons -->
          <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 3px 6px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, 0.08);">
            <button class="signal-filter-btn ${filterMode === 'MATRIX' ? 'active' : ''}" data-mode="MATRIX" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🔥 STRIKE MATRIX (5)
            </button>
            <button class="signal-filter-btn ${filterMode === 'BUYER' ? 'active' : ''}" data-mode="BUYER" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🚀 BUY SIGNALS ONLY
            </button>
            <button class="signal-filter-btn ${filterMode === 'SELLER' ? 'active' : ''}" data-mode="SELLER" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🛡️ SELL SIGNALS ONLY
            </button>
            <button class="signal-filter-btn ${filterMode === 'TOP' ? 'active' : ''}" data-mode="TOP" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              ⭐ AI TOP PICKS (4 INDICES)
            </button>
          </div>
        </div>
      </div>

      <!-- Dynamic Content Mount: Corridor Summary Card + Strike Table -->
      <div id="atm-signals-dynamic-content">
        ${buildDynamicContentHTML(signals, filterMode, activeSym)}
      </div>
    </div>
  `;
}

function buildDynamicContentHTML(signals, filterMode, activeSym) {
  if (!signals || signals.length === 0) {
    return `
      <div style="text-align: center; padding: 40px; color: var(--text-muted);">
        <div style="display: flex; flex-direction: column; align-items: center; gap: 8px;">
          <span style="font-size: 28px;">⏳</span>
          <span style="font-size: 13px;">Streaming live ATM ± 2 option chain & PineScript indicators...</span>
        </div>
      </div>
    `;
  }

  // If in TOP picks mode, render the executive 4-index comparison view
  if (filterMode === 'TOP') {
    return buildExecutiveTopPicksHTML(signals);
  }

  // Find the selected symbol's dataset
  const symData = signals.find(s => s.symbol === activeSym) || signals[0];
  if (!symData) return '';

  const spot = symData.spot_price || 0;
  const atm = symData.atm_strike || 0;
  const tech = symData.technical_indicators || {};
  const ott = tech.ott_state || 'NEUTRAL';
  const adx = tech.adx || 20.0;
  const velocity = tech.velocity || 'MODERATE';
  const corridor = symData.atm_corridor_summary || {};
  const matrix = symData.strikes_matrix || [];

  // Filter rows if BUYER or SELLER mode is active
  let displayStrikes = matrix;
  if (filterMode === 'BUYER') {
    displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'BUYER');
  } else if (filterMode === 'SELLER') {
    displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'SELLER');
  }

  return `
    <!-- 1. Live Corridor Summary Glass Banner -->
    <div id="atm-corridor-summary-banner" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-bottom: 14px; background: rgba(0, 0, 0, 0.4); padding: 12px 16px; border-radius: 10px; border: 1px solid rgba(255, 255, 255, 0.06);">
      ${buildCorridorSummaryBannerInner(symData)}
    </div>

    <!-- Mobile Quick Jump Bar (For easy 1-tap navigation between Call, Strike, Put, and Action Signals) -->
    <div class="atm-quick-jump-bar" style="display: flex; gap: 6px; margin-bottom: 10px; overflow-x: auto; padding-bottom: 4px;">
      <span style="font-size: 10px; font-weight: 800; color: #94a3b8; align-self: center; margin-right: 4px;">QUICK VIEW:</span>
      <button class="atm-jump-btn" id="atm-jump-calls" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(16,185,129,0.4); background: rgba(16,185,129,0.15); color: #34d399; cursor: pointer; white-space: nowrap;">
        🟢 Calls (CE)
      </button>
      <button class="atm-jump-btn" id="atm-jump-strike" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(56,189,248,0.4); background: rgba(56,189,248,0.15); color: #38bdf8; cursor: pointer; white-space: nowrap;">
        ⚓ Strike (ATM)
      </button>
      <button class="atm-jump-btn" id="atm-jump-puts" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(239,68,68,0.4); background: rgba(239,68,68,0.15); color: #f87171; cursor: pointer; white-space: nowrap;">
        🔴 Puts (PE)
      </button>
      <button class="atm-jump-btn" id="atm-jump-signals" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(245,158,11,0.4); background: rgba(245,158,11,0.15); color: #fbbf24; cursor: pointer; white-space: nowrap;">
        ⚡ Action Signals
      </button>
    </div>

    <!-- 2. The Full ATM ± 2 Strike Matrix Table -->
    <div id="atm-matrix-scroll-wrapper" style="overflow-x: auto; -webkit-overflow-scrolling: touch; position: relative;">
      <table class="terminal-table atm-table" style="width: 100%; min-width: 900px; font-size: 12px; border-collapse: separate; border-spacing: 0 4px;">
        <thead>
          <tr style="background: rgba(255, 255, 255, 0.04); color: var(--text-muted); font-size: 10px; text-transform: uppercase; letter-spacing: 0.5px;">
            <th id="atm-th-strike" style="padding: 10px; text-align: left; position: sticky; left: 0; background: #0c1324; z-index: 10; border-right: 1px solid rgba(56,189,248,0.3);">STRIKE / TAG</th>
            <th id="atm-th-ce" style="padding: 10px; text-align: left; background: rgba(16, 185, 129, 0.04);">CALL (CE) CONTRACT & OI</th>
            <th id="atm-th-diff" style="padding: 10px; text-align: center; background: rgba(56, 189, 248, 0.04);">OI DIFFERENCE & PCR</th>
            <th id="atm-th-pe" style="padding: 10px; text-align: right; background: rgba(239, 68, 68, 0.04);">PUT (PE) CONTRACT & OI</th>
            <th id="atm-th-sig" style="padding: 10px; text-align: center; background: rgba(245, 158, 11, 0.08); border-left: 1px solid rgba(245, 158, 11, 0.3); border-right: 1px solid rgba(245, 158, 11, 0.3); color: #f8fafc; font-weight: 800;">
              ⚡ ACTION SIGNAL (BUY / SELL)
            </th>
            <th style="padding: 10px; text-align: center;">TQS SCORE</th>
            <th style="padding: 10px; text-align: center;">5m CHART</th>
          </tr>
        </thead>
        <tbody id="atm-matrix-table-body">
          ${displayStrikes.length > 0 ? displayStrikes.map(r => renderMatrixRow(symData.symbol, r, spot, atm)).join('') : `
            <tr>
              <td colspan="7" style="text-align: center; padding: 25px; color: var(--text-muted);">
                No strikes matched filter mode "${filterMode}" for ${symData.symbol}.
              </td>
            </tr>
          `}
        </tbody>
      </table>
    </div>
  `;
}

function buildCorridorSummaryBannerInner(symData) {
  const spot = symData.spot_price || 0;
  const atm = symData.atm_strike || 0;
  const tech = symData.technical_indicators || {};
  const ott = tech.ott_state || 'NEUTRAL';
  const adx = tech.adx || 20.0;
  const corridor = symData.atm_corridor_summary || {};

  return `
    <!-- Spot & ATM -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        ${symData.symbol} SPOT & ATM
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 16px; font-family: var(--font-mono); color: #f8fafc;">
          ${spot.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
        </strong>
        <span style="font-size: 11px; color: #38bdf8; font-weight: 700;">
          (ATM: ${intOrFloat(atm)})
        </span>
      </div>
    </div>

    <!-- Corridor Total OI -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        ATM ± 2 CORRIDOR TOTAL OI
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 15px; font-family: var(--font-mono); color: #cbd5e1;">
          ${corridor.total_corridor_oi_formatted || '--'}
        </strong>
        <span style="font-size: 10.5px; color: ${corridor.total_put_oi_chg >= 0 ? '#10b981' : '#ef4444'};">
          (${corridor.total_call_oi_chg_formatted || '0'} CE : ${corridor.total_put_oi_chg_formatted || '0'} PE)
        </span>
      </div>
    </div>

    <!-- Difference in OI (Net Lead) -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        DIFFERENCE IN OI (NET BIAS)
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 14px; font-family: var(--font-mono); color: ${corridor.corridor_oi_diff >= 0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_oi_diff_formatted || '--'}
        </strong>
      </div>
      <div style="font-size: 10px; color: var(--text-muted); margin-top: 1px;">
        &Delta;OI Diff: <span style="color: ${corridor.corridor_oi_chg_diff >= 0 ? '#10b981' : '#ef4444'}; font-weight: 700;">${corridor.corridor_oi_chg_diff_formatted || '0'}</span>
      </div>
    </div>

    <!-- Corridor PCR -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        CORRIDOR PCR
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 16px; font-family: var(--font-mono); color: ${corridor.corridor_pcr >= 1.0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_pcr || '--'}
        </strong>
        <span style="font-size: 10.5px; font-weight: 700; color: ${corridor.corridor_pcr >= 1.0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_pcr >= 1.15 ? 'BULLISH SUPPORT' : (corridor.corridor_pcr <= 0.85 ? 'BEARISH RESISTANCE' : 'BALANCED')}
        </span>
      </div>
    </div>

    <!-- Spot PineScript OTT & Momentum -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        SPOT PINESCRIPT OTT & ADX
      </div>
      <div style="display: flex; align-items: center; gap: 6px; margin-top: 3px;">
        <span style="font-size: 11px; padding: 2px 7px; border-radius: 4px; font-weight: 800; ${ott === 'BULLISH' ? 'background: rgba(16, 185, 129, 0.2); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.4);' : (ott === 'BEARISH' ? 'background: rgba(239, 68, 68, 0.2); color: #ef4444; border: 1px solid rgba(239, 68, 68, 0.4);' : 'background: rgba(245, 158, 11, 0.2); color: #f59e0b; border: 1px solid rgba(245, 158, 11, 0.4);')}">
          ${ott === 'BULLISH' ? '🐂 OTT BULLISH' : (ott === 'BEARISH' ? '🐻 OTT BEARISH' : '⚖️ OTT NEUTRAL')}
        </span>
        <span style="font-size: 10.5px; font-family: var(--font-mono); color: var(--text-secondary);">
          ADX: <strong>${adx.toFixed(1)}</strong>
        </span>
      </div>
    </div>
  `;
}

function _setupAtmScrollListeners(container) {
  const scrollWrapper = container.querySelector('#atm-matrix-scroll-wrapper');
  if (!scrollWrapper) return;

  scrollWrapper.addEventListener('touchstart', () => { _isUserTouchingAtm = true; }, { passive: true });
  scrollWrapper.addEventListener('touchend', () => { 
    _isUserTouchingAtm = false; 
    _lastAtmScrollLeft = scrollWrapper.scrollLeft;
  }, { passive: true });
  scrollWrapper.addEventListener('scroll', () => {
    _lastAtmScrollLeft = scrollWrapper.scrollLeft;
  }, { passive: true });

  if (_lastAtmScrollLeft !== null) {
    scrollWrapper.scrollLeft = _lastAtmScrollLeft;
    requestAnimationFrame(() => { scrollWrapper.scrollLeft = _lastAtmScrollLeft; });
    setTimeout(() => { scrollWrapper.scrollLeft = _lastAtmScrollLeft; }, 50);
  }

  // Quick jump listeners
  const btnJumpCalls = container.querySelector('#atm-jump-calls');
  const btnJumpStrike = container.querySelector('#atm-jump-strike');
  const btnJumpPuts = container.querySelector('#atm-jump-puts');
  const btnJumpSignals = container.querySelector('#atm-jump-signals');

  btnJumpCalls?.addEventListener('click', () => {
    scrollWrapper.scrollTo({ left: 0, behavior: 'smooth' });
  });
  btnJumpStrike?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-strike');
    if (el) scrollWrapper.scrollTo({ left: 0, behavior: 'smooth' });
  });
  btnJumpPuts?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-pe');
    if (el) scrollWrapper.scrollTo({ left: el.offsetLeft - 30, behavior: 'smooth' });
  });
  btnJumpSignals?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-sig');
    if (el) scrollWrapper.scrollTo({ left: el.offsetLeft - 30, behavior: 'smooth' });
  });
}

function renderMatrixRow(sym, row, spot, atm) {
  const stk = row.strike;
  const stepTag = row.step_tag;
  const isAtm = stepTag === 'ATM';
  const ce = row.call || {};
  const pe = row.put || {};
  const sig = row.signal || {};
  const oiDiff = row.oi_diff || 0;
  const strikePcr = row.strike_pcr || 1.0;

  // Moneyness / Step Tag styling
  let tagBg = 'rgba(255, 255, 255, 0.06)';
  let tagColor = '#94a3b8';
  if (isAtm) {
    tagBg = 'rgba(56, 189, 248, 0.2)';
    tagColor = '#38bdf8';
  } else if (stepTag.includes('1')) {
    tagBg = 'rgba(16, 185, 129, 0.15)';
    tagColor = '#34d399';
  } else if (stepTag.includes('2')) {
    tagBg = 'rgba(245, 158, 11, 0.15)';
    tagColor = '#fbbf24';
  }

  // Action Signal Badge & Detail
  let signalHtml = '';
  const act = sig.action || 'NEUTRAL';
  const tqs = sig.tqs_score || 50.0;
  const tqsColor = tqs >= 85 ? '#10b981' : (tqs >= 70 ? '#38bdf8' : '#f59e0b');

  if (act === 'BUY_CE' || act === 'BUY_PE') {
    const isCe = act === 'BUY_CE';
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
        <span style="display: inline-block; padding: 3px 9px; border-radius: 6px; font-size: 11px; font-weight: 800; letter-spacing: 0.3px; ${isCe ? 'background: linear-gradient(135deg, rgba(16, 185, 129, 0.25), rgba(5, 150, 105, 0.3)); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.5); box-shadow: 0 0 10px rgba(16, 185, 129, 0.2);' : 'background: linear-gradient(135deg, rgba(239, 68, 68, 0.25), rgba(220, 38, 38, 0.3)); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.5); box-shadow: 0 0 10px rgba(239, 68, 68, 0.2);'}">
          ${sig.action_label}
        </span>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); line-height: 1.2;">
          <span style="color: #10b981; font-weight: 700;">T1: ₹${sig.target_price}</span> | <span style="color: #ef4444;">SL: ₹${sig.stop_loss_price}</span>
        </div>
        <div style="font-size: 9.5px; color: #94a3b8; max-width: 190px; text-align: center; white-space: normal; line-height: 1.15; margin-top: 1px;">
          ${sig.reason || ''}
        </div>
      </div>
    `;
  } else if (act === 'SELL_CE' || act === 'SELL_PE') {
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
        <span style="display: inline-block; padding: 3px 9px; border-radius: 6px; font-size: 11px; font-weight: 800; letter-spacing: 0.3px; background: linear-gradient(135deg, rgba(56, 189, 248, 0.25), rgba(2, 132, 199, 0.3)); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.5); box-shadow: 0 0 10px rgba(56, 189, 248, 0.2);">
          ${sig.action_label}
        </span>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); line-height: 1.2;">
          <span style="color: #38bdf8; font-weight: 700;">Credit: ₹${sig.net_credit}</span> | <span style="color: #cbd5e1;">Tgt: ₹${sig.target_price}</span>
        </div>
        <div style="font-size: 9.5px; color: #94a3b8; max-width: 190px; text-align: center; white-space: normal; line-height: 1.15; margin-top: 1px;">
          ${sig.reason || ''}
        </div>
      </div>
    `;
  } else {
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 2px;">
        <span style="display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 10.5px; font-weight: 700; background: rgba(255, 255, 255, 0.05); color: #94a3b8; border: 1px solid rgba(255, 255, 255, 0.1);">
          ⚖️ NEUTRAL
        </span>
        <div style="font-size: 9.5px; color: #64748b; max-width: 160px; text-align: center; white-space: normal;">
          ${sig.reason || 'Monitoring corridor'}
        </div>
      </div>
    `;
  }

  return `
    <tr style="background: ${isAtm ? 'rgba(56, 189, 248, 0.03)' : 'rgba(255, 255, 255, 0.015)'}; border-bottom: 1px solid rgba(255, 255, 255, 0.04); transition: background 0.15s ease;" onmouseover="this.style.background='rgba(56, 189, 248, 0.06)'" onmouseout="this.style.background='${isAtm ? 'rgba(56, 189, 248, 0.03)' : 'rgba(255, 255, 255, 0.015)'}'">
      <!-- 1. STRIKE & TAG -->
      <td style="padding: 10px; white-space: nowrap;">
        <div style="display: flex; align-items: center; gap: 6px;">
          <strong style="font-size: 14px; font-family: var(--font-mono); color: #f8fafc;">
            ${intOrFloat(stk)}
          </strong>
          <span style="font-size: 10px; font-weight: 800; padding: 1px 6px; border-radius: 4px; background: ${tagBg}; color: ${tagColor}; border: 1px solid ${tagColor};">
            ${stepTag}
          </span>
        </div>
        <div style="font-size: 10px; color: var(--text-muted); font-family: var(--font-mono); margin-top: 2px;">
          ${row.dist_from_spot > 0 ? `+${row.dist_from_spot}` : row.dist_from_spot} pts from spot
        </div>
      </td>

      <!-- 2. CALL (CE) CONTRACT -->
      <td style="padding: 10px; background: rgba(16, 185, 129, 0.015);">
        <div style="display: flex; align-items: baseline; gap: 6px;">
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #38bdf8;">
            ₹${(ce.ltp || 0).toFixed(2)}
          </strong>
          <span style="font-size: 10.5px; font-family: var(--font-mono); color: ${ce.pchange >= 0 ? '#10b981' : '#ef4444'};">
            ${ce.pchange >= 0 ? '+' : ''}${(ce.pchange || 0).toFixed(1)}%
          </span>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${ce.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${ce.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${ce.oi_chg_formatted || '0'})</span>
        </div>
        <div style="display: flex; align-items: center; gap: 4px; margin-top: 2px;">
          <span class="badge ${ce.buildup_badge || 'badge-neutral'}" style="font-size: 8.5px; padding: 1px 4px; border-radius: 3px; font-weight: 800;">
            ${ce.buildup ? ce.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
          <span style="font-size: 9.5px; font-weight: 700; color: ${ce.opt_above_ott ? '#10b981' : '#f59e0b'};">
            ${ce.opt_above_ott ? `▲ Opt > OTT (+₹${ce.opt_distance})` : '▼ Under OTT'}
          </span>
        </div>
      </td>

      <!-- 3. OI DIFFERENCE & PCR -->
      <td style="padding: 10px; text-align: center; background: rgba(56, 189, 248, 0.015);">
        <div style="font-family: var(--font-mono); font-size: 12px; font-weight: 800; color: ${oiDiff >= 0 ? '#10b981' : '#ef4444'};">
          ${row.oi_diff_formatted || '--'}
        </div>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); margin-top: 1px;">
          &Delta;OI: <strong style="color: ${row.oi_chg_diff >= 0 ? '#10b981' : '#ef4444'};">${row.oi_chg_diff_formatted || '0'}</strong>
        </div>
        <div style="display: inline-flex; align-items: center; gap: 4px; margin-top: 2px;">
          <span style="font-size: 10px; font-family: var(--font-mono); color: #cbd5e1;">
            PCR: <strong style="color: ${strikePcr >= 1.0 ? '#10b981' : '#ef4444'};">${strikePcr.toFixed(2)}</strong>
          </span>
        </div>
        <div style="font-size: 8.5px; font-weight: 800; color: ${row.writer_bias === 'BULLISH_SUPPORT' ? '#10b981' : (row.writer_bias === 'BEARISH_RESISTANCE' ? '#ef4444' : '#94a3b8')}; margin-top: 1px;">
          ${row.dominant_writer || ''}
        </div>
      </td>

      <!-- 4. PUT (PE) CONTRACT -->
      <td style="padding: 10px; text-align: right; background: rgba(239, 68, 68, 0.015);">
        <div style="display: flex; align-items: baseline; justify-content: flex-end; gap: 6px;">
          <span style="font-size: 10.5px; font-family: var(--font-mono); color: ${pe.pchange >= 0 ? '#10b981' : '#ef4444'};">
            ${pe.pchange >= 0 ? '+' : ''}${(pe.pchange || 0).toFixed(1)}%
          </span>
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #38bdf8;">
            ₹${(pe.ltp || 0).toFixed(2)}
          </strong>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${pe.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${pe.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${pe.oi_chg_formatted || '0'})</span>
        </div>
        <div style="display: flex; align-items: center; justify-content: flex-end; gap: 4px; margin-top: 2px;">
          <span style="font-size: 9.5px; font-weight: 700; color: ${pe.opt_above_ott ? '#10b981' : '#f59e0b'};">
            ${pe.opt_above_ott ? `▲ Opt > OTT (+₹${pe.opt_distance})` : '▼ Under OTT'}
          </span>
          <span class="badge ${pe.buildup_badge || 'badge-neutral'}" style="font-size: 8.5px; padding: 1px 4px; border-radius: 3px; font-weight: 800;">
            ${pe.buildup ? pe.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
        </div>
      </td>

      <!-- 5. ACTION SIGNAL (BUY / SELL) -->
      <td style="padding: 10px; text-align: center; background: rgba(245, 158, 11, 0.03); border-left: 1px solid rgba(245, 158, 11, 0.15); border-right: 1px solid rgba(245, 158, 11, 0.15);">
        ${signalHtml}
      </td>

      <!-- 6. TQS SCORE -->
      <td style="padding: 10px; text-align: center;">
        <div style="font-size: 13px; font-family: var(--font-mono); font-weight: 800; color: ${tqsColor};">
          ${tqs.toFixed(0)} <span style="font-size: 9.5px; color: var(--text-muted);">/100</span>
        </div>
        <div style="font-size: 9px; font-weight: 700; color: ${tqsColor};">
          ${sig.conviction || 'NEUTRAL'}
        </div>
      </td>

      <!-- 7. 5m CHART BUTTONS -->
      <td style="padding: 10px; text-align: center; white-space: nowrap;">
        <div style="display: flex; flex-direction: column; gap: 4px; align-items: center;">
          <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${stk}" data-type="CE" style="padding: 2px 7px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35); cursor: pointer;">
            🕯️ CE 5m
          </button>
          <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${stk}" data-type="PE" style="padding: 2px 7px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(239, 68, 68, 0.15); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.35); cursor: pointer;">
            🕯️ PE 5m
          </button>
        </div>
      </td>
    </tr>
  `;
}

function buildExecutiveTopPicksHTML(signals) {
  return `
    <div style="overflow-x: auto;">
      <table class="terminal-table atm-table" style="width: 100%; font-size: 12px; border-collapse: separate; border-spacing: 0 4px;">
        <thead>
          <tr style="background: rgba(255, 255, 255, 0.04); color: var(--text-muted); font-size: 10.5px; text-transform: uppercase;">
            <th style="padding: 10px; text-align: left;">INDEX / SPOT</th>
            <th style="padding: 10px; text-align: center;">PINESCRIPT TREND</th>
            <th style="padding: 10px; text-align: center;">ROLE</th>
            <th style="padding: 10px; text-align: left;">TOP STRIKE (ATM ± 2)</th>
            <th style="padding: 10px; text-align: right;">LTP & SPREAD</th>
            <th style="padding: 10px; text-align: right;">TARGET / CREDIT</th>
            <th style="padding: 10px; text-align: center;">TQS SCORE</th>
            <th style="padding: 10px; text-align: left;">BOT STATUS</th>
          </tr>
        </thead>
        <tbody>
          ${signals.map(s => {
            const buyer = s.best_buyer_trade;
            const seller = s.best_seller_trade;
            const top = s.top_recommendation || {};
            let rows = [];
            if (buyer) rows.push(renderTopRow(s.symbol, s.spot_price, s.atm_strike, s.lot_size, s.technical_indicators, buyer, 'BUYER', top.role === 'BUYER', s.bot_status));
            if (seller) rows.push(renderTopRow(s.symbol, s.spot_price, s.atm_strike, s.lot_size, s.technical_indicators, seller, 'SELLER', top.role === 'SELLER', s.bot_status));
            return rows.join('');
          }).join('')}
        </tbody>
      </table>
    </div>
  `;
}

function renderTopRow(sym, spot, atm, lotSize, tech, trade, role, isTop, botStatus) {
  if (!trade) return '';
  const isBuyer = role === 'BUYER';
  const ott = tech?.ott_state || 'NEUTRAL';
  const adx = tech?.adx || 20.0;
  const isOttBull = ott === 'BULLISH';
  const isOttBear = ott === 'BEARISH';
  const tqs = trade.tqs_score || 80.0;
  const tqsColor = tqs >= 85 ? '#10b981' : (tqs >= 70 ? '#38bdf8' : '#f59e0b');

  return `
    <tr style="background: rgba(255, 255, 255, 0.02); transition: background 0.15s ease;" onmouseover="this.style.background='rgba(56, 189, 248, 0.05)'" onmouseout="this.style.background='rgba(255, 255, 255, 0.02)'">
      <td style="padding: 10px;">
        <div style="display: flex; align-items: center; gap: 8px;">
          <strong style="font-size: 13px; color: #f8fafc;">${sym}</strong>
          ${isTop ? `<span style="font-size: 9.5px; padding: 1px 5px; border-radius: 4px; background: rgba(239, 68, 68, 0.2); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.4); font-weight: 800;">★ TOP PICK</span>` : ''}
        </div>
        <div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted); margin-top: 2px;">
          Spot: <span style="color: var(--text-primary); font-weight: 600;">${spot.toLocaleString('en-IN', { minimumFractionDigits: 1 })}</span> | ATM: ${intOrFloat(atm)}
        </div>
      </td>
      <td style="padding: 10px; text-align: center;">
        <div style="display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 4px; font-weight: 800; font-size: 10.5px; ${isOttBull ? 'background: rgba(16, 185, 129, 0.15); color: #10b981;' : (isOttBear ? 'background: rgba(239, 68, 68, 0.15); color: #ef4444;' : 'background: rgba(245, 158, 11, 0.15); color: #f59e0b;')}">
          ${isOttBull ? '🐂' : (isOttBear ? '🐻' : '⚖️')} OTT ${ott}
        </div>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); margin-top: 2px;">
          ADX: ${adx.toFixed(1)}
        </div>
      </td>
      <td style="padding: 10px; text-align: center;">
        <span style="display: inline-block; padding: 3px 8px; border-radius: 5px; font-size: 10.5px; font-weight: 800; ${isBuyer ? 'background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4);' : 'background: rgba(56, 189, 248, 0.2); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4);'}">
          ${isBuyer ? '🚀 BUY MOMENTUM' : '🛡️ SELL DECAY'}
        </span>
      </td>
      <td style="padding: 10px;">
        <div style="display: flex; align-items: center; gap: 6px;">
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #f1f5f9;">
            ${trade.strike_label || trade.strike}
          </strong>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${trade.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${trade.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${trade.oi_chg_formatted || '0'})</span>
        </div>
        <div style="font-size: 9.5px; font-weight: 700; color: ${trade.option_ott_confirmed ? '#10b981' : '#f59e0b'}; margin-top: 1px;">
          ${trade.option_ott_confirmed ? '▲ Opt Confirmed with OTT' : '▼ Opt Testing OTT'}
        </div>
      </td>
      <td style="padding: 10px; text-align: right;">
        <div style="font-family: var(--font-mono); font-size: 13px; font-weight: 800; color: #38bdf8;">
          ₹${(trade.ltp || 0).toFixed(2)}
        </div>
      </td>
      <td style="padding: 10px; text-align: right;">
        ${isBuyer ? `
          <div style="font-family: var(--font-mono); font-size: 11px; color: #10b981; font-weight: 700;">
            T1: ₹${(trade.target1_price || 0).toFixed(1)}
          </div>
          <div style="font-family: var(--font-mono); font-size: 10px; color: #ef4444;">
            SL: ₹${(trade.stop_loss_price || 0).toFixed(1)}
          </div>
        ` : `
          <div style="font-family: var(--font-mono); font-size: 11px; color: #38bdf8; font-weight: 700;">
            Credit: ₹${(trade.net_credit_inr || 0).toLocaleString('en-IN')}
          </div>
          <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted);">
            Theta: ₹${trade.daily_theta_inr || 0}/d
          </div>
        `}
      </td>
      <td style="padding: 10px; text-align: center;">
        <div style="font-size: 13px; font-family: var(--font-mono); font-weight: 800; color: ${tqsColor};">
          ${tqs.toFixed(0)} <span style="font-size: 9.5px; color: var(--text-muted);">/100</span>
        </div>
      </td>
      <td style="padding: 10px;">
        <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${trade.strike}" data-type="${trade.option_type || (isBuyer ? 'CE' : 'PE')}" style="padding: 3px 8px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.35); cursor: pointer;">
          🕯️ View 5m Chart
        </button>
      </td>
    </tr>
  `;
}

function intOrFloat(val) {
  if (val === undefined || val === null) return '--';
  return Number.isInteger(val) ? val : Math.round(val);
}

/**
 * Continuous Live ATM +- 2 Signals & Strike Matrix Component
 * Displays real-time PineScript OTT & ADX indicators + Option Chain Pricing
 * Strictly monitors ATM +- 2 Options (ATM-2, ATM-1, ATM, ATM+1, ATM+2).
 * Features:
 * - Real-time auto-refresh every 2.5s with live spot & option pricing.
 * - Total OI, Change in OI, Strike PCR, Net Difference in OI (PE - CE, PE Chg - CE Chg).
 * - Action Signal Column: BUY CE, BUY PE, SELL CE, SELL PE, NEUTRAL.
 * - Filters: [🔥 Strike Matrix (ATM ± 2)] [🚀 Buying Signals] [🛡️ Selling Signals] [⭐ AI Top Picks]
 * - Symbol Switcher: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY.
 * - Interactive 5m Option Candlestick Chart link for each strike.
 */
import { ApiClient } from '../api.js';

let currentFilterMode = 'MATRIX'; // 'MATRIX' | 'BUYER' | 'SELLER' | 'TOP'
let currentSymbol = 'NIFTY';       // 'NIFTY' | 'BANKNIFTY' | 'FINNIFTY' | 'MIDCPNIFTY'
let refreshTimer = null;
let lastSignalsData = [];

let _lastAtmScrollLeft = null;
let _isUserTouchingAtm = false;

export function renderAtmSignalsTable(container, initialData = null) {
  if (initialData && initialData.length > 0) {
    lastSignalsData = initialData;
  }

  // Initial render
  container.innerHTML = buildTableHTML(lastSignalsData, currentFilterMode, currentSymbol);
  attachTableEventListeners(container);

  // Start continuous polling loop (every 2.5 seconds)
  if (refreshTimer) {
    clearInterval(refreshTimer);
  }

  const pollAtmSignals = async () => {
    // Only continue polling if container is still connected to the DOM
    if (!document.body.contains(container)) {
      clearInterval(refreshTimer);
      refreshTimer = null;
      return;
    }

    // If user is actively touching or scrolling on mobile, pause DOM update to prevent interruption
    if (_isUserTouchingAtm) return;

    try {
      const data = await ApiClient.fetchAtmSignals();
      if (data && data.length > 0) {
        lastSignalsData = data;
        const countSpan = container.querySelector('#signals-count-badge');
        if (countSpan) {
          countSpan.textContent = `● LIVE UPDATING (${lastSignalsData.length} INDICES)`;
        }

        const scrollWrapper = container.querySelector('#atm-matrix-scroll-wrapper');
        const existingTbody = container.querySelector('#atm-matrix-table-body');
        const summaryBanner = container.querySelector('#atm-corridor-summary-banner');

        // FLICKER-FREE & SCROLL-PRESERVING IN-PLACE UPDATE:
        // If not in TOP picks mode and the table elements exist, update ONLY the rows and summary!
        // This ensures the browser NEVER resets scrollLeft to 0 (Call data) during background polling!
        if (currentFilterMode !== 'TOP' && scrollWrapper && existingTbody) {
          if (scrollWrapper.scrollLeft > 0) {
            _lastAtmScrollLeft = scrollWrapper.scrollLeft;
          }

          const symData = lastSignalsData.find(s => s.symbol === currentSymbol) || lastSignalsData[0];
          if (symData) {
            const spot = symData.spot_price || 0;
            const atm = symData.atm_strike || 0;
            const matrix = symData.strikes_matrix || [];

            let displayStrikes = matrix;
            if (currentFilterMode === 'BUYER') {
              displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'BUYER');
            } else if (currentFilterMode === 'SELLER') {
              displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'SELLER');
            }

            existingTbody.innerHTML = displayStrikes.length > 0 
              ? displayStrikes.map(r => renderMatrixRow(symData.symbol, r, spot, atm)).join('') 
              : `<tr><td colspan="7" style="text-align: center; padding: 25px; color: var(--text-muted);">No strikes matched filter mode "${currentFilterMode}" for ${symData.symbol}.</td></tr>`;

            if (summaryBanner) {
              summaryBanner.innerHTML = buildCorridorSummaryBannerInner(symData);
            }

            attachChartClickListeners(container);
            return;
          }
        }

        // Full dynamic content render if switching modes or first load
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
          _setupAtmScrollListeners(container);
        }
      }
    } catch (err) {
      console.debug('ATM signals refresh error:', err);
    }
  };

  // Immediate first poll if no initial data
  if (!initialData || initialData.length === 0) {
    pollAtmSignals();
  }

  refreshTimer = setInterval(pollAtmSignals, 2500);
}

function attachTableEventListeners(container) {
  // Filter button clicks
  container.querySelectorAll('.signal-filter-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const mode = btn.getAttribute('data-mode');
      if (mode && mode !== currentFilterMode) {
        currentFilterMode = mode;
        container.querySelectorAll('.signal-filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
        }
      }
    });
  });

  // Symbol selector pills
  container.querySelectorAll('.atm-sym-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const sym = btn.getAttribute('data-sym');
      if (sym && sym !== currentSymbol) {
        currentSymbol = sym;
        container.querySelectorAll('.atm-sym-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        const matrixMount = container.querySelector('#atm-signals-dynamic-content');
        if (matrixMount) {
          matrixMount.innerHTML = buildDynamicContentHTML(lastSignalsData, currentFilterMode, currentSymbol);
          attachChartClickListeners(container);
        }
      }
    });
  });

  attachChartClickListeners(container);
}

function attachChartClickListeners(container) {
  container.querySelectorAll('.view-opt-chart-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const sym = btn.getAttribute('data-sym');
      const stk = parseFloat(btn.getAttribute('data-stk'));
      const otype = btn.getAttribute('data-type');

      // Dispatch global event for option chart
      window.dispatchEvent(new CustomEvent('open-option-chart', {
        detail: { symbol: sym, strike: stk, optionType: otype }
      }));

      // Click option-chart tab
      const chartTabBtn = document.querySelector('.tab-btn[data-tab="option-chart"]');
      if (chartTabBtn) {
        chartTabBtn.click();
      }
    });
  });
}

function buildTableHTML(signals, filterMode, activeSym) {
  return `
    <div class="glass-panel atm-signals-panel" style="margin-bottom: 20px; padding: 18px; border: 1px solid rgba(56, 189, 248, 0.28); background: linear-gradient(180deg, rgba(15, 23, 42, 0.92) 0%, rgba(10, 15, 30, 0.98) 100%); border-radius: 12px; box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);">
      <!-- Header with Title, Mode Filters, and Symbol Pills -->
      <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px; margin-bottom: 16px; border-bottom: 1px solid rgba(255, 255, 255, 0.08); padding-bottom: 14px;">
        <div style="display: flex; align-items: center; gap: 12px;">
          <span style="font-size: 26px;">⚡</span>
          <div>
            <div style="display: flex; align-items: center; gap: 8px;">
              <h3 style="margin: 0; font-size: 16px; font-weight: 800; letter-spacing: 0.5px; color: #f8fafc;">
                CONTINUOUS LIVE ATM ± 2 SIGNALS & STRIKE MATRIX
              </h3>
              <span id="signals-count-badge" class="badge-active" style="font-size: 10px; padding: 2px 8px; border-radius: 9999px; background: rgba(16, 185, 129, 0.15); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.3);">
                ● LIVE UPDATING (4 INDICES)
              </span>
            </div>
            <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 3px;">
              Strictly monitors <strong>ATM ± 2 Strikes (ATM-2, ATM-1, ATM, ATM+1, ATM+2)</strong> | Total OI, &Delta;OI, Strike PCR, Net Difference in OI & PineScript OTT Action Engine
            </div>
          </div>
        </div>

        <!-- Controls: Symbol Selector & Filter Modes -->
        <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 10px;">
          <!-- Index Switcher Pills -->
          <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 3px 6px; border-radius: 8px; border: 1px solid rgba(56, 189, 248, 0.2);">
            <span style="font-size: 10px; font-weight: 800; color: #94a3b8; margin-right: 2px;">INDEX:</span>
            ${['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(s => `
              <button class="atm-sym-btn ${activeSym === s ? 'active' : ''}" data-sym="${s}" style="padding: 4px 10px; font-size: 11px; font-weight: 800; border-radius: 5px; border: none; cursor: pointer; transition: all 0.2s ease;">
                ${s}
              </button>
            `).join('')}
          </div>

          <!-- View Mode Filter Buttons -->
          <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 3px 6px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, 0.08);">
            <button class="signal-filter-btn ${filterMode === 'MATRIX' ? 'active' : ''}" data-mode="MATRIX" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🔥 STRIKE MATRIX (5)
            </button>
            <button class="signal-filter-btn ${filterMode === 'BUYER' ? 'active' : ''}" data-mode="BUYER" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🚀 BUY SIGNALS ONLY
            </button>
            <button class="signal-filter-btn ${filterMode === 'SELLER' ? 'active' : ''}" data-mode="SELLER" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              🛡️ SELL SIGNALS ONLY
            </button>
            <button class="signal-filter-btn ${filterMode === 'TOP' ? 'active' : ''}" data-mode="TOP" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 6px; border: none; cursor: pointer;">
              ⭐ AI TOP PICKS (4 INDICES)
            </button>
          </div>
        </div>
      </div>

      <!-- Dynamic Content Mount: Corridor Summary Card + Strike Table -->
      <div id="atm-signals-dynamic-content">
        ${buildDynamicContentHTML(signals, filterMode, activeSym)}
      </div>
    </div>
  `;
}

function buildDynamicContentHTML(signals, filterMode, activeSym) {
  if (!signals || signals.length === 0) {
    return `
      <div style="text-align: center; padding: 40px; color: var(--text-muted);">
        <div style="display: flex; flex-direction: column; align-items: center; gap: 8px;">
          <span style="font-size: 28px;">⏳</span>
          <span style="font-size: 13px;">Streaming live ATM ± 2 option chain & PineScript indicators...</span>
        </div>
      </div>
    `;
  }

  // If in TOP picks mode, render the executive 4-index comparison view
  if (filterMode === 'TOP') {
    return buildExecutiveTopPicksHTML(signals);
  }

  // Find the selected symbol's dataset
  const symData = signals.find(s => s.symbol === activeSym) || signals[0];
  if (!symData) return '';

  const spot = symData.spot_price || 0;
  const atm = symData.atm_strike || 0;
  const tech = symData.technical_indicators || {};
  const ott = tech.ott_state || 'NEUTRAL';
  const adx = tech.adx || 20.0;
  const velocity = tech.velocity || 'MODERATE';
  const corridor = symData.atm_corridor_summary || {};
  const matrix = symData.strikes_matrix || [];

  // Filter rows if BUYER or SELLER mode is active
  let displayStrikes = matrix;
  if (filterMode === 'BUYER') {
    displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'BUYER');
  } else if (filterMode === 'SELLER') {
    displayStrikes = matrix.filter(r => r.signal && r.signal.role === 'SELLER');
  }

  return `
    <!-- 1. Live Corridor Summary Glass Banner -->
    <div id="atm-corridor-summary-banner" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-bottom: 14px; background: rgba(0, 0, 0, 0.4); padding: 12px 16px; border-radius: 10px; border: 1px solid rgba(255, 255, 255, 0.06);">
      ${buildCorridorSummaryBannerInner(symData)}
    </div>

    <!-- Mobile Quick Jump Bar (For easy 1-tap navigation between Call, Strike, Put, and Action Signals) -->
    <div class="atm-quick-jump-bar" style="display: flex; gap: 6px; margin-bottom: 10px; overflow-x: auto; padding-bottom: 4px;">
      <span style="font-size: 10px; font-weight: 800; color: #94a3b8; align-self: center; margin-right: 4px;">QUICK VIEW:</span>
      <button class="atm-jump-btn" id="atm-jump-calls" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(16,185,129,0.4); background: rgba(16,185,129,0.15); color: #34d399; cursor: pointer; white-space: nowrap;">
        🟢 Calls (CE)
      </button>
      <button class="atm-jump-btn" id="atm-jump-strike" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(56,189,248,0.4); background: rgba(56,189,248,0.15); color: #38bdf8; cursor: pointer; white-space: nowrap;">
        ⚓ Strike (ATM)
      </button>
      <button class="atm-jump-btn" id="atm-jump-puts" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(239,68,68,0.4); background: rgba(239,68,68,0.15); color: #f87171; cursor: pointer; white-space: nowrap;">
        🔴 Puts (PE)
      </button>
      <button class="atm-jump-btn" id="atm-jump-signals" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(245,158,11,0.4); background: rgba(245,158,11,0.15); color: #fbbf24; cursor: pointer; white-space: nowrap;">
        ⚡ Action Signals
      </button>
    </div>

    <!-- 2. The Full ATM ± 2 Strike Matrix Table -->
    <div id="atm-matrix-scroll-wrapper" style="overflow-x: auto; -webkit-overflow-scrolling: touch; position: relative;">
      <table class="terminal-table atm-table" style="width: 100%; min-width: 900px; font-size: 12px; border-collapse: separate; border-spacing: 0 4px;">
        <thead>
          <tr style="background: rgba(255, 255, 255, 0.04); color: var(--text-muted); font-size: 10px; text-transform: uppercase; letter-spacing: 0.5px;">
            <th id="atm-th-strike" style="padding: 10px; text-align: left; position: sticky; left: 0; background: #0c1324; z-index: 10; border-right: 1px solid rgba(56,189,248,0.3);">STRIKE / TAG</th>
            <th id="atm-th-ce" style="padding: 10px; text-align: left; background: rgba(16, 185, 129, 0.04);">CALL (CE) CONTRACT & OI</th>
            <th id="atm-th-diff" style="padding: 10px; text-align: center; background: rgba(56, 189, 248, 0.04);">OI DIFFERENCE & PCR</th>
            <th id="atm-th-pe" style="padding: 10px; text-align: right; background: rgba(239, 68, 68, 0.04);">PUT (PE) CONTRACT & OI</th>
            <th id="atm-th-sig" style="padding: 10px; text-align: center; background: rgba(245, 158, 11, 0.08); border-left: 1px solid rgba(245, 158, 11, 0.3); border-right: 1px solid rgba(245, 158, 11, 0.3); color: #f8fafc; font-weight: 800;">
              ⚡ ACTION SIGNAL (BUY / SELL)
            </th>
            <th style="padding: 10px; text-align: center;">TQS SCORE</th>
            <th style="padding: 10px; text-align: center;">5m CHART</th>
          </tr>
        </thead>
        <tbody id="atm-matrix-table-body">
          ${displayStrikes.length > 0 ? displayStrikes.map(r => renderMatrixRow(symData.symbol, r, spot, atm)).join('') : `
            <tr>
              <td colspan="7" style="text-align: center; padding: 25px; color: var(--text-muted);">
                No strikes matched filter mode "${filterMode}" for ${symData.symbol}.
              </td>
            </tr>
          `}
        </tbody>
      </table>
    </div>
  `;
}

function buildCorridorSummaryBannerInner(symData) {
  const spot = symData.spot_price || 0;
  const atm = symData.atm_strike || 0;
  const tech = symData.technical_indicators || {};
  const ott = tech.ott_state || 'NEUTRAL';
  const adx = tech.adx || 20.0;
  const corridor = symData.atm_corridor_summary || {};

  return `
    <!-- Spot & ATM -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        ${symData.symbol} SPOT & ATM
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 16px; font-family: var(--font-mono); color: #f8fafc;">
          ${spot.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
        </strong>
        <span style="font-size: 11px; color: #38bdf8; font-weight: 700;">
          (ATM: ${intOrFloat(atm)})
        </span>
      </div>
    </div>

    <!-- Corridor Total OI -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        ATM ± 2 CORRIDOR TOTAL OI
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 15px; font-family: var(--font-mono); color: #cbd5e1;">
          ${corridor.total_corridor_oi_formatted || '--'}
        </strong>
        <span style="font-size: 10.5px; color: ${corridor.total_put_oi_chg >= 0 ? '#10b981' : '#ef4444'};">
          (${corridor.total_call_oi_chg_formatted || '0'} CE : ${corridor.total_put_oi_chg_formatted || '0'} PE)
        </span>
      </div>
    </div>

    <!-- Difference in OI (Net Lead) -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        DIFFERENCE IN OI (NET BIAS)
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 14px; font-family: var(--font-mono); color: ${corridor.corridor_oi_diff >= 0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_oi_diff_formatted || '--'}
        </strong>
      </div>
      <div style="font-size: 10px; color: var(--text-muted); margin-top: 1px;">
        &Delta;OI Diff: <span style="color: ${corridor.corridor_oi_chg_diff >= 0 ? '#10b981' : '#ef4444'}; font-weight: 700;">${corridor.corridor_oi_chg_diff_formatted || '0'}</span>
      </div>
    </div>

    <!-- Corridor PCR -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        CORRIDOR PCR
      </div>
      <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 3px;">
        <strong style="font-size: 16px; font-family: var(--font-mono); color: ${corridor.corridor_pcr >= 1.0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_pcr || '--'}
        </strong>
        <span style="font-size: 10.5px; font-weight: 700; color: ${corridor.corridor_pcr >= 1.0 ? '#10b981' : '#ef4444'};">
          ${corridor.corridor_pcr >= 1.15 ? 'BULLISH SUPPORT' : (corridor.corridor_pcr <= 0.85 ? 'BEARISH RESISTANCE' : 'BALANCED')}
        </span>
      </div>
    </div>

    <!-- Spot PineScript OTT & Momentum -->
    <div>
      <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
        SPOT PINESCRIPT OTT & ADX
      </div>
      <div style="display: flex; align-items: center; gap: 6px; margin-top: 3px;">
        <span style="font-size: 11px; padding: 2px 7px; border-radius: 4px; font-weight: 800; ${ott === 'BULLISH' ? 'background: rgba(16, 185, 129, 0.2); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.4);' : (ott === 'BEARISH' ? 'background: rgba(239, 68, 68, 0.2); color: #ef4444; border: 1px solid rgba(239, 68, 68, 0.4);' : 'background: rgba(245, 158, 11, 0.2); color: #f59e0b; border: 1px solid rgba(245, 158, 11, 0.4);')}">
          ${ott === 'BULLISH' ? '🐂 OTT BULLISH' : (ott === 'BEARISH' ? '🐻 OTT BEARISH' : '⚖️ OTT NEUTRAL')}
        </span>
        <span style="font-size: 10.5px; font-family: var(--font-mono); color: var(--text-secondary);">
          ADX: <strong>${adx.toFixed(1)}</strong>
        </span>
      </div>
    </div>
  `;
}

function _setupAtmScrollListeners(container) {
  const scrollWrapper = container.querySelector('#atm-matrix-scroll-wrapper');
  if (!scrollWrapper) return;

  scrollWrapper.addEventListener('touchstart', () => { _isUserTouchingAtm = true; }, { passive: true });
  scrollWrapper.addEventListener('touchend', () => { 
    _isUserTouchingAtm = false; 
    _lastAtmScrollLeft = scrollWrapper.scrollLeft;
  }, { passive: true });
  scrollWrapper.addEventListener('scroll', () => {
    _lastAtmScrollLeft = scrollWrapper.scrollLeft;
  }, { passive: true });

  if (_lastAtmScrollLeft !== null) {
    scrollWrapper.scrollLeft = _lastAtmScrollLeft;
    requestAnimationFrame(() => { scrollWrapper.scrollLeft = _lastAtmScrollLeft; });
    setTimeout(() => { scrollWrapper.scrollLeft = _lastAtmScrollLeft; }, 50);
  }

  // Quick jump listeners
  const btnJumpCalls = container.querySelector('#atm-jump-calls');
  const btnJumpStrike = container.querySelector('#atm-jump-strike');
  const btnJumpPuts = container.querySelector('#atm-jump-puts');
  const btnJumpSignals = container.querySelector('#atm-jump-signals');

  btnJumpCalls?.addEventListener('click', () => {
    scrollWrapper.scrollTo({ left: 0, behavior: 'smooth' });
  });
  btnJumpStrike?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-strike');
    if (el) scrollWrapper.scrollTo({ left: 0, behavior: 'smooth' });
  });
  btnJumpPuts?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-pe');
    if (el) scrollWrapper.scrollTo({ left: el.offsetLeft - 30, behavior: 'smooth' });
  });
  btnJumpSignals?.addEventListener('click', () => {
    const el = container.querySelector('#atm-th-sig');
    if (el) scrollWrapper.scrollTo({ left: el.offsetLeft - 30, behavior: 'smooth' });
  });
}

function renderMatrixRow(sym, row, spot, atm) {
  const stk = row.strike;
  const stepTag = row.step_tag;
  const isAtm = stepTag === 'ATM';
  const ce = row.call || {};
  const pe = row.put || {};
  const sig = row.signal || {};
  const oiDiff = row.oi_diff || 0;
  const strikePcr = row.strike_pcr || 1.0;

  // Moneyness / Step Tag styling
  let tagBg = 'rgba(255, 255, 255, 0.06)';
  let tagColor = '#94a3b8';
  if (isAtm) {
    tagBg = 'rgba(56, 189, 248, 0.2)';
    tagColor = '#38bdf8';
  } else if (stepTag.includes('1')) {
    tagBg = 'rgba(16, 185, 129, 0.15)';
    tagColor = '#34d399';
  } else if (stepTag.includes('2')) {
    tagBg = 'rgba(245, 158, 11, 0.15)';
    tagColor = '#fbbf24';
  }

  // Action Signal Badge & Detail
  let signalHtml = '';
  const act = sig.action || 'NEUTRAL';
  const tqs = sig.tqs_score || 50.0;
  const tqsColor = tqs >= 85 ? '#10b981' : (tqs >= 70 ? '#38bdf8' : '#f59e0b');

  if (act === 'BUY_CE' || act === 'BUY_PE') {
    const isCe = act === 'BUY_CE';
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
        <span style="display: inline-block; padding: 3px 9px; border-radius: 6px; font-size: 11px; font-weight: 800; letter-spacing: 0.3px; ${isCe ? 'background: linear-gradient(135deg, rgba(16, 185, 129, 0.25), rgba(5, 150, 105, 0.3)); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.5); box-shadow: 0 0 10px rgba(16, 185, 129, 0.2);' : 'background: linear-gradient(135deg, rgba(239, 68, 68, 0.25), rgba(220, 38, 38, 0.3)); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.5); box-shadow: 0 0 10px rgba(239, 68, 68, 0.2);'}">
          ${sig.action_label}
        </span>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); line-height: 1.2;">
          <span style="color: #10b981; font-weight: 700;">T1: ₹${sig.target_price}</span> | <span style="color: #ef4444;">SL: ₹${sig.stop_loss_price}</span>
        </div>
        <div style="font-size: 9.5px; color: #94a3b8; max-width: 190px; text-align: center; white-space: normal; line-height: 1.15; margin-top: 1px;">
          ${sig.reason || ''}
        </div>
      </div>
    `;
  } else if (act === 'SELL_CE' || act === 'SELL_PE') {
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
        <span style="display: inline-block; padding: 3px 9px; border-radius: 6px; font-size: 11px; font-weight: 800; letter-spacing: 0.3px; background: linear-gradient(135deg, rgba(56, 189, 248, 0.25), rgba(2, 132, 199, 0.3)); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.5); box-shadow: 0 0 10px rgba(56, 189, 248, 0.2);">
          ${sig.action_label}
        </span>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); line-height: 1.2;">
          <span style="color: #38bdf8; font-weight: 700;">Credit: ₹${sig.net_credit}</span> | <span style="color: #cbd5e1;">Tgt: ₹${sig.target_price}</span>
        </div>
        <div style="font-size: 9.5px; color: #94a3b8; max-width: 190px; text-align: center; white-space: normal; line-height: 1.15; margin-top: 1px;">
          ${sig.reason || ''}
        </div>
      </div>
    `;
  } else {
    signalHtml = `
      <div style="display: flex; flex-direction: column; align-items: center; gap: 2px;">
        <span style="display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: 10.5px; font-weight: 700; background: rgba(255, 255, 255, 0.05); color: #94a3b8; border: 1px solid rgba(255, 255, 255, 0.1);">
          ⚖️ NEUTRAL
        </span>
        <div style="font-size: 9.5px; color: #64748b; max-width: 160px; text-align: center; white-space: normal;">
          ${sig.reason || 'Monitoring corridor'}
        </div>
      </div>
    `;
  }

  return `
    <tr style="background: ${isAtm ? 'rgba(56, 189, 248, 0.03)' : 'rgba(255, 255, 255, 0.015)'}; border-bottom: 1px solid rgba(255, 255, 255, 0.04); transition: background 0.15s ease;" onmouseover="this.style.background='rgba(56, 189, 248, 0.06)'" onmouseout="this.style.background='${isAtm ? 'rgba(56, 189, 248, 0.03)' : 'rgba(255, 255, 255, 0.015)'}'">
      <!-- 1. STRIKE & TAG -->
      <td style="padding: 10px; white-space: nowrap;">
        <div style="display: flex; align-items: center; gap: 6px;">
          <strong style="font-size: 14px; font-family: var(--font-mono); color: #f8fafc;">
            ${intOrFloat(stk)}
          </strong>
          <span style="font-size: 10px; font-weight: 800; padding: 1px 6px; border-radius: 4px; background: ${tagBg}; color: ${tagColor}; border: 1px solid ${tagColor};">
            ${stepTag}
          </span>
        </div>
        <div style="font-size: 10px; color: var(--text-muted); font-family: var(--font-mono); margin-top: 2px;">
          ${row.dist_from_spot > 0 ? `+${row.dist_from_spot}` : row.dist_from_spot} pts from spot
        </div>
      </td>

      <!-- 2. CALL (CE) CONTRACT -->
      <td style="padding: 10px; background: rgba(16, 185, 129, 0.015);">
        <div style="display: flex; align-items: baseline; gap: 6px;">
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #38bdf8;">
            ₹${(ce.ltp || 0).toFixed(2)}
          </strong>
          <span style="font-size: 10.5px; font-family: var(--font-mono); color: ${ce.pchange >= 0 ? '#10b981' : '#ef4444'};">
            ${ce.pchange >= 0 ? '+' : ''}${(ce.pchange || 0).toFixed(1)}%
          </span>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${ce.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${ce.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${ce.oi_chg_formatted || '0'})</span>
        </div>
        <div style="display: flex; align-items: center; gap: 4px; margin-top: 2px;">
          <span class="badge ${ce.buildup_badge || 'badge-neutral'}" style="font-size: 8.5px; padding: 1px 4px; border-radius: 3px; font-weight: 800;">
            ${ce.buildup ? ce.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
          <span style="font-size: 9.5px; font-weight: 700; color: ${ce.opt_above_ott ? '#10b981' : '#f59e0b'};">
            ${ce.opt_above_ott ? `▲ Opt > OTT (+₹${ce.opt_distance})` : '▼ Under OTT'}
          </span>
        </div>
      </td>

      <!-- 3. OI DIFFERENCE & PCR -->
      <td style="padding: 10px; text-align: center; background: rgba(56, 189, 248, 0.015);">
        <div style="font-family: var(--font-mono); font-size: 12px; font-weight: 800; color: ${oiDiff >= 0 ? '#10b981' : '#ef4444'};">
          ${row.oi_diff_formatted || '--'}
        </div>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); margin-top: 1px;">
          &Delta;OI: <strong style="color: ${row.oi_chg_diff >= 0 ? '#10b981' : '#ef4444'};">${row.oi_chg_diff_formatted || '0'}</strong>
        </div>
        <div style="display: inline-flex; align-items: center; gap: 4px; margin-top: 2px;">
          <span style="font-size: 10px; font-family: var(--font-mono); color: #cbd5e1;">
            PCR: <strong style="color: ${strikePcr >= 1.0 ? '#10b981' : '#ef4444'};">${strikePcr.toFixed(2)}</strong>
          </span>
        </div>
        <div style="font-size: 8.5px; font-weight: 800; color: ${row.writer_bias === 'BULLISH_SUPPORT' ? '#10b981' : (row.writer_bias === 'BEARISH_RESISTANCE' ? '#ef4444' : '#94a3b8')}; margin-top: 1px;">
          ${row.dominant_writer || ''}
        </div>
      </td>

      <!-- 4. PUT (PE) CONTRACT -->
      <td style="padding: 10px; text-align: right; background: rgba(239, 68, 68, 0.015);">
        <div style="display: flex; align-items: baseline; justify-content: flex-end; gap: 6px;">
          <span style="font-size: 10.5px; font-family: var(--font-mono); color: ${pe.pchange >= 0 ? '#10b981' : '#ef4444'};">
            ${pe.pchange >= 0 ? '+' : ''}${(pe.pchange || 0).toFixed(1)}%
          </span>
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #38bdf8;">
            ₹${(pe.ltp || 0).toFixed(2)}
          </strong>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${pe.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${pe.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${pe.oi_chg_formatted || '0'})</span>
        </div>
        <div style="display: flex; align-items: center; justify-content: flex-end; gap: 4px; margin-top: 2px;">
          <span style="font-size: 9.5px; font-weight: 700; color: ${pe.opt_above_ott ? '#10b981' : '#f59e0b'};">
            ${pe.opt_above_ott ? `▲ Opt > OTT (+₹${pe.opt_distance})` : '▼ Under OTT'}
          </span>
          <span class="badge ${pe.buildup_badge || 'badge-neutral'}" style="font-size: 8.5px; padding: 1px 4px; border-radius: 3px; font-weight: 800;">
            ${pe.buildup ? pe.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
        </div>
      </td>

      <!-- 5. ACTION SIGNAL (BUY / SELL) -->
      <td style="padding: 10px; text-align: center; background: rgba(245, 158, 11, 0.03); border-left: 1px solid rgba(245, 158, 11, 0.15); border-right: 1px solid rgba(245, 158, 11, 0.15);">
        ${signalHtml}
      </td>

      <!-- 6. TQS SCORE -->
      <td style="padding: 10px; text-align: center;">
        <div style="font-size: 13px; font-family: var(--font-mono); font-weight: 800; color: ${tqsColor};">
          ${tqs.toFixed(0)} <span style="font-size: 9.5px; color: var(--text-muted);">/100</span>
        </div>
        <div style="font-size: 9px; font-weight: 700; color: ${tqsColor};">
          ${sig.conviction || 'NEUTRAL'}
        </div>
      </td>

      <!-- 7. 5m CHART BUTTONS -->
      <td style="padding: 10px; text-align: center; white-space: nowrap;">
        <div style="display: flex; flex-direction: column; gap: 4px; align-items: center;">
          <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${stk}" data-type="CE" style="padding: 2px 7px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(16, 185, 129, 0.15); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.35); cursor: pointer;">
            🕯️ CE 5m
          </button>
          <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${stk}" data-type="PE" style="padding: 2px 7px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(239, 68, 68, 0.15); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.35); cursor: pointer;">
            🕯️ PE 5m
          </button>
        </div>
      </td>
    </tr>
  `;
}

function buildExecutiveTopPicksHTML(signals) {
  return `
    <div style="overflow-x: auto;">
      <table class="terminal-table atm-table" style="width: 100%; font-size: 12px; border-collapse: separate; border-spacing: 0 4px;">
        <thead>
          <tr style="background: rgba(255, 255, 255, 0.04); color: var(--text-muted); font-size: 10.5px; text-transform: uppercase;">
            <th style="padding: 10px; text-align: left;">INDEX / SPOT</th>
            <th style="padding: 10px; text-align: center;">PINESCRIPT TREND</th>
            <th style="padding: 10px; text-align: center;">ROLE</th>
            <th style="padding: 10px; text-align: left;">TOP STRIKE (ATM ± 2)</th>
            <th style="padding: 10px; text-align: right;">LTP & SPREAD</th>
            <th style="padding: 10px; text-align: right;">TARGET / CREDIT</th>
            <th style="padding: 10px; text-align: center;">TQS SCORE</th>
            <th style="padding: 10px; text-align: left;">BOT STATUS</th>
          </tr>
        </thead>
        <tbody>
          ${signals.map(s => {
            const buyer = s.best_buyer_trade;
            const seller = s.best_seller_trade;
            const top = s.top_recommendation || {};
            let rows = [];
            if (buyer) rows.push(renderTopRow(s.symbol, s.spot_price, s.atm_strike, s.lot_size, s.technical_indicators, buyer, 'BUYER', top.role === 'BUYER', s.bot_status));
            if (seller) rows.push(renderTopRow(s.symbol, s.spot_price, s.atm_strike, s.lot_size, s.technical_indicators, seller, 'SELLER', top.role === 'SELLER', s.bot_status));
            return rows.join('');
          }).join('')}
        </tbody>
      </table>
    </div>
  `;
}

function renderTopRow(sym, spot, atm, lotSize, tech, trade, role, isTop, botStatus) {
  if (!trade) return '';
  const isBuyer = role === 'BUYER';
  const ott = tech?.ott_state || 'NEUTRAL';
  const adx = tech?.adx || 20.0;
  const isOttBull = ott === 'BULLISH';
  const isOttBear = ott === 'BEARISH';
  const tqs = trade.tqs_score || 80.0;
  const tqsColor = tqs >= 85 ? '#10b981' : (tqs >= 70 ? '#38bdf8' : '#f59e0b');

  return `
    <tr style="background: rgba(255, 255, 255, 0.02); transition: background 0.15s ease;" onmouseover="this.style.background='rgba(56, 189, 248, 0.05)'" onmouseout="this.style.background='rgba(255, 255, 255, 0.02)'">
      <td style="padding: 10px;">
        <div style="display: flex; align-items: center; gap: 8px;">
          <strong style="font-size: 13px; color: #f8fafc;">${sym}</strong>
          ${isTop ? `<span style="font-size: 9.5px; padding: 1px 5px; border-radius: 4px; background: rgba(239, 68, 68, 0.2); color: #f87171; border: 1px solid rgba(239, 68, 68, 0.4); font-weight: 800;">★ TOP PICK</span>` : ''}
        </div>
        <div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted); margin-top: 2px;">
          Spot: <span style="color: var(--text-primary); font-weight: 600;">${spot.toLocaleString('en-IN', { minimumFractionDigits: 1 })}</span> | ATM: ${intOrFloat(atm)}
        </div>
      </td>
      <td style="padding: 10px; text-align: center;">
        <div style="display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 4px; font-weight: 800; font-size: 10.5px; ${isOttBull ? 'background: rgba(16, 185, 129, 0.15); color: #10b981;' : (isOttBear ? 'background: rgba(239, 68, 68, 0.15); color: #ef4444;' : 'background: rgba(245, 158, 11, 0.15); color: #f59e0b;')}">
          ${isOttBull ? '🐂' : (isOttBear ? '🐻' : '⚖️')} OTT ${ott}
        </div>
        <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted); margin-top: 2px;">
          ADX: ${adx.toFixed(1)}
        </div>
      </td>
      <td style="padding: 10px; text-align: center;">
        <span style="display: inline-block; padding: 3px 8px; border-radius: 5px; font-size: 10.5px; font-weight: 800; ${isBuyer ? 'background: rgba(16, 185, 129, 0.2); color: #34d399; border: 1px solid rgba(16, 185, 129, 0.4);' : 'background: rgba(56, 189, 248, 0.2); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.4);'}">
          ${isBuyer ? '🚀 BUY MOMENTUM' : '🛡️ SELL DECAY'}
        </span>
      </td>
      <td style="padding: 10px;">
        <div style="display: flex; align-items: center; gap: 6px;">
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #f1f5f9;">
            ${trade.strike_label || trade.strike}
          </strong>
        </div>
        <div style="font-family: var(--font-mono); font-size: 10.5px; color: #cbd5e1; margin-top: 2px;">
          OI: <strong>${trade.oi_formatted || '--'}</strong> <span style="font-size: 9.5px; color: ${trade.oi_chg >= 0 ? '#10b981' : '#ef4444'};">(${trade.oi_chg_formatted || '0'})</span>
        </div>
        <div style="font-size: 9.5px; font-weight: 700; color: ${trade.option_ott_confirmed ? '#10b981' : '#f59e0b'}; margin-top: 1px;">
          ${trade.option_ott_confirmed ? '▲ Opt Confirmed with OTT' : '▼ Opt Testing OTT'}
        </div>
      </td>
      <td style="padding: 10px; text-align: right;">
        <div style="font-family: var(--font-mono); font-size: 13px; font-weight: 800; color: #38bdf8;">
          ₹${(trade.ltp || 0).toFixed(2)}
        </div>
      </td>
      <td style="padding: 10px; text-align: right;">
        ${isBuyer ? `
          <div style="font-family: var(--font-mono); font-size: 11px; color: #10b981; font-weight: 700;">
            T1: ₹${(trade.target1_price || 0).toFixed(1)}
          </div>
          <div style="font-family: var(--font-mono); font-size: 10px; color: #ef4444;">
            SL: ₹${(trade.stop_loss_price || 0).toFixed(1)}
          </div>
        ` : `
          <div style="font-family: var(--font-mono); font-size: 11px; color: #38bdf8; font-weight: 700;">
            Credit: ₹${(trade.net_credit_inr || 0).toLocaleString('en-IN')}
          </div>
          <div style="font-family: var(--font-mono); font-size: 10px; color: var(--text-muted);">
            Theta: ₹${trade.daily_theta_inr || 0}/d
          </div>
        `}
      </td>
      <td style="padding: 10px; text-align: center;">
        <div style="font-size: 13px; font-family: var(--font-mono); font-weight: 800; color: ${tqsColor};">
          ${tqs.toFixed(0)} <span style="font-size: 9.5px; color: var(--text-muted);">/100</span>
        </div>
      </td>
      <td style="padding: 10px;">
        <button class="view-opt-chart-btn" data-sym="${sym}" data-stk="${trade.strike}" data-type="${trade.option_type || (isBuyer ? 'CE' : 'PE')}" style="padding: 3px 8px; font-size: 9.5px; font-weight: 700; border-radius: 4px; background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.35); cursor: pointer;">
          🕯️ View 5m Chart
        </button>
      </td>
    </tr>
  `;
}

function intOrFloat(val) {
  if (val === undefined || val === null) return '--';
  return Number.isInteger(val) ? val : Math.round(val);
}

/**
 * Fyers Broker API Authentication Modal Component
 */
import { store } from '../state.js';
import { ApiClient } from '../api.js';

export function renderAuthModal(container, onClose) {
  const state = store.getState();
  const fyers = state.fyersStatus || {};

  container.innerHTML = `
    <div class="modal-overlay active" id="fyers-modal-overlay">
      <div class="modal-card">
        <div class="modal-header">
          <div class="modal-title">⚡ Fyers Broker API Integration</div>
          <button class="modal-close" id="modal-close-btn">&times;</button>
        </div>

        <div style="font-family: var(--font-mono); font-size: 11px; padding: 10px; border-radius: 6px; background: ${fyers.has_token ? 'rgba(16, 185, 129, 0.15)' : 'rgba(245, 158, 11, 0.15)'}; border: 1px solid ${fyers.has_token ? '#10b981' : '#f59e0b'};">
          STATUS: <strong>${fyers.has_token ? '● ACTIVE & VERIFIED' : '● TOKEN NOT SET / EXPIRED'}</strong><br/>
          CLIENT ID: <strong>${fyers.client_id || '7BRKBHOFP8-100'}</strong><br/>
          REDIRECT URI: <span style="opacity: 0.8;">${fyers.redirect_uri || 'https://137.23.42.11/api/fyers/callback'}</span>
        </div>

        <!-- 1-Click OAuth Login -->
        <div style="display: flex; flex-direction: column; gap: 8px;">
          <label class="form-label">METHOD 1: AUTOMATIC 3-LEGGED OAUTH</label>
          <a href="/api/fyers/login" class="btn-primary" style="text-align: center; text-decoration: none; display: block;" target="_blank">
            🔑 LOGIN WITH FYERS BROKER
          </a>
          <span style="font-size: 10.5px; color: var(--text-muted); font-family: var(--font-mono);">
            Opens Fyers login page in new tab. Redirects back to complete authentication.
          </span>
        </div>

        <div style="height: 1px; background: var(--border-subtle); margin: 4px 0;"></div>

        <!-- Direct Token Paste -->
        <div class="form-group">
          <label class="form-label">METHOD 2: DIRECT ACCESS TOKEN PASTE</label>
          <input 
            type="password" 
            class="form-input" 
            id="input-access-token" 
            placeholder="Paste your daily Fyers Access Token..."
          />
          <button class="btn-primary" id="btn-save-token" style="background: #1e293b; border: 1px solid rgba(56, 189, 248, 0.4); color: #38bdf8;">
            VERIFY & ACTIVATE TOKEN
          </button>
          <div id="token-status-msg" style="font-family: var(--font-mono); font-size: 11px; display: none;"></div>
        </div>
      </div>
    </div>
  `;

  // Attach handlers
  const closeBtn = container.querySelector('#modal-close-btn');
  const overlay = container.querySelector('#fyers-modal-overlay');

  const doClose = () => {
    container.innerHTML = '';
    if (onClose) onClose();
  };

  closeBtn.addEventListener('click', doClose);
  overlay.addEventListener('click', (e) => {
    if (e.target === overlay) doClose();
  });

  const saveTokenBtn = container.querySelector('#btn-save-token');
  const tokenInput = container.querySelector('#input-access-token');
  const statusMsg = container.querySelector('#token-status-msg');

  saveTokenBtn.addEventListener('click', async () => {
    const token = tokenInput.value.trim();
    if (!token) return;

    saveTokenBtn.disabled = true;
    saveTokenBtn.innerText = 'VERIFYING WITH FYERS...';
    statusMsg.style.display = 'none';

    try {
      const res = await ApiClient.saveFyersToken(token);
      statusMsg.style.display = 'block';
      statusMsg.style.color = '#10b981';
      statusMsg.innerText = '✓ ' + (res.message || 'Token successfully verified!');
      
      // Refresh status in store
      const newStatus = await ApiClient.fetchFyersStatus();
      if (newStatus) store.setState({ fyersStatus: newStatus });

      setTimeout(() => doClose(), 1500);
    } catch (err) {
      statusMsg.style.display = 'block';
      statusMsg.style.color = '#ef4444';
      statusMsg.innerText = '✕ ' + (err.message || 'Verification failed.');
    } finally {
      saveTokenBtn.disabled = false;
      saveTokenBtn.innerText = 'VERIFY & ACTIVATE TOKEN';
    }
  });
}


/**
 * Full Option Chain Table Component
 * Features:
 * - Desktop Layout (>768px): Sensibull / Institutional 12-Column Matrix
 * - Mobile Layout (<=768px): Dedicated Center-Locked Strike Architecture
 *   - Strike is locked in the center with ATM halo and Max Pain badge
 *   - Side Focus Filters: [⚡ BOTH DUAL] [🔴 PUTS FOCUS] [🟢 CALLS FOCUS]
 *     - When PUTS FOCUS is active: Shows Strike | Put Signals | Put OI | Put LTP | Put Vol
 *       with 100% full-screen visibility of Put signals, ZERO reorientation to Call data!
 *   - Metric Quick-Pills: SIGNALS, OI, PRICE, OI CHG, VOLUME, DUAL
 *   - STRICT SCROLL POSITION MEMORY: Never resets scroll positions during live polling ticks!
 *   - Quick-Jump buttons in full table mode: [‹ Calls] [• Strike •] [Puts & Signals ›]
 */
import { store } from '../state.js';

let activeMobileMetric = 'SIGNALS'; // Default to SIGNALS so Put/Call signals are immediately visible!
let activeMobileViewMode = 'CENTERED'; // 'CENTERED' | 'TABLE'
let activeMobileSide = 'BOTH'; // 'BOTH' | 'PUTS' | 'CALLS'
let hasInitialChainAligned = false;
let lastRenderedSymbol = null;
let persistentTableScrollLeft = null;
let persistentTableScrollTop = null;
let isUserTouchingChain = false;

const METRICS = [
  { id: 'SIGNALS', label: '🎯 SIGNALS', short: 'Buildup Signals' },
  { id: 'OI', label: '📊 OI', short: 'Open Interest' },
  { id: 'PRICE', label: '⚡ PRICE', short: 'LTP & %' },
  { id: 'OICHG', label: '📈 OI CHG', short: 'OI Change' },
  { id: 'VOL', label: '🌊 VOLUME', short: 'Traded Vol' },
  { id: 'DUAL', label: '⚖️ DUAL', short: 'Price + OI' }
];

function fmtNumber(n) {
  if (n === null || n === undefined || isNaN(n) || n === 0) return '-';
  const abs = Math.abs(n);
  if (abs >= 10000000) return (n / 10000000).toFixed(2) + ' Cr';
  if (abs >= 100000) return (n / 100000).toFixed(2) + ' L';
  if (abs >= 1000) return (n / 1000).toFixed(2) + ' K';
  return n.toFixed(0);
}

function getBuildup(pChg, oiChg) {
  if (pChg >= 0 && oiChg >= 0) return { label: '↗ L', name: 'Long Buildup', cls: 'buildup-long' };
  if (pChg >= 0 && oiChg < 0) return { label: '↑ SC', name: 'Short Covering', cls: 'buildup-sc' };
  if (pChg < 0 && oiChg >= 0) return { label: '↘ S', name: 'Short Buildup', cls: 'buildup-short' };
  return { label: '↓ LU', name: 'Long Unwinding', cls: 'buildup-lu' };
}

function getOIChgPct(oi, oiChg) {
  if (!oi && !oiChg) return 0;
  const base = Math.max(0, oi - oiChg);
  if (base > 0) return Math.round((oiChg / base) * 100);
  if (oi > 0) return 100;
  return 0;
}

function getPineScriptSignal(contract, strike, spot, atm, step, otype) {
  if (!contract) return null;

  // 1. If backend has already enriched signal
  if (contract.signal_label) {
    return {
      action: contract.signal || 'HOLD',
      label: contract.signal_label,
      cls: contract.signal_cls || 'sig-hold',
      tooltip: contract.reason || `PineScript OTT: ${contract.ott || '--'}, Buildup: ${contract.buildup || '--'}`
    };
  }

  // 2. Client-side evaluation for ATM +- 2 strikes
  const isAtm2 = Math.abs(strike - atm) <= (2 * step) + 0.1;
  if (!isAtm2) return null;

  const ltp = contract.lastPrice || 0;
  const pChg = contract.pChange || 0;
  const oiChg = contract.changeinOpenInterest || 0;
  const build = getBuildup(pChg, oiChg);
  const ott = contract.ott || 0;
  const isAboveOtt = ott > 0 ? (ltp > ott) : (pChg > 0);

  if (otype === 'CE') {
    if (isAboveOtt && (build.name === 'Long Buildup' || build.name === 'Short Covering')) {
      return {
        action: 'BUY',
        label: '🚀 BUY CE',
        shortLabel: 'BUY CE',
        cls: 'sig-buy-ce',
        tooltip: `CE Breakout above OTT (${ltp.toFixed(1)} > ${ott ? ott.toFixed(1) : 'LTP'}) + ${build.name}`
      };
    } else if (!isAboveOtt && build.name === 'Short Buildup' && strike >= (atm - 0.1)) {
      return {
        action: 'SELL',
        label: '🛡️ SELL CE',
        shortLabel: 'SELL CE',
        cls: 'sig-sell-ce',
        tooltip: `CE Under OTT (${ltp.toFixed(1)} <= ${ott ? ott.toFixed(1) : 'LTP'}) + Call Writer Resistance`
      };
    } else if (!isAboveOtt && build.name === 'Long Unwinding') {
      return {
        action: 'EXIT',
        label: '⚠️ EXIT CE',
        shortLabel: 'EXIT CE',
        cls: 'sig-neutral',
        tooltip: `CE Under OTT + Long Unwinding`
      };
    } else {
      return {
        action: 'HOLD',
        label: 'HOLD',
        shortLabel: 'HOLD',
        cls: 'sig-neutral',
        tooltip: `CE Neutral (${build.name})`
      };
    }
  } else {
    // PE
    if (isAboveOtt && (build.name === 'Long Buildup' || build.name === 'Short Covering')) {
      return {
        action: 'BUY',
        label: '🚀 BUY PE',
        shortLabel: 'BUY PE',
        cls: 'sig-buy-pe',
        tooltip: `PE Breakout above OTT (${ltp.toFixed(1)} > ${ott ? ott.toFixed(1) : 'LTP'}) + ${build.name}`
      };
    } else if (!isAboveOtt && build.name === 'Short Buildup' && strike <= (atm + 0.1)) {
      return {
        action: 'SELL',
        label: '🛡️ SELL PE',
        shortLabel: 'SELL PE',
        cls: 'sig-sell-pe',
        tooltip: `PE Under OTT (${ltp.toFixed(1)} <= ${ott ? ott.toFixed(1) : 'LTP'}) + Put Writer Support Defense`
      };
    } else if (!isAboveOtt && build.name === 'Long Unwinding') {
      return {
        action: 'EXIT',
        label: '⚠️ EXIT PE',
        shortLabel: 'EXIT PE',
        cls: 'sig-neutral',
        tooltip: `PE Under OTT + Long Unwinding`
      };
    } else {
      return {
        action: 'HOLD',
        label: 'HOLD',
        shortLabel: 'HOLD',
        cls: 'sig-neutral',
        tooltip: `PE Neutral (${build.name})`
      };
    }
  }
}

function getCombinedStrikeSignal(ceSig, peSig, strike, atm, step) {
  const isAtm2 = Math.abs(strike - atm) <= (2 * step) + 0.1;
  if (!isAtm2) {
    return { isAtm2: false, label: '-', cls: 'chain-signal-none', tooltip: 'Beyond ATM ± 2 strikes' };
  }

  const ceAct = ceSig ? ceSig.action : 'HOLD';
  const peAct = peSig ? peSig.action : 'HOLD';

  if (ceAct === 'BUY' && peAct === 'SELL') {
    return {
      isAtm2: true,
      label: '🚀 BUY CE / 🛡️ SELL PE',
      isDual: true,
      ceLabel: '🚀 BUY CE',
      peLabel: '🛡️ SELL PE',
      cls: 'sig-buy-ce',
      shortLabel: 'BUY CE / SELL PE',
      tooltip: 'Bullish PineScript: Call Momentum Breakout + Put Writing Support'
    };
  }
  if (peAct === 'BUY' && ceAct === 'SELL') {
    return {
      isAtm2: true,
      label: '🚀 BUY PE / 🛡️ SELL CE',
      isDual: true,
      ceLabel: '🛡️ SELL CE',
      peLabel: '🚀 BUY PE',
      cls: 'sig-buy-pe',
      shortLabel: 'BUY PE / SELL CE',
      tooltip: 'Bearish PineScript: Put Momentum Breakout + Call Writing Resistance'
    };
  }
  if (ceAct === 'BUY') {
    return {
      isAtm2: true,
      label: ceSig.label || '🚀 BUY CE',
      cls: 'sig-buy-ce',
      shortLabel: 'BUY CE',
      tooltip: ceSig.tooltip || 'Call Option Momentum Breakout above OTT'
    };
  }
  if (peAct === 'BUY') {
    return {
      isAtm2: true,
      label: peSig.label || '🚀 BUY PE',
      cls: 'sig-buy-pe',
      shortLabel: 'BUY PE',
      tooltip: peSig.tooltip || 'Put Option Momentum Breakout above OTT'
    };
  }
  if (ceAct === 'SELL') {
    return {
      isAtm2: true,
      label: ceSig.label || '🛡️ SELL CE',
      cls: 'sig-sell-ce',
      shortLabel: 'SELL CE',
      tooltip: ceSig.tooltip || 'Call Option Theta Decay under OTT'
    };
  }
  if (peAct === 'SELL') {
    return {
      isAtm2: true,
      label: peSig.label || '🛡️ SELL PE',
      cls: 'sig-sell-pe',
      shortLabel: 'SELL PE',
      tooltip: peSig.tooltip || 'Put Option Theta Decay under OTT'
    };
  }

  return {
    isAtm2: true,
    label: '⚖️ HOLD',
    cls: 'sig-neutral',
    shortLabel: 'HOLD',
    tooltip: 'Neutral Consolidation / Near OTT without clear edge'
  };
}

function renderStrikeSignalCell(sig) {
  if (!sig || !sig.isAtm2 || sig.label === '-') {
    return `<span class="chain-signal-none" title="Beyond ATM ± 2 strikes">-</span>`;
  }
  if (sig.isDual) {
    return `
      <div class="chain-signal-dual" title="${sig.tooltip}">
        <span class="chain-signal-badge sig-buy-ce">${sig.ceLabel}</span>
        <span class="chain-signal-badge sig-sell-pe">${sig.peLabel}</span>
      </div>
    `;
  }
  return `
    <span class="chain-signal-badge ${sig.cls}" title="${sig.tooltip}">
      ${sig.label}
    </span>
  `;
}

export function renderChainTable(container, onSelectChainSymbol) {
  // If user is actively touching or scrolling on mobile, pause DOM update to prevent gesture cancellation
  if (isUserTouchingChain) return;

  const state = store.getState();
  const s1 = state.symbol1;
  const s2 = state.symbol2;
  const activeChainSym = state.activeChainSymbol || s1;
  const chainRange = state.chainRange || 10; // Default ATM ± 10 strikes

  // Capture existing scroll positions before updating DOM
  const prevTbl = container.querySelector('#chain-table-container');
  const prevRows = container.querySelector('#mobile-chain-rows');
  const prevScrollLeft = prevTbl ? prevTbl.scrollLeft : null;
  const prevScrollTop = prevTbl ? prevTbl.scrollTop : null;
  const prevRowsScrollTop = prevRows ? prevRows.scrollTop : null;

  if (prevScrollLeft !== null && prevScrollLeft > 0) {
    persistentTableScrollLeft = prevScrollLeft;
  }
  if (prevScrollTop !== null && prevScrollTop > 0) {
    persistentTableScrollTop = prevScrollTop;
  }

  // If active symbol changed, allow one fresh alignment
  if (lastRenderedSymbol !== activeChainSym) {
    lastRenderedSymbol = activeChainSym;
    hasInitialChainAligned = false;
    persistentTableScrollLeft = null;
  }

  // Determine which chain dataset to show
  const isS1 = activeChainSym === s1;
  const chain = isS1 ? (state.optionChain1 || {}) : (state.optionChain2 || {});
  const strikes = chain.strikes || [];
  const spot = chain.spot_price || (isS1 ? state.oiData1?.spot_price : state.oiData2?.spot_price) || 0;
  const atm = chain.atm_strike || 0;
  const maxPain = chain.max_pain || atm;

  // Step size for index
  const step = activeChainSym === 'BANKNIFTY' ? 100 : (activeChainSym === 'MIDCPNIFTY' ? 25 : 50);

  // Slice strikes strictly to ATM ± 10 by default
  const atmIdx = strikes.findIndex(r => r.strikePrice === atm);
  let visibleStrikes = strikes;
  if (chainRange !== 'ALL' && atmIdx !== -1) {
    const rNum = parseInt(chainRange, 10) || 10;
    const start = Math.max(0, atmIdx - rNum);
    const end = Math.min(strikes.length, atmIdx + rNum + 1);
    visibleStrikes = strikes.slice(start, end);
  }

  // Compute maxima across visible strikes for heatmap highlighting
  const maxCeVol = Math.max(1, ...visibleStrikes.map(r => r.CE?.totalTradedVolume || 0));
  const maxPeVol = Math.max(1, ...visibleStrikes.map(r => r.PE?.totalTradedVolume || 0));
  const maxCeOI = Math.max(1, ...visibleStrikes.map(r => r.CE?.openInterest || 0));
  const maxPeOI = Math.max(1, ...visibleStrikes.map(r => r.PE?.openInterest || 0));

  // Calculate ATM +- 2 PineScript Signals summary
  let atmBuyingCount = 0;
  let atmSellingCount = 0;
  strikes.forEach(r => {
    const stk = r.strikePrice;
    if (Math.abs(stk - atm) <= (2 * step) + 0.1) {
      const cSig = getPineScriptSignal(r.CE, stk, spot, atm, step, 'CE');
      const pSig = getPineScriptSignal(r.PE, stk, spot, atm, step, 'PE');
      if (cSig?.action === 'BUY') atmBuyingCount++;
      if (pSig?.action === 'BUY') atmBuyingCount++;
      if (cSig?.action === 'SELL') atmSellingCount++;
      if (pSig?.action === 'SELL') atmSellingCount++;
    }
  });

  container.innerHTML = `
    <div class="glass-panel">
      <!-- TOP TOOLBAR & CONTROLS -->
      <div class="panel-header" style="flex-wrap: wrap; gap: 10px;">
        <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
          <div class="panel-title">
            <span>⛓️</span>
            <span>OPTION CHAIN MATRIX</span>
          </div>

          <!-- Dual Symbol Switcher -->
          <div class="symbol-selector">
            <button class="pair-btn ${activeChainSym === s1 ? 'active' : ''}" data-chain-toggle="${s1}">
              <span>⚡</span>
              <span>${s1}</span>
            </button>
            <button class="pair-btn ${activeChainSym === s2 ? 'active' : ''}" data-chain-toggle="${s2}">
              <span>⚡</span>
              <span>${s2}</span>
            </button>
          </div>

          <!-- Range Filter Toggle -->
          <div class="chart-controls" style="display: flex; gap: 3px;">
            <button class="chart-mode-btn ${chainRange === 2 ? 'active' : ''}" data-chain-range="2" title="Focus strictly on ATM ± 2 PineScript Signals">🎯 ATM ± 2</button>
            <button class="chart-mode-btn ${chainRange === 10 ? 'active' : ''}" data-chain-range="10">±10</button>
            <button class="chart-mode-btn ${chainRange === 15 ? 'active' : ''}" data-chain-range="15">±15</button>
            <button class="chart-mode-btn ${chainRange === 'ALL' ? 'active' : ''}" data-chain-range="ALL">ALL</button>
          </div>

          <!-- Mobile View Switcher (Centered vs Full Table) -->
          <div class="mobile-only-toggle">
            <button class="chart-mode-btn ${activeMobileViewMode === 'CENTERED' ? 'active' : ''}" id="btn-toggle-m-centered" title="Strikes fixed at center">🎯 Centered</button>
            <button class="chart-mode-btn ${activeMobileViewMode === 'TABLE' ? 'active' : ''}" id="btn-toggle-m-table" title="Full 14-Column Matrix Table">📋 Table</button>
          </div>
        </div>

        <div style="font-family: var(--font-mono); font-size: 11px; display: flex; gap: 12px; color: var(--text-secondary); align-items: center; flex-wrap: wrap;">
          <span>SPOT: <strong style="color: #38bdf8;">${spot ? spot.toLocaleString('en-IN', { minimumFractionDigits: 1 }) : '--'}</strong></span>
          <span>ATM: <strong style="color: #f59e0b;">${atm || '--'}</strong></span>
          <span>PCR: <strong style="color: #10b981;">${chain.pcr ? chain.pcr.toFixed(2) : '--'}</strong></span>
          <span>MAX PAIN: <strong style="color: #fbbf24;">${maxPain || '--'}</strong></span>
          <span style="background: rgba(56, 189, 248, 0.1); border: 1px solid rgba(56, 189, 248, 0.3); padding: 2px 7px; border-radius: 4px;">ATM ± 2: <strong style="color: #10b981;">${atmBuyingCount} BUYING 🟢</strong> <span style="color: var(--text-muted);">|</span> <strong style="color: #ef4444;">${atmSellingCount} SELLING 🛡️</strong></span>
          <span class="logo-badge" style="color: #10b981;">● ${chain.source || 'FYERS_LIVE'}</span>
        </div>
      </div>

      <!-- ========================================================================= -->
      <!-- MOBILE CENTER-LOCKED STRIKE COMPONENT (Active on screens <= 768px)       -->
      <!-- ========================================================================= -->
      <div class="mobile-chain-wrapper ${activeMobileViewMode === 'TABLE' ? 'hidden-force' : ''}" id="mobile-chain-wrapper">
        <!-- Side Focus Filter Bar: Allows dedicated view of PUT signals with zero Call interference -->
        <div class="m-side-filter-bar">
          <button class="m-side-btn ${activeMobileSide === 'BOTH' ? 'active' : ''}" data-m-side="BOTH" title="Calls on Left, Strike Center, Puts on Right">
            ⚡ BOTH (DUAL)
          </button>
          <button class="m-side-btn m-side-puts ${activeMobileSide === 'PUTS' ? 'active' : ''}" data-m-side="PUTS" title="Focus 100% on Put Signals, OI, and Prices">
            🔴 PUTS FOCUS (Signals & OI)
          </button>
          <button class="m-side-btn m-side-calls ${activeMobileSide === 'CALLS' ? 'active' : ''}" data-m-side="CALLS" title="Focus on Call Signals and OI">
            🟢 CALLS FOCUS
          </button>
        </div>

        <!-- Mobile Metric Quick-Selector Toolbar (for BOTH mode) -->
        <div class="mobile-metric-bar" style="${activeMobileSide !== 'BOTH' ? 'display: none;' : ''}">
          <div class="m-metric-pills">
            ${METRICS.map(m => `
              <button class="m-metric-btn ${activeMobileMetric === m.id ? 'active' : ''}" data-m-metric="${m.id}">
                ${m.label}
              </button>
            `).join('')}
          </div>
          <div class="m-drag-hint">
            <span>Tap any metric pill above to compare under strike</span>
          </div>
        </div>

        <!-- Mobile Option Chain Table Viewport -->
        <div class="mobile-chain-viewport" id="mobile-chain-viewport">
          <!-- Header -->
          <div class="mobile-chain-header ${activeMobileSide === 'PUTS' ? 'm-hdr-puts-focus' : activeMobileSide === 'CALLS' ? 'm-hdr-calls-focus' : ''}">
            ${activeMobileSide === 'PUTS' ? `
              <div class="m-focus-hdr-strike">STRIKE</div>
              <div class="m-focus-hdr-signal">PUT SIGNALS</div>
              <div class="m-focus-hdr-oi">PUT OI</div>
              <div class="m-focus-hdr-ltp">LTP / CHG%</div>
            ` : activeMobileSide === 'CALLS' ? `
              <div class="m-focus-hdr-ltp">LTP / CHG%</div>
              <div class="m-focus-hdr-oi">CALL OI</div>
              <div class="m-focus-hdr-signal">CALL SIGNALS</div>
              <div class="m-focus-hdr-strike">STRIKE</div>
            ` : `
              <div class="m-hdr-call">
                <span>CALLS (CE)</span>
                <span class="m-hdr-sub" id="m-hdr-call-sub">${getActiveMetricLabel(activeMobileMetric)}</span>
              </div>
              <div class="m-hdr-strike">
                <span>STRIKE</span>
              </div>
              <div class="m-hdr-put">
                <span>PUTS (PE)</span>
                <span class="m-hdr-sub" id="m-hdr-put-sub">${getActiveMetricLabel(activeMobileMetric)}</span>
              </div>
            `}
          </div>

          <!-- Rows Container -->
          <div class="mobile-chain-rows" id="mobile-chain-rows">
            ${visibleStrikes.length ? visibleStrikes.map(r => {
              const strike = r.strikePrice;
              const isATM = strike === atm;
              const isMaxPain = strike === maxPain;
              const isCallITM = spot > 0 && strike < spot;
              const isPutITM = spot > 0 && strike > spot;
              const isDeepCallITM = isCallITM && (spot - strike >= 3 * step);
              const isDeepPutITM = isPutITM && (strike - spot >= 3 * step);

              const ce = r.CE || {};
              const pe = r.PE || {};

              const ceVol = ce.totalTradedVolume || 0;
              const ceOI = ce.openInterest || 0;
              const ceOIChg = ce.changeinOpenInterest || 0;
              const ceOIChgPct = getOIChgPct(ceOI, ceOIChg);
              const ceLTP = ce.lastPrice || 0;
              const cePChg = ce.pChange || 0;
              const ceBuild = getBuildup(cePChg, ceOIChg);

              const peVol = pe.totalTradedVolume || 0;
              const peOI = pe.openInterest || 0;
              const peOIChg = pe.changeinOpenInterest || 0;
              const peOIChgPct = getOIChgPct(peOI, peOIChg);
              const peLTP = pe.lastPrice || 0;
              const pePChg = pe.pChange || 0;
              const peBuild = getBuildup(pePChg, peOIChg);

              const ceBarWidth = Math.min(100, Math.max(2, (ceOI / maxCeOI) * 100));
              const peBarWidth = Math.min(100, Math.max(2, (peOI / maxPeOI) * 100));

              const isAtm2 = Math.abs(strike - atm) <= (2 * step) + 0.1;
              const ceSig = getPineScriptSignal(ce, strike, spot, atm, step, 'CE');
              const peSig = getPineScriptSignal(pe, strike, spot, atm, step, 'PE');
              const combinedSig = getCombinedStrikeSignal(ceSig, peSig, strike, atm, step);

              // Dedicated PUTS FOCUS View
              if (activeMobileSide === 'PUTS') {
                return `
                  <div class="mobile-chain-row m-row-focus-puts ${isATM ? 'atm-row' : ''} ${isPutITM ? 'm-row-itm-pe' : ''}" data-strike="${strike}">
                    <!-- Strike Cell -->
                    <div class="m-focus-strike-cell ${isATM ? 'atm-strike-cell' : ''}">
                      <div class="m-strike-num">${strike}</div>
                      ${isATM ? '<span class="m-atm-tag">ATM</span>' : ''}
                      ${isMaxPain ? '<span class="strike-maxpain-tag">Max Pain</span>' : ''}
                    </div>

                    <!-- Put Buildup Signal & PineScript Signal -->
                    <div class="m-focus-signal-cell" style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
                      ${peSig ? `
                        <span class="pinescript-sig-pill ${peSig.cls}" style="font-size: 9.5px; padding: 1.5px 6px;" title="${peSig.tooltip}">
                          ${peSig.label}
                        </span>
                      ` : ''}
                      <span class="buildup-badge ${peBuild.cls}" style="font-size: 10px; padding: 2px 6px; min-width: 70px;">
                        ${peBuild.label} ${peBuild.name.split(' ')[0]}
                      </span>
                    </div>

                    <!-- Put OI & Gauge -->
                    <div class="m-focus-oi-cell oi-cell">
                      <div class="oi-gauge-bar oi-gauge-pe" style="width: ${peBarWidth}%;"></div>
                      <span class="oi-val-text">${fmtNumber(peOI)}</span>
                      <span style="font-size: 9px; color: ${peOIChgPct >= 0 ? '#10b981' : '#ef4444'}; margin-left: 3px;">
                        ${peOIChgPct >= 0 ? '+' : ''}${peOIChgPct}%
                      </span>
                    </div>

                    <!-- Put LTP & % -->
                    <div class="m-focus-ltp-cell">
                      <span class="m-ltp-val">${peLTP ? peLTP.toFixed(2) : '-'}</span>
                      <span class="m-pchg-val ${pePChg >= 0 ? 'text-bull' : 'text-bear'}">
                        ${pePChg >= 0 ? '+' : ''}${pePChg.toFixed(1)}%
                      </span>
                      ${isDeepPutITM ? '<span class="itm-warning" title="Deep In-The-Money (ITM) Strike: Caution - Lower liquidity, wide bid-ask spread & exercise risk" style="cursor: help;">⚠️</span>' : ''}
                    </div>
                  </div>
                `;
              }

              // Dedicated CALLS FOCUS View
              if (activeMobileSide === 'CALLS') {
                return `
                  <div class="mobile-chain-row m-row-focus-calls ${isATM ? 'atm-row' : ''} ${isCallITM ? 'm-row-itm-ce' : ''}" data-strike="${strike}">
                    <!-- Call LTP & % -->
                    <div class="m-focus-ltp-cell" style="justify-content: flex-start;">
                      ${isDeepCallITM ? '<span class="itm-warning" title="Deep In-The-Money (ITM) Strike: Caution - Lower liquidity, wide bid-ask spread & exercise risk" style="cursor: help;">⚠️</span>' : ''}
                      <span class="m-ltp-val">${ceLTP ? ceLTP.toFixed(2) : '-'}</span>
                      <span class="m-pchg-val ${cePChg >= 0 ? 'text-bull' : 'text-bear'}">
                        ${cePChg >= 0 ? '+' : ''}${cePChg.toFixed(1)}%
                      </span>
                    </div>

                    <!-- Call OI & Gauge -->
                    <div class="m-focus-oi-cell oi-cell">
                      <div class="oi-gauge-bar oi-gauge-ce" style="width: ${ceBarWidth}%;"></div>
                      <span class="oi-val-text">${fmtNumber(ceOI)}</span>
                      <span style="font-size: 9px; color: ${ceOIChgPct >= 0 ? '#10b981' : '#ef4444'}; margin-left: 3px;">
                        ${ceOIChgPct >= 0 ? '+' : ''}${ceOIChgPct}%
                      </span>
                    </div>

                    <!-- Call Buildup Signal & PineScript Signal -->
                    <div class="m-focus-signal-cell" style="display: flex; flex-direction: column; align-items: center; gap: 3px;">
                      ${ceSig ? `
                        <span class="pinescript-sig-pill ${ceSig.cls}" style="font-size: 9.5px; padding: 1.5px 6px;" title="${ceSig.tooltip}">
                          ${ceSig.label}
                        </span>
                      ` : ''}
                      <span class="buildup-badge ${ceBuild.cls}" style="font-size: 10px; padding: 2px 6px; min-width: 70px;">
                        ${ceBuild.label} ${ceBuild.name.split(' ')[0]}
                      </span>
                    </div>

                    <!-- Strike Cell -->
                    <div class="m-focus-strike-cell ${isATM ? 'atm-strike-cell' : ''}">
                      <div class="m-strike-num">${strike}</div>
                      ${isATM ? '<span class="m-atm-tag">ATM</span>' : ''}
                      ${isMaxPain ? '<span class="strike-maxpain-tag">Max Pain</span>' : ''}
                    </div>
                  </div>
                `;
              }

              // Dual BOTH View (Strike Centered)
              return `
                <div class="mobile-chain-row ${isATM ? 'atm-row' : ''} ${isCallITM ? 'm-row-itm-ce' : ''} ${isPutITM ? 'm-row-itm-pe' : ''}" data-strike="${strike}">
                  <!-- Left: Call Metric Cell -->
                  <div class="m-call-cell ${isCallITM ? 'itm-call' : ''}">
                    ${renderMobileMetricCell('CE', activeMobileMetric, {
                      ltp: ceLTP, pchg: cePChg, oi: ceOI, oichg: ceOIChg, oichgpct: ceOIChgPct,
                      vol: ceVol, build: ceBuild, sig: ceSig, barW: ceBarWidth, isDeep: isDeepCallITM
                    })}
                  </div>

                  <!-- Center: Strike Cell (Fixed & Anchored) -->
                  <div class="m-strike-cell ${isATM ? 'atm-strike-cell' : ''}">
                    <div class="m-strike-num">${strike}</div>
                    ${isMaxPain ? '<span class="strike-maxpain-tag">Max Pain</span>' : ''}
                    ${isATM ? '<span class="m-atm-tag">ATM</span>' : ''}
                    ${combinedSig && combinedSig.isAtm2 && combinedSig.label !== '-' ? `
                      <span class="m-chain-sig-tag ${combinedSig.cls}" title="${combinedSig.tooltip}">${combinedSig.shortLabel || combinedSig.label}</span>
                    ` : ''}
                  </div>

                  <!-- Right: Put Metric Cell -->
                  <div class="m-put-cell ${isPutITM ? 'itm-put' : ''}">
                    ${renderMobileMetricCell('PE', activeMobileMetric, {
                      ltp: peLTP, pchg: pePChg, oi: peOI, oichg: peOIChg, oichgpct: peOIChgPct,
                      vol: peVol, build: peBuild, sig: peSig, barW: peBarWidth, isDeep: isDeepPutITM
                    })}
                  </div>
                </div>
              `;
            }).join('') : `
              <div style="text-align: center; padding: 40px; color: var(--text-muted); font-size: 12px;">
                Awaiting Option Chain data for ${activeChainSym}...
              </div>
            `}
          </div>
        </div>
      </div>

      <!-- ========================================================================= -->
      <!-- FULL 13-COLUMN MATRIX TABLE VIEW (With ATM ± 2 PineScript Signal Column)   -->
      <!-- ========================================================================= -->
      <div class="chain-table-container ${activeMobileViewMode === 'CENTERED' ? 'desktop-only-table' : ''}" id="chain-table-container">
        <!-- Quick Horizontal Jump Buttons for Mobile Table Mode -->
        <div class="table-quick-nav">
          <button class="table-jump-btn" id="btn-jump-calls">‹ Calls (CE)</button>
          <button class="table-jump-btn" id="btn-jump-strike">• Center Strike & Signals •</button>
          <button class="table-jump-btn" id="btn-jump-puts">Puts (PE) ›</button>
        </div>

        <table class="sensibull-chain-table" id="sensibull-chain-table">
          <thead>
            <!-- Super Header -->
            <tr class="chain-super-header">
              <th colspan="5" class="super-call">Call</th>
              <th class="super-strike">Strike <span style="font-size: 10px;">▲</span></th>
              <th class="super-signal" title="PineScript OTT Indicator Buy/Sell Signals for ATM ± 2 strikes">Signal (ATM±2)</th>
              <th class="super-iv">IV</th>
              <th colspan="5" class="super-put">Put</th>
            </tr>

            <!-- Column Sub-Header -->
            <tr class="chain-col-header">
              <!-- Calls (5 columns) -->
              <th style="width: 65px; text-align: center;">Buildup</th>
              <th style="text-align: right;">Volume</th>
              <th style="text-align: right;">OI Chg%</th>
              <th style="text-align: right;">OI</th>
              <th style="text-align: right;">LTP</th>

              <!-- Center (3 columns) -->
              <th class="col-strike" style="width: 85px;">Strike</th>
              <th class="col-signal" style="min-width: 145px; text-align: center;" title="PineScript OTT & Institutional Buildup Signal for ATM ± 2 strikes">Signal (ATM±2)</th>
              <th class="col-iv" style="width: 50px;">IV</th>

              <!-- Puts (5 columns) -->
              <th style="text-align: left;">LTP</th>
              <th style="text-align: left;">OI</th>
              <th style="text-align: left;">OI Chg%</th>
              <th style="text-align: left;">Volume</th>
              <th style="width: 65px; text-align: center;">Buildup</th>
            </tr>
          </thead>
          <tbody>
            ${visibleStrikes.length ? visibleStrikes.map(r => {
              const strike = r.strikePrice;
              const isATM = strike === atm;
              const isMaxPain = strike === maxPain;
              const isCallITM = spot > 0 && strike < spot;
              const isPutITM = spot > 0 && strike > spot;
              const isDeepCallITM = isCallITM && (spot - strike >= 3 * step);
              const isDeepPutITM = isPutITM && (strike - spot >= 3 * step);

              const ce = r.CE || {};
              const pe = r.PE || {};

              // Call Metrics
              const ceVol = ce.totalTradedVolume || 0;
              const ceOI = ce.openInterest || 0;
              const ceOIChg = ce.changeinOpenInterest || 0;
              const ceOIChgPct = getOIChgPct(ceOI, ceOIChg);
              const ceLTP = ce.lastPrice || 0;
              const cePChg = ce.pChange || 0;
              const ceBuild = getBuildup(cePChg, ceOIChg);

              // Put Metrics
              const peVol = pe.totalTradedVolume || 0;
              const peOI = pe.openInterest || 0;
              const peOIChg = pe.changeinOpenInterest || 0;
              const peOIChgPct = getOIChgPct(peOI, peOIChg);
              const peLTP = pe.lastPrice || 0;
              const pePChg = pe.pChange || 0;
              const peBuild = getBuildup(pePChg, peOIChg);

              // PineScript ATM +- 2 Signals
              const isAtm2 = Math.abs(strike - atm) <= (2 * step) + 0.1;
              const ceSig = getPineScriptSignal(ce, strike, spot, atm, step, 'CE');
              const peSig = getPineScriptSignal(pe, strike, spot, atm, step, 'PE');
              const combinedSig = getCombinedStrikeSignal(ceSig, peSig, strike, atm, step);

              // Heatmap class for Call Volume
              let ceVolClass = '';
              if (ceVol >= maxCeVol * 0.75) ceVolClass = 'vol-heat-heavy-call';
              else if (ceVol >= maxCeVol * 0.45) ceVolClass = 'vol-heat-med-call';
              else if (ceVol >= maxCeVol * 0.25) ceVolClass = 'vol-heat-light-call';

              // Heatmap class for Put Volume
              let peVolClass = '';
              if (peVol >= maxPeVol * 0.75) peVolClass = 'vol-heat-heavy-put';
              else if (peVol >= maxPeVol * 0.45) peVolClass = 'vol-heat-med-put';
              else if (peVol >= maxPeVol * 0.25) peVolClass = 'vol-heat-light-put';

              // Surge class for OI Chg%
              const ceSurgeClass = ceOIChgPct >= 100 ? 'oi-surge-call' : '';
              const peSurgeClass = peOIChgPct >= 100 ? 'oi-surge-put' : '';

              // Relative bar widths for OI
              const ceBarWidth = Math.min(100, Math.max(2, (ceOI / maxCeOI) * 100));
              const peBarWidth = Math.min(100, Math.max(2, (peOI / maxPeOI) * 100));
              const ceIsPeak = ceOI === maxCeOI && ceOI > 0;
              const peIsPeak = peOI === maxPeOI && peOI > 0;

              return `
                <tr class="${isATM ? 'atm-row' : ''} ${isAtm2 ? 'atm2-corridor-row' : ''}">
                  <!-- 1. Call Buildup -->
                  <td class="${isCallITM ? 'itm-call' : ''}" style="text-align: center;">
                    <span class="buildup-badge ${ceBuild.cls}" title="${ceBuild.name}">
                      ${ceBuild.label}
                    </span>
                  </td>

                  <!-- 2. Call Volume -->
                  <td class="${isCallITM ? 'itm-call' : ''} ${ceVolClass}" style="text-align: right;">
                    ${fmtNumber(ceVol)}
                  </td>

                  <!-- 3. Call OI Chg% -->
                  <td class="${isCallITM ? 'itm-call' : ''} ${ceSurgeClass}" style="text-align: right; font-weight: 700; color: ${ceOIChgPct >= 0 ? '#10b981' : '#ef4444'};">
                    ${ceOIChgPct >= 0 ? '+' : ''}${ceOIChgPct}%
                  </td>

                  <!-- 4. Call OI with Relative Bar Gauge -->
                  <td class="${isCallITM ? 'itm-call' : ''} oi-cell ${ceIsPeak ? 'oi-peak-ce' : ''}">
                    <div class="oi-gauge-bar oi-gauge-ce" style="width: ${ceBarWidth}%;"></div>
                    <span class="oi-val-text">${fmtNumber(ceOI)}</span>
                  </td>

                  <!-- 5. Call LTP -->
                  <td class="${isCallITM ? 'itm-call' : ''}" style="text-align: right; font-weight: 700;">
                    ${isDeepCallITM ? '<span class="itm-warning" title="Deep In-The-Money (ITM) Strike: Caution - Lower liquidity, wide bid-ask spread & exercise risk" style="cursor: help; margin-right: 3px;">⚠️</span>' : ''}
                    <span>${ceLTP ? ceLTP.toFixed(2) : '-'}</span>
                    <span style="font-size: 9.5px; margin-left: 4px; color: ${cePChg >= 0 ? '#10b981' : '#ef4444'};">
                      ${cePChg >= 0 ? '+' : ''}${cePChg.toFixed(0)}%
                    </span>
                  </td>

                  <!-- 6. Strike Column (Center) -->
                  <td class="chain-strike-cell">
                    <div>${strike}</div>
                    ${isMaxPain ? '<span class="strike-maxpain-tag">Max Pain</span>' : ''}
                  </td>

                  <!-- 7. Signal (ATM+-2) Column (Center) -->
                  <td class="chain-signal-cell" style="text-align: center;">
                    ${renderStrikeSignalCell(combinedSig)}
                  </td>

                  <!-- 8. IV Column (Center) -->
                  <td class="chain-iv-cell">
                    ${ce.impliedVolatility ? ce.impliedVolatility.toFixed(1) : (pe.impliedVolatility ? pe.impliedVolatility.toFixed(1) : '-')}
                  </td>

                  <!-- 9. Put LTP -->
                  <td class="${isPutITM ? 'itm-put' : ''}" style="text-align: left; font-weight: 700;">
                    <span>${peLTP ? peLTP.toFixed(2) : '-'}</span>
                    <span style="font-size: 9.5px; margin-left: 4px; color: ${pePChg >= 0 ? '#10b981' : '#ef4444'};">
                      ${pePChg >= 0 ? '+' : ''}${pePChg.toFixed(0)}%
                    </span>
                    ${isDeepPutITM ? '<span class="itm-warning" title="Deep In-The-Money (ITM) Strike: Caution - Lower liquidity, wide bid-ask spread & exercise risk" style="cursor: help; margin-left: 3px;">⚠️</span>' : ''}
                  </td>

                  <!-- 10. Put OI with Relative Bar Gauge -->
                  <td class="${isPutITM ? 'itm-put' : ''} oi-cell ${peIsPeak ? 'oi-peak-pe' : ''}" style="text-align: left; padding-left: 8px;">
                    <div class="oi-gauge-bar oi-gauge-pe" style="width: ${peBarWidth}%;"></div>
                    <span class="oi-val-text">${fmtNumber(peOI)}</span>
                  </td>

                  <!-- 11. Put OI Chg% -->
                  <td class="${isPutITM ? 'itm-put' : ''} ${peSurgeClass}" style="text-align: left; font-weight: 700; color: ${peOIChgPct >= 0 ? '#10b981' : '#ef4444'};">
                    ${peOIChgPct >= 0 ? '+' : ''}${peOIChgPct}%
                  </td>

                  <!-- 12. Put Volume -->
                  <td class="${isPutITM ? 'itm-put' : ''} ${peVolClass}" style="text-align: left;">
                    ${fmtNumber(peVol)}
                  </td>

                  <!-- 13. Put Buildup -->
                  <td class="${isPutITM ? 'itm-put' : ''}" style="text-align: center;">
                    <span class="buildup-badge ${peBuild.cls}" title="${peBuild.name}">
                      ${peBuild.label}
                    </span>
                  </td>
                </tr>
              `;
            }).join('') : `
              <tr>
                <td colspan="13" style="text-align: center; padding: 40px; color: var(--text-muted); font-size: 12px;">
                  Awaiting Option Chain Matrix data for ${activeChainSym}...
                </td>
              </tr>
            `}
          </tbody>
        </table>
      </div>
    </div>
  `;

  // Attach Symbol Switcher Listeners
  container.querySelectorAll('[data-chain-toggle]').forEach(btn => {
    btn.addEventListener('click', () => {
      const sym = btn.getAttribute('data-chain-toggle');
      hasInitialChainAligned = false; // Allow fresh alignment for new symbol
      if (onSelectChainSymbol) onSelectChainSymbol(sym);
      store.setState({ activeChainSymbol: sym });
    });
  });

  // Attach Range Filter Listeners (ATM ± 10, ±15, ALL)
  container.querySelectorAll('[data-chain-range]').forEach(btn => {
    btn.addEventListener('click', () => {
      const rVal = btn.getAttribute('data-chain-range');
      store.setState({ chainRange: rVal === 'ALL' ? 'ALL' : parseInt(rVal, 10) });
    });
  });

  // Mobile View Toggle Listeners (Centered vs Table)
  const btnCentered = container.querySelector('#btn-toggle-m-centered');
  const btnTable = container.querySelector('#btn-toggle-m-table');
  const mWrap = container.querySelector('#mobile-chain-wrapper');
  const dTable = container.querySelector('#chain-table-container');

  if (btnCentered && btnTable) {
    btnCentered.addEventListener('click', () => {
      activeMobileViewMode = 'CENTERED';
      btnCentered.classList.add('active');
      btnTable.classList.remove('active');
      if (mWrap) mWrap.classList.remove('hidden-force');
      if (dTable) dTable.classList.add('desktop-only-table');
      scrollMobileATMIntoView(container);
    });

    btnTable.addEventListener('click', () => {
      activeMobileViewMode = 'TABLE';
      btnTable.classList.add('active');
      btnCentered.classList.remove('active');
      if (mWrap) mWrap.classList.add('hidden-force');
      if (dTable) dTable.classList.remove('desktop-only-table');
      // Jump smoothly to strike on mode switch
      const tbl = container.querySelector('#chain-table-container');
      const sc = container.querySelector('.col-strike');
      if (tbl && sc) {
        tbl.scrollLeft = sc.offsetLeft - (tbl.clientWidth / 2) + (sc.clientWidth / 2);
      }
    });
  }

  // Side Filter Listeners ([BOTH], [PUTS], [CALLS])
  container.querySelectorAll('[data-m-side]').forEach(btn => {
    btn.addEventListener('click', () => {
      const side = btn.getAttribute('data-m-side');
      activeMobileSide = side;
      // Re-render table with new side focus
      renderChainTable(container, onSelectChainSymbol);
    });
  });

  // Mobile Metric Pill Buttons
  container.querySelectorAll('[data-m-metric]').forEach(btn => {
    btn.addEventListener('click', () => {
      const metric = btn.getAttribute('data-m-metric');
      setMobileMetric(container, metric, visibleStrikes, spot, atm, maxCeOI, maxPeOI, step);
    });
  });

  // Full Table Quick Jump Buttons (Jump to Calls, Strike, or Puts)
  const btnJumpCalls = container.querySelector('#btn-jump-calls');
  const btnJumpStrike = container.querySelector('#btn-jump-strike');
  const btnJumpPuts = container.querySelector('#btn-jump-puts');
  const tblContainer = container.querySelector('#chain-table-container');

  if (btnJumpCalls && tblContainer) {
    btnJumpCalls.addEventListener('click', () => {
      persistentTableScrollLeft = 0;
      tblContainer.scrollTo({ left: 0, behavior: 'smooth' });
    });
  }
  if (btnJumpStrike && tblContainer) {
    btnJumpStrike.addEventListener('click', () => {
      const sc = tblContainer.querySelector('.col-strike');
      if (sc) {
        const tgt = Math.max(0, sc.offsetLeft - (tblContainer.clientWidth / 2) + (sc.clientWidth / 2));
        persistentTableScrollLeft = tgt;
        tblContainer.scrollTo({ left: tgt, behavior: 'smooth' });
      }
    });
  }
  if (btnJumpPuts && tblContainer) {
    btnJumpPuts.addEventListener('click', () => {
      persistentTableScrollLeft = tblContainer.scrollWidth;
      tblContainer.scrollTo({ left: tblContainer.scrollWidth, behavior: 'smooth' });
    });
  }

  // Active touch and scroll tracking to prevent background polling reset
  if (tblContainer) {
    tblContainer.addEventListener('touchstart', () => { isUserTouchingChain = true; }, { passive: true });
    tblContainer.addEventListener('touchend', () => { 
      isUserTouchingChain = false; 
      if (tblContainer.scrollLeft > 0) persistentTableScrollLeft = tblContainer.scrollLeft;
      persistentTableScrollTop = tblContainer.scrollTop;
    }, { passive: true });
    tblContainer.addEventListener('scroll', () => {
      if (tblContainer.scrollLeft > 0) persistentTableScrollLeft = tblContainer.scrollLeft;
      persistentTableScrollTop = tblContainer.scrollTop;
    }, { passive: true });
  }

  // Attach Touch & Mouse Drag Listeners on Mobile Chain Viewport (for BOTH mode)
  if (activeMobileSide === 'BOTH') {
    attachMobileDragInteractivity(container, visibleStrikes, spot, maxCeOI, maxPeOI, step);
  }

  // =========================================================================
  // SCROLL POSITION MANAGEMENT: NEVER OVERRIDE USER DURING POLLING!
  // =========================================================================
  const targetScrollLeft = persistentTableScrollLeft !== null ? persistentTableScrollLeft : prevScrollLeft;
  const targetScrollTop = persistentTableScrollTop !== null ? persistentTableScrollTop : prevScrollTop;

  if (!hasInitialChainAligned) {
    // Only perform auto-scroll ONCE on initial mount!
    hasInitialChainAligned = true;
    setTimeout(() => {
      scrollMobileATMIntoView(container);
      if (activeMobileViewMode === 'TABLE' && tblContainer) {
        const sc = tblContainer.querySelector('.col-strike');
        if (sc) {
          const initLeft = sc.offsetLeft - (tblContainer.clientWidth / 2) + (sc.clientWidth / 2);
          persistentTableScrollLeft = Math.max(0, initLeft);
          tblContainer.scrollLeft = persistentTableScrollLeft;
        }
      }
    }, 80);
  } else {
    // Background polling update: RESTORE exact user scroll positions!
    // NEVER snap or reorient back to call data!
    if (targetScrollLeft !== null && tblContainer) {
      tblContainer.scrollLeft = targetScrollLeft;
      tblContainer.scrollTop = targetScrollTop || 0;
      requestAnimationFrame(() => {
        if (tblContainer) tblContainer.scrollLeft = targetScrollLeft;
      });
      setTimeout(() => {
        if (tblContainer) tblContainer.scrollLeft = targetScrollLeft;
      }, 50);
      setTimeout(() => {
        if (tblContainer) tblContainer.scrollLeft = targetScrollLeft;
      }, 150);
    }
    if (prevRowsScrollTop !== null) {
      const newRows = container.querySelector('#mobile-chain-rows');
      if (newRows) {
        newRows.scrollTop = prevRowsScrollTop;
      }
    }
  }
}

function getActiveMetricLabel(metricId) {
  const m = METRICS.find(x => x.id === metricId);
  return m ? m.short : metricId;
}

function renderMobileMetricCell(side, metricId, data) {
  const isCE = side === 'CE';
  const align = isCE ? 'flex-end' : 'flex-start';

  if (metricId === 'PRICE') {
    return `
      <div class="m-cell-content" style="justify-content: ${align};">
        ${isCE && data.isDeep ? '<span class="itm-warning" title="Deep In-The-Money (ITM) Strike: Caution - Lower liquidity, wide bid-ask spread & exercise risk" style="cursor: help;">⚠️</span>' : ''}
        <span class="m-ltp-val">${data.ltp ? data.ltp.toFixed(2) : '-'}</span>
        <span class="m-pchg-val ${data.pchg >= 0 ? 'text-bull' : 'text-bear'}">
          ${data.pchg >= 0 ? '+' : ''}${data.pchg.toFixed(0)}%
        </span>
        ${!isCE && data.isDeep ? '<span class="itm-warning" title="Deep In-The-Money (ITM) Strike: Caution - Lower liquidity, wide bid-ask spread & exercise risk" style="cursor: help;">⚠️</span>' : ''}
      </div>
    `;
  }

  if (metricId === 'OI') {
    return `
      <div class="m-cell-content oi-cell" style="justify-content: ${align}; width: 100%;">
        <div class="oi-gauge-bar ${isCE ? 'oi-gauge-ce' : 'oi-gauge-pe'}" style="width: ${data.barW}%;"></div>
        <span class="oi-val-text">${fmtNumber(data.oi)}</span>
      </div>
    `;
  }

  if (metricId === 'OICHG') {
    return `
      <div class="m-cell-content" style="justify-content: ${align};">
        <span style="font-weight: 700; color: ${data.oichgpct >= 0 ? '#10b981' : '#ef4444'};">
          ${data.oichgpct >= 0 ? '+' : ''}${data.oichgpct}%
        </span>
        <span style="font-size: 9.5px; color: var(--text-muted); margin-left: 4px;">
          (${fmtNumber(data.oichg)})
        </span>
      </div>
    `;
  }

  if (metricId === 'SIGNALS') {
    return `
      <div class="m-cell-content" style="justify-content: ${align}; gap: 3px; flex-wrap: wrap;">
        ${data.sig ? `
          <span class="pinescript-sig-pill ${data.sig.cls}" style="font-size: 9px; padding: 1.5px 5px;" title="${data.sig.tooltip}">
            ${data.sig.label}
          </span>
        ` : ''}
        <span class="buildup-badge ${data.build.cls}" title="${data.build.name}">
          ${data.build.label} ${data.build.name.split(' ')[0]}
        </span>
      </div>
    `;
  }

  if (metricId === 'VOL') {
    return `
      <div class="m-cell-content" style="justify-content: ${align};">
        <span style="font-weight: 600;">${fmtNumber(data.vol)}</span>
      </div>
    `;
  }

  // DUAL (Price + OI)
  return `
    <div class="m-cell-content m-dual-cell" style="justify-content: ${align};">
      ${isCE ? `
        <span class="m-dual-sub">${fmtNumber(data.oi)}</span>
        <span class="m-dual-main">${data.ltp ? data.ltp.toFixed(1) : '-'}</span>
      ` : `
        <span class="m-dual-main">${data.ltp ? data.ltp.toFixed(1) : '-'}</span>
        <span class="m-dual-sub">${fmtNumber(data.oi)}</span>
      `}
    </div>
  `;
}

function setMobileMetric(container, metricId, visibleStrikes, spot, atm, maxCeOI, maxPeOI, step) {
  if (activeMobileMetric === metricId) return;
  activeMobileMetric = metricId;

  // Update button active state
  container.querySelectorAll('[data-m-metric]').forEach(btn => {
    if (btn.getAttribute('data-m-metric') === metricId) {
      btn.classList.add('active');
    } else {
      btn.classList.remove('active');
    }
  });

  // Update header labels
  const hdrCall = container.querySelector('#m-hdr-call-sub');
  const hdrPut = container.querySelector('#m-hdr-put-sub');
  const label = getActiveMetricLabel(metricId);
  if (hdrCall) hdrCall.textContent = label;
  if (hdrPut) hdrPut.textContent = label;

  // Re-render cells in-place with smooth animation
  const rowsContainer = container.querySelector('#mobile-chain-rows');
  if (!rowsContainer || !visibleStrikes || !visibleStrikes.length) return;

  const rows = rowsContainer.querySelectorAll('.mobile-chain-row');
  rows.forEach((rowEl, i) => {
    const r = visibleStrikes[i];
    if (!r) return;

    const strike = r.strikePrice;
    const isCallITM = spot > 0 && strike < spot;
    const isPutITM = spot > 0 && strike > spot;
    const isDeepCallITM = isCallITM && (spot - strike >= 3 * step);
    const isDeepPutITM = isPutITM && (strike - spot >= 3 * step);

    const ce = r.CE || {};
    const pe = r.PE || {};
    const ceVol = ce.totalTradedVolume || 0;
    const ceOI = ce.openInterest || 0;
    const ceOIChg = ce.changeinOpenInterest || 0;
    const ceOIChgPct = getOIChgPct(ceOI, ceOIChg);
    const ceLTP = ce.lastPrice || 0;
    const cePChg = ce.pChange || 0;
    const ceBuild = getBuildup(cePChg, ceOIChg);

    const peVol = pe.totalTradedVolume || 0;
    const peOI = pe.openInterest || 0;
    const peOIChg = pe.changeinOpenInterest || 0;
    const peOIChgPct = getOIChgPct(peOI, peOIChg);
    const peLTP = pe.lastPrice || 0;
    const pePChg = pe.pChange || 0;
    const peBuild = getBuildup(pePChg, peOIChg);

    const ceBarWidth = Math.min(100, Math.max(2, (ceOI / maxCeOI) * 100));
    const peBarWidth = Math.min(100, Math.max(2, (peOI / maxPeOI) * 100));

    const isAtm2 = Math.abs(strike - atm) <= (2 * step) + 0.1;
    const ceSig = getPineScriptSignal(ce, strike, spot, atm, step, 'CE');
    const peSig = getPineScriptSignal(pe, strike, spot, atm, step, 'PE');

    const callCell = rowEl.querySelector('.m-call-cell');
    const putCell = rowEl.querySelector('.m-put-cell');

    if (callCell) {
      callCell.innerHTML = renderMobileMetricCell('CE', metricId, {
        ltp: ceLTP, pchg: cePChg, oi: ceOI, oichg: ceOIChg, oichgpct: ceOIChgPct,
        vol: ceVol, build: ceBuild, sig: ceSig, barW: ceBarWidth, isDeep: isDeepCallITM
      });
      callCell.classList.add('m-metric-animate');
      setTimeout(() => callCell.classList.remove('m-metric-animate'), 200);
    }

    if (putCell) {
      putCell.innerHTML = renderMobileMetricCell('PE', metricId, {
        ltp: peLTP, pchg: pePChg, oi: peOI, oichg: peOIChg, oichgpct: peOIChgPct,
        vol: peVol, build: peBuild, sig: peSig, barW: peBarWidth, isDeep: isDeepPutITM
      });
      putCell.classList.add('m-metric-animate');
      setTimeout(() => putCell.classList.remove('m-metric-animate'), 200);
    }
  });
}

function attachMobileDragInteractivity(container, visibleStrikes, spot, maxCeOI, maxPeOI, step) {
  const viewport = container.querySelector('#mobile-chain-viewport');
  if (!viewport) return;

  let startX = 0;
  let startY = 0;
  let isDragging = false;
  const threshold = 70; // Strict threshold to prevent accidental switches during vertical scrolling

  const handleStart = (x, y) => {
    startX = x;
    startY = y;
    isDragging = true;
  };

  const handleEnd = (x, y) => {
    if (!isDragging) return;
    isDragging = false;

    const dx = x - startX;
    const dy = y - startY;

    // Only switch metric if clear horizontal swipe intent (horizontal >= 3x vertical)
    if (Math.abs(dx) > threshold && Math.abs(dx) > 3 * Math.abs(dy)) {
      const curIdx = METRICS.findIndex(m => m.id === activeMobileMetric);
      if (dx < 0) {
        // Swipe left -> advance to next metric
        const nextIdx = (curIdx + 1) % METRICS.length;
        setMobileMetric(container, METRICS[nextIdx].id, visibleStrikes, spot, maxCeOI, maxPeOI, step);
      } else {
        // Swipe right -> previous metric
        const prevIdx = (curIdx - 1 + METRICS.length) % METRICS.length;
        setMobileMetric(container, METRICS[prevIdx].id, visibleStrikes, spot, maxCeOI, maxPeOI, step);
      }
    }
  };

  viewport.addEventListener('touchstart', (e) => {
    if (e.touches && e.touches[0]) {
      handleStart(e.touches[0].clientX, e.touches[0].clientY);
    }
  }, { passive: true });

  viewport.addEventListener('touchend', (e) => {
    if (e.changedTouches && e.changedTouches[0]) {
      handleEnd(e.changedTouches[0].clientX, e.changedTouches[0].clientY);
    }
  }, { passive: true });

  viewport.addEventListener('mousedown', (e) => handleStart(e.clientX, e.clientY));
  viewport.addEventListener('mouseup', (e) => handleEnd(e.clientX, e.clientY));
}

function scrollMobileATMIntoView(container) {
  const rowsWrap = container.querySelector('#mobile-chain-rows');
  const atmRow = container.querySelector('.mobile-chain-row.atm-row');
  if (rowsWrap && atmRow) {
    const topPos = atmRow.offsetTop - rowsWrap.offsetTop - (rowsWrap.clientHeight / 2) + (atmRow.clientHeight / 2);
    rowsWrap.scrollTo({ top: Math.max(0, topPos), behavior: 'smooth' });
  }
}

/**
 * Top Navigation & Telemetry Header Component
 * FLICKER-FREE: skeleton built once; only dynamic values patched on each call.
 */
import { store } from '../state.js';

let _headerBuilt = false;
let _lastActivePair = null;
let _lastViewMode   = null;
let _lastFyersToken = null;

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
      '      <span id="hdr-fyers-label">CONNECT FYERS</span>',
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
    const col = src === 'FYERS_LIVE' ? '#10b981' : (src === 'NSE_LIVE' ? '#38bdf8' : '#f59e0b');
    dsEl.style.color = col;
    _setText(dsEl, '\u25cf ' + src);
  }

  if (fyers.has_token !== _lastFyersToken) {
    _lastFyersToken = fyers.has_token;
    const dotEl   = container.querySelector('#hdr-fyers-dot');
    const labelEl = container.querySelector('#hdr-fyers-label');
    if (dotEl)   dotEl.className   = `fyers-dot ${fyers.has_token ? 'connected' : ''}`;
    if (labelEl) labelEl.textContent = fyers.has_token ? 'FYERS ACTIVE' : 'CONNECT FYERS';
  }
}

function _setText(el, text) {
  if (el && el.textContent !== text) el.textContent = text;
}


/**
 * Index Candlestick Chart — TradingView Lightweight Charts Engine
 * ═══════════════════════════════════════════════════════════════
 * ZERO-FLICKER ARCHITECTURE:
 * • Chart instance created ONCE per symbol, reused across polls
 * • Incremental update() for the last bar, setData() only when new bars arrive
 * • Data fingerprint comparison — identical API responses are SKIPPED
 * • Scroll/zoom position preserved across poll cycles
 * • Clean destruction on symbol/interval change
 */
import { ApiClient } from '../api.js';

/* ─── Module State ─────────────────────────────────────────────────────────── */
let selectedSymbol   = 'NIFTY';
let selectedInterval = 5;
let chartPollTimer   = null;

/* Chart engine state */
let chartInstance     = null;
let candleSeries     = null;
let _dataFingerprint = '';
let _lastBarCount    = 0;
let _initialFitDone  = false;
let _resizeHandler   = null;
let _isFetching      = false;

/* ─── Time Parsing ─────────────────────────────────────────────────────────── */
function parseTimeStr(timeStr) {
  if (!timeStr) return 0;
  if (timeStr.includes('-')) {
    const d = new Date(timeStr.replace(' ', 'T'));
    if (isNaN(d.getTime())) return 0;
    return Math.floor(d.getTime() / 1000);
  }
  const now = new Date();
  const [h, m] = timeStr.split(':').map(Number);
  now.setHours(h, m, 0, 0);
  return Math.floor(now.getTime() / 1000);
}

/* ─── Dedup & Sort ─────────────────────────────────────────────────────────── */
function _dedup(arr) {
  const seen = new Set();
  const out = [];
  for (const item of arr) {
    if (!seen.has(item.time) && item.time > 0) {
      seen.add(item.time);
      out.push(item);
    }
  }
  return out.sort((a, b) => a.time - b.time);
}

/* ─── Clean Destroy ────────────────────────────────────────────────────────── */
function _destroyChart() {
  if (_resizeHandler) {
    window.removeEventListener('resize', _resizeHandler);
    _resizeHandler = null;
  }
  if (chartInstance) {
    try { chartInstance.remove(); } catch (_) {}
    chartInstance = null;
    candleSeries = null;
  }
  _dataFingerprint = '';
  _lastBarCount = 0;
  _initialFitDone = false;
}

/* ─── Entry Point ──────────────────────────────────────────────────────────── */
export async function renderIndexChart(container) {
  if (chartPollTimer) { clearInterval(chartPollTimer); chartPollTimer = null; }
  _destroyChart();

  const symBtns = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(sym => {
    const cls = sym === selectedSymbol ? 'active' : '';
    return `<button class="idx-sym-btn ${cls}" data-sym="${sym}" `
         + `style="padding:5px 12px;font-size:11px;font-weight:700;border:none;border-radius:4px;cursor:pointer;">`
         + `${sym}</button>`;
  }).join('');

  const intBtns = [1, 3, 5, 15].map(int => {
    const cls = int === selectedInterval ? 'active' : '';
    return `<button class="idx-int-btn ${cls}" data-int="${int}" `
         + `style="padding:5px 12px;font-size:11px;font-weight:700;border:none;border-radius:4px;cursor:pointer;">`
         + `${int}M</button>`;
  }).join('');

  container.innerHTML = `
    <div class="index-chart-container" style="padding:16px;">
      <div class="glass-panel" style="padding:14px;margin-bottom:16px;border:1px solid rgba(56,189,248,0.25);">
        <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;">
          <div style="display:flex;align-items:center;gap:6px;">
            <span style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;">Index:</span>
            <div style="display:flex;gap:4px;background:rgba(0,0,0,0.4);padding:3px;border-radius:6px;">
              ${symBtns}
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:6px;">
            <span style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;">Interval:</span>
            <div style="display:flex;gap:4px;background:rgba(0,0,0,0.4);padding:3px;border-radius:6px;">
              ${intBtns}
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;">
            <span style="font-size:11px;padding:4px 10px;border-radius:6px;background:rgba(16,185,129,0.2);color:#10b981;">LIVE CANDLES</span>
            <span class="status-pulse pulse-green" title="Auto-refreshing"></span>
          </div>
        </div>
      </div>
      <div class="glass-panel" style="padding:16px;margin-bottom:14px;">
        <div id="index-tv-chart" style="width:100%;height:500px;background:rgba(5,10,20,0.6);border-radius:8px;border:1px solid rgba(255,255,255,0.05);overflow:hidden;"></div>
      </div>
    </div>
  `;

  // Attach controls
  container.querySelectorAll('.idx-sym-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const sym = btn.getAttribute('data-sym');
      if (sym !== selectedSymbol) {
        selectedSymbol = sym;
        _destroyChart();
        container.querySelectorAll('.idx-sym-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        await loadAndRenderData();
      }
    });
  });

  container.querySelectorAll('.idx-int-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const int = parseInt(btn.getAttribute('data-int'), 10);
      if (int !== selectedInterval) {
        selectedInterval = int;
        _destroyChart();
        container.querySelectorAll('.idx-int-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        await loadAndRenderData();
      }
    });
  });

  await loadAndRenderData();

  chartPollTimer = setInterval(async () => {
    if (!document.body.contains(container)) {
      clearInterval(chartPollTimer); chartPollTimer = null;
      _destroyChart();
      return;
    }
    await loadAndRenderData();
  }, 5000);
}

/* ─── Data Fetch & Smart Update ────────────────────────────────────────────── */
async function loadAndRenderData() {
  if (_isFetching) return;
  _isFetching = true;
  try {
    const res = await ApiClient.fetchSmartOITrend(selectedSymbol, selectedInterval);
    if (!res || !res.trend || res.trend.length === 0) return;

    // Build fingerprint
    const last = res.trend[res.trend.length - 1];
    const fp = `${res.trend.length}|${last.time}|${last.close || last.spot}`;
    if (fp === _dataFingerprint) return; // identical data — skip entirely
    _dataFingerprint = fp;

    const data = [];
    for (const t of res.trend) {
      const time = parseTimeStr(t.time);
      const open  = parseFloat(t.open  || t.spot || 0);
      const high  = parseFloat(t.high  || t.spot || 0);
      const low   = parseFloat(t.low   || t.spot || 0);
      const close = parseFloat(t.close || t.spot || 0);
      if (time && open) data.push({ time, open, high, low, close });
    }
    const uniqueData = _dedup(data);
    if (uniqueData.length === 0) return;

    // Create chart if needed
    if (!chartInstance) {
      const mount = document.getElementById('index-tv-chart');
      if (!mount) return;

      chartInstance = LightweightCharts.createChart(mount, {
        width: mount.clientWidth,
        height: mount.clientHeight,
        layout: {
          background: { type: 'solid', color: 'transparent' },
          textColor: '#94a3b8',
          fontSize: 11,
          fontFamily: "'JetBrains Mono', 'SF Mono', monospace",
        },
        grid: {
          vertLines: { color: 'rgba(255, 255, 255, 0.04)' },
          horzLines: { color: 'rgba(255, 255, 255, 0.04)' },
        },
        timeScale: {
          timeVisible: true,
          secondsVisible: false,
          borderColor: 'rgba(255, 255, 255, 0.06)',
          rightOffset: 5,
          barSpacing: 8,
          minBarSpacing: 3,
        },
        rightPriceScale: {
          borderColor: 'rgba(255, 255, 255, 0.06)',
          scaleMargins: { top: 0.1, bottom: 0.08 },
        },
        crosshair: {
          mode: LightweightCharts.CrosshairMode.Normal,
          vertLine: { color: 'rgba(56, 189, 248, 0.3)', width: 1, style: 2, labelBackgroundColor: '#1e293b' },
          horzLine: { color: 'rgba(56, 189, 248, 0.3)', width: 1, style: 2, labelBackgroundColor: '#1e293b' },
        },
        handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
        handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
      });

      candleSeries = chartInstance.addCandlestickSeries({
        upColor: '#10b981',
        downColor: '#ef4444',
        borderDownColor: '#ef4444',
        borderUpColor: '#10b981',
        wickDownColor: '#b91c1c',
        wickUpColor: '#059669',
      });

      _resizeHandler = () => {
        const el = document.getElementById('index-tv-chart');
        if (chartInstance && el) chartInstance.applyOptions({ width: el.clientWidth });
      };
      window.addEventListener('resize', _resizeHandler);
    }

    // Smart update
    const newCount = uniqueData.length;
    if (newCount !== _lastBarCount || _lastBarCount === 0) {
      candleSeries.setData(uniqueData);
      if (!_initialFitDone) {
        chartInstance.timeScale().fitContent();
        _initialFitDone = true;
      }
      _lastBarCount = newCount;
    } else {
      candleSeries.update(uniqueData[uniqueData.length - 1]);
    }

  } catch (err) {
    console.warn('Index chart poll error:', err);
  } finally {
    _isFetching = false;
  }
}

/**
 * Call vs Put Open Interest Visualizations Component
 * Displays Simultaneous Dual Views:
 * - Default: NIFTY & BANKNIFTY side-by-side
 * - Secondary: FINNIFTY & MIDCPNIFTY side-by-side
 * Features:
 * - Intraday OI Timeline of ATM ± 20 strikes for smooth institutional accumulation/unwinding curves
 * - Strike OI Bar Chart (ATM ± 15 strikes default, selectable ±10, ±15, ±20)
 * - Composite StockMojo-style View: Total OI + OI Change breakdown with hatched increase & hollow decrease
 * - Floating Spot Price & Max Pain pin markers
 * - Fixed Full-Day Intraday Time Scale (09:15 AM to 15:40 PM IST)
 * - Responsive Mobile & Desktop Layout with Interactive HUD Scrubbing
 */
import { store } from '../state.js';

// Fixed Market Session Constants (IST)
const MARKET_START_MIN = 9 * 60 + 15; // 09:15 = 555 min
const MARKET_END_MIN = 15 * 60 + 40;  // 15:40 = 940 min
const TOTAL_SESSION_MIN = MARKET_END_MIN - MARKET_START_MIN; // 385 minutes

const FIXED_TIME_TICKS = [
  { time: "09:15", label: "09:15" },
  { time: "10:00", label: "10:00" },
  { time: "11:00", label: "11:00" },
  { time: "12:00", label: "12:00" },
  { time: "13:00", label: "13:00" },
  { time: "14:00", label: "14:00" },
  { time: "15:00", label: "15:00" },
  { time: "15:40", label: "15:40" }
];

function timeToMinutes(timeStr) {
  if (!timeStr || typeof timeStr !== 'string') return null;
  const parts = timeStr.split(':');
  if (parts.length < 2) return null;
  const h = parseInt(parts[0], 10);
  const m = parseInt(parts[1], 10);
  if (isNaN(h) || isNaN(m)) return null;
  return h * 60 + m;
}

let hasInitialStrikeAligned1 = false;
let hasInitialStrikeAligned2 = false;
let lastOISymbol1 = null;
let lastOISymbol2 = null;

export function renderOICharts(container, onMode1Change, onMode2Change, onStrike1Change, onStrike2Change) {
  const state = store.getState();
  const s1 = state.symbol1;
  const s2 = state.symbol2;
  const d1 = state.oiData1 || {};
  const d2 = state.oiData2 || {};
  const m1 = state.chartMode1 || 'total';
  const m2 = state.chartMode2 || 'total';
  const sm1 = state.strikeChartMode1 || 'composite';
  const sm2 = state.strikeChartMode2 || 'composite';
  const sr1 = state.strikeRange1 || 15;
  const sr2 = state.strikeRange2 || 15;

  if (lastOISymbol1 !== s1) {
    lastOISymbol1 = s1;
    hasInitialStrikeAligned1 = false;
  }
  if (lastOISymbol2 !== s2) {
    lastOISymbol2 = s2;
    hasInitialStrikeAligned2 = false;
  }

  const prevScroll1 = container.querySelector('#strike-chart-container-1')?.scrollLeft;
  const prevScroll2 = container.querySelector('#strike-chart-container-2')?.scrollLeft;

  container.innerHTML = `
    <div class="dual-symbol-grid">
      <!-- COLUMN 1: SYMBOL 1 (NIFTY by default) -->
      <div class="symbol-column">
        ${renderSymbolOIBlock(s1, d1, m1, sm1, sr1, 1)}
      </div>

      <!-- COLUMN 2: SYMBOL 2 (BANKNIFTY by default) -->
      <div class="symbol-column">
        ${renderSymbolOIBlock(s2, d2, m2, sm2, sr2, 2)}
      </div>
    </div>
  `;

  // Control listeners for Column 1
  container.querySelectorAll('[data-mode1]').forEach(btn => {
    btn.addEventListener('click', () => {
      const mode = btn.getAttribute('data-mode1');
      if (onMode1Change) onMode1Change(mode);
    });
  });

  container.querySelectorAll('[data-smode1]').forEach(btn => {
    btn.addEventListener('click', () => {
      const smode = btn.getAttribute('data-smode1');
      store.setState({ strikeChartMode1: smode });
    });
  });

  container.querySelectorAll('[data-srange1]').forEach(btn => {
    btn.addEventListener('click', () => {
      const range = parseInt(btn.getAttribute('data-srange1'), 10);
      store.setState({ strikeRange1: range });
    });
  });

  // Control listeners for Column 2
  container.querySelectorAll('[data-mode2]').forEach(btn => {
    btn.addEventListener('click', () => {
      const mode = btn.getAttribute('data-mode2');
      if (onMode2Change) onMode2Change(mode);
    });
  });

  container.querySelectorAll('[data-smode2]').forEach(btn => {
    btn.addEventListener('click', () => {
      const smode = btn.getAttribute('data-smode2');
      store.setState({ strikeChartMode2: smode });
    });
  });

  container.querySelectorAll('[data-srange2]').forEach(btn => {
    btn.addEventListener('click', () => {
      const range = parseInt(btn.getAttribute('data-srange2'), 10);
      store.setState({ strikeRange2: range });
    });
  });

  // Attach interactive crosshair & tooltip handlers for timelines
  attachChartInteractivity(container, 1, d1.timeline || []);
  attachChartInteractivity(container, 2, d2.timeline || []);

  // Attach interactive tooltip handlers for strike bars
  attachStrikeInteractivity(container, 1, prevScroll1);
  attachStrikeInteractivity(container, 2, prevScroll2);
}

function renderSymbolOIBlock(symbol, data, chartMode, strikeMode, strikeRange, colIndex) {
  const timeline = data.timeline || [];
  const strikes = data.strike_comparison || [];
  const walls = data.walls || {};
  const pressure = data.pressure || {};
  const spot = data.spot_price || 0;
  const atm = data.atm_strike || 0;
  const maxPain = data.max_pain || atm;
  const pcr = data.pcr || 1.0;

  const toLakhs = (num) => {
    if (!num) return '0 L';
    if (Math.abs(num) >= 10000000) return (num / 10000000).toFixed(2) + ' Cr';
    return (num / 100000).toFixed(1) + ' L';
  };

  return `
    <!-- Column Title & Live Spot -->
    <div class="symbol-col-header">
      <div class="symbol-col-title">
        <span>⚡</span>
        <span>${symbol}</span>
        <span class="logo-badge" style="color: #10b981;">● ${data.source || 'FYERS_LIVE'}</span>
      </div>
      <div class="symbol-col-spot">
        SPOT: ${spot ? spot.toLocaleString('en-IN', { minimumFractionDigits: 1 }) : '--'}
      </div>
    </div>

    <!-- 4 KPI Telemetry Strip (Responsive Grid) -->
    <div class="oi-metric-cards">
      <div class="oi-stat-card">
        <span class="oi-stat-label">PUT / CALL RATIO (PCR)</span>
        <div class="oi-stat-val ${pcr >= 1.1 ? 'text-bull' : pcr <= 0.85 ? 'text-bear' : 'text-orange'}">
          ${pcr.toFixed(2)}
        </div>
        <span class="oi-stat-sub">
          ${pcr >= 1.1 ? '● BULLISH BIAS' : pcr <= 0.85 ? '● BEARISH BIAS' : '● BALANCED RANGE'}
        </span>
      </div>

      <div class="oi-stat-card">
        <span class="oi-stat-label">WRITER PRESSURE</span>
        <div class="oi-stat-val" style="color: ${pressure.dominant_side === 'PUT_SUPPORT' ? '#10b981' : '#ef4444'}; font-size: 16px;">
          ${pressure.put_writer_pressure_pct || 50}% PE : ${pressure.call_writer_pressure_pct || 50}% CE
        </div>
        <span class="oi-stat-sub">
          ${pressure.dominant_side === 'PUT_SUPPORT' ? 'Put Support Floor' : 'Call Resistance'}
        </span>
      </div>

      <div class="oi-stat-card">
        <span class="oi-stat-label">PUT SUPPORT WALL</span>
        <div class="oi-stat-val text-bull">
          ${walls.support_strike || '--'} PE
        </div>
        <span class="oi-stat-sub">
          Strength: ${toLakhs(walls.support_oi)} Contracts
        </span>
      </div>

      <div class="oi-stat-card">
        <span class="oi-stat-label">CALL RESISTANCE WALL</span>
        <div class="oi-stat-val text-bear">
          ${walls.resistance_strike || '--'} CE
        </div>
        <span class="oi-stat-sub">
          Strength: ${toLakhs(walls.resistance_oi)} Contracts
        </span>
      </div>
    </div>

    <!-- CHART 1: INTRADAY TIMELINE GRAPH (ATM ± 20 STRIKES, FIXED 09:15 - 15:40) -->
    <div class="glass-panel">
      <div class="panel-header" style="flex-wrap: wrap; gap: 8px;">
        <div class="panel-title" style="font-size: 11.5px; display: flex; align-items: center; gap: 6px;">
          <span>📈</span>
          <span>${symbol} INTRADAY OI TIMELINE (ATM ± 20 STRIKES)</span>
        </div>

        <div class="chart-controls">
          <button class="chart-mode-btn ${chartMode === 'total' ? 'active' : ''}" data-mode${colIndex}="total">TOTAL</button>
          <button class="chart-mode-btn ${chartMode === 'change' ? 'active' : ''}" data-mode${colIndex}="change">CHANGE</button>
          <button class="chart-mode-btn ${chartMode === 'diff' ? 'active' : ''}" data-mode${colIndex}="diff">NET DIFF</button>
        </div>
      </div>

      <!-- HUD Telemetry Hover/Touch Tooltip Container -->
      <div id="chart-hud-${colIndex}" class="chart-hud-badge" style="display: none;"></div>

      <div class="svg-chart-container" id="chart-container-${colIndex}" style="height: 230px; position: relative;">
        ${renderTimelineSVG(timeline, chartMode, colIndex)}
      </div>

      <div class="chart-legend">
        ${chartMode !== 'diff' ? `
          <div class="legend-item">
            <span class="legend-dot" style="background: #10b981;"></span>
            <span>PUT OI (Bulls / Support)</span>
          </div>
          <div class="legend-item">
            <span class="legend-dot" style="background: #ef4444;"></span>
            <span>CALL OI (Bears / Resistance)</span>
          </div>
        ` : `
          <div class="legend-item">
            <span class="legend-dot" style="background: #38bdf8;"></span>
            <span>NET DIFF (CE - PE)</span>
          </div>
        `}
        <div class="legend-item" style="margin-left: auto;">
          <span class="legend-dot" style="background: #f59e0b; border-radius: 50%;"></span>
          <span>SPOT PRICE (Secondary Axis)</span>
        </div>
      </div>
    </div>

    <!-- CHART 2: STRIKE-WISE COMPARATIVE BAR CHART (ATM ± 15 STRIKES COMPOSITE) -->
    <div class="glass-panel">
      <div class="panel-header" style="flex-wrap: wrap; gap: 8px;">
        <div class="panel-title" style="font-size: 11.5px; display: flex; align-items: center; gap: 6px;">
          <span>📊</span>
          <span>${symbol} STRIKE OI (ATM ± ${strikeRange} STRIKES)</span>
        </div>

        <div class="chart-controls" style="display: flex; gap: 6px; flex-wrap: wrap; align-items: center;">
          <!-- View Modes -->
          <div style="display: flex; gap: 3px;">
            <button class="chart-mode-btn ${strikeMode === 'composite' ? 'active' : ''}" data-smode${colIndex}="composite" title="Change stacked on Total OI">Change + Total</button>
            <button class="chart-mode-btn ${strikeMode === 'change' ? 'active' : ''}" data-smode${colIndex}="change">OI Change</button>
            <button class="chart-mode-btn ${strikeMode === 'total' ? 'active' : ''}" data-smode${colIndex}="total">Total OI</button>
          </div>

          <!-- Range Selector Buttons -->
          <div style="display: flex; gap: 3px; margin-left: 6px; border-left: 1px solid rgba(255,255,255,0.12); padding-left: 6px;">
            <button class="chart-mode-btn ${strikeRange === 10 ? 'active' : ''}" data-srange${colIndex}="10" title="ATM ± 10 strikes">±10</button>
            <button class="chart-mode-btn ${strikeRange === 15 ? 'active' : ''}" data-srange${colIndex}="15" title="ATM ± 15 strikes">±15</button>
            <button class="chart-mode-btn ${strikeRange === 20 ? 'active' : ''}" data-srange${colIndex}="20" title="ATM ± 20 strikes">±20</button>
          </div>
        </div>
      </div>

      <!-- Strike Hover Telemetry HUD -->
      <div id="strike-hud-${colIndex}" class="chart-hud-badge" style="display: none; margin-bottom: 6px;"></div>

      <div class="strike-bar-chart" id="strike-chart-container-${colIndex}">
        ${renderStrikeBarChart(strikes, atm, spot, maxPain, strikeMode, strikeRange, colIndex)}
      </div>

      <div class="chart-legend" style="flex-wrap: wrap; gap: 10px 14px; font-size: 10px;">
        <div class="legend-item">
          <span class="legend-pattern-box legend-ce-solid"></span>
          <span>Call OI</span>
        </div>
        <div class="legend-item">
          <span class="legend-pattern-box legend-ce-increase"></span>
          <span>Call OI Increase</span>
        </div>
        <div class="legend-item">
          <span class="legend-pattern-box legend-ce-decrease"></span>
          <span>Call OI Decrease</span>
        </div>
        <div class="legend-item">
          <span class="legend-pattern-box legend-pe-solid"></span>
          <span>Put OI</span>
        </div>
        <div class="legend-item">
          <span class="legend-pattern-box legend-pe-increase"></span>
          <span>Put OI Increase</span>
        </div>
        <div class="legend-item">
          <span class="legend-pattern-box legend-pe-decrease"></span>
          <span>Put OI Decrease</span>
        </div>
        <div class="legend-item" style="margin-left: auto;">
          <span class="legend-dot" style="background: rgba(245, 158, 11, 0.4); border: 1px solid #f59e0b;"></span>
          <span>ATM: ${atm}</span>
        </div>
        <div class="legend-item">
          <span class="legend-dot" style="background: #fbbf24;"></span>
          <span>Max Pain: ${maxPain || '--'}</span>
        </div>
        <div class="legend-item">
          <span class="legend-dot" style="background: #38bdf8;"></span>
          <span>Spot: ${spot ? spot.toFixed(1) : '--'}</span>
        </div>
      </div>
    </div>
  `;
}

function filterTodaySessionPoints(points) {
  if (!points || !points.length) return [];
  const latestDate = points.reduce((acc, p) => {
    const d = (p.timestamp || '').slice(0, 10);
    return d > acc ? d : acc;
  }, '');
  if (!latestDate) return [];

  return points.filter(p => {
    const d = (p.timestamp || '').slice(0, 10);
    if (d !== latestDate) return false;
    const m = timeToMinutes(p.time);
    return m !== null && m >= MARKET_START_MIN && m <= MARKET_END_MIN + 5;
  });
}

function renderTimelineSVG(points, mode, colIndex) {
  const activePts = filterTodaySessionPoints(points);
  if (activePts.length === 0) {
    return `<div style="height: 100%; display: flex; align-items: center; justify-content: center; color: var(--text-muted); font-family: var(--font-mono); font-size: 11px;">Awaiting Intraday Snapshots (09:15 - 15:40 IST)...</div>`;
  }

  const width = 640;
  const height = 210;
  const paddingLeft = 52;
  const paddingRight = 52;
  const paddingTop = 22;
  const paddingBottom = 32;

  const chartW = width - paddingLeft - paddingRight;
  const chartH = height - paddingTop - paddingBottom;

  let val1 = [];
  let val2 = [];
  const spots = activePts.map(p => p.spot || 0);

  if (mode === 'total') {
    val1 = activePts.map(p => p.ce_oi || 0);
    val2 = activePts.map(p => p.pe_oi || 0);
  } else if (mode === 'change') {
    val1 = activePts.map(p => p.ce_oi_chg || 0);
    val2 = activePts.map(p => p.pe_oi_chg || 0);
  } else {
    val1 = activePts.map(p => (p.ce_oi || 0) - (p.pe_oi || 0));
  }

  const allOI = mode === 'diff' ? val1 : [...val1, ...val2];
  let minOI = Math.min(...allOI);
  let maxOI = Math.max(...allOI);
  if (minOI === maxOI) { minOI -= 100; maxOI += 100; }
  const oiRange = maxOI - minOI || 1;

  let minSpot = Math.min(...spots);
  let maxSpot = Math.max(...spots);
  if (minSpot === maxSpot) { minSpot -= 50; maxSpot += 50; }
  const spotRange = maxSpot - minSpot || 1;

  // STRICT FIXED TIME MAPPING: 09:15 (0%) -> 15:40 (100%)
  const getXByTimeStr = (tStr) => {
    const m = timeToMinutes(tStr);
    if (m === null) return paddingLeft;
    const clamped = Math.max(MARKET_START_MIN, Math.min(MARKET_END_MIN, m));
    const frac = (clamped - MARKET_START_MIN) / TOTAL_SESSION_MIN;
    return paddingLeft + frac * chartW;
  };

  const getY_OI = (val) => paddingTop + chartH - ((val - minOI) / oiRange) * chartH;
  const getY_Spot = (val) => paddingTop + chartH - ((val - minSpot) / spotRange) * chartH;

  // Build SVG path strings using exact clock time coordinates
  const spotPath = activePts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${getXByTimeStr(p.time).toFixed(1)} ${getY_Spot(p.spot).toFixed(1)}`).join(' ');
  const val1Path = activePts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${getXByTimeStr(p.time).toFixed(1)} ${getY_OI(val1[i]).toFixed(1)}`).join(' ');
  const val2Path = mode !== 'diff' ? activePts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${getXByTimeStr(p.time).toFixed(1)} ${getY_OI(val2[i]).toFixed(1)}`).join(' ') : '';

  const fmtLakh = (n) => {
    if (Math.abs(n) >= 10000000) return (n / 10000000).toFixed(2) + 'Cr';
    return (n / 100000).toFixed(1) + 'L';
  };

  // Current Live Marker position
  const latestPt = activePts[activePts.length - 1];
  const latestX = latestPt ? getXByTimeStr(latestPt.time) : null;
  const latestSpotY = latestPt ? getY_Spot(latestPt.spot) : null;
  const latestV1Y = latestPt ? getY_OI(val1[val1.length - 1]) : null;
  const latestV2Y = latestPt && mode !== 'diff' ? getY_OI(val2[val2.length - 1]) : null;

  return `
    <svg viewBox="0 0 ${width} ${height}" class="terminal-chart-svg" style="width: 100%; height: 100%; overflow: visible;" data-chart-col="${colIndex}">
      <defs>
        <filter id="glow-${colIndex}" x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="1.2" result="blur" />
          <feMerge>
            <feMergeNode in="blur"/>
            <feMergeNode in="SourceGraphic"/>
          </feMerge>
        </filter>
      </defs>

      <!-- Horizontal OI & Spot Gridlines -->
      ${[0, 0.33, 0.66, 1.0].map(frac => {
        const y = paddingTop + frac * chartH;
        const oiVal = maxOI - frac * oiRange;
        const sVal = maxSpot - frac * spotRange;
        return `
          <line x1="${paddingLeft}" y1="${y}" x2="${width - paddingRight}" y2="${y}" stroke="rgba(255,255,255,0.06)" stroke-dasharray="2,2" />
          <text x="${paddingLeft - 6}" y="${y + 3}" fill="#64748b" font-size="9" font-family="JetBrains Mono" text-anchor="end">${fmtLakh(oiVal)}</text>
          <text x="${width - paddingRight + 6}" y="${y + 3}" fill="#f59e0b" font-size="9" font-family="JetBrains Mono" text-anchor="start">${sVal.toFixed(0)}</text>
        `;
      }).join('')}

      <!-- FIXED FULL-DAY VERTICAL TIME GRIDLINES & LABELS (09:15 to 15:40) -->
      ${FIXED_TIME_TICKS.map(tick => {
        const x = getXByTimeStr(tick.time);
        const anchor = tick.time === "09:15" ? "start" : tick.time === "15:40" ? "end" : "middle";
        return `
          <line x1="${x}" y1="${paddingTop}" x2="${x}" y2="${height - paddingBottom}" stroke="rgba(255,255,255,0.05)" stroke-dasharray="2,2" />
          <text x="${x}" y="${height - 10}" fill="#64748b" font-size="9" font-family="JetBrains Mono" text-anchor="${anchor}">
            ${tick.label}
          </text>
        `;
      }).join('')}

      <!-- Spot Price Line (Gold Dashed) -->
      <path d="${spotPath}" fill="none" stroke="#f59e0b" stroke-width="1.8" stroke-dasharray="3,3" opacity="0.85" />

      <!-- Call & Put / Diff OI Lines -->
      ${mode !== 'diff' ? `
        <path d="${val2Path}" fill="none" stroke="#10b981" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" filter="url(#glow-${colIndex})" />
        <path d="${val1Path}" fill="none" stroke="#ef4444" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" filter="url(#glow-${colIndex})" />
      ` : `
        <path d="${val1Path}" fill="none" stroke="#38bdf8" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" filter="url(#glow-${colIndex})" />
      `}

      <!-- LIVE / NOW Vertical Marker & Beacon -->
      ${latestPt && latestX ? `
        <line x1="${latestX}" y1="${paddingTop}" x2="${latestX}" y2="${height - paddingBottom}" stroke="#38bdf8" stroke-width="1.2" stroke-dasharray="3,3" opacity="0.85" />
        <rect x="${latestX - 22}" y="${paddingTop - 16}" width="44" height="14" rx="3" fill="rgba(14, 165, 233, 0.25)" stroke="#38bdf8" stroke-width="0.8"/>
        <text x="${latestX}" y="${paddingTop - 6}" fill="#38bdf8" font-size="8.5" font-family="JetBrains Mono" font-weight="700" text-anchor="middle">
          ${latestPt.time || ''}
        </text>

        <!-- Pulsing Dots at Line Heads -->
        <circle cx="${latestX}" cy="${latestSpotY}" r="3.5" fill="#f59e0b" stroke="#0f172a" stroke-width="1.5" />
        ${mode !== 'diff' ? `
          <circle cx="${latestX}" cy="${latestV2Y}" r="3.5" fill="#10b981" stroke="#0f172a" stroke-width="1.5" />
          <circle cx="${latestX}" cy="${latestV1Y}" r="3.5" fill="#ef4444" stroke="#0f172a" stroke-width="1.5" />
        ` : `
          <circle cx="${latestX}" cy="${latestV1Y}" r="3.5" fill="#38bdf8" stroke="#0f172a" stroke-width="1.5" />
        `}
      ` : ''}

      <!-- Interactive Crosshair -->
      <g id="crosshair-group-${colIndex}" style="display: none;">
        <line id="crosshair-v-${colIndex}" x1="0" y1="${paddingTop}" x2="0" y2="${height - paddingBottom}" stroke="#ffffff" stroke-width="1" stroke-dasharray="2,2" opacity="0.6"/>
        <circle id="crosshair-dot-${colIndex}" cx="0" cy="0" r="4" fill="#38bdf8" stroke="#fff" stroke-width="1.5"/>
      </g>

      <!-- Transparent Touch/Mouse Overlay for Scrubbing -->
      <rect 
        x="${paddingLeft}" 
        y="${paddingTop}" 
        width="${chartW}" 
        height="${chartH}" 
        fill="transparent" 
        style="cursor: crosshair; touch-action: none;" 
        id="chart-overlay-${colIndex}"
      />
    </svg>
  `;
}

function renderStrikeBarChart(strikes, atm, spot, maxPain, mode = 'composite', strikeRange = 15, colIndex = 1) {
  if (!strikes || strikes.length === 0) {
    return `<div style="padding: 16px; text-align: center; color: var(--text-muted); font-family: var(--font-mono); font-size: 11px;">Awaiting strike option data...</div>`;
  }

  // Slice visible strikes around ATM based on strikeRange (10, 15, or 20)
  const atmIdx = strikes.findIndex(s => s.strike === atm);
  let visibleStrikes = strikes;
  if (atmIdx !== -1) {
    const start = Math.max(0, atmIdx - strikeRange);
    const end = Math.min(strikes.length, atmIdx + strikeRange + 1);
    visibleStrikes = strikes.slice(start, end);
  } else {
    visibleStrikes = strikes.slice(0, Math.min(strikes.length, strikeRange * 2 + 1));
  }

  if (!visibleStrikes.length) return '';

  // Identify strikes closest to Spot and Max Pain for floating markers
  let closestSpotStrike = visibleStrikes[0].strike;
  let minSpotDiff = Math.abs(closestSpotStrike - spot);
  let closestMaxPainStrike = maxPain || atm;

  visibleStrikes.forEach(s => {
    const sDiff = Math.abs(s.strike - spot);
    if (sDiff < minSpotDiff) {
      minSpotDiff = sDiff;
      closestSpotStrike = s.strike;
    }
  });

  // Compute scale ceiling across visible strikes
  let maxVal = 1;
  visibleStrikes.forEach(s => {
    const cTot = Math.max(0, s.ce_oi || 0);
    const pTot = Math.max(0, s.pe_oi || 0);
    const cChg = s.ce_oi_chg || 0;
    const pChg = s.pe_oi_chg || 0;

    if (mode === 'total') {
      if (cTot > maxVal) maxVal = cTot;
      if (pTot > maxVal) maxVal = pTot;
    } else if (mode === 'change') {
      if (Math.abs(cChg) > maxVal) maxVal = Math.abs(cChg);
      if (Math.abs(pChg) > maxVal) maxVal = Math.abs(pChg);
    } else {
      // Composite (Change + Total)
      const cPeak = cChg < 0 ? cTot + Math.abs(cChg) : cTot;
      const pPeak = pChg < 0 ? pTot + Math.abs(pChg) : pTot;
      if (cPeak > maxVal) maxVal = cPeak;
      if (pPeak > maxVal) maxVal = pPeak;
    }
  });

  const toLakhs = (n) => {
    if (n === undefined || n === null) return '0 L';
    const sign = n < 0 ? '-' : '+';
    const abs = Math.abs(n);
    if (abs >= 10000000) return sign + (abs / 10000000).toFixed(2) + ' Cr';
    return sign + (abs / 100000).toFixed(1) + ' L';
  };

  const toLakhsRaw = (n) => {
    if (!n) return '0 L';
    if (n >= 10000000) return (n / 10000000).toFixed(2) + ' Cr';
    return (n / 100000).toFixed(1) + ' L';
  };

  return `
    <div class="strike-bars-row">
      ${visibleStrikes.map(s => {
        const isATM = s.strike === atm;
        const isSpot = s.strike === closestSpotStrike;
        const isMaxPain = s.strike === closestMaxPainStrike && Math.abs(s.strike - closestSpotStrike) > 0;

        const cTot = Math.max(0, s.ce_oi || 0);
        const pTot = Math.max(0, s.pe_oi || 0);
        const cChg = s.ce_oi_chg || 0;
        const pChg = s.pe_oi_chg || 0;

        let cBaseHeight = 0, cIncHeight = 0, cDecHeight = 0;
        let pBaseHeight = 0, pIncHeight = 0, pDecHeight = 0;

        if (mode === 'total') {
          cBaseHeight = Math.max(3, (cTot / maxVal) * 100);
          pBaseHeight = Math.max(3, (pTot / maxVal) * 100);
        } else if (mode === 'change') {
          if (cChg >= 0) {
            cIncHeight = Math.max(3, (cChg / maxVal) * 100);
          } else {
            cDecHeight = Math.max(3, (Math.abs(cChg) / maxVal) * 100);
          }
          if (pChg >= 0) {
            pIncHeight = Math.max(3, (pChg / maxVal) * 100);
          } else {
            pDecHeight = Math.max(3, (Math.abs(pChg) / maxVal) * 100);
          }
        } else {
          // Composite (Change + Total)
          if (cChg >= 0) {
            const baseVal = Math.max(0, cTot - cChg);
            cBaseHeight = (baseVal / maxVal) * 100;
            cIncHeight = Math.max(2, (cChg / maxVal) * 100);
          } else {
            cBaseHeight = Math.max(2, (cTot / maxVal) * 100);
            cDecHeight = Math.max(2, (Math.abs(cChg) / maxVal) * 100);
          }

          if (pChg >= 0) {
            const baseVal = Math.max(0, pTot - pChg);
            pBaseHeight = (baseVal / maxVal) * 100;
            pIncHeight = Math.max(2, (pChg / maxVal) * 100);
          } else {
            pBaseHeight = Math.max(2, (pTot / maxVal) * 100);
            pDecHeight = Math.max(2, (Math.abs(pChg) / maxVal) * 100);
          }
        }

        return `
          <div 
            class="strike-col ${isATM ? 'strike-col-atm' : ''}" 
            data-col-index="${colIndex}"
            data-strike="${s.strike}"
            data-ce-tot="${cTot}"
            data-ce-chg="${cChg}"
            data-pe-tot="${pTot}"
            data-pe-chg="${pChg}"
          >
            <!-- Floating Spot Marker -->
            ${isSpot ? `
              <div class="strike-floating-marker marker-spot">
                Spot: ${spot.toFixed(1)}
              </div>
              <div class="marker-pin-line pin-spot"></div>
            ` : ''}

            <!-- Floating Max Pain Marker -->
            ${isMaxPain ? `
              <div class="strike-floating-marker marker-maxpain">
                Max Pain: ${closestMaxPainStrike}
              </div>
              <div class="marker-pin-line pin-maxpain"></div>
            ` : ''}

            <div class="strike-bars-pair">
              <!-- CALL BAR (Green) -->
              <div class="strike-bar-composite" title="Call OI ${s.strike}: ${toLakhsRaw(cTot)} (${toLakhs(cChg)})">
                ${cDecHeight > 0 ? `<div class="strike-bar-segment bar-ce-decrease" style="height: ${cDecHeight}%;"></div>` : ''}
                ${cIncHeight > 0 ? `<div class="strike-bar-segment bar-ce-increase" style="height: ${cIncHeight}%;"></div>` : ''}
                ${cBaseHeight > 0 ? `<div class="strike-bar-segment bar-ce-solid" style="height: ${cBaseHeight}%;"></div>` : ''}
              </div>

              <!-- PUT BAR (Red) -->
              <div class="strike-bar-composite" title="Put OI ${s.strike}: ${toLakhsRaw(pTot)} (${toLakhs(pChg)})">
                ${pDecHeight > 0 ? `<div class="strike-bar-segment bar-pe-decrease" style="height: ${pDecHeight}%;"></div>` : ''}
                ${pIncHeight > 0 ? `<div class="strike-bar-segment bar-pe-increase" style="height: ${pIncHeight}%;"></div>` : ''}
                ${pBaseHeight > 0 ? `<div class="strike-bar-segment bar-pe-solid" style="height: ${pBaseHeight}%;"></div>` : ''}
              </div>
            </div>

            <!-- Strike Label Tag -->
            <div class="strike-label-tag ${isATM ? 'atm-tag' : ''}">
              ${s.strike}
            </div>
          </div>
        `;
      }).join('')}
    </div>
  `;
}

/**
 * Attaches touch/mouse scrubbing for the intraday timeline
 */
function attachChartInteractivity(container, colIndex, timeline) {
  const overlay = container.querySelector(`#chart-overlay-${colIndex}`);
  const hud = container.querySelector(`#chart-hud-${colIndex}`);
  const crosshairGroup = container.querySelector(`#crosshair-group-${colIndex}`);
  const crosshairV = container.querySelector(`#crosshair-v-${colIndex}`);
  const crosshairDot = container.querySelector(`#crosshair-dot-${colIndex}`);

  const activeTimeline = filterTodaySessionPoints(timeline);
  if (!overlay || !hud || !activeTimeline || activeTimeline.length === 0) return;

  const width = 640;
  const paddingLeft = 52;
  const paddingRight = 52;
  const chartW = width - paddingLeft - paddingRight;

  const handlePointer = (clientX, clientY) => {
    const rect = overlay.getBoundingClientRect();
    const relX = clientX - rect.left;
    const frac = Math.max(0, Math.min(1, relX / rect.width));

    const targetMin = MARKET_START_MIN + frac * TOTAL_SESSION_MIN;

    let closestPt = null;
    let minDist = Infinity;

    for (const pt of activeTimeline) {
      const m = timeToMinutes(pt.time);
      if (m !== null) {
        const dist = Math.abs(m - targetMin);
        if (dist < minDist) {
          minDist = dist;
          closestPt = pt;
        }
      }
    }

    if (!closestPt) return;

    const ptMin = timeToMinutes(closestPt.time) || targetMin;
    const clampedMin = Math.max(MARKET_START_MIN, Math.min(MARKET_END_MIN, ptMin));
    const svgPtX = paddingLeft + ((clampedMin - MARKET_START_MIN) / TOTAL_SESSION_MIN) * chartW;

    if (crosshairGroup && crosshairV) {
      crosshairGroup.style.display = 'inline';
      crosshairV.setAttribute('x1', svgPtX);
      crosshairV.setAttribute('x2', svgPtX);
      if (crosshairDot) {
        crosshairDot.setAttribute('cx', svgPtX);
        crosshairDot.setAttribute('cy', 80);
      }
    }

    const toLakhs = (n) => {
      if (Math.abs(n) >= 10000000) return (n / 10000000).toFixed(2) + 'Cr';
      return (n / 100000).toFixed(1) + 'L';
    };
    const diff = (closestPt.ce_oi || 0) - (closestPt.pe_oi || 0);

    hud.style.display = 'flex';
    hud.innerHTML = `
      <span style="color: #38bdf8; font-weight: 700;">🕒 ${closestPt.time || '--:--'}</span>
      <span>SPOT: <b style="color: #f59e0b;">${closestPt.spot ? closestPt.spot.toFixed(1) : '--'}</b></span>
      <span>PE OI: <b style="color: #ef4444;">${toLakhs(closestPt.pe_oi)}</b></span>
      <span>CE OI: <b style="color: #10b981;">${toLakhs(closestPt.ce_oi)}</b></span>
      <span>DIFF: <b style="color: ${diff <= 0 ? '#ef4444' : '#10b981'};">${toLakhs(diff)}</b></span>
      <span>PCR: <b style="color: #38bdf8;">${closestPt.pcr ? closestPt.pcr.toFixed(2) : '--'}</b></span>
    `;
  };

  const hideHUD = () => {
    if (hud) hud.style.display = 'none';
    if (crosshairGroup) crosshairGroup.style.display = 'none';
  };

  overlay.addEventListener('mousemove', (e) => handlePointer(e.clientX, e.clientY));
  overlay.addEventListener('mouseleave', hideHUD);

  overlay.addEventListener('touchstart', (e) => {
    if (e.touches && e.touches[0]) {
      handlePointer(e.touches[0].clientX, e.touches[0].clientY);
    }
  }, { passive: true });

  overlay.addEventListener('touchmove', (e) => {
    if (e.touches && e.touches[0]) {
      handlePointer(e.touches[0].clientX, e.touches[0].clientY);
    }
  }, { passive: true });

  overlay.addEventListener('touchend', hideHUD);
}

/**
 * Attaches interactive tooltip hover/scrub for strike bars
 */
function attachStrikeInteractivity(container, colIndex, prevScroll) {
  const chartContainer = container.querySelector(`#strike-chart-container-${colIndex}`);
  const hud = container.querySelector(`#strike-hud-${colIndex}`);
  if (!chartContainer || !hud) return;

  const toLakhs = (n) => {
    if (n === undefined || n === null) return '0 L';
    const sign = n < 0 ? '-' : '+';
    const abs = Math.abs(n);
    if (abs >= 10000000) return sign + (abs / 10000000).toFixed(2) + ' Cr';
    return sign + (abs / 100000).toFixed(1) + ' L';
  };

  const toLakhsRaw = (n) => {
    if (!n) return '0 L';
    if (n >= 10000000) return (n / 10000000).toFixed(2) + ' Cr';
    return (n / 100000).toFixed(1) + ' L';
  };

  chartContainer.querySelectorAll('.strike-col').forEach(col => {
    col.addEventListener('mouseenter', () => {
      const strike = col.getAttribute('data-strike');
      const cTot = parseInt(col.getAttribute('data-ce-tot') || '0', 10);
      const cChg = parseInt(col.getAttribute('data-ce-chg') || '0', 10);
      const pTot = parseInt(col.getAttribute('data-pe-tot') || '0', 10);
      const pChg = parseInt(col.getAttribute('data-pe-chg') || '0', 10);
      const diff = pTot - cTot;

      hud.style.display = 'flex';
      hud.innerHTML = `
        <span style="color: #f59e0b; font-weight: 800;">STRIKE ${strike}</span>
        <span>CALL OI: <b style="color: #10b981;">${toLakhsRaw(cTot)} (${toLakhs(cChg)})</b></span>
        <span>PUT OI: <b style="color: #ef4444;">${toLakhsRaw(pTot)} (${toLakhs(pChg)})</b></span>
        <span>NET DIFF (PE - CE): <b style="color: ${diff >= 0 ? '#10b981' : '#ef4444'};">${toLakhs(diff)}</b></span>
        <span style="color: ${diff >= 0 ? '#10b981' : '#ef4444'}; font-weight: 700;">● ${diff >= 0 ? 'PUT SUPPORT' : 'CALL RESISTANCE'}</span>
      `;
    });
  });

  chartContainer.addEventListener('mouseleave', () => {
    hud.style.display = 'none';
  });

  // Only auto-center on ATM on initial load or symbol change
  // During live polling, preserve user's exact scroll position so it never jumps back!
  const isAligned = colIndex === 1 ? hasInitialStrikeAligned1 : hasInitialStrikeAligned2;
  if (!isAligned) {
    if (colIndex === 1) hasInitialStrikeAligned1 = true;
    else hasInitialStrikeAligned2 = true;

    const atmCol = chartContainer.querySelector('.strike-col-atm');
    if (atmCol) {
      setTimeout(() => {
        const targetScroll = atmCol.offsetLeft - (chartContainer.clientWidth / 2) + (atmCol.clientWidth / 2);
        chartContainer.scrollLeft = Math.max(0, targetScroll);
      }, 60);
    }
  } else if (prevScroll !== undefined && prevScroll !== null) {
    chartContainer.scrollLeft = prevScroll;
  }
}

/**
 * Interactive Option Candlestick Chart with PineScript OTT & ADX Overlays
 * ═══════════════════════════════════════════════════════════════════════════
 * ZERO-FLICKER ARCHITECTURE (TradingView Lightweight Charts Engine):
 *
 * 1. Chart canvas created ONCE, reused forever — never recreated on poll.
 * 2. Incremental update: only the LAST candle calls `update()`,
 *    historical bars use `setData()` only when the bar-count changes.
 * 3. Data fingerprint comparison — identical API responses are SKIPPED entirely.
 * 4. Scroll & zoom position PRESERVED across polls — never auto-fits.
 * 5. Chart instances properly destroyed only on symbol/strike/type change.
 * 6. Status banner, strike pills, and badges are surgically patched in-place.
 */
import { ApiClient } from '../api.js';
import { renderAtmSignalsTable } from './atm_signals_table.js';

/* ─── Module State ─────────────────────────────────────────────────────────── */
let selectedSymbol     = 'NIFTY';
let selectedOptionType = 'CE';
let selectedStrike     = null;
let chartPollTimer     = null;
let cachedActiveStrikes = [];
let cachedChartData    = null;
let _strikesFingerprint = '';

/* Chart engine state */
let _chartContractKey   = '';        // "NIFTY|23200|CE" — used to detect symbol/strike changes
let _dataFingerprint    = '';        // hash of candle timestamps+closes to skip identical polls
let _lastCandleCount    = 0;         // track bar count for incremental vs full update
let _initialFitDone     = false;     // only fitContent() on first data load

/* Lightweight Charts instances */
let optionChartInstance  = null;
let optionCandleSeries   = null;
let optionOttSeries      = null;
let optionMavgSeries     = null;

let adxChartInstance     = null;
let adxSeriesLine        = null;
let pdiSeriesLine        = null;
let mdiSeriesLine        = null;

/* Resize handler reference for cleanup */
let _resizeHandler       = null;

/* ─── Time Parsing ─────────────────────────────────────────────────────────── */
function parseTvTime(timeStr) {
  if (!timeStr) return 0;
  if (typeof timeStr === 'number') return timeStr;
  if (timeStr.includes('-')) {
    const d = new Date(timeStr.replace(' ', 'T'));
    return isNaN(d.getTime()) ? 0 : Math.floor(d.getTime() / 1000);
  }
  const parts = timeStr.split(':').map(Number);
  if (parts.length >= 2 && !isNaN(parts[0]) && !isNaN(parts[1])) {
    const d = new Date();
    d.setHours(parts[0], parts[1], parts[2] || 0, 0);
    return Math.floor(d.getTime() / 1000);
  }
  return 0;
}

/* ─── Data Fingerprinting ──────────────────────────────────────────────────── */
function _computeFingerprint(chartRes) {
  const candles = chartRes?.candles;
  if (!candles || candles.length === 0) return '';
  const last = candles[candles.length - 1];
  // Fingerprint = count + last candle's OHLC + last indicator values
  const inds = chartRes.indicators || {};
  const ottLast = (inds.ott || [])[candles.length - 1] || 0;
  const adxLast = (inds.adx || [])[candles.length - 1] || 0;
  return `${candles.length}|${last.time}|${last.open}|${last.high}|${last.low}|${last.close}|${ottLast}|${adxLast}`;
}

/* ─── Deduplicate & Sort ───────────────────────────────────────────────────── */
function _dedup(arr) {
  const seen = new Set();
  const out = [];
  for (const item of arr) {
    if (!seen.has(item.time) && item.time > 0) {
      seen.add(item.time);
      out.push(item);
    }
  }
  return out.sort((a, b) => a.time - b.time);
}

/* ─── Destroy Charts Cleanly ───────────────────────────────────────────────── */
function _destroyCharts() {
  if (_resizeHandler) {
    window.removeEventListener('resize', _resizeHandler);
    _resizeHandler = null;
  }
  if (optionChartInstance) {
    try { optionChartInstance.remove(); } catch (_) {}
    optionChartInstance = null;
    optionCandleSeries = null;
    optionOttSeries = null;
    optionMavgSeries = null;
  }
  if (adxChartInstance) {
    try { adxChartInstance.remove(); } catch (_) {}
    adxChartInstance = null;
    adxSeriesLine = null;
    pdiSeriesLine = null;
    mdiSeriesLine = null;
  }
  _lastCandleCount = 0;
  _lastAdxCount = 0;
  _dataFingerprint = '';
  _initialFitDone = false;
  _adxInitialFit = false;
}

/* ─── Event listener for deep-linking from ATM signals ─────────────────────── */
window.addEventListener('open-option-chart', (e) => {
  if (e.detail) {
    if (e.detail.symbol)     selectedSymbol     = e.detail.symbol;
    if (e.detail.optionType) selectedOptionType = e.detail.optionType;
    if (e.detail.strike)     selectedStrike     = e.detail.strike;
  }
});

/* =========================================================================
   ENTRY POINT — called once when the tab activates
   Writes the static skeleton then starts the poll loop.
========================================================================= */
export async function renderOptionChart(container) {
  if (chartPollTimer) { clearInterval(chartPollTimer); chartPollTimer = null; }
  _strikesFingerprint = '';
  _destroyCharts();
  _chartContractKey = '';

  const symBtns = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(sym => {
    const cls = sym === selectedSymbol ? 'active' : '';
    return `<button class="opt-sym-btn ${cls}" data-sym="${sym}" `
         + `style="padding:5px 12px;font-size:11px;font-weight:700;border:none;border-radius:4px;cursor:pointer;">`
         + `${sym}</button>`;
  }).join('');
  const ceCls = selectedOptionType === 'CE' ? 'active-ce' : '';
  const peCls = selectedOptionType === 'PE' ? 'active-pe' : '';

  container.innerHTML = [
    '<div class="option-chart-container" style="padding:16px;">',

    // ── Controls topbar ────────────────────────────────────────────────────
    '<div class="glass-panel" style="padding:14px;margin-bottom:16px;border:1px solid rgba(56,189,248,0.25);">',
    '<div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;">',

    '<div style="display:flex;align-items:center;gap:6px;">',
    '<span style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;">Index:</span>',
    '<div style="display:flex;gap:4px;background:rgba(0,0,0,0.4);padding:3px;border-radius:6px;">',
    symBtns,
    '</div></div>',

    '<div style="display:flex;align-items:center;gap:6px;">',
    '<span style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;">Option:</span>',
    '<div style="display:flex;gap:4px;background:rgba(0,0,0,0.4);padding:3px;border-radius:6px;">',
    `<button class="opt-type-btn ${ceCls}" data-type="CE" style="padding:5px 14px;font-size:11px;font-weight:800;border:none;border-radius:4px;cursor:pointer;">CALLS (CE)</button>`,
    `<button class="opt-type-btn ${peCls}" data-type="PE" style="padding:5px 14px;font-size:11px;font-weight:800;border:none;border-radius:4px;cursor:pointer;">PUTS (PE)</button>`,
    '</div></div>',

    '<div style="display:flex;align-items:center;gap:8px;">',
    '<span class="badge-active" style="font-size:11px;padding:4px 10px;border-radius:6px;">\u23f1 5-MIN CANDLES (PINESCRIPT OTT)</span>',
    '<span id="chart-live-dot" class="status-pulse pulse-green" title="Auto-refreshing every 3s"></span>',
    '</div>',
    '</div>',

    // Strike pills
    '<div style="margin-top:12px;border-top:1px solid rgba(255,255,255,0.06);padding-top:10px;">',
    '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;" id="active-strikes-mount">',
    '<span style="font-size:11px;color:var(--text-muted);">Loading ATM \u00b1 2 strikes...</span>',
    '</div></div>',
    '</div>',

    // ── Status banner ────────────────────────────────────────────────────
    '<div id="contract-status-banner-mount" style="margin-bottom:14px;"></div>',

    // ── Candlestick chart ──────────────────────────────────────────────────
    '<div class="glass-panel" style="padding:16px;margin-bottom:14px;">',
    '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">',
    '<div style="display:flex;align-items:center;gap:8px;">',
    '<span style="font-size:18px;">\ud83d\udd6f\ufe0f</span>',
    '<strong id="chart-contract-title" style="font-size:14px;color:#f8fafc;">Option Chart</strong>',
    '<span id="chart-trigger-badge"></span>',
    '</div>',
    '<div style="display:flex;align-items:center;gap:14px;font-size:11px;">',
    '<span style="display:flex;align-items:center;gap:4px;color:#06b6d4;"><span style="display:inline-block;width:14px;height:3px;background:#06b6d4;"></span> OTT Line</span>',
    '<span style="display:flex;align-items:center;gap:4px;color:#eab308;"><span style="display:inline-block;width:14px;height:3px;background:#eab308;"></span> MAVG Line</span>',
    '<span style="display:flex;align-items:center;gap:4px;color:#10b981;">\u25b2 Buy Marker</span>',
    '<span style="display:flex;align-items:center;gap:4px;color:#ef4444;">\u25bc Exit Marker</span>',
    '</div></div>',
    '<div id="candlestick-tv-mount" style="width:100%;height:420px;position:relative;background:rgba(5,10,20,0.6);border-radius:8px;border:1px solid rgba(255,255,255,0.05);overflow:hidden;">',
    '</div>',
    '</div>',

    // ── ADX sub-panel ──────────────────────────────────────────────────────
    '<div class="glass-panel" style="padding:14px;">',
    '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">',
    '<div style="font-size:12px;font-weight:700;color:#cbd5e1;">\u26a1 OPTION PREMIUM ADX &amp; DMI MOMENTUM (5-MIN)</div>',
    '<div style="display:flex;align-items:center;gap:12px;font-size:10.5px;">',
    '<span style="color:#a855f7;">\u25cf ADX (Speed)</span>',
    '<span style="color:#10b981;">\u25cf +DI (Call Momentum)</span>',
    '<span style="color:#ef4444;">\u25cf -DI (Put Momentum)</span>',
    '<span style="color:var(--text-muted);">--- 18 Trend Floor | --- 25 High Momentum</span>',
    '</div></div>',
    '<div id="adx-tv-mount" style="width:100%;height:150px;background:rgba(5,10,20,0.6);border-radius:8px;border:1px solid rgba(255,255,255,0.05);overflow:hidden;"></div>',
    '</div>',

    // ── ATM signals table ────────────────────────────────────────────────
    '<div id="option-chart-atm-signals-mount" style="margin-top:20px;"></div>',
    '</div>',
  ].join('');

  const signalsMount = container.querySelector('#option-chart-atm-signals-mount');
  if (signalsMount) renderAtmSignalsTable(signalsMount);

  _attachControlsListeners(container);

  // First data load
  await _loadAndRenderChart(container);

  // Poll — 3 second cadence, but with fingerprint guard so identical data is free
  chartPollTimer = setInterval(async () => {
    if (!document.body.contains(container)) {
      clearInterval(chartPollTimer); chartPollTimer = null;
      _destroyCharts();
      return;
    }
    await _loadAndRenderChart(container);
  }, 3000);
}

/* =========================================================================
   CONTROL LISTENERS
========================================================================= */
function _attachControlsListeners(container) {
  container.querySelectorAll('.opt-sym-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const sym = btn.getAttribute('data-sym');
      if (sym && sym !== selectedSymbol) {
        selectedSymbol = sym; selectedStrike = null; _strikesFingerprint = '';
        _destroyCharts(); _chartContractKey = '';
        container.querySelectorAll('.opt-sym-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        await _loadAndRenderChart(container);
      }
    });
  });
  container.querySelectorAll('.opt-type-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const otype = btn.getAttribute('data-type');
      if (otype && otype !== selectedOptionType) {
        selectedOptionType = otype; _strikesFingerprint = '';
        _destroyCharts(); _chartContractKey = '';
        container.querySelectorAll('.opt-type-btn').forEach(b => b.classList.remove('active-ce', 'active-pe'));
        btn.classList.add(otype === 'CE' ? 'active-ce' : 'active-pe');
        await _loadAndRenderChart(container);
      }
    });
  });
}

/* =========================================================================
   DATA FETCH → PATCH DYNAMIC REGIONS
   The fingerprint guard ensures that if data hasn't changed, the chart
   is never touched — zero work, zero flicker, zero reflow.
========================================================================= */
let _isFetching = false;

async function _loadAndRenderChart(container) {
  if (_isFetching) return;  // debounce overlapping fetches
  _isFetching = true;
  try {
    const strikesRes = await ApiClient.fetchActiveOptionStrikes(selectedSymbol);
    if (strikesRes && strikesRes.active_contracts) {
      cachedActiveStrikes = strikesRes.active_contracts;
      if (!selectedStrike && strikesRes.atm_strike) selectedStrike = strikesRes.atm_strike;
      _updateStrikePills(container, strikesRes);
    }
    const chartRes = await ApiClient.fetchOptionChart(selectedSymbol, selectedStrike, selectedOptionType);
    if (chartRes) {
      // Check if contract changed — if so, destroy and rebuild charts
      const contractKey = `${chartRes.symbol}|${chartRes.strike}|${chartRes.option_type}`;
      if (contractKey !== _chartContractKey) {
        _destroyCharts();
        _chartContractKey = contractKey;
      }

      cachedChartData = chartRes;
      _patchStatusBanner(container, chartRes);

      // Check fingerprint — update chart if data changed OR chart instance is not yet mounted
      const fp = _computeFingerprint(chartRes);
      const dataChanged = fp !== _dataFingerprint || !optionChartInstance;

      if (dataChanged) {
        _updateCandlestickChart(container, chartRes);
        _updateAdxChart(container, chartRes);
        _dataFingerprint = fp;
      }
    }
  } catch (err) {
    console.warn('Option chart poll error:', err);
  } finally {
    _isFetching = false;
  }
}

/* =========================================================================
   STRIKE PILLS — re-render only when structure changes; patch LTP in-place
========================================================================= */
function _updateStrikePills(container, strikesRes) {
  const mount = container.querySelector('#active-strikes-mount');
  if (!mount) return;
  const contracts = cachedActiveStrikes.filter(c => c.option_type === selectedOptionType);
  if (!contracts || contracts.length === 0) return;

  const newFp = contracts.map(c => `${c.strike}|${c.strike_tag}|${c.ott_state}`).join(',')
              + `|sel=${selectedStrike}`;

  const ltpChanged = contracts.some(c => {
    const btn = mount.querySelector(`[data-strike="${c.strike}"]`);
    if (!btn) return true;
    const el = btn.querySelector('.pill-ltp');
    return el && el.textContent !== `\u20b9${c.ltp.toFixed(1)}`;
  });

  if (newFp === _strikesFingerprint && !ltpChanged) return;

  if (newFp !== _strikesFingerprint) {
    _strikesFingerprint = newFp;
    const pillHtml = contracts.map(c => {
      const isSel  = selectedStrike === c.strike;
      const isBull = c.ott_state === 'BULLISH';
      const isAtm  = c.strike_tag === 'ATM';
      const bdr    = isSel ? '#38bdf8' : 'rgba(255,255,255,0.08)';
      const bg     = isSel ? 'rgba(56,189,248,0.15)' : 'rgba(255,255,255,0.02)';
      const tagBg  = isAtm ? 'rgba(56,189,248,0.2)' : 'rgba(255,255,255,0.06)';
      const tagC   = isAtm ? '#38bdf8' : 'var(--text-muted)';
      const ottC   = isBull ? '#10b981' : '#ef4444';
      const ottL   = isBull ? '\u25b2 OTT' : '\u25bc OTT';
      return [
        `<button class="opt-strike-pill${isSel ? ' selected' : ''}" data-strike="${c.strike}"`,
        ` style="display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:6px;`,
        `font-family:var(--font-mono);font-size:11px;cursor:pointer;`,
        `border:1px solid ${bdr};background:${bg};color:#f8fafc;">`,
        `<strong>${intOrFloat(c.strike)}</strong>`,
        `<span style="font-size:9.5px;padding:1px 4px;border-radius:3px;font-weight:800;background:${tagBg};color:${tagC};">${c.strike_tag}</span>`,
        `<span class="pill-ltp" style="color:#38bdf8;font-weight:700;">\u20b9${c.ltp.toFixed(1)}</span>`,
        `<span style="font-size:9.5px;font-weight:700;color:${ottC};">${ottL}</span>`,
        `</button>`,
      ].join('');
    }).join('');

    mount.innerHTML = `<span style="font-size:11px;font-weight:700;color:var(--text-muted);text-transform:uppercase;">ATM \u00b1 2 Strikes:</span>${pillHtml}`;

    mount.querySelectorAll('.opt-strike-pill').forEach(btn => {
      btn.addEventListener('click', async () => {
        const stk = parseFloat(btn.getAttribute('data-strike'));
        if (stk && stk !== selectedStrike) {
          selectedStrike = stk; _strikesFingerprint = '';
          _destroyCharts(); _chartContractKey = '';
          await _loadAndRenderChart(container);
        }
      });
    });
  } else {
    contracts.forEach(c => {
      const el = mount.querySelector(`[data-strike="${c.strike}"] .pill-ltp`);
      if (el) el.textContent = `\u20b9${c.ltp.toFixed(1)}`;
    });
  }
}

/* =========================================================================
   STATUS BANNER — patch individual elements; build once, patch thereafter
========================================================================= */
function _patchStatusBanner(container, chartRes) {
  const mount      = container.querySelector('#contract-status-banner-mount');
  const titleMount = container.querySelector('#chart-contract-title');
  const badgeMount = container.querySelector('#chart-trigger-badge');
  if (!mount) return;

  const curr    = chartRes.current_state || {};
  const close   = curr.close      || 0;
  const ott     = curr.ott        || 0;
  const state   = curr.ott_state  || 'NEUTRAL';
  const adx     = curr.adx        || 20;
  const trigger = curr.signal_trigger || 'NEUTRAL_HOLD';
  const distPts = curr.distance_pts   || 0;
  const distPct = curr.distance_pct   || 0;
  const oi      = curr.oi;
  const oiChg   = curr.oi_chg;
  const buildup = curr.buildup        || 'NEUTRAL';

  const isBull    = state === 'BULLISH';
  const isBuy     = trigger === 'OPTION_BUY_CONFIRMED';
  const isExit    = trigger === 'OPTION_EXIT_SIGNAL';
  const isBupBull = buildup === 'LONG_BUILDUP' || buildup === 'SHORT_COVERING';
  const bupCls    = isBupBull ? 'badge-active' : (buildup === 'SHORT_BUILDUP' ? 'badge-bear' : 'badge-neutral');
  const label     = `${chartRes.symbol} ${intOrFloat(chartRes.strike)} ${chartRes.option_type}`;

  if (titleMount) titleMount.textContent = `${label} (5-Min Option Chart)`;

  if (badgeMount) {
    const txt = isBuy  ? '\ud83d\ude80 OPTION BUY CONFIRMED (ABOVE OTT)'
              : isExit ? '\ud83d\udea8 OPTION EXIT TRIGGER (BELOW OTT)'
                       : '\u2696\ufe0f NEUTRAL CONSOLIDATION';
    const sty = isBuy  ? 'background:rgba(16,185,129,0.2);color:#34d399;border:1px solid rgba(16,185,129,0.4);'
              : isExit ? 'background:rgba(239,68,68,0.2);color:#f87171;border:1px solid rgba(239,68,68,0.4);'
                       : 'background:rgba(245,158,11,0.15);color:#f59e0b;border:1px solid rgba(245,158,11,0.3);';
    const existing = badgeMount.querySelector('span');
    if (!existing || existing.textContent.trim() !== txt) {
      badgeMount.innerHTML = `<span style="padding:2px 8px;border-radius:4px;font-size:10.5px;font-weight:800;letter-spacing:0.3px;${sty}">${txt}</span>`;
    }
  }

  const borderC = `1px solid ${isBull ? 'rgba(16,185,129,0.3)' : 'rgba(239,68,68,0.3)'}`;
  const bgG     = isBull
    ? 'linear-gradient(90deg,rgba(16,185,129,0.08) 0%,rgba(15,23,42,0.6) 100%)'
    : 'linear-gradient(90deg,rgba(239,68,68,0.08) 0%,rgba(15,23,42,0.6) 100%)';

  const sbGrid = mount.querySelector('.sbgrid');
  if (!sbGrid) {
    mount.innerHTML = [
      `<div class="glass-panel sbgrid" style="padding:12px 16px;border:${borderC};background:${bgG};">`,
      `<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px;align-items:center;">`,

      `<div><span style="font-size:10px;color:var(--text-muted);text-transform:uppercase;">Option Premium (LTP)</span>`,
      `<div id="sb-ltp" style="font-size:18px;font-family:var(--font-mono);font-weight:800;color:#38bdf8;">\u20b9${close.toFixed(2)}</div></div>`,

      `<div><span style="font-size:10px;color:var(--text-muted);text-transform:uppercase;">PineScript OTT Line</span>`,
      `<div id="sb-ott" style="font-size:16px;font-family:var(--font-mono);font-weight:800;color:#06b6d4;">\u20b9${ott.toFixed(2)}</div></div>`,

      `<div><span style="font-size:10px;color:var(--text-muted);text-transform:uppercase;">Distance from OTT</span>`,
      `<div id="sb-dist" style="font-size:15px;font-family:var(--font-mono);font-weight:800;color:${distPts >= 0 ? '#10b981' : '#ef4444'};">`,
      `${distPts >= 0 ? '+' : ''}${distPts.toFixed(2)} pts (${distPct >= 0 ? '+' : ''}${distPct.toFixed(1)}%)</div></div>`,

      `<div><span style="font-size:10px;color:var(--text-muted);text-transform:uppercase;">Open Interest (OI)</span>`,
      `<div id="sb-oi" style="font-size:15px;font-family:var(--font-mono);font-weight:800;color:#f8fafc;">`,
      `${formatOI(oi)} <span id="sb-oi-chg" style="font-size:11px;font-weight:700;color:${(oiChg || 0) >= 0 ? '#10b981' : '#ef4444'};">(${formatOIChg(oiChg)})</span></div></div>`,

      `<div><span style="font-size:10px;color:var(--text-muted);text-transform:uppercase;">Institutional Buildup</span>`,
      `<div style="margin-top:2px;"><span id="sb-buildup" class="badge ${bupCls}" style="font-size:10px;font-weight:800;padding:2px 7px;border-radius:4px;">`,
      `${buildup.replace('_', ' ')}</span></div></div>`,

      `<div><span style="font-size:10px;color:var(--text-muted);text-transform:uppercase;">Option ADX Speed</span>`,
      `<div id="sb-adx" style="font-size:15px;font-family:var(--font-mono);font-weight:800;color:${adx >= 25 ? '#38bdf8' : 'var(--text-secondary)'};">`,
      `${adx.toFixed(1)} ${adx >= 25 ? '\u26a1 High' : (adx >= 18 ? '\u25cf Trend' : '\u2615 Low')}</div></div>`,

      `</div></div>`,
    ].join('');
    return;
  }

  // Subsequent polls — surgical patch only
  sbGrid.style.border     = borderC;
  sbGrid.style.background = bgG;

  const sb = id => mount.querySelector(`#${id}`);
  _setText(sb('sb-ltp'), `\u20b9${close.toFixed(2)}`);
  _setText(sb('sb-ott'), `\u20b9${ott.toFixed(2)}`);

  const distEl = sb('sb-dist');
  if (distEl) {
    distEl.textContent = `${distPts >= 0 ? '+' : ''}${distPts.toFixed(2)} pts (${distPct >= 0 ? '+' : ''}${distPct.toFixed(1)}%)`;
    distEl.style.color = distPts >= 0 ? '#10b981' : '#ef4444';
  }

  const oiEl = sb('sb-oi');
  if (oiEl) {
    const txt = formatOI(oi);
    const firstNode = oiEl.firstChild;
    if (firstNode && firstNode.nodeType === 3) {
      if (firstNode.textContent.trim() !== txt) firstNode.textContent = txt + ' ';
    }
  }
  const oiChgEl = sb('sb-oi-chg');
  if (oiChgEl) {
    oiChgEl.textContent = `(${formatOIChg(oiChg)})`;
    oiChgEl.style.color = (oiChg || 0) >= 0 ? '#10b981' : '#ef4444';
  }

  const bupEl = sb('sb-buildup');
  if (bupEl) { bupEl.textContent = buildup.replace('_', ' '); bupEl.className = `badge ${bupCls}`; }

  const adxEl = sb('sb-adx');
  if (adxEl) {
    adxEl.textContent = `${adx.toFixed(1)} ${adx >= 25 ? '\u26a1 High' : (adx >= 18 ? '\u25cf Trend' : '\u2615 Low')}`;
    adxEl.style.color = adx >= 25 ? '#38bdf8' : 'var(--text-secondary)';
  }
}

/* =========================================================================
   CANDLESTICK CHART — TradingView Lightweight Charts (zero-flicker engine)
   ─────────────────────────────────────────────────────────────────────────
   Strategy:
   • Chart instance created ONCE per contract (symbol+strike+type)
   • If new candle count > previous → setData() for all historical +
     update() for the new last bar, then fitContent() ONLY on first load
   • If candle count is same → update() ONLY the last bar (in-place)
   • User scroll/zoom position is NEVER reset during live polling
========================================================================= */
function _updateCandlestickChart(container, chartRes) {
  const mount = container.querySelector('#candlestick-tv-mount');
  if (!mount) return;

  if (typeof LightweightCharts === 'undefined') {
    mount.innerHTML = `
      <div style="display:flex;height:100%;align-items:center;justify-content:center;color:#f59e0b;font-size:12px;font-family:var(--font-mono);gap:8px;">
        <span class="status-pulse pulse-yellow"></span> Loading TradingView chart library...
      </div>`;
    return;
  }

  const candles = chartRes.candles || [];
  if (candles.length === 0) {
    if (!optionChartInstance) {
      mount.innerHTML = `
        <div style="display:flex;flex-direction:column;height:100%;align-items:center;justify-content:center;color:#94a3b8;font-size:12px;font-family:var(--font-mono);gap:8px;">
          <span class="status-pulse pulse-green"></span>
          <span>Awaiting 5-minute candle data for ${chartRes.symbol} ${intOrFloat(chartRes.strike)} ${chartRes.option_type}...</span>
          <span style="font-size:11px;color:var(--text-muted);">Real-time ticks are being recorded. Candles will plot as data arrives.</span>
        </div>`;
    }
    return;
  }

  // Clear any placeholder before creating chart
  if (!optionChartInstance) {
    mount.innerHTML = '';
  }

  // ── Create chart instance if needed ──────────────────────────────────
  if (!optionChartInstance) {
    optionChartInstance = LightweightCharts.createChart(mount, {
      width: mount.clientWidth,
      height: mount.clientHeight,
      layout: {
        background: { type: 'solid', color: 'transparent' },
        textColor: '#94a3b8',
        fontSize: 11,
        fontFamily: "'JetBrains Mono', 'SF Mono', monospace",
      },
      grid: {
        vertLines: { color: 'rgba(255, 255, 255, 0.04)' },
        horzLines: { color: 'rgba(255, 255, 255, 0.04)' },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        borderColor: 'rgba(255, 255, 255, 0.06)',
        rightOffset: 5,
        barSpacing: 8,
        minBarSpacing: 3,
      },
      rightPriceScale: {
        borderColor: 'rgba(255, 255, 255, 0.06)',
        scaleMargins: { top: 0.1, bottom: 0.08 },
      },
      crosshair: {
        mode: LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: 'rgba(56, 189, 248, 0.3)', width: 1, style: 2, labelBackgroundColor: '#1e293b' },
        horzLine: { color: 'rgba(56, 189, 248, 0.3)', width: 1, style: 2, labelBackgroundColor: '#1e293b' },
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
    });

    optionCandleSeries = optionChartInstance.addCandlestickSeries({
      upColor: '#10b981',
      downColor: '#ef4444',
      borderDownColor: '#ef4444',
      borderUpColor: '#10b981',
      wickDownColor: '#b91c1c',
      wickUpColor: '#059669',
    });

    optionOttSeries = optionChartInstance.addLineSeries({
      color: '#06b6d4',
      lineWidth: 2,
      lineStyle: 0,
      crosshairMarkerVisible: false,
      priceLineVisible: false,
      lastValueVisible: false,
    });

    optionMavgSeries = optionChartInstance.addLineSeries({
      color: '#eab308',
      lineWidth: 1,
      lineStyle: 2,
      crosshairMarkerVisible: false,
      priceLineVisible: false,
      lastValueVisible: false,
    });

    // Single resize handler
    _resizeHandler = () => {
      const tvMount = document.getElementById('candlestick-tv-mount');
      const adxMount = document.getElementById('adx-tv-mount');
      if (optionChartInstance && tvMount) {
        optionChartInstance.applyOptions({ width: tvMount.clientWidth });
      }
      if (adxChartInstance && adxMount) {
        adxChartInstance.applyOptions({ width: adxMount.clientWidth });
      }
    };
    window.addEventListener('resize', _resizeHandler);
  }

  // ── Build data arrays ───────────────────────────────────────────────
  const inds  = chartRes.indicators || {};
  const ottV  = inds.ott  || [];
  const mavgV = inds.mavg || [];

  const cData = [];
  const oData = [];
  const mData = [];
  const markers = [];

  for (let i = 0; i < candles.length; i++) {
    const c = candles[i];
    const t = parseTvTime(c.time);
    if (!t) continue;
    cData.push({ time: t, open: c.open, high: c.high, low: c.low, close: c.close });
    if (ottV[i] !== undefined && ottV[i] !== null)  oData.push({ time: t, value: ottV[i] });
    if (mavgV[i] !== undefined && mavgV[i] !== null) mData.push({ time: t, value: mavgV[i] });
  }

  (chartRes.signals || []).forEach(sig => {
    if (sig.index >= candles.length) return;
    const t = parseTvTime(candles[sig.index].time);
    if (!t) return;
    if (sig.type === 'BUY') {
      markers.push({ time: t, position: 'belowBar', color: '#10b981', shape: 'arrowUp', text: 'BUY' });
    } else if (sig.type === 'EXIT') {
      markers.push({ time: t, position: 'aboveBar', color: '#ef4444', shape: 'arrowDown', text: 'EXIT' });
    }
  });

  const candlesFinal = _dedup(cData);
  const ottFinal     = _dedup(oData);
  const mavgFinal    = _dedup(mData);

  // ── Smart update strategy ───────────────────────────────────────────
  const newCount = candlesFinal.length;

  if (newCount !== _lastCandleCount || _lastCandleCount === 0) {
    // Structure changed (new bar added) — full setData, but only fit on first load
    optionCandleSeries.setData(candlesFinal);
    optionOttSeries.setData(ottFinal);
    optionMavgSeries.setData(mavgFinal);

    if (!_initialFitDone) {
      optionChartInstance.timeScale().fitContent();
      _initialFitDone = true;
    }
    _lastCandleCount = newCount;
  } else {
    // Same bar count — just update the LAST bar in-place (zero redraw)
    if (candlesFinal.length > 0) {
      optionCandleSeries.update(candlesFinal[candlesFinal.length - 1]);
    }
    if (ottFinal.length > 0) {
      optionOttSeries.update(ottFinal[ottFinal.length - 1]);
    }
    if (mavgFinal.length > 0) {
      optionMavgSeries.update(mavgFinal[mavgFinal.length - 1]);
    }
  }

  // Markers always set (deduplicated by time & sorted)
  const seenMarkerTimes = new Set();
  const sortedMarkers = [];
  markers.sort((a, b) => a.time - b.time);
  for (const m of markers) {
    if (!seenMarkerTimes.has(m.time)) {
      seenMarkerTimes.add(m.time);
      sortedMarkers.push(m);
    }
  }
  try {
    optionCandleSeries.setMarkers(sortedMarkers);
  } catch (_) {}
}

/* =========================================================================
   ADX CHART — Lightweight Charts (same zero-flicker strategy)
========================================================================= */
let _lastAdxCount = 0;
let _adxInitialFit = false;

function _updateAdxChart(container, chartRes) {
  const mount = container.querySelector('#adx-tv-mount');
  if (!mount) return;

  if (typeof LightweightCharts === 'undefined') return;

  const candles = chartRes.candles || [];
  if (candles.length < 2) {
    if (!adxChartInstance) {
      mount.innerHTML = `
        <div style="display:flex;height:100%;align-items:center;justify-content:center;color:var(--text-muted);font-size:11px;font-family:var(--font-mono);">
          ADX momentum requires at least 2 bars to calculate
        </div>`;
    }
    return;
  }

  // Clear placeholder before mounting chart
  if (!adxChartInstance) {
    mount.innerHTML = '';
  }

  if (!adxChartInstance) {
    adxChartInstance = LightweightCharts.createChart(mount, {
      width: mount.clientWidth,
      height: mount.clientHeight,
      layout: {
        background: { type: 'solid', color: 'transparent' },
        textColor: '#94a3b8',
        fontSize: 10,
        fontFamily: "'JetBrains Mono', 'SF Mono', monospace",
      },
      grid: {
        vertLines: { color: 'rgba(255, 255, 255, 0.04)' },
        horzLines: { color: 'rgba(255, 255, 255, 0.04)' },
      },
      timeScale: {
        timeVisible: true,
        secondsVisible: false,
        borderColor: 'rgba(255, 255, 255, 0.06)',
        rightOffset: 5,
        barSpacing: 8,
        minBarSpacing: 3,
      },
      rightPriceScale: {
        borderColor: 'rgba(255, 255, 255, 0.06)',
        scaleMargins: { top: 0.08, bottom: 0.08 },
      },
      crosshair: {
        mode: LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: 'rgba(56, 189, 248, 0.3)', width: 1, style: 2, labelBackgroundColor: '#1e293b' },
        horzLine: { color: 'rgba(56, 189, 248, 0.3)', width: 1, style: 2, labelBackgroundColor: '#1e293b' },
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
    });

    adxSeriesLine = adxChartInstance.addLineSeries({ color: '#a855f7', lineWidth: 2, priceLineVisible: false, lastValueVisible: true });
    pdiSeriesLine = adxChartInstance.addLineSeries({ color: '#10b981', lineWidth: 1, lineStyle: 0, priceLineVisible: false, lastValueVisible: false });
    mdiSeriesLine = adxChartInstance.addLineSeries({ color: '#ef4444', lineWidth: 1, lineStyle: 0, priceLineVisible: false, lastValueVisible: false });

    // Reference lines at 18 and 25
    adxSeriesLine.createPriceLine({ price: 18, color: 'rgba(255,255,255,0.12)', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '18' });
    adxSeriesLine.createPriceLine({ price: 25, color: 'rgba(56,189,248,0.3)',   lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '25' });
  }

  const inds = chartRes.indicators || {};
  const adxV = inds.adx      || [];
  const pdiV = inds.plus_di  || [];
  const mdiV = inds.minus_di || [];

  const aData = [];
  const pData = [];
  const mData = [];

  for (let i = 0; i < candles.length; i++) {
    const t = parseTvTime(candles[i].time);
    if (!t) continue;
    if (adxV[i] !== undefined && adxV[i] !== null) aData.push({ time: t, value: adxV[i] });
    if (pdiV[i] !== undefined && pdiV[i] !== null) pData.push({ time: t, value: pdiV[i] });
    if (mdiV[i] !== undefined && mdiV[i] !== null) mData.push({ time: t, value: mdiV[i] });
  }

  const adxFinal = _dedup(aData);
  const pdiFinal = _dedup(pData);
  const mdiFinal = _dedup(mData);

  const newCount = adxFinal.length;

  if (newCount !== _lastAdxCount || _lastAdxCount === 0) {
    adxSeriesLine.setData(adxFinal);
    pdiSeriesLine.setData(pdiFinal);
    mdiSeriesLine.setData(mdiFinal);
    if (!_adxInitialFit) {
      adxChartInstance.timeScale().fitContent();
      _adxInitialFit = true;
    }
    _lastAdxCount = newCount;
  } else {
    if (adxFinal.length > 0) adxSeriesLine.update(adxFinal[adxFinal.length - 1]);
    if (pdiFinal.length > 0) pdiSeriesLine.update(pdiFinal[pdiFinal.length - 1]);
    if (mdiFinal.length > 0) mdiSeriesLine.update(mdiFinal[mdiFinal.length - 1]);
  }
}

/* =========================================================================
   UTILITY HELPERS
========================================================================= */
function _setText(el, text) {
  if (el && el.textContent !== text) el.textContent = text;
}

function formatOI(oi) {
  if (!oi) return '--';
  if (Math.abs(oi) >= 10000000) return (oi / 10000000).toFixed(2) + 'Cr';
  if (Math.abs(oi) >= 100000)   return (oi / 100000).toFixed(1)   + 'L';
  if (Math.abs(oi) >= 1000)     return (oi / 1000).toFixed(0)     + 'K';
  return oi.toString();
}

function formatOIChg(chg) {
  if (chg === undefined || chg === null) return '0';
  const sign = chg >= 0 ? '+' : '';
  if (Math.abs(chg) >= 10000000) return sign + (chg / 10000000).toFixed(2) + 'Cr';
  if (Math.abs(chg) >= 100000)   return sign + (chg / 100000).toFixed(1)   + 'L';
  if (Math.abs(chg) >= 1000)     return sign + (chg / 1000).toFixed(0)     + 'K';
  return sign + chg.toString();
}

function intOrFloat(val) {
  if (val === undefined || val === null) return '--';
  return Number.isInteger(val) ? val : Math.round(val);
}

/**
 * Option Confluence Analysis Dashboard Component (ATM +- 2 Strikes)
 * ═══════════════════════════════════════════════════════════════════════
 * Professional Trading Terminal Table integrating:
 * Layer 1: Raw Option Chain metrics (OI, ΔOI, LTP, Vol, IV, PCR)
 * Layer 2: Derived Positioning & Flow (Writing, Unwinding, Long/Short Buildup)
 * Layer 3: Price Confirmation (AlphaTrend, TrendDirection, Shonya, Proximity)
 * Layer 4: Mathematical Multi-Dimensional Confluence Score & Signals
 *
 * MOBILE-FIRST ARCHITECTURE:
 * - Sticky/Fixed Strike Anchor Column (horizontal scroll for metrics)
 * - Dynamic ATM Row Highlighting with glowing borders
 * - Symmetrical corridor expansion (ATM +- 2 default, +-3, +-5)
 * - 1-Click deep link to TradingView 5-min Option Candlestick Chart
 */
import { ApiClient } from '../api.js';

let currentSymbol = 'NIFTY';       // 'NIFTY' | 'BANKNIFTY' | 'FINNIFTY' | 'MIDCPNIFTY'
let currentRange  = 2;             // 2 (ATM +- 2), 3 (ATM +- 3), 5 (ATM +- 5)
let currentFilter = 'ALL';           // 'ALL' | 'BULLISH' | 'BEARISH' | 'HIGH_SCORE'
let pollTimer     = null;
let isFetching    = false;
let lastData      = null;

export async function renderOptionConfluence(container) {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }

  // 1. Write the static frame
  container.innerHTML = `
    <div class="option-confluence-container" style="padding: 16px;">
      <!-- Top Control Bar: Title, Symbol Switcher, Range Selector, Filters -->
      <div class="glass-panel" style="padding: 16px; margin-bottom: 16px; border: 1px solid rgba(56, 189, 248, 0.28); border-radius: 12px; background: linear-gradient(180deg, rgba(15, 23, 42, 0.95) 0%, rgba(10, 15, 30, 0.98) 100%); box-shadow: 0 10px 30px rgba(0,0,0,0.5);">
        <div style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px;">
          
          <!-- Left: Title & Subtitle -->
          <div style="display: flex; align-items: center; gap: 12px;">
            <span style="font-size: 28px;">🎯</span>
            <div>
              <div style="display: flex; align-items: center; gap: 8px;">
                <h2 style="margin: 0; font-size: 16px; font-weight: 800; letter-spacing: 0.5px; color: #f8fafc;">
                  OPTION CONFLUENCE ANALYSIS (ATM ± 2)
                </h2>
                <span id="confluence-live-badge" class="badge-active" style="font-size: 10px; padding: 2px 8px; border-radius: 9999px;">
                  ● LIVE STREAMING
                </span>
              </div>
              <div style="font-size: 11.5px; color: var(--text-muted); margin-top: 3px;">
                Multi-layer institutional analysis: <strong>Raw Option Chain + Derived Buildups + AlphaTrend &amp; TrendDirection Momentum + Confluence Score</strong>
              </div>
            </div>
          </div>

          <!-- Right: Controls -->
          <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 10px;">
            
            <!-- Index Selector -->
            <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 4px 6px; border-radius: 8px; border: 1px solid rgba(56, 189, 248, 0.2);">
              <span style="font-size: 10px; font-weight: 800; color: #94a3b8; margin-right: 4px;">INDEX:</span>
              ${['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(s => `
                <button class="conf-sym-btn ${s === currentSymbol ? 'active' : ''}" data-sym="${s}" style="padding: 4px 10px; font-size: 11px; font-weight: 800; border-radius: 5px; border: none; cursor: pointer;">
                  ${s}
                </button>
              `).join('')}
            </div>

            <!-- Corridor Range Selector -->
            <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 4px 6px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, 0.08);">
              <span style="font-size: 10px; font-weight: 800; color: #94a3b8; margin-right: 4px;">CORRIDOR:</span>
              <button class="conf-range-btn ${currentRange === 2 ? 'active' : ''}" data-range="2" style="padding: 4px 8px; font-size: 10.5px; font-weight: 700; border-radius: 4px; border: none; cursor: pointer;" title="ATM +- 2 strikes (Top 5 active strikes)">
                ATM ± 2 (5)
              </button>
              <button class="conf-range-btn ${currentRange === 3 ? 'active' : ''}" data-range="3" style="padding: 4px 8px; font-size: 10.5px; font-weight: 700; border-radius: 4px; border: none; cursor: pointer;" title="ATM +- 3 strikes (7 strikes)">
                ± 3 (7)
              </button>
              <button class="conf-range-btn ${currentRange === 5 ? 'active' : ''}" data-range="5" style="padding: 4px 8px; font-size: 10.5px; font-weight: 700; border-radius: 4px; border: none; cursor: pointer;" title="ATM +- 5 strikes (11 strikes)">
                ± 5 (11)
              </button>
            </div>

            <!-- Signal Filter Pills -->
            <div style="display: flex; align-items: center; gap: 4px; background: rgba(0, 0, 0, 0.45); padding: 4px 6px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, 0.08);">
              <button class="conf-filter-btn ${currentFilter === 'ALL' ? 'active' : ''}" data-filter="ALL" style="padding: 4px 8px; font-size: 10.5px; font-weight: 700; border-radius: 4px; border: none; cursor: pointer;">
                ALL
              </button>
              <button class="conf-filter-btn ${currentFilter === 'BULLISH' ? 'active' : ''}" data-filter="BULLISH" style="padding: 4px 8px; font-size: 10.5px; font-weight: 700; border-radius: 4px; border: none; cursor: pointer;">
                🟢 BULLISH
              </button>
              <button class="conf-filter-btn ${currentFilter === 'BEARISH' ? 'active' : ''}" data-filter="BEARISH" style="padding: 4px 8px; font-size: 10.5px; font-weight: 700; border-radius: 4px; border: none; cursor: pointer;">
                🔴 BEARISH
              </button>
              <button class="conf-filter-btn ${currentFilter === 'HIGH_SCORE' ? 'active' : ''}" data-filter="HIGH_SCORE" style="padding: 4px 8px; font-size: 10.5px; font-weight: 700; border-radius: 4px; border: none; cursor: pointer;" title="High Confluence Score >= 65">
                ⚡ HIGH CONVICTION
              </button>
            </div>

          </div>
        </div>
      </div>

      <!-- Mount: Compact Executive Summary Panel -->
      <div id="confluence-summary-mount" style="margin-bottom: 16px;"></div>

      <!-- Mount: Primary Analytical Table -->
      <div id="confluence-table-mount" style="margin-bottom: 20px;"></div>
    </div>
  `;

  _attachListeners(container);

  // Initial fetch
  await _loadAndRender(container);

  // Continuous live update every 3 seconds
  pollTimer = setInterval(async () => {
    if (!document.body.contains(container)) {
      clearInterval(pollTimer);
      pollTimer = null;
      return;
    }
    await _loadAndRender(container);
  }, 3000);
}

// ─────────────────────────────────────────────────────────────────────────────
// DATA FETCH & RENDERING ORCHESTRATOR
// ─────────────────────────────────────────────────────────────────────────────
async function _loadAndRender(container) {
  if (isFetching) return;
  isFetching = true;
  try {
    const data = await ApiClient.fetchOptionConfluence(currentSymbol, currentRange);
    if (data && data.success) {
      lastData = data;
      _renderSummary(container, data);
      _renderTable(container, data);
    }
  } catch (err) {
    console.debug('Option confluence polling tick error:', err);
  } finally {
    isFetching = false;
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// 1. SUMMARY PANEL RENDERING
// ─────────────────────────────────────────────────────────────────────────────
function _renderSummary(container, data) {
  const mount = container.querySelector('#confluence-summary-mount');
  if (!mount) return;

  const s = data.summary || {};
  const spot = data.spot_price || 0;
  const atm = data.atm_strike || 0;
  const score = s.confluence_score || 50;
  const bias = s.overall_bias || 'NEUTRAL';
  const biasCls = s.overall_bias_class || 'badge-neutral';
  const ind1 = s.indicator_1 || {};
  const ind2 = s.indicator_2 || {};
  const ind3 = s.indicator_3 || {};
  const ind4 = s.indicator_4 || {};

  const isBull = bias.includes('BULLISH');
  const isBear = bias.includes('BEARISH');
  const scoreColor = score >= 65 ? '#10b981' : (score <= 35 ? '#ef4444' : '#f59e0b');

  mount.innerHTML = `
    <div class="glass-panel" style="padding: 14px 18px; border: 1px solid rgba(255, 255, 255, 0.08); background: rgba(10, 15, 28, 0.75); border-radius: 10px;">
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px; align-items: center;">
        
        <!-- Spot & ATM -->
        <div>
          <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
            ${data.symbol} UNDERLYING SPOT
          </div>
          <div style="display: flex; align-items: baseline; gap: 6px; margin-top: 2px;">
            <strong style="font-size: 18px; font-family: var(--font-mono); color: #f8fafc;">
              ₹${spot.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
            </strong>
            <span style="font-size: 11px; color: #38bdf8; font-weight: 800; font-family: var(--font-mono);">
              (ATM: ${atm})
            </span>
          </div>
          <div style="font-size: 10px; color: var(--text-muted); margin-top: 1px;">
            Step: ${data.strike_step} pts | Scope: ATM ± ${data.range}
          </div>
        </div>

        <!-- Overall Bias & Confluence Score -->
        <div>
          <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
            OVERALL CORRIDOR CONFLUENCE
          </div>
          <div style="display: flex; align-items: center; gap: 8px; margin-top: 4px;">
            <span class="badge ${biasCls}" style="font-size: 11px; font-weight: 800; padding: 3px 9px; border-radius: 5px;">
              ${bias}
            </span>
            <div style="display: flex; align-items: baseline; gap: 3px;">
              <strong style="font-size: 16px; font-family: var(--font-mono); color: ${scoreColor};">
                ${score}
              </strong>
              <span style="font-size: 10px; color: var(--text-muted); font-family: var(--font-mono);">/100</span>
            </div>
          </div>
          <div style="font-size: 10px; color: var(--text-muted); margin-top: 2px;">
            PCR: <strong style="color: ${s.corridor_pcr >= 1 ? '#10b981' : '#ef4444'};">${s.corridor_pcr || '1.0'}</strong> | Net ΔOI: <strong>${s.corridor_oi_chg_diff_formatted || '0'}</strong>
          </div>
        </div>

        <!-- Support & Resistance Anchors -->
        <div>
          <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
            KEY ANCHORS (ATM CORRIDOR)
          </div>
          <div style="font-size: 11.5px; margin-top: 3px; font-family: var(--font-mono);">
            <span style="color: #10b981; font-weight: 700;">🟢 Strong Support:</span>
            <strong style="color: #f8fafc;">₹${s.strong_support || '--'}</strong>
          </div>
          <div style="font-size: 11.5px; margin-top: 2px; font-family: var(--font-mono);">
            <span style="color: #ef4444; font-weight: 700;">🔴 Strong Resistance:</span>
            <strong style="color: #f8fafc;">₹${s.strong_resistance || '--'}</strong>
          </div>
        </div>

        <!-- Institutional Positioning -->
        <div>
          <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
            CE &amp; PE POSITIONING FLOW
          </div>
          <div style="font-size: 11px; color: #cbd5e1; margin-top: 3px; font-weight: 600;">
            CE: <span style="color: ${s.ce_positioning.includes('Unwinding') ? '#34d399' : '#f87171'};">${s.ce_positioning}</span>
          </div>
          <div style="font-size: 11px; color: #cbd5e1; margin-top: 2px; font-weight: 600;">
            PE: <span style="color: ${s.pe_positioning.includes('Writing') ? '#34d399' : '#f87171'};">${s.pe_positioning}</span>
          </div>
        </div>

        <!-- Primary Indicators (AlphaTrend & TrendDirection) -->
        <div>
          <div style="font-size: 10px; font-weight: 700; color: var(--text-muted); text-transform: uppercase;">
            PRICE BEHAVIOUR INDICATORS
          </div>
          <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-top: 4px;">
            <span style="font-size: 10.5px; padding: 2px 7px; border-radius: 4px; font-weight: 800; font-family: var(--font-mono); ${ind1.state === 'BULLISH' ? 'background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(16,185,129,0.4);' : (ind1.state === 'BEARISH' ? 'background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.4);' : 'background: rgba(245,158,11,0.15); color: #f59e0b;')}">
              ${ind1.name || 'AlphaTrend'}: ${ind1.state || 'NEUTRAL'}
            </span>
            <span style="font-size: 10.5px; padding: 2px 7px; border-radius: 4px; font-weight: 800; font-family: var(--font-mono); ${ind2.state && ind2.state.includes('BULLISH') ? 'background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(16,185,129,0.4);' : (ind2.state && ind2.state.includes('BEARISH') ? 'background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.4);' : 'background: rgba(245,158,11,0.15); color: #f59e0b;')}">
              ${ind2.name || 'TrendDir'}: ${ind2.strength !== undefined ? (ind2.strength > 0 ? '+' : '') + ind2.strength.toFixed(2) : '0.0'}
            </span>
          </div>
          <div style="font-size: 9.5px; color: var(--text-muted); margin-top: 3px;">
            Shonya: <strong>${ind3.state || 'NEUTRAL'}</strong> | Proximity: <strong>${ind4.per ? ind4.per.toFixed(0) + '%' : '50%'}</strong>
          </div>
        </div>

      </div>
    </div>
  `;
}

// ─────────────────────────────────────────────────────────────────────────────
// 2. PRIMARY TABLE RENDERING (MOBILE-STICKY STRIKE ANCHOR & SCROLL PRESERVATION)
// ─────────────────────────────────────────────────────────────────────────────
let _confluenceScrollLeft = null;
let _isUserTouchingConfluence = false;

function _renderTable(container, data) {
  const mount = container.querySelector('#confluence-table-mount');
  if (!mount) return;

  // If user is actively touching or dragging on mobile, skip DOM update to prevent gesture cancellation
  if (_isUserTouchingConfluence) return;

  const strikes = data.strikes || [];
  const spot = data.spot_price || 0;
  const atm = data.atm_strike || 0;

  // Apply filters if selected
  let rows = strikes;
  if (currentFilter === 'BULLISH') {
    rows = strikes.filter(s => s.confluence.final_bias.includes('BULLISH'));
  } else if (currentFilter === 'BEARISH') {
    rows = strikes.filter(s => s.confluence.final_bias.includes('BEARISH'));
  } else if (currentFilter === 'HIGH_SCORE') {
    rows = strikes.filter(s => s.confluence.score >= 65 || s.confluence.score <= 35);
  }

  const scrollWrapper = mount.querySelector('#confluence-table-scroll-wrapper');
  const existingTbody = mount.querySelector('#confluence-table-body');

  // FLICKER-FREE & SCROLL-PRESERVING UPDATE:
  // If table already exists, update ONLY tbody rows without touching the scroll wrapper!
  // This ensures the browser NEVER resets scrollLeft to 0 (Call data) during background polling!
  if (scrollWrapper && existingTbody) {
    if (scrollWrapper.scrollLeft > 0) {
      _confluenceScrollLeft = scrollWrapper.scrollLeft;
    }
    existingTbody.innerHTML = rows.length > 0 
      ? rows.map(r => _renderRow(data.symbol, r, spot, atm)).join('') 
      : `<tr><td colspan="23" style="text-align: center; padding: 30px; color: var(--text-muted);">No strikes matched the active filter "${currentFilter}".</td></tr>`;
    _attachChartClickLinks(mount);
    return;
  }

  // Full Initial Render of Table Container
  mount.innerHTML = `
    <div class="glass-panel" style="padding: 12px; border: 1px solid rgba(255, 255, 255, 0.08); background: rgba(5, 10, 20, 0.7); border-radius: 12px; overflow: hidden;">
      
      <!-- Mobile Quick Jump Bar (For easy 1-tap navigation between Call, Strike, Put, and Confluence) -->
      <div class="conf-quick-jump-bar" style="display: flex; gap: 6px; margin-bottom: 10px; overflow-x: auto; padding-bottom: 4px;">
        <span style="font-size: 10px; font-weight: 800; color: #94a3b8; align-self: center; margin-right: 4px;">QUICK VIEW:</span>
        <button class="conf-jump-btn" id="conf-jump-calls" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(16,185,129,0.4); background: rgba(16,185,129,0.15); color: #34d399; cursor: pointer; white-space: nowrap;">
          🟢 Calls (CE)
        </button>
        <button class="conf-jump-btn" id="conf-jump-strike" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(56,189,248,0.4); background: rgba(56,189,248,0.15); color: #38bdf8; cursor: pointer; white-space: nowrap;">
          ⚓ Strike (ATM)
        </button>
        <button class="conf-jump-btn" id="conf-jump-puts" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(239,68,68,0.4); background: rgba(239,68,68,0.15); color: #f87171; cursor: pointer; white-space: nowrap;">
          🔴 Puts (PE)
        </button>
        <button class="conf-jump-btn" id="conf-jump-confirm" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(245,158,11,0.4); background: rgba(245,158,11,0.15); color: #fbbf24; cursor: pointer; white-space: nowrap;">
          📈 Indicators
        </button>
        <button class="conf-jump-btn" id="conf-jump-verdict" style="padding: 4px 10px; font-size: 11px; font-weight: 700; border-radius: 5px; border: 1px solid rgba(139,92,246,0.4); background: rgba(139,92,246,0.15); color: #c084fc; cursor: pointer; white-space: nowrap;">
          🎯 Confluence Verdict
        </button>
      </div>

      <!-- Responsive Table Container with Horizontal Scroll & Sticky Anchor -->
      <div id="confluence-table-scroll-wrapper" style="width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; position: relative;">
        <table class="terminal-table confluence-table" style="width: 100%; min-width: 1850px; border-collapse: separate; border-spacing: 0 4px; font-size: 11.5px;">
          
          <!-- Super Header Grouping -->
          <thead>
            <tr style="background: rgba(255, 255, 255, 0.03); font-size: 10px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px;">
              <!-- Sticky Strike Super-Header -->
              <th class="sticky-strike-cell" style="padding: 8px 10px; text-align: left; border-right: 1px solid rgba(56, 189, 248, 0.3); background: #0f172a; position: sticky; left: 0; z-index: 20; min-width: 125px; width: 125px;">
                STRIKE (ANCHOR)
              </th>

              <!-- CE Super-Header (6 cols) -->
              <th colspan="6" id="super-hdr-ce" style="padding: 8px; text-align: center; color: #34d399; background: rgba(16, 185, 129, 0.08); border-right: 1px solid rgba(255, 255, 255, 0.08);">
                CALL (CE) CONTRACT &amp; POSITIONING
              </th>

              <!-- OI Difference & PCR Super-Header (2 cols) -->
              <th colspan="2" style="padding: 8px; text-align: center; color: #38bdf8; background: rgba(56, 189, 248, 0.08); border-right: 1px solid rgba(255, 255, 255, 0.08);">
                CORRIDOR FLOW
              </th>

              <!-- PE Super-Header (6 cols) -->
              <th colspan="6" id="super-hdr-pe" style="padding: 8px; text-align: center; color: #f87171; background: rgba(239, 68, 68, 0.08); border-right: 1px solid rgba(255, 255, 255, 0.08);">
                PUT (PE) CONTRACT &amp; POSITIONING
              </th>

              <!-- Price Behaviour Super-Header (4 cols: AlphaTrend, TrendDir, Shonya, Proximity) -->
              <th colspan="4" id="super-hdr-indicators" style="padding: 8px; text-align: center; color: #fbbf24; background: rgba(245, 158, 11, 0.08); border-right: 1px solid rgba(255, 255, 255, 0.08);">
                PRICE CONFIRMATION (PINESCRIPT)
              </th>

              <!-- Confluence Super-Header (3 cols: Score, Bias, Actionable Signal) -->
              <th colspan="3" id="super-hdr-confluence" style="padding: 8px; text-align: center; color: #f8fafc; background: rgba(56, 189, 248, 0.15); border-right: 1px solid rgba(56, 189, 248, 0.3);">
                FINAL CONFLUENCE &amp; VERDICT
              </th>

              <!-- 5m Chart link (1 col) -->
              <th style="padding: 8px; text-align: center; color: var(--text-muted); background: rgba(255, 255, 255, 0.02); min-width: 100px; width: 100px;">
                CHART
              </th>
            </tr>

            <!-- Detailed Sub-Headers (23 columns total) -->
            <tr style="background: rgba(255, 255, 255, 0.02); font-size: 9.5px; color: var(--text-muted); text-transform: uppercase;">
              <!-- Sticky Strike Sub-Header -->
              <th class="sticky-strike-cell" style="padding: 8px 10px; text-align: left; position: sticky; left: 0; background: #0f172a; z-index: 20; border-right: 1px solid rgba(56, 189, 248, 0.3); min-width: 125px; width: 125px;">
                PRICE / TAG
              </th>

              <!-- CE Sub-Headers -->
              <th style="padding: 6px 8px; text-align: right; min-width: 65px;" title="Call Open Interest">OI</th>
              <th style="padding: 6px 8px; text-align: right; min-width: 65px;" title="Change in Call Open Interest">ΔOI</th>
              <th style="padding: 6px 8px; text-align: right; min-width: 85px;" title="Call Option Premium & % Change">LTP</th>
              <th style="padding: 6px 8px; text-align: right; min-width: 60px;" title="Call Volume">VOL</th>
              <th style="padding: 6px 8px; text-align: center; min-width: 45px;" title="Call Implied Volatility">IV</th>
              <th style="padding: 6px 8px; text-align: left; min-width: 130px; border-right: 1px solid rgba(255, 255, 255, 0.08);" title="Call Institutional Flow / Buildup">FLOW / VIEW</th>

              <!-- Flow Sub-Headers -->
              <th style="padding: 6px 8px; text-align: right; min-width: 70px;" title="Net Difference in OI (PE OI - CE OI)">ΔDIFF</th>
              <th style="padding: 6px 8px; text-align: center; min-width: 55px; border-right: 1px solid rgba(255, 255, 255, 0.08);" title="Strike PCR (PE OI / CE OI)">PCR</th>

              <!-- PE Sub-Headers -->
              <th style="padding: 6px 8px; text-align: right; min-width: 65px;" title="Put Open Interest">OI</th>
              <th style="padding: 6px 8px; text-align: right; min-width: 65px;" title="Change in Put Open Interest">ΔOI</th>
              <th style="padding: 6px 8px; text-align: right; min-width: 85px;" title="Put Option Premium & % Change">LTP</th>
              <th style="padding: 6px 8px; text-align: right; min-width: 60px;" title="Put Volume">VOL</th>
              <th style="padding: 6px 8px; text-align: center; min-width: 45px;" title="Put Implied Volatility">IV</th>
              <th style="padding: 6px 8px; text-align: left; min-width: 130px; border-right: 1px solid rgba(255, 255, 255, 0.08);" title="Put Institutional Flow / Buildup">FLOW / VIEW</th>

              <!-- Indicators Sub-Headers (4 PineScript Indicators) -->
              <th style="padding: 6px 8px; text-align: center; min-width: 85px;" title="AlphaTrend Indicator (Trend direction on underlying)">ALPHATREND</th>
              <th style="padding: 6px 8px; text-align: center; min-width: 80px;" title="TrendDirection Logistic Momentum (-1 to +1)">TRENDDIR</th>
              <th style="padding: 6px 8px; text-align: center; min-width: 80px;" title="Shonya Gravity Mean Reversion & Bias">SHONYA</th>
              <th style="padding: 6px 8px; text-align: center; min-width: 80px; border-right: 1px solid rgba(255, 255, 255, 0.08);" title="Proximity MAPO Range Percentile">PROXIMITY</th>

              <!-- Final Confluence Sub-Headers -->
              <th style="padding: 6px 8px; text-align: center; min-width: 60px;" title="Multi-Factor Strike Confluence Score (0 - 100)">SCORE</th>
              <th style="padding: 6px 8px; text-align: center; min-width: 100px;" title="Strike Mathematical Bias">BIAS</th>
              <th style="padding: 6px 10px; text-align: left; width: 260px; min-width: 260px; max-width: 260px; border-right: 1px solid rgba(56, 189, 248, 0.3);" title="Actionable Institutional Signal">ACTIONABLE SIGNAL &amp; INTERPRETATION</th>

              <!-- 5m Option Chart Link -->
              <th style="padding: 6px 8px; text-align: center; min-width: 100px; width: 100px;">5M CHART</th>
            </tr>
          </thead>

          <!-- Table Body -->
          <tbody id="confluence-table-body">
            ${rows.length > 0 ? rows.map(r => _renderRow(data.symbol, r, spot, atm)).join('') : `
              <tr>
                <td colspan="23" style="text-align: center; padding: 30px; color: var(--text-muted);">
                  No strikes matched the active filter "${currentFilter}".
                </td>
              </tr>
            `}
          </tbody>
        </table>
      </div>
    </div>
  `;

  // Attach touch listeners to prevent gesture cancellation during active mobile swipe
  const newScrollWrapper = mount.querySelector('#confluence-table-scroll-wrapper');
  if (newScrollWrapper) {
    newScrollWrapper.addEventListener('touchstart', () => { _isUserTouchingConfluence = true; }, { passive: true });
    newScrollWrapper.addEventListener('touchend', () => { 
      _isUserTouchingConfluence = false; 
      _confluenceScrollLeft = newScrollWrapper.scrollLeft;
    }, { passive: true });
    newScrollWrapper.addEventListener('scroll', () => {
      _confluenceScrollLeft = newScrollWrapper.scrollLeft;
    }, { passive: true });

    // Restore previous scroll position if known
    if (_confluenceScrollLeft !== null) {
      newScrollWrapper.scrollLeft = _confluenceScrollLeft;
      requestAnimationFrame(() => { newScrollWrapper.scrollLeft = _confluenceScrollLeft; });
      setTimeout(() => { newScrollWrapper.scrollLeft = _confluenceScrollLeft; }, 50);
    }
  }

  // Quick jump listeners
  const btnJumpCalls = mount.querySelector('#conf-jump-calls');
  const btnJumpStrike = mount.querySelector('#conf-jump-strike');
  const btnJumpPuts = mount.querySelector('#conf-jump-puts');
  const btnJumpConfirm = mount.querySelector('#conf-jump-confirm');
  const btnJumpVerdict = mount.querySelector('#conf-jump-verdict');

  if (newScrollWrapper) {
    btnJumpCalls?.addEventListener('click', () => {
      newScrollWrapper.scrollTo({ left: 0, behavior: 'smooth' });
    });
    btnJumpStrike?.addEventListener('click', () => {
      const el = mount.querySelector('#super-hdr-ce');
      if (el) newScrollWrapper.scrollTo({ left: Math.max(0, el.offsetLeft - 80), behavior: 'smooth' });
    });
    btnJumpPuts?.addEventListener('click', () => {
      const el = mount.querySelector('#super-hdr-pe');
      if (el) newScrollWrapper.scrollTo({ left: el.offsetLeft - 40, behavior: 'smooth' });
    });
    btnJumpConfirm?.addEventListener('click', () => {
      const el = mount.querySelector('#super-hdr-indicators');
      if (el) newScrollWrapper.scrollTo({ left: el.offsetLeft - 40, behavior: 'smooth' });
    });
    btnJumpVerdict?.addEventListener('click', () => {
      newScrollWrapper.scrollTo({ left: newScrollWrapper.scrollWidth, behavior: 'smooth' });
    });
  }

  _attachChartClickLinks(mount);
}

function _attachChartClickLinks(mount) {
  mount.querySelectorAll('.conf-chart-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const sym = btn.getAttribute('data-sym');
      const stk = parseFloat(btn.getAttribute('data-stk'));
      const otype = btn.getAttribute('data-type');

      // Dispatch global event for option chart
      window.dispatchEvent(new CustomEvent('open-option-chart', {
        detail: { symbol: sym, strike: stk, optionType: otype }
      }));

      // Switch to option-chart tab
      const chartTab = document.querySelector('.tab-btn[data-tab="option-chart"]');
      if (chartTab) chartTab.click();
    });
  });
}

// ─────────────────────────────────────────────────────────────────────────────
// 3. ROW RENDERING (WITH STICKY ANCHOR & ATM HIGHLIGHT)
// ─────────────────────────────────────────────────────────────────────────────
function _renderRow(symbol, row, spot, atm) {
  const stk = row.strike;
  const isAtm = row.step_tag === 'ATM';
  const ce = row.ce || {};
  const pe = row.pe || {};
  const conf = row.confluence || {};
  const ind = row.indicators || {};
  const ind1 = ind.ind1 || {};
  const ind2 = ind.ind2 || {};
  const ind3 = ind.ind3 || {};
  const ind4 = ind.ind4 || {};

  // Row background styling: prominent highlight if ATM
  const rowBg = isAtm 
    ? 'background: rgba(56, 189, 248, 0.08); border-left: 3px solid #38bdf8;' 
    : 'background: rgba(255, 255, 255, 0.015);';

  // Sticky cell background (must be opaque so scrolling cells slide under it cleanly)
  const stickyBg = isAtm ? 'background: #112240;' : 'background: #0f172a;';

  // Tag styling
  let tagColor = '#94a3b8';
  let tagBg = 'rgba(255, 255, 255, 0.06)';
  if (isAtm) {
    tagColor = '#38bdf8';
    tagBg = 'rgba(56, 189, 248, 0.25)';
  } else if (row.step_tag.includes('-')) {
    tagColor = '#34d399';
    tagBg = 'rgba(16, 185, 129, 0.15)';
  } else {
    tagColor = '#fbbf24';
    tagBg = 'rgba(245, 158, 11, 0.15)';
  }

  // Score styling
  const score = conf.score || 50;
  const scoreCol = score >= 65 ? '#10b981' : (score <= 35 ? '#ef4444' : '#f59e0b');

  return `
    <tr style="${rowBg} border-bottom: 1px solid rgba(255, 255, 255, 0.04); transition: background 0.15s ease;">
      
      <!-- 1. STICKY STRIKE ANCHOR COLUMN -->
      <td class="sticky-strike-cell" style="padding: 8px 10px; white-space: nowrap; position: sticky; left: 0; z-index: 10; ${stickyBg} border-right: 1px solid rgba(56, 189, 248, 0.3); box-shadow: 2px 0 6px rgba(0,0,0,0.5); min-width: 125px; width: 125px;">
        <div style="display: flex; align-items: center; gap: 6px;">
          <strong style="font-size: 13px; font-family: var(--font-mono); color: #f8fafc;">
            ${stk.toLocaleString('en-IN')}
          </strong>
          <span style="font-size: 9px; font-weight: 800; padding: 1px 5px; border-radius: 4px; background: ${tagBg}; color: ${tagColor}; border: 1px solid ${tagColor};">
            ${row.step_tag}
          </span>
        </div>
        <div style="font-size: 9.5px; font-family: var(--font-mono); color: var(--text-muted); margin-top: 1px;">
          ${row.distance_pts > 0 ? '+' : ''}${row.distance_pts} pts | CE:${row.moneyness_ce} PE:${row.moneyness_pe}
        </div>
      </td>

      <!-- 2. CALL (CE) METRICS (6 cols) -->
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); color: #cbd5e1; min-width: 65px;">
        ${ce.oi_formatted}
      </td>
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); font-weight: 700; color: ${ce.oi_chg >= 0 ? '#10b981' : '#ef4444'}; min-width: 65px;">
        ${ce.oi_chg_formatted}
      </td>
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); min-width: 85px;">
        <span style="color: #38bdf8; font-weight: 700;">₹${ce.ltp.toFixed(1)}</span>
        <span style="font-size: 9px; color: ${ce.pchange >= 0 ? '#10b981' : '#ef4444'};">(${ce.pchange >= 0 ? '+' : ''}${ce.pchange.toFixed(1)}%)</span>
      </td>
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); color: var(--text-muted); font-size: 10px; min-width: 60px;">
        ${ce.volume_formatted}
      </td>
      <td style="padding: 6px 8px; text-align: center; font-family: var(--font-mono); color: var(--text-secondary); font-size: 10px; min-width: 45px;">
        ${ce.iv ? ce.iv.toFixed(1) : '--'}
      </td>
      <td style="padding: 6px 8px; text-align: left; border-right: 1px solid rgba(255, 255, 255, 0.08); min-width: 130px;">
        <div style="display: flex; flex-direction: column; gap: 2px;">
          <span class="badge ${ce.bias === 'BULLISH' ? 'badge-bull' : (ce.bias === 'BEARISH' ? 'badge-bear' : 'badge-neutral')}" style="font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 800; align-self: flex-start;">
            ${ce.buildup ? ce.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
          <span style="font-size: 9.5px; color: ${ce.bias === 'BULLISH' ? '#34d399' : (ce.bias === 'BEARISH' ? '#f87171' : 'var(--text-muted)')}; line-height: 1.1;">
            ${ce.interpretation}
          </span>
        </div>
      </td>

      <!-- 3. CORRIDOR FLOW (2 cols) -->
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); font-weight: 700; color: ${row.oi_diff >= 0 ? '#10b981' : '#ef4444'}; min-width: 70px;">
        ${row.oi_diff_formatted}
      </td>
      <td style="padding: 6px 8px; text-align: center; border-right: 1px solid rgba(255, 255, 255, 0.08); font-family: var(--font-mono); font-weight: 800; color: ${row.pcr >= 1 ? '#10b981' : '#ef4444'}; min-width: 55px;">
        ${row.pcr.toFixed(2)}
      </td>

      <!-- 4. PUT (PE) METRICS (6 cols) -->
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); color: #cbd5e1; min-width: 65px;">
        ${pe.oi_formatted}
      </td>
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); font-weight: 700; color: ${pe.oi_chg >= 0 ? '#10b981' : '#ef4444'}; min-width: 65px;">
        ${pe.oi_chg_formatted}
      </td>
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); min-width: 85px;">
        <span style="color: #f87171; font-weight: 700;">₹${pe.ltp.toFixed(1)}</span>
        <span style="font-size: 9px; color: ${pe.pchange >= 0 ? '#10b981' : '#ef4444'};">(${pe.pchange >= 0 ? '+' : ''}${pe.pchange.toFixed(1)}%)</span>
      </td>
      <td style="padding: 6px 8px; text-align: right; font-family: var(--font-mono); color: var(--text-muted); font-size: 10px; min-width: 60px;">
        ${pe.volume_formatted}
      </td>
      <td style="padding: 6px 8px; text-align: center; font-family: var(--font-mono); color: var(--text-secondary); font-size: 10px; min-width: 45px;">
        ${pe.iv ? pe.iv.toFixed(1) : '--'}
      </td>
      <td style="padding: 6px 8px; text-align: left; border-right: 1px solid rgba(255, 255, 255, 0.08); min-width: 130px;">
        <div style="display: flex; flex-direction: column; gap: 2px;">
          <span class="badge ${pe.bias === 'BULLISH' ? 'badge-bull' : (pe.bias === 'BEARISH' ? 'badge-bear' : 'badge-neutral')}" style="font-size: 9px; padding: 1px 5px; border-radius: 3px; font-weight: 800; align-self: flex-start;">
            ${pe.buildup ? pe.buildup.replace('_', ' ') : 'NEUTRAL'}
          </span>
          <span style="font-size: 9.5px; color: ${pe.bias === 'BULLISH' ? '#34d399' : (pe.bias === 'BEARISH' ? '#f87171' : 'var(--text-muted)')}; line-height: 1.1;">
            ${pe.interpretation}
          </span>
        </div>
      </td>

      <!-- 5. PRICE BEHAVIOUR INDICATORS (4 cols) -->
      <!-- 5.1 AlphaTrend (Strike vs AlphaTrend Line) -->
      <td style="padding: 6px 8px; text-align: center; font-family: var(--font-mono); min-width: 85px;">
        <span style="font-size: 9.5px; padding: 2px 6px; border-radius: 3px; font-weight: 800; ${ind1.state === 'ABOVE' ? 'background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(16,185,129,0.3);' : (ind1.state === 'BELOW' ? 'background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.3);' : 'background: rgba(56,189,248,0.18); color: #38bdf8; border: 1px solid rgba(56,189,248,0.3);')}" title="AlphaTrend Line: ₹${ind1.val || '--'} (${ind1.state})">
          ${ind1.detail || ind1.state || 'PIVOT'}
        </span>
      </td>
      <!-- 5.2 TrendDirection (Strike Contract Velocity) -->
      <td style="padding: 6px 8px; text-align: center; font-family: var(--font-mono); min-width: 80px;">
        <span style="font-size: 9.5px; font-weight: 800; color: ${ind2.strength > 0.05 ? '#34d399' : (ind2.strength < -0.05 ? '#f87171' : '#f59e0b')};" title="Strike Momentum: ${ind2.desc || ind2.state || ''}">
          ${ind2.detail || (ind2.strength !== undefined ? (ind2.strength > 0 ? '+' : '') + ind2.strength.toFixed(2) : '0.0')}
        </span>
      </td>
      <!-- 5.3 Shonya Gravity (Strike Gravity Zone) -->
      <td style="padding: 6px 8px; text-align: center; font-family: var(--font-mono); min-width: 80px;">
        <span style="font-size: 9.5px; padding: 2px 5px; border-radius: 3px; font-weight: 800; ${ind3.state === 'ABOVE' ? 'background: rgba(16,185,129,0.18); color: #34d399; border: 1px solid rgba(16,185,129,0.3);' : (ind3.state === 'BELOW' ? 'background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.3);' : 'background: rgba(56,189,248,0.18); color: #38bdf8; border: 1px solid rgba(56,189,248,0.3);')}" title="Shonya Gravity Equilibrium Position">
          ${ind3.detail || ind3.state || 'AT GRAV'}
        </span>
      </td>
      <!-- 5.4 Proximity MAPO (Strike Corridor Percentile) -->
      <td style="padding: 6px 8px; text-align: center; border-right: 1px solid rgba(255, 255, 255, 0.08); font-family: var(--font-mono); min-width: 80px;">
        <span style="font-size: 9.5px; font-weight: 800; color: ${ind4.per >= 65 ? '#34d399' : (ind4.per <= 35 ? '#f87171' : '#38bdf8')};" title="Corridor Percentile: ${ind4.per !== undefined ? ind4.per + '%' : '50%'}">
          ${ind4.detail || (ind4.per !== undefined ? ind4.per + '%' : '50%')}
        </span>
      </td>

      <!-- 6. FINAL CONFLUENCE & ACTIONABLE VERDICT (3 cols) -->
      <td style="padding: 6px 8px; text-align: center; font-family: var(--font-mono); min-width: 60px;">
        <strong style="font-size: 13px; color: ${scoreCol};">
          ${score}
        </strong>
      </td>
      <td style="padding: 6px 8px; text-align: center; min-width: 100px;">
        <span class="badge ${conf.bias_class || 'badge-neutral'}" style="font-size: 9.5px; padding: 2px 6px; border-radius: 4px; font-weight: 800; white-space: nowrap;">
          ${conf.final_bias}
        </span>
      </td>
      <td style="padding: 6px 10px; text-align: left; width: 260px; min-width: 260px; max-width: 260px; border-right: 1px solid rgba(56, 189, 248, 0.3); box-sizing: border-box; overflow: hidden;">
        <div style="width: 100%; max-width: 240px; box-sizing: border-box;">
          <div style="font-size: 11px; font-weight: 800; color: ${conf.score >= 60 ? '#34d399' : (conf.score <= 40 ? '#f87171' : '#f59e0b')}; line-height: 1.25; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${conf.signal}">
            ${conf.signal}
          </div>
          <div style="font-size: 9.5px; color: #94a3b8; line-height: 1.25; margin-top: 2px; white-space: normal; word-break: break-word; overflow-wrap: break-word;" title="${conf.interpretation}">
            ${conf.interpretation}
          </div>
        </div>
      </td>

      <!-- 7. 5M OPTION CHART QUICK-LINK (1 col) -->
      <td style="padding: 6px 8px; text-align: center; min-width: 100px; width: 100px; white-space: nowrap;">
        <div style="display: flex; gap: 4px; justify-content: center; align-items: center; white-space: nowrap;">
          <button class="conf-chart-btn" data-sym="${symbol}" data-stk="${stk}" data-type="CE" style="padding: 3px 6px; font-size: 9.5px; font-weight: 800; border-radius: 3px; border: 1px solid rgba(16,185,129,0.4); background: rgba(16,185,129,0.15); color: #34d399; cursor: pointer; white-space: nowrap;" title="Open 5m Call Chart for ₹${stk}">
            CE 🕯️
          </button>
          <button class="conf-chart-btn" data-sym="${symbol}" data-stk="${stk}" data-type="PE" style="padding: 3px 6px; font-size: 9.5px; font-weight: 800; border-radius: 3px; border: 1px solid rgba(239,68,68,0.4); background: rgba(239,68,68,0.15); color: #f87171; cursor: pointer; white-space: nowrap;" title="Open 5m Put Chart for ₹${stk}">
            PE 🕯️
          </button>
        </div>
      </td>

    </tr>
  `;
}

// ─────────────────────────────────────────────────────────────────────────────
// 4. EVENT LISTENERS
// ─────────────────────────────────────────────────────────────────────────────
function _attachListeners(container) {
  // Symbol switch
  container.querySelectorAll('.conf-sym-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const sym = btn.getAttribute('data-sym');
      if (sym && sym !== currentSymbol) {
        currentSymbol = sym;
        container.querySelectorAll('.conf-sym-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        await _loadAndRender(container);
      }
    });
  });

  // Range switch
  container.querySelectorAll('.conf-range-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const rng = parseInt(btn.getAttribute('data-range'), 10);
      if (rng && rng !== currentRange) {
        currentRange = rng;
        container.querySelectorAll('.conf-range-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        await _loadAndRender(container);
      }
    });
  });

  // Filter switch
  container.querySelectorAll('.conf-filter-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const flt = btn.getAttribute('data-filter');
      if (flt && flt !== currentFilter) {
        currentFilter = flt;
        container.querySelectorAll('.conf-filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        if (lastData) {
          _renderTable(container, lastData);
        }
      }
    });
  });
}

/**
 * Price vs OI Matrix Component (StockMojo Parity)
 * Multi-pane synchronized options lab tracking any strike:
 * 1. Price (Call vs Put)
 * 2. Straddle Price + PCR
 * 3. OI (Call vs Put)
 * 4. OI Change (Call vs Put)
 * 5. CE - Price vs OI (Dual-Axis Divergence)
 * 6. PE - Price vs OI (Dual-Axis Divergence)
 * Synchronized crosshair & HUD across all 6 panels.
 */
import { store } from '../state.js';
import { ApiClient } from '../api.js';

// Component State
let activeSymbol = 'NIFTY';
let activeMode = 'HISTORICAL'; // 'LIVE' | 'HISTORICAL'
let activeDate = null;
let availableDates = [];
let activeInterval = 1; // 1, 3, 5, 15
let activeStrike = null;
let availableStrikes = [];
let expiryDates = [];
let chartData = { series: [], latest: {}, spot_price: 0, atm_strike: 0 };
let hoverIdx = null;

export async function renderPriceVsOIMatrix(container) {
  const state = store.getState();
  const isMarketOpen = Boolean(state.session?.is_market_open);
  const currentSymbol = state.symbol1 || 'NIFTY';

  if (activeSymbol !== currentSymbol && ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].includes(currentSymbol)) {
    activeSymbol = currentSymbol;
  }

  // If market is closed and user hasn't selected mode, default to HISTORICAL
  if (!isMarketOpen && activeMode === 'LIVE' && chartData.series.length === 0) {
    activeMode = 'HISTORICAL';
  }

  // Load available dates once if empty
  if (availableDates.length === 0) {
    try {
      const dRes = await ApiClient.fetchPriceVsOIDates(activeSymbol);
      availableDates = dRes?.dates || [];
      if (!activeDate && availableDates.length > 0) {
        activeDate = availableDates[0];
      }
    } catch (e) {
      console.debug('Error fetching dates for price-vs-oi:', e);
    }
  }

  // Load initial data if empty
  if (chartData.series.length === 0) {
    await loadData();
  }

  const existing = container.querySelector('.pvo-container');
  if (existing) {
    updateView(container);
    return;
  }

  container.innerHTML = `
    <div class="pvo-container">
      <!-- LEFT SETTINGS SIDEBAR -->
      <aside class="pvo-sidebar">
        <div class="pvo-sidebar-header">
          <span class="pvo-title">Settings</span>
          <span class="pvo-collapse-icon">«</span>
        </div>

        <!-- Symbol Selector -->
        <div class="pvo-control-group">
          <div class="pvo-symbol-picker">
            <span class="pvo-sym-tag">IDX</span>
            <select id="pvo-symbol-select" class="pvo-select-inline">
              ${['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'].map(s => `
                <option value="${s}" ${s === activeSymbol ? 'selected' : ''}>${s}</option>
              `).join('')}
            </select>
            <div class="pvo-sym-arrows">
              <button class="pvo-arrow-btn" id="pvo-sym-prev">‹</button>
              <button class="pvo-arrow-btn" id="pvo-sym-next">›</button>
            </div>
          </div>
        </div>

        <!-- Mode Selector -->
        <div class="pvo-control-group">
          <label class="pvo-label">Select Mode</label>
          <div class="pvo-btn-group">
            <button class="pvo-btn ${activeMode === 'LIVE' ? 'active' : ''}" id="pvo-btn-live">
              ${isMarketOpen ? 'Live' : 'Live (Closed)'}
            </button>
            <button class="pvo-btn ${activeMode === 'HISTORICAL' ? 'active' : ''}" id="pvo-btn-hist">
              Historical
            </button>
          </div>
        </div>

        <!-- Date Selector -->
        <div class="pvo-control-group ${activeMode === 'HISTORICAL' ? '' : 'hidden'}" id="pvo-date-group">
          <label class="pvo-label">Date</label>
          <div class="pvo-date-picker-wrap">
            <select id="pvo-date-select" class="pvo-select-full">
              ${(availableDates.length > 0 ? availableDates : ['No Dates Found']).map(d => `
                <option value="${d}" ${d === activeDate ? 'selected' : ''}>${formatDisplayDate(d)}</option>
              `).join('')}
            </select>
            <div class="pvo-date-arrows">
              <button class="pvo-arrow-btn" id="pvo-date-prev">‹</button>
              <button class="pvo-arrow-btn" id="pvo-date-next">›</button>
            </div>
          </div>
        </div>

        <!-- Expiry Selector -->
        <div class="pvo-control-group">
          <label class="pvo-label">Expiry</label>
          <select id="pvo-expiry-select" class="pvo-select-full">
            ${(expiryDates.length > 0 ? expiryDates : ['Near Expiry']).map((exp, i) => `
              <option value="${exp}" ${i === 0 ? 'selected' : ''}>${exp}</option>
            `).join('')}
          </select>
        </div>

        <!-- Timeframe Selector -->
        <div class="pvo-control-group">
          <label class="pvo-label">Timeframe</label>
          <div class="pvo-tf-group">
            ${[1, 3, 5, 15].map(tf => `
              <button class="pvo-tf-btn ${activeInterval === tf ? 'active' : ''}" data-tf="${tf}">
                ${tf}m
              </button>
            `).join('')}
          </div>
        </div>

        <!-- Vertical Strike Selector -->
        <div class="pvo-control-group pvo-strike-group">
          <div class="pvo-strike-header">
            <span>Select Strike</span>
            <span class="pvo-strike-sub">ATM: ${chartData.atm_strike || '--'}</span>
          </div>
          <div class="pvo-strike-list" id="pvo-strike-list">
            <!-- Strike rows rendered dynamically -->
          </div>
        </div>
      </aside>

      <!-- RIGHT MAIN CONTENT: 6-PANEL SYNCHRONIZED MATRIX -->
      <main class="pvo-main">
        <!-- TOP STATUS HEADER BAR -->
        <header class="pvo-top-bar">
          <div class="pvo-bar-left">
            <span class="pvo-strike-hero" id="pvo-hero-strike">${activeStrike || chartData.atm_strike || '--'}</span>
            <span class="pvo-hero-tag">STRIKE MATRIX</span>
            <span class="pvo-hero-spot" id="pvo-hero-spot">Spot: ≈ ₹${(chartData.spot_price || 0).toLocaleString('en-IN')}</span>
          </div>
          <div class="pvo-bar-right">
            <span class="pvo-metric-pill" id="pvo-pill-straddle">Straddle: ₹${(chartData.latest?.straddle_price || 0).toFixed(2)}</span>
            <span class="pvo-metric-pill" id="pvo-pill-pcr">PCR: ${(chartData.latest?.pcr || 0).toFixed(3)}</span>
            <span class="pvo-metric-pill pvo-badge-${isMarketOpen ? 'live' : 'closed'}">
              ${isMarketOpen ? '● LIVE' : 'MARKET CLOSED'}
            </span>
          </div>
        </header>

        <!-- 6-PANEL SYNCHRONIZED CHARTS GRID -->
        <div class="pvo-charts-grid" id="pvo-charts-grid">
          <!-- CARD 1: Price (Call vs Put) -->
          <div class="pvo-chart-card" id="pvo-card-1">
            <div class="pvo-chart-header">
              <div class="pvo-chart-title">
                <span>📈 Price (Call vs Put)</span>
              </div>
              <div class="pvo-chart-legend">
                <span class="pvo-leg-item leg-ce">🟢 <span class="pvo-leg-ce-label">${activeStrike} CE Price</span></span>
                <span class="pvo-leg-item leg-pe">🔴 <span class="pvo-leg-pe-label">${activeStrike} PE Price</span></span>
                <span class="pvo-leg-item leg-pcr">🔵 PCR</span>
              </div>
            </div>
            <div class="pvo-svg-container" id="pvo-svg-wrap-1"></div>
          </div>

          <!-- CARD 2: Straddle Price + PCR -->
          <div class="pvo-chart-card" id="pvo-card-2">
            <div class="pvo-chart-header">
              <div class="pvo-chart-title">
                <span id="pvo-card2-title">${activeStrike} - Straddle Price + PCR</span>
              </div>
              <div class="pvo-chart-legend">
                <span class="pvo-leg-item leg-straddle">🔵 Straddle Price</span>
                <span class="pvo-leg-item leg-pcr">⚪ PCR</span>
              </div>
            </div>
            <div class="pvo-svg-container" id="pvo-svg-wrap-2"></div>
          </div>

          <!-- CARD 3: OI (Call vs Put) -->
          <div class="pvo-chart-card" id="pvo-card-3">
            <div class="pvo-chart-header">
              <div class="pvo-chart-title">
                <span>📊 OI (Call vs Put)</span>
              </div>
              <div class="pvo-chart-legend">
                <span class="pvo-leg-item leg-ce">🟢 <span class="pvo-leg-ce-oi-label">${activeStrike} CE OI</span></span>
                <span class="pvo-leg-item leg-pe">🔴 <span class="pvo-leg-pe-oi-label">${activeStrike} PE OI</span></span>
                <span class="pvo-leg-item leg-pcr">🔵 PCR</span>
              </div>
            </div>
            <div class="pvo-svg-container" id="pvo-svg-wrap-3"></div>
          </div>

          <!-- CARD 4: OI Change (Call vs Put) -->
          <div class="pvo-chart-card" id="pvo-card-4">
            <div class="pvo-chart-header">
              <div class="pvo-chart-title">
                <span>📊 OI Change (Call vs Put)</span>
              </div>
              <div class="pvo-chart-legend">
                <span class="pvo-leg-item leg-ce">🟢 <span class="pvo-leg-ce-oichg-label">${activeStrike} CE OI Change</span></span>
                <span class="pvo-leg-item leg-pe">🔴 <span class="pvo-leg-pe-oichg-label">${activeStrike} PE OI Change</span></span>
              </div>
            </div>
            <div class="pvo-svg-container" id="pvo-svg-wrap-4"></div>
          </div>

          <!-- CARD 5: CE - Price vs OI -->
          <div class="pvo-chart-card" id="pvo-card-5">
            <div class="pvo-chart-header">
              <div class="pvo-chart-title">
                <span id="pvo-card5-title">${activeStrike} CE - Price vs OI</span>
              </div>
              <div class="pvo-chart-legend">
                <span class="pvo-leg-item leg-ce">🟢 CE Price</span>
                <span class="pvo-leg-item leg-oi">⚪ CE OI</span>
                <span class="pvo-leg-item leg-pcr">🔵 PCR</span>
              </div>
            </div>
            <div class="pvo-svg-container" id="pvo-svg-wrap-5"></div>
          </div>

          <!-- CARD 6: PE - Price vs OI -->
          <div class="pvo-chart-card" id="pvo-card-6">
            <div class="pvo-chart-header">
              <div class="pvo-chart-title">
                <span id="pvo-card6-title">${activeStrike} PE - Price vs OI</span>
              </div>
              <div class="pvo-chart-legend">
                <span class="pvo-leg-item leg-pe">🔴 PE Price</span>
                <span class="pvo-leg-item leg-oi">⚪ PE OI</span>
                <span class="pvo-leg-item leg-pcr">🔵 PCR</span>
              </div>
            </div>
            <div class="pvo-svg-container" id="pvo-svg-wrap-6"></div>
          </div>
        </div>

        <!-- SYNCHRONIZED FLOATING HUD TOOLTIP -->
        <div class="pvo-hud-tooltip hidden" id="pvo-hud-tooltip"></div>
      </main>
    </div>
  `;

  attachEventListeners(container);
  renderStrikeList();
  renderAllCharts();
}

async function loadData() {
  try {
    const res = await ApiClient.fetchPriceVsOIData(
      activeSymbol,
      activeStrike,
      activeDate,
      activeInterval,
      activeMode
    );
    if (res) {
      chartData = res;
      if (!activeStrike && res.strike) {
        activeStrike = res.strike;
      }
      if (res.available_strikes && res.available_strikes.length > 0) {
        availableStrikes = res.available_strikes;
      }
      if (res.available_dates && res.available_dates.length > 0) {
        availableDates = res.available_dates;
        if (!activeDate) activeDate = availableDates[0];
      }
      if (res.expiry_dates && res.expiry_dates.length > 0) {
        expiryDates = res.expiry_dates;
      }
    }
  } catch (err) {
    console.debug('Error loading Price vs OI data:', err);
  }
}

function updateView(container) {
  // Update header indicators
  const heroStk = container.querySelector('#pvo-hero-strike');
  const heroSpot = container.querySelector('#pvo-hero-spot');
  const pillStraddle = container.querySelector('#pvo-pill-straddle');
  const pillPcr = container.querySelector('#pvo-pill-pcr');

  if (heroStk) heroStk.textContent = activeStrike || chartData.atm_strike || '--';
  if (heroSpot) heroSpot.textContent = `Spot: ≈ ₹${(chartData.spot_price || 0).toLocaleString('en-IN')}`;
  if (pillStraddle) pillStraddle.textContent = `Straddle: ₹${(chartData.latest?.straddle_price || 0).toFixed(2)}`;
  if (pillPcr) pillPcr.textContent = `PCR: ${(chartData.latest?.pcr || 0).toFixed(3)}`;

  // Update card titles and legend labels
  const card2Title = container.querySelector('#pvo-card2-title');
  const card5Title = container.querySelector('#pvo-card5-title');
  const card6Title = container.querySelector('#pvo-card6-title');
  if (card2Title) card2Title.textContent = `${activeStrike} - Straddle Price + PCR`;
  if (card5Title) card5Title.textContent = `${activeStrike} CE - Price vs OI`;
  if (card6Title) card6Title.textContent = `${activeStrike} PE - Price vs OI`;

  container.querySelectorAll('.pvo-leg-ce-label').forEach(el => el.textContent = `${activeStrike} CE Price`);
  container.querySelectorAll('.pvo-leg-pe-label').forEach(el => el.textContent = `${activeStrike} PE Price`);
  container.querySelectorAll('.pvo-leg-ce-oi-label').forEach(el => el.textContent = `${activeStrike} CE OI`);
  container.querySelectorAll('.pvo-leg-pe-oi-label').forEach(el => el.textContent = `${activeStrike} PE OI`);
  container.querySelectorAll('.pvo-leg-ce-oichg-label').forEach(el => el.textContent = `${activeStrike} CE OI Change`);
  container.querySelectorAll('.pvo-leg-pe-oichg-label').forEach(el => el.textContent = `${activeStrike} PE OI Change`);

  renderStrikeList();
  renderAllCharts();
}

function renderStrikeList() {
  const listEl = document.getElementById('pvo-strike-list');
  if (!listEl) return;

  if (!availableStrikes || availableStrikes.length === 0) {
    listEl.innerHTML = `<div class="pvo-empty-msg">No strikes available</div>`;
    return;
  }

  listEl.innerHTML = availableStrikes.map(s => {
    const isSelected = (s.strike === activeStrike);
    const isAtm = s.is_atm;
    return `
      <div class="pvo-strike-row ${isSelected ? 'selected' : ''}" data-strike="${s.strike}">
        <span class="pvo-stk-val">${Math.round(s.strike)}</span>
        <div class="pvo-stk-tags">
          ${isAtm ? '<span class="pvo-tag-atm">ATM</span>' : ''}
          ${isSelected ? '<span class="pvo-check">✓</span>' : ''}
        </div>
      </div>
    `;
  }).join('');

  // Attach click listener on strike rows
  listEl.querySelectorAll('.pvo-strike-row').forEach(row => {
    row.addEventListener('click', async () => {
      const stk = parseFloat(row.getAttribute('data-strike'));
      if (stk && stk !== activeStrike) {
        activeStrike = stk;
        await loadData();
        const container = document.querySelector('.pvo-container');
        if (container) updateView(container);
      }
    });
  });

  // Auto-scroll inside list container only (never scroll window)
  const selRow = listEl.querySelector('.pvo-strike-row.selected');
  if (selRow && listEl) {
    listEl.scrollTop = selRow.offsetTop - listEl.clientHeight / 2;
  }
}

function attachEventListeners(container) {
  // 1. Symbol change
  const symSelect = container.querySelector('#pvo-symbol-select');
  if (symSelect) {
    symSelect.addEventListener('change', async (e) => {
      activeSymbol = e.target.value;
      activeStrike = null;
      await loadData();
      updateView(container);
    });
  }

  const symPrev = container.querySelector('#pvo-sym-prev');
  const symNext = container.querySelector('#pvo-sym-next');
  const symbols = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY'];
  if (symPrev) {
    symPrev.addEventListener('click', async () => {
      const idx = symbols.indexOf(activeSymbol);
      activeSymbol = symbols[(idx - 1 + symbols.length) % symbols.length];
      if (symSelect) symSelect.value = activeSymbol;
      activeStrike = null;
      await loadData();
      updateView(container);
    });
  }
  if (symNext) {
    symNext.addEventListener('click', async () => {
      const idx = symbols.indexOf(activeSymbol);
      activeSymbol = symbols[(idx + 1) % symbols.length];
      if (symSelect) symSelect.value = activeSymbol;
      activeStrike = null;
      await loadData();
      updateView(container);
    });
  }

  // 2. Mode toggle
  const btnLive = container.querySelector('#pvo-btn-live');
  const btnHist = container.querySelector('#pvo-btn-hist');
  const dateGroup = container.querySelector('#pvo-date-group');

  if (btnLive) {
    btnLive.addEventListener('click', async () => {
      activeMode = 'LIVE';
      btnLive.classList.add('active');
      btnHist.classList.remove('active');
      if (dateGroup) dateGroup.classList.add('hidden');
      await loadData();
      updateView(container);
    });
  }

  if (btnHist) {
    btnHist.addEventListener('click', async () => {
      activeMode = 'HISTORICAL';
      btnHist.classList.add('active');
      btnLive.classList.remove('active');
      if (dateGroup) dateGroup.classList.remove('hidden');
      if (!activeDate && availableDates.length > 0) activeDate = availableDates[0];
      await loadData();
      updateView(container);
    });
  }

  // 3. Date select
  const dateSelect = container.querySelector('#pvo-date-select');
  if (dateSelect) {
    dateSelect.addEventListener('change', async (e) => {
      activeDate = e.target.value;
      await loadData();
      updateView(container);
    });
  }

  const datePrev = container.querySelector('#pvo-date-prev');
  const dateNext = container.querySelector('#pvo-date-next');
  if (datePrev) {
    datePrev.addEventListener('click', async () => {
      const idx = availableDates.indexOf(activeDate);
      if (idx < availableDates.length - 1) {
        activeDate = availableDates[idx + 1];
        if (dateSelect) dateSelect.value = activeDate;
        await loadData();
        updateView(container);
      }
    });
  }
  if (dateNext) {
    dateNext.addEventListener('click', async () => {
      const idx = availableDates.indexOf(activeDate);
      if (idx > 0) {
        activeDate = availableDates[idx - 1];
        if (dateSelect) dateSelect.value = activeDate;
        await loadData();
        updateView(container);
      }
    });
  }

  // 4. Timeframe buttons
  container.querySelectorAll('.pvo-tf-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      activeInterval = parseInt(btn.getAttribute('data-tf'), 10);
      container.querySelectorAll('.pvo-tf-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      await loadData();
      updateView(container);
    });
  });

  // Global window resize
  window.addEventListener('resize', () => {
    renderAllCharts();
  });
}

function renderAllCharts() {
  const series = chartData.series || [];
  renderCard1('pvo-svg-wrap-1', series);
  renderCard2('pvo-svg-wrap-2', series);
  renderCard3('pvo-svg-wrap-3', series);
  renderCard4('pvo-svg-wrap-4', series);
  renderCard5('pvo-svg-wrap-5', series);
  renderCard6('pvo-svg-wrap-6', series);
}

// ==============================================================================
// 6 SVG CHART RENDERERS (High-DPI Vector Rendering with Synchronized Crosshairs)
// ==============================================================================

function getDims(containerId) {
  const el = document.getElementById(containerId);
  if (!el) return { w: 400, h: 260, padL: 45, padR: 50, padT: 20, padB: 30 };
  const w = el.clientWidth || 400;
  const h = el.clientHeight || 260;
  return { w, h, padL: 45, padR: 50, padT: 20, padB: 30 };
}

/**
 * Card 1: Price (Call vs Put)
 * Green CE Price vs Red PE Price with right axis tags
 */
function renderCard1(wrapId, series) {
  const container = document.getElementById(wrapId);
  if (!container) return;
  const { w, h, padL, padR, padT, padB } = getDims(wrapId);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  if (!series || series.length === 0) {
    container.innerHTML = renderEmptySVG(w, h, 'No Price Data');
    return;
  }

  const cePrices = series.map(d => d.ce_price);
  const pePrices = series.map(d => d.pe_price);
  const allPrices = [...cePrices, ...pePrices];

  let minP = Math.min(...allPrices);
  let maxP = Math.max(...allPrices);
  if (minP === maxP) { minP -= 10; maxP += 10; }
  const rangeP = (maxP - minP) * 1.1;
  const baseP = minP - rangeP * 0.05;

  const getX = (i) => padL + (i / Math.max(1, series.length - 1)) * innerW;
  const getY = (val) => padT + innerH - ((val - baseP) / rangeP) * innerH;

  const cePath = makeLinePath(series, (d, i) => [getX(i), getY(d.ce_price)]);
  const pePath = makeLinePath(series, (d, i) => [getX(i), getY(d.pe_price)]);

  const lastCe = cePrices[cePrices.length - 1] || 0;
  const lastPe = pePrices[pePrices.length - 1] || 0;

  const yCe = getY(lastCe);
  const yPe = getY(lastPe);

  const crosshairX = (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < series.length) ? getX(hoverIdx) : null;

  container.innerHTML = `
    <svg width="${w}" height="${h}" class="pvo-svg" data-wrap="${wrapId}">
      <rect width="${w}" height="${h}" fill="#0a0e17" />
      ${renderGrid(padL, padR, padT, padB, innerW, innerH, series)}
      
      <!-- Right Y-Axis Price Labels -->
      <text x="${w - 8}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">₹${Math.round(maxP)}</text>
      <text x="${w - 8}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">₹${Math.round((maxP + minP) / 2)}</text>
      <text x="${w - 8}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">₹${Math.round(minP)}</text>

      <!-- CE Price Curve (Green) -->
      <path d="${cePath}" fill="none" stroke="#10b981" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- PE Price Curve (Red) -->
      <path d="${pePath}" fill="none" stroke="#ef4444" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- Right Price Axis Tags -->
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yCe - 8))})">
        <rect width="44" height="16" rx="3" fill="#10b981" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${lastCe.toFixed(1)}</text>
      </g>
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yPe - 8))})">
        <rect width="44" height="16" rx="3" fill="#ef4444" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${lastPe.toFixed(1)}</text>
      </g>

      ${renderCrosshair(crosshairX, padT, innerH)}
      ${renderInteractiveOverlay(w, h, padL, innerW, series.length)}
    </svg>
  `;

  bindCrosshairHover(container, series);
}

/**
 * Card 2: Straddle Price + PCR
 * Blue Straddle combined premium + White/Slate PCR
 */
function renderCard2(wrapId, series) {
  const container = document.getElementById(wrapId);
  if (!container) return;
  const { w, h, padL, padR, padT, padB } = getDims(wrapId);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  if (!series || series.length === 0) {
    container.innerHTML = renderEmptySVG(w, h, 'No Straddle Data');
    return;
  }

  const straddles = series.map(d => d.straddle_price);
  const pcrs = series.map(d => d.pcr);

  let minS = Math.min(...straddles);
  let maxS = Math.max(...straddles);
  if (minS === maxS) { minS -= 10; maxS += 10; }
  const rangeS = (maxS - minS) * 1.1;
  const baseS = minS - rangeS * 0.05;

  let minPCR = Math.min(...pcrs);
  let maxPCR = Math.max(...pcrs);
  if (minPCR === maxPCR) { minPCR -= 0.2; maxPCR += 0.2; }
  const rangePCR = Math.max(0.1, (maxPCR - minPCR) * 1.2);
  const basePCR = Math.max(0, minPCR - rangePCR * 0.05);

  const getX = (i) => padL + (i / Math.max(1, series.length - 1)) * innerW;
  const getYS = (val) => padT + innerH - ((val - baseS) / rangeS) * innerH;
  const getYPCR = (val) => padT + innerH - ((val - basePCR) / rangePCR) * innerH;

  const sPath = makeLinePath(series, (d, i) => [getX(i), getYS(d.straddle_price)]);
  const pcrPath = makeLinePath(series, (d, i) => [getX(i), getYPCR(d.pcr)]);

  const lastS = straddles[straddles.length - 1] || 0;
  const lastPCR = pcrs[pcrs.length - 1] || 0;

  const yS = getYS(lastS);
  const yPCR = getYPCR(lastPCR);
  const crosshairX = (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < series.length) ? getX(hoverIdx) : null;

  container.innerHTML = `
    <svg width="${w}" height="${h}" class="pvo-svg" data-wrap="${wrapId}">
      <rect width="${w}" height="${h}" fill="#0a0e17" />
      ${renderGrid(padL, padR, padT, padB, innerW, innerH, series)}
      
      <!-- Left Y-Axis PCR Labels -->
      <text x="${padL - 6}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">${maxPCR.toFixed(2)}</text>
      <text x="${padL - 6}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">${((maxPCR + minPCR) / 2).toFixed(2)}</text>
      <text x="${padL - 6}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">${minPCR.toFixed(2)}</text>

      <!-- Right Y-Axis Straddle Labels -->
      <text x="${w - 8}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">₹${Math.round(maxS)}</text>
      <text x="${w - 8}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">₹${Math.round((maxS + minS) / 2)}</text>
      <text x="${w - 8}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">₹${Math.round(minS)}</text>

      <!-- PCR Curve (Slate/Dotted) -->
      <path d="${pcrPath}" fill="none" stroke="#64748b" stroke-width="1.5" stroke-dasharray="3,3" />

      <!-- Straddle Curve (Cyan/Blue) -->
      <path d="${sPath}" fill="none" stroke="#38bdf8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- Left PCR Tag -->
      <g transform="translate(${padL - 38}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yPCR - 8))})">
        <rect width="36" height="16" rx="3" fill="#334155" />
        <text x="18" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${lastPCR.toFixed(2)}</text>
      </g>

      <!-- Right Straddle Tag -->
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yS - 8))})">
        <rect width="44" height="16" rx="3" fill="#0284c7" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${lastS.toFixed(1)}</text>
      </g>

      ${renderCrosshair(crosshairX, padT, innerH)}
      ${renderInteractiveOverlay(w, h, padL, innerW, series.length)}
    </svg>
  `;

  bindCrosshairHover(container, series);
}

/**
 * Card 3: OI (Call vs Put)
 * Green CE OI vs Red PE OI (in Lakhs / Crores)
 */
function renderCard3(wrapId, series) {
  const container = document.getElementById(wrapId);
  if (!container) return;
  const { w, h, padL, padR, padT, padB } = getDims(wrapId);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  if (!series || series.length === 0) {
    container.innerHTML = renderEmptySVG(w, h, 'No OI Data');
    return;
  }

  const ceOIs = series.map(d => d.ce_oi);
  const peOIs = series.map(d => d.pe_oi);
  const allOIs = [...ceOIs, ...peOIs];

  let minOI = Math.min(...allOIs);
  let maxOI = Math.max(...allOIs);
  if (minOI === maxOI) { minOI = 0; maxOI += 100000; }
  const rangeOI = (maxOI - minOI) * 1.1;
  const baseOI = Math.max(0, minOI - rangeOI * 0.05);

  const getX = (i) => padL + (i / Math.max(1, series.length - 1)) * innerW;
  const getY = (val) => padT + innerH - ((val - baseOI) / rangeOI) * innerH;

  const cePath = makeLinePath(series, (d, i) => [getX(i), getY(d.ce_oi)]);
  const pePath = makeLinePath(series, (d, i) => [getX(i), getY(d.pe_oi)]);

  const lastCeOI = ceOIs[ceOIs.length - 1] || 0;
  const lastPeOI = peOIs[peOIs.length - 1] || 0;
  const yCe = getY(lastCeOI);
  const yPe = getY(lastPeOI);

  const crosshairX = (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < series.length) ? getX(hoverIdx) : null;

  container.innerHTML = `
    <svg width="${w}" height="${h}" class="pvo-svg" data-wrap="${wrapId}">
      <rect width="${w}" height="${h}" fill="#0a0e17" />
      ${renderGrid(padL, padR, padT, padB, innerW, innerH, series)}
      
      <!-- Right Y-Axis OI Labels -->
      <text x="${w - 8}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(maxOI)}</text>
      <text x="${w - 8}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">${formatCompactOI((maxOI + minOI) / 2)}</text>
      <text x="${w - 8}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(minOI)}</text>

      <!-- CE OI Curve (Green) -->
      <path d="${cePath}" fill="none" stroke="#10b981" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- PE OI Curve (Red) -->
      <path d="${pePath}" fill="none" stroke="#ef4444" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- Right OI Tags -->
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yCe - 8))})">
        <rect width="44" height="16" rx="3" fill="#10b981" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${formatCompactOI(lastCeOI)}</text>
      </g>
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yPe - 8))})">
        <rect width="44" height="16" rx="3" fill="#ef4444" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${formatCompactOI(lastPeOI)}</text>
      </g>

      ${renderCrosshair(crosshairX, padT, innerH)}
      ${renderInteractiveOverlay(w, h, padL, innerW, series.length)}
    </svg>
  `;

  bindCrosshairHover(container, series);
}

/**
 * Card 4: OI Change (Call vs Put)
 * Net additions / liquidations with zero line
 */
function renderCard4(wrapId, series) {
  const container = document.getElementById(wrapId);
  if (!container) return;
  const { w, h, padL, padR, padT, padB } = getDims(wrapId);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  if (!series || series.length === 0) {
    container.innerHTML = renderEmptySVG(w, h, 'No OI Change Data');
    return;
  }

  const ceChgs = series.map(d => d.ce_oi_chg);
  const peChgs = series.map(d => d.pe_oi_chg);
  const allChgs = [...ceChgs, ...peChgs, 0];

  let minChg = Math.min(...allChgs);
  let maxChg = Math.max(...allChgs);
  if (minChg === maxChg) { minChg = -10000; maxChg = 10000; }
  const rangeChg = (maxChg - minChg) * 1.15;
  const baseChg = minChg - rangeChg * 0.05;

  const getX = (i) => padL + (i / Math.max(1, series.length - 1)) * innerW;
  const getY = (val) => padT + innerH - ((val - baseChg) / rangeChg) * innerH;

  const cePath = makeLinePath(series, (d, i) => [getX(i), getY(d.ce_oi_chg)]);
  const pePath = makeLinePath(series, (d, i) => [getX(i), getY(d.pe_oi_chg)]);
  const zeroY = getY(0);

  const lastCeChg = ceChgs[ceChgs.length - 1] || 0;
  const lastPeChg = peChgs[peChgs.length - 1] || 0;
  const yCe = getY(lastCeChg);
  const yPe = getY(lastPeChg);

  const crosshairX = (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < series.length) ? getX(hoverIdx) : null;

  container.innerHTML = `
    <svg width="${w}" height="${h}" class="pvo-svg" data-wrap="${wrapId}">
      <rect width="${w}" height="${h}" fill="#0a0e17" />
      ${renderGrid(padL, padR, padT, padB, innerW, innerH, series)}

      <!-- Zero Line -->
      <line x1="${padL}" y1="${zeroY}" x2="${padL + innerW}" y2="${zeroY}" stroke="#334155" stroke-width="1.5" stroke-dasharray="2,2" />
      
      <!-- Right Y-Axis OI Change Labels -->
      <text x="${w - 8}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(maxChg)}</text>
      <text x="${w - 8}" y="${zeroY - 4}" text-anchor="end" class="pvo-axis-text">0</text>
      <text x="${w - 8}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(minChg)}</text>

      <!-- CE OI Change Curve (Green) -->
      <path d="${cePath}" fill="none" stroke="#10b981" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- PE OI Change Curve (Red) -->
      <path d="${pePath}" fill="none" stroke="#ef4444" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- Right OI Change Tags -->
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yCe - 8))})">
        <rect width="44" height="16" rx="3" fill="#10b981" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${(lastCeChg >= 0 ? '+' : '') + formatCompactOI(lastCeChg)}</text>
      </g>
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yPe - 8))})">
        <rect width="44" height="16" rx="3" fill="#ef4444" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${(lastPeChg >= 0 ? '+' : '') + formatCompactOI(lastPeChg)}</text>
      </g>

      ${renderCrosshair(crosshairX, padT, innerH)}
      ${renderInteractiveOverlay(w, h, padL, innerW, series.length)}
    </svg>
  `;

  bindCrosshairHover(container, series);
}

/**
 * Card 5: CE - Price vs OI (Dual Axis)
 * Left: Green CE Price | Right: Grey CE OI
 */
function renderCard5(wrapId, series) {
  const container = document.getElementById(wrapId);
  if (!container) return;
  const { w, h, padL, padR, padT, padB } = getDims(wrapId);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  if (!series || series.length === 0) {
    container.innerHTML = renderEmptySVG(w, h, 'No CE Data');
    return;
  }

  const cePrices = series.map(d => d.ce_price);
  const ceOIs = series.map(d => d.ce_oi);

  let minP = Math.min(...cePrices);
  let maxP = Math.max(...cePrices);
  if (minP === maxP) { minP -= 10; maxP += 10; }
  const rangeP = (maxP - minP) * 1.1;
  const baseP = minP - rangeP * 0.05;

  let minOI = Math.min(...ceOIs);
  let maxOI = Math.max(...ceOIs);
  if (minOI === maxOI) { minOI = 0; maxOI += 100000; }
  const rangeOI = (maxOI - minOI) * 1.1;
  const baseOI = Math.max(0, minOI - rangeOI * 0.05);

  const getX = (i) => padL + (i / Math.max(1, series.length - 1)) * innerW;
  const getYP = (val) => padT + innerH - ((val - baseP) / rangeP) * innerH;
  const getYOI = (val) => padT + innerH - ((val - baseOI) / rangeOI) * innerH;

  const pricePath = makeLinePath(series, (d, i) => [getX(i), getYP(d.ce_price)]);
  const oiPath = makeLinePath(series, (d, i) => [getX(i), getYOI(d.ce_oi)]);

  const lastP = cePrices[cePrices.length - 1] || 0;
  const lastOI = ceOIs[ceOIs.length - 1] || 0;
  const yP = getYP(lastP);
  const yOI = getYOI(lastOI);

  const crosshairX = (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < series.length) ? getX(hoverIdx) : null;

  container.innerHTML = `
    <svg width="${w}" height="${h}" class="pvo-svg" data-wrap="${wrapId}">
      <rect width="${w}" height="${h}" fill="#0a0e17" />
      ${renderGrid(padL, padR, padT, padB, innerW, innerH, series)}
      
      <!-- Left Y-Axis Price Labels -->
      <text x="${padL - 6}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">₹${Math.round(maxP)}</text>
      <text x="${padL - 6}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">₹${Math.round((maxP + minP) / 2)}</text>
      <text x="${padL - 6}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">₹${Math.round(minP)}</text>

      <!-- Right Y-Axis OI Labels -->
      <text x="${w - 8}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(maxOI)}</text>
      <text x="${w - 8}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">${formatCompactOI((maxOI + minOI) / 2)}</text>
      <text x="${w - 8}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(minOI)}</text>

      <!-- CE OI Curve (Grey/White) -->
      <path d="${oiPath}" fill="none" stroke="#64748b" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />

      <!-- CE Price Curve (Green) -->
      <path d="${pricePath}" fill="none" stroke="#10b981" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- Left Price Tag -->
      <g transform="translate(${padL - 42}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yP - 8))})">
        <rect width="40" height="16" rx="3" fill="#10b981" />
        <text x="20" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${lastP.toFixed(1)}</text>
      </g>

      <!-- Right OI Tag -->
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yOI - 8))})">
        <rect width="44" height="16" rx="3" fill="#475569" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${formatCompactOI(lastOI)}</text>
      </g>

      ${renderCrosshair(crosshairX, padT, innerH)}
      ${renderInteractiveOverlay(w, h, padL, innerW, series.length)}
    </svg>
  `;

  bindCrosshairHover(container, series);
}

/**
 * Card 6: PE - Price vs OI (Dual Axis)
 * Left: Red PE Price | Right: Grey PE OI
 */
function renderCard6(wrapId, series) {
  const container = document.getElementById(wrapId);
  if (!container) return;
  const { w, h, padL, padR, padT, padB } = getDims(wrapId);
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  if (!series || series.length === 0) {
    container.innerHTML = renderEmptySVG(w, h, 'No PE Data');
    return;
  }

  const pePrices = series.map(d => d.pe_price);
  const peOIs = series.map(d => d.pe_oi);

  let minP = Math.min(...pePrices);
  let maxP = Math.max(...pePrices);
  if (minP === maxP) { minP -= 10; maxP += 10; }
  const rangeP = (maxP - minP) * 1.1;
  const baseP = minP - rangeP * 0.05;

  let minOI = Math.min(...peOIs);
  let maxOI = Math.max(...peOIs);
  if (minOI === maxOI) { minOI = 0; maxOI += 100000; }
  const rangeOI = (maxOI - minOI) * 1.1;
  const baseOI = Math.max(0, minOI - rangeOI * 0.05);

  const getX = (i) => padL + (i / Math.max(1, series.length - 1)) * innerW;
  const getYP = (val) => padT + innerH - ((val - baseP) / rangeP) * innerH;
  const getYOI = (val) => padT + innerH - ((val - baseOI) / rangeOI) * innerH;

  const pricePath = makeLinePath(series, (d, i) => [getX(i), getYP(d.pe_price)]);
  const oiPath = makeLinePath(series, (d, i) => [getX(i), getYOI(d.pe_oi)]);

  const lastP = pePrices[pePrices.length - 1] || 0;
  const lastOI = peOIs[peOIs.length - 1] || 0;
  const yP = getYP(lastP);
  const yOI = getYOI(lastOI);

  const crosshairX = (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < series.length) ? getX(hoverIdx) : null;

  container.innerHTML = `
    <svg width="${w}" height="${h}" class="pvo-svg" data-wrap="${wrapId}">
      <rect width="${w}" height="${h}" fill="#0a0e17" />
      ${renderGrid(padL, padR, padT, padB, innerW, innerH, series)}
      
      <!-- Left Y-Axis Price Labels -->
      <text x="${padL - 6}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">₹${Math.round(maxP)}</text>
      <text x="${padL - 6}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">₹${Math.round((maxP + minP) / 2)}</text>
      <text x="${padL - 6}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">₹${Math.round(minP)}</text>

      <!-- Right Y-Axis OI Labels -->
      <text x="${w - 8}" y="${padT + 10}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(maxOI)}</text>
      <text x="${w - 8}" y="${padT + innerH / 2}" text-anchor="end" class="pvo-axis-text">${formatCompactOI((maxOI + minOI) / 2)}</text>
      <text x="${w - 8}" y="${padT + innerH}" text-anchor="end" class="pvo-axis-text">${formatCompactOI(minOI)}</text>

      <!-- PE OI Curve (Grey/White) -->
      <path d="${oiPath}" fill="none" stroke="#64748b" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />

      <!-- PE Price Curve (Red) -->
      <path d="${pricePath}" fill="none" stroke="#ef4444" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" />

      <!-- Left Price Tag -->
      <g transform="translate(${padL - 42}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yP - 8))})">
        <rect width="40" height="16" rx="3" fill="#ef4444" />
        <text x="20" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${lastP.toFixed(1)}</text>
      </g>

      <!-- Right OI Tag -->
      <g transform="translate(${w - 48}, ${Math.max(padT + 8, Math.min(padT + innerH - 8, yOI - 8))})">
        <rect width="44" height="16" rx="3" fill="#475569" />
        <text x="22" y="11" text-anchor="middle" fill="#ffffff" class="pvo-pill-text">${formatCompactOI(lastOI)}</text>
      </g>

      ${renderCrosshair(crosshairX, padT, innerH)}
      ${renderInteractiveOverlay(w, h, padL, innerW, series.length)}
    </svg>
  `;

  bindCrosshairHover(container, series);
}

// ==============================================================================
// HELPER UTILITIES: PATHS, GRIDS, CROSSHAIRS & TOOLTIPS
// ==============================================================================

function makeLinePath(series, coordFn) {
  if (!series || series.length === 0) return '';
  let path = '';
  for (let i = 0; i < series.length; i++) {
    const [x, y] = coordFn(series[i], i);
    if (isNaN(x) || isNaN(y)) continue;
    path += (i === 0 ? `M ${x.toFixed(1)} ${y.toFixed(1)}` : ` L ${x.toFixed(1)} ${y.toFixed(1)}`);
  }
  return path;
}

function renderGrid(padL, padR, padT, padB, innerW, innerH, series) {
  const horizontalLines = [0.25, 0.5, 0.75].map(ratio => {
    const y = padT + innerH * ratio;
    return `<line x1="${padL}" y1="${y}" x2="${padL + innerW}" y2="${y}" stroke="rgba(255,255,255,0.05)" stroke-width="1" />`;
  }).join('');

  // X Axis markers (09:30, 11:30, 13:30, 15:30)
  const timeIndices = [
    0,
    Math.floor(series.length * 0.25),
    Math.floor(series.length * 0.5),
    Math.floor(series.length * 0.75),
    series.length - 1
  ];

  const xMarkers = timeIndices.map(idx => {
    if (!series[idx]) return '';
    const x = padL + (idx / Math.max(1, series.length - 1)) * innerW;
    const timeLabel = series[idx].time || '';
    return `
      <line x1="${x}" y1="${padT}" x2="${x}" y2="${padT + innerH}" stroke="rgba(255,255,255,0.04)" stroke-width="1" stroke-dasharray="2,2" />
      <text x="${x}" y="${padT + innerH + 18}" text-anchor="middle" class="pvo-axis-text">${timeLabel}</text>
    `;
  }).join('');

  return `${horizontalLines}${xMarkers}`;
}

function renderCrosshair(x, padT, innerH) {
  if (x === null || isNaN(x)) return '';
  return `
    <line x1="${x}" y1="${padT}" x2="${x}" y2="${padT + innerH}" stroke="#38bdf8" stroke-width="1.5" stroke-dasharray="3,3" class="pvo-crosshair-hairline" style="pointer-events: none;" />
  `;
}

function renderInteractiveOverlay(w, h, padL, innerW, totalPoints) {
  return `
    <rect class="pvo-hover-overlay" x="${padL}" y="0" width="${innerW}" height="${h}" fill="rgba(0,0,0,0.001)" pointer-events="all" style="cursor: crosshair; pointer-events: all;" />
  `;
}

function bindCrosshairHover(container, series) {
  const overlay = container.querySelector('.pvo-hover-overlay');
  if (!overlay) return;

  overlay.addEventListener('mousemove', (e) => {
    const rect = overlay.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const pct = Math.max(0, Math.min(1, x / rect.width));
    const idx = Math.min(series.length - 1, Math.floor(pct * series.length));

    hoverIdx = idx;
    updateCrosshairPosition(e, series[idx]);
  });

  overlay.addEventListener('mouseleave', () => {
    hoverIdx = null;
    hideCrosshairs();
  });
}

function updateCrosshairPosition(e, point) {
  if (!point) return;

  // Re-render hair lines across all charts
  document.querySelectorAll('.pvo-crosshair-hairline').forEach(el => el.remove());

  document.querySelectorAll('.pvo-svg').forEach(svg => {
    const wrapId = svg.getAttribute('data-wrap');
    const { w, padL, padR, padT, innerH } = getDims(wrapId);
    const innerW = w - padL - padR;
    const series = chartData.series || [];
    if (series.length > 0 && hoverIdx !== null) {
      const x = padL + (hoverIdx / Math.max(1, series.length - 1)) * innerW;
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      line.setAttribute('x1', x);
      line.setAttribute('y1', padT);
      line.setAttribute('x2', x);
      line.setAttribute('y2', padT + innerH);
      line.setAttribute('stroke', '#38bdf8');
      line.setAttribute('stroke-width', '1.5');
      line.setAttribute('stroke-dasharray', '3,3');
      line.setAttribute('class', 'pvo-crosshair-hairline');
      line.style.pointerEvents = 'none';
      svg.appendChild(line);
    }
  });

  // Render Synchronized Tooltip
  showHUDTooltip(e, point);
}

function showHUDTooltip(e, p) {
  const tooltip = document.getElementById('pvo-hud-tooltip');
  if (!tooltip) return;

  const cePchg = (p.ce_oi_chg >= 0 ? '+' : '') + formatCompactOI(p.ce_oi_chg);
  const pePchg = (p.pe_oi_chg >= 0 ? '+' : '') + formatCompactOI(p.pe_oi_chg);

  // Sentiment analysis
  let insight = "Neutral Positioning";
  if (p.ce_oi_chg > p.pe_oi_chg && p.ce_price < p.pe_price) {
    insight = "Call Writing Wall Dominating (Bearish Resistance)";
  } else if (p.pe_oi_chg > p.ce_oi_chg && p.pe_price < p.ce_price) {
    insight = "Put Writing Support Cushion (Bullish Floor)";
  } else if (p.ce_price > p.pe_price && p.pcr > 1.2) {
    insight = "Call Momentum / Bulls Expanding";
  }

  tooltip.innerHTML = `
    <div class="pvo-hud-header">
      <span class="pvo-hud-time">🕒 ${p.time || '--:--'}</span>
      <span class="pvo-hud-strike-tag">${activeStrike} Matrix</span>
    </div>

    <div class="pvo-hud-grid">
      <div class="pvo-hud-cell">
        <span class="pvo-hud-k">CE Price</span>
        <span class="pvo-hud-v mono text-green">₹${p.ce_price.toFixed(2)}</span>
      </div>
      <div class="pvo-hud-cell">
        <span class="pvo-hud-k">PE Price</span>
        <span class="pvo-hud-v mono text-red">₹${p.pe_price.toFixed(2)}</span>
      </div>
      <div class="pvo-hud-cell">
        <span class="pvo-hud-k">Straddle Premium</span>
        <span class="pvo-hud-v mono text-cyan">₹${p.straddle_price.toFixed(2)}</span>
      </div>
      <div class="pvo-hud-cell">
        <span class="pvo-hud-k">Strike PCR</span>
        <span class="pvo-hud-v mono text-white">${p.pcr.toFixed(3)}</span>
      </div>
      <div class="pvo-hud-cell">
        <span class="pvo-hud-k">CE Open Interest</span>
        <span class="pvo-hud-v mono text-green">${formatCompactOI(p.ce_oi)} (${cePchg})</span>
      </div>
      <div class="pvo-hud-cell">
        <span class="pvo-hud-k">PE Open Interest</span>
        <span class="pvo-hud-v mono text-red">${formatCompactOI(p.pe_oi)} (${pePchg})</span>
      </div>
    </div>

    <div class="pvo-hud-insight">
      <span class="pvo-insight-bulb">💡</span>
      <span class="pvo-insight-txt">${insight}</span>
    </div>
  `;

  tooltip.classList.remove('hidden');
  positionTooltip(e);
}

function positionTooltip(e) {
  const tooltip = document.getElementById('pvo-hud-tooltip');
  if (!tooltip) return;

  const pad = 16;
  let x = e.clientX + pad;
  let y = e.clientY + pad;

  if (x + 320 > window.innerWidth) {
    x = e.clientX - 330;
  }
  if (y + 220 > window.innerHeight) {
    y = e.clientY - 230;
  }

  tooltip.style.left = `${x}px`;
  tooltip.style.top = `${y}px`;
}

function hideCrosshairs() {
  document.querySelectorAll('.pvo-crosshair-hairline').forEach(el => el.remove());
  const tooltip = document.getElementById('pvo-hud-tooltip');
  if (tooltip) tooltip.classList.add('hidden');
}

function renderEmptySVG(w, h, msg) {
  return `
    <svg width="${w}" height="${h}" class="pvo-svg">
      <rect width="${w}" height="${h}" fill="#0a0e17" />
      <text x="${w / 2}" y="${h / 2}" text-anchor="middle" fill="#475569" font-size="12" font-family="var(--font-mono)">
        ${msg}
      </text>
    </svg>
  `;
}

function formatCompactOI(val) {
  if (val === null || val === undefined) return '0';
  const abs = Math.abs(val);
  const sign = val < 0 ? '-' : '';
  if (abs >= 10000000) {
    return sign + (abs / 10000000).toFixed(2) + 'Cr';
  } else if (abs >= 100000) {
    return sign + (abs / 100000).toFixed(2) + 'L';
  } else if (abs >= 1000) {
    return sign + (abs / 1000).toFixed(1) + 'k';
  }
  return sign + Math.round(abs);
}

function formatDisplayDate(dateStr) {
  if (!dateStr) return '';
  try {
    const [y, m, d] = dateStr.split('-');
    const date = new Date(parseInt(y), parseInt(m) - 1, parseInt(d));
    return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  } catch (e) {
    return dateStr;
  }
}

/**
 * Confluence Signal Radar & Institutional Dual-Regime Trade Recommendation Engine
 * Adheres to UI Design Agent & Backend Architectural Guidelines.
 * Features:
 * - Dynamic Regime Classification:
 *   - 🛡️ SELLER REGIME: When market is uncertain, choppy, or mild drift (Earn by Theta Decay & Safety Cushions)
 *   - 🚀 BUYER REGIME: When market is strongly trending or breakout velocity (Explode on Delta Acceleration)
 * - Interactive Mode Selectors: [🔥 AI Top Pick] [🛡️ Option Seller (Decay)] [🎯 Option Buyer (Momentum)]
 * - Real live strike execution parameters, lot sizes, ₹ profit/loss calculations, and daily theta decay.
 * - Dual-Symbol Simultaneous Grid (NIFTY & BANKNIFTY / FINNIFTY & MIDCPNIFTY).
 */
import { store } from '../state.js';
import { renderAtmSignalsTable } from './atm_signals_table.js?v=4.5.0';

// Interactive tab state per symbol: 'TOP' | 'SELLER' | 'BUYER'
if (!window._signalTabState) {
  window._signalTabState = {};
}

export function renderSignalRadar(container) {
  const state = store.getState();
  const s1 = state.symbol1;
  const s2 = state.symbol2;
  const sig1 = state.signals1?.data || state.signals1 || {};
  const sig2 = state.signals2?.data || state.signals2 || {};
  const spot1 = state.oiData1?.spot_price || sig1.spot_price || 0;
  const spot2 = state.oiData2?.spot_price || sig2.spot_price || 0;

  container.innerHTML = `
    <!-- Top Continuous Live ATM +- 1 Signals Table (PineScript + Option Chain) -->
    <div id="radar-atm-signals-mount"></div>

    <div class="dual-symbol-grid">
      <!-- COLUMN 1: SYMBOL 1 (NIFTY by default) -->
      <div class="symbol-column">
        ${renderSymbolSignalBlock(s1, sig1, spot1)}
      </div>

      <!-- COLUMN 2: SYMBOL 2 (BANKNIFTY by default) -->
      <div class="symbol-column">
        ${renderSymbolSignalBlock(s2, sig2, spot2)}
      </div>
    </div>
  `;

  // Mount Continuous Live ATM +- 1 Signals Table
  const atmMount = container.querySelector('#radar-atm-signals-mount');
  if (atmMount) {
    renderAtmSignalsTable(atmMount);
  }


  // Attach interactive tab listeners
  container.querySelectorAll('.strat-tab-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      const sym = btn.getAttribute('data-sym');
      const mode = btn.getAttribute('data-mode');
      if (sym && mode) {
        window._signalTabState[sym] = mode;
        renderSignalRadar(container);
      }
    });
  });
}

function renderSymbolSignalBlock(symbol, signals, spot) {
  const conf = signals.confluence_score || 50.0;
  const dir = signals.direction || 'NEUTRAL';
  const stateLabel = signals.operational_state || 'WATCH';
  const activeRegime = signals.active_regime || 'SELLER_REGIME';
  const certaintyPct = signals.market_certainty_pct || 50.0;
  const regimeTitle = signals.regime_title || 'UNCERTAIN / RANGE-BOUND (SELLER DECAY ADVANTAGE)';
  const regimeDesc = signals.regime_description || 'Market direction is uncertain. Theta decay & safety buffers provide statistical edge.';
  const lotSize = signals.lot_size || (symbol === 'BANKNIFTY' ? 30 : 75);

  const topRec = signals.top_recommendation || {};
  const sellerStrat = signals.seller_strategy || {};
  const buyerStrat = signals.buyer_strategy || {};

  const factors = signals.factors || {
    positioning_score: 50.0,
    price_action_score: 50.0,
    wall_proximity_score: 50.0,
    straddle_decay_score: 50.0,
  };

  const isBull = dir === 'BULLISH';
  const isBear = dir === 'BEARISH';
  const badgeClass = isBull ? 'badge-bull-lg' : isBear ? 'badge-bear-lg' : 'badge-neut-lg';

  // Active View Tab for this symbol
  const activeTab = window._signalTabState[symbol] || 'TOP';

  // Determine which strategy payload to display in the main card
  let activeStrategy = null;
  let activeCardType = 'SELLER';
  let activeCardTitle = '';

  if (activeTab === 'SELLER') {
    activeStrategy = sellerStrat;
    activeCardType = 'SELLER';
    activeCardTitle = '🛡️ OPTION SELLER STRATEGY (DECAY & BUFFER ADVANTAGE)';
  } else if (activeTab === 'BUYER') {
    activeStrategy = buyerStrat;
    activeCardType = 'BUYER';
    activeCardTitle = '🚀 OPTION BUYER STRATEGY (MOMENTUM VELOCITY)';
  } else {
    // TOP PICK
    if (activeRegime === 'BUYER_REGIME') {
      activeStrategy = buyerStrat;
      activeCardType = 'BUYER';
      activeCardTitle = '🔥 AI TOP PICK: MOMENTUM BUYER EXPLOSION';
    } else {
      activeStrategy = sellerStrat;
      activeCardType = 'SELLER';
      activeCardTitle = '🔥 AI TOP PICK: HIGH-PROBABILITY SELLER DECAY';
    }
  }

  const isSellerRegime = activeRegime === 'SELLER_REGIME';

  return `
    <!-- Column Header -->
    <div class="symbol-col-header">
      <div class="symbol-col-title">
        <span>⚡</span>
        <span>${symbol} SIGNAL & TRADE RADAR</span>
        <span class="logo-badge" style="color: #10b981;">● LIVE</span>
      </div>
      <div class="symbol-col-spot">
        SPOT: ${spot ? spot.toLocaleString('en-IN', { minimumFractionDigits: 1 }) : '--'}
      </div>
    </div>

    <!-- Dual-Regime Market Status Banner -->
    <div class="regime-banner ${isSellerRegime ? 'regime-seller-banner' : 'regime-buyer-banner'}">
      <div class="regime-banner-header">
        <div class="regime-banner-title">
          <span>${isSellerRegime ? '🛡️' : '🚀'}</span>
          <span>${regimeTitle}</span>
        </div>
        <div class="regime-certainty-badge">
          CERTAINTY: <strong>${certaintyPct.toFixed(0)}%</strong>
        </div>
      </div>
      <div class="regime-banner-desc">${regimeDesc}</div>
    </div>

    <!-- Confluence Radar Radial & Factors -->
    <div class="glass-panel confluence-box">
      <div class="panel-title" style="margin-bottom: 0;">
        <span>🎯</span>
        <span>CONFLUENCE SCORE & RADAR</span>
      </div>

      <!-- Radial Dial -->
      <div class="confluence-radial">
        <svg width="140" height="140" viewBox="0 0 140 140">
          <circle cx="70" cy="70" r="54" fill="none" stroke="rgba(255,255,255,0.06)" stroke-width="12" />
          <circle 
            cx="70" cy="70" r="54" 
            fill="none" 
            stroke="${isBull ? '#10b981' : isBear ? '#ef4444' : '#f59e0b'}" 
            stroke-width="12"
            stroke-dasharray="339"
            stroke-dashoffset="${339 - (339 * conf) / 100}"
            stroke-linecap="round"
            transform="rotate(-90 70 70)"
            style="transition: stroke-dashoffset 0.8s ease;"
          />
        </svg>
        <div style="position: absolute; display: flex; flex-direction: column; align-items: center;">
          <span class="radial-score" style="color: ${isBull ? '#10b981' : isBear ? '#ef4444' : '#f59e0b'}; font-size: 30px;">
            ${conf.toFixed(0)}
          </span>
          <span class="radial-label">OUT OF 100</span>
        </div>
      </div>

      <!-- Decision Badge -->
      <div class="direction-badge ${badgeClass}">
        ${dir} ${dir === 'BULLISH' ? '▲' : dir === 'BEARISH' ? '▼' : '◆'}
      </div>

      <div style="font-family: var(--font-mono); font-size: 11.5px; color: var(--text-secondary);">
        STATE: <strong style="color: var(--text-primary);">${stateLabel}</strong>
      </div>

      <!-- 4 Factor Breakdown -->
      <div class="factor-list">
        <div class="factor-item">
          <div class="factor-header">
            <span>POSITIONING (35%)</span>
            <span>${factors.positioning_score}%</span>
          </div>
          <div class="factor-bar-bg">
            <div class="factor-bar-fill" style="width: ${factors.positioning_score}%;"></div>
          </div>
        </div>

        <div class="factor-item">
          <div class="factor-header">
            <span>PRICE ACTION (30%)</span>
            <span>${factors.price_action_score}%</span>
          </div>
          <div class="factor-bar-bg">
            <div class="factor-bar-fill" style="width: ${factors.price_action_score}%;"></div>
          </div>
        </div>

        <div class="factor-item">
          <div class="factor-header">
            <span>WALL PROXIMITY (15%)</span>
            <span>${factors.wall_proximity_score}%</span>
          </div>
          <div class="factor-bar-bg">
            <div class="factor-bar-fill" style="width: ${factors.wall_proximity_score}%;"></div>
          </div>
        </div>

        <div class="factor-item">
          <div class="factor-header">
            <span>STRADDLE DECAY (20%)</span>
            <span>${factors.straddle_decay_score}%</span>
          </div>
          <div class="factor-bar-bg">
            <div class="factor-bar-fill" style="width: ${factors.straddle_decay_score}%;"></div>
          </div>
        </div>
      </div>
    </div>

    <!-- Trade Strategy Section: Multi-Mode Selector -->
    <div class="glass-panel" style="display: flex; flex-direction: column; gap: 12px;">
      <!-- Tab Selector Toolbar -->
      <div class="strategy-mode-tabs">
        <button class="strat-tab-btn ${activeTab === 'TOP' ? 'active' : ''}" data-sym="${symbol}" data-mode="TOP">
          🔥 AI Top Pick
        </button>
        <button class="strat-tab-btn ${activeTab === 'SELLER' ? 'active' : ''}" data-sym="${symbol}" data-mode="SELLER">
          🛡️ Option Seller (Decay)
        </button>
        <button class="strat-tab-btn ${activeTab === 'BUYER' ? 'active' : ''}" data-sym="${symbol}" data-mode="BUYER">
          🎯 Option Buyer (Momentum)
        </button>
      </div>

      <!-- Strategy Header -->
      <div class="panel-header" style="margin-bottom: 0;">
        <div class="panel-title" style="font-size: 11.5px;">
          <span>${activeCardType === 'SELLER' ? '🛡️' : '🚀'}</span>
          <span>${activeCardTitle}</span>
        </div>
        <span class="logo-badge" style="color: ${activeCardType === 'SELLER' ? '#10b981' : '#38bdf8'}; font-weight: 700;">
          LOT: ${lotSize} QTY
        </span>
      </div>

      <!-- Render Strategy Details -->
      ${activeCardType === 'SELLER' ? renderSellerCard(activeStrategy, lotSize) : renderBuyerCard(activeStrategy, lotSize)}

      <!-- Analytical Context -->
      <div class="strategy-context-box">
        <div class="context-row">
          <span class="context-lbl">MARKET REGIME:</span>
          <span class="context-val">${activeRegime.replace('_', ' ')}</span>
        </div>
        <div class="context-row">
          <span class="context-lbl">CONFIDENCE / CERTAINTY:</span>
          <span class="context-val" style="color: ${certaintyPct >= 65 ? '#10b981' : '#f59e0b'};">
            ${certaintyPct.toFixed(0)}% (${certaintyPct >= 65 ? 'High Conviction' : 'Range / Chop Mode'})
          </span>
        </div>
        <div class="context-row">
          <span class="context-lbl">EXECUTION TIP:</span>
          <span class="context-val" style="color: var(--text-secondary);">
            ${activeCardType === 'SELLER' ? 'Earns steady decay if market stays flat or drifts slightly.' : 'Needs momentum breakout to outpace daily theta.'}
          </span>
        </div>
      </div>
    </div>
  `;
}

function renderSellerCard(strat, lotSize) {
  if (!strat || !strat.name) {
    return `<div class="strategy-card">Awaiting option chain feed to compute exact seller strikes...</div>`;
  }

  const netCreditPts = strat.net_credit_pts || 0;
  const netCreditInr = strat.net_credit_inr || (netCreditPts * lotSize);
  const maxRiskInr = strat.max_risk_inr || 0;
  const dailyTheta = strat.daily_theta_decay_inr || 0;
  const pop = strat.probability_of_profit_pct || 75;

  return `
    <div class="strategy-card seller-card">
      <div class="strategy-title">
        <span>🛡️</span>
        <span>${strat.name}</span>
        <span class="pop-pill">POP: ${pop}%</span>
      </div>

      <!-- Action Legs -->
      <div class="strategy-legs" style="font-size: 13px; font-weight: 700; color: #10b981; line-height: 1.4;">
        ${strat.action}
      </div>

      <!-- 4-Grid Seller Financial Metrics -->
      <div class="strategy-grid">
        <div class="strategy-param">
          <div class="strategy-param-lbl">NET CREDIT (MAX PROFIT)</div>
          <div class="strategy-param-val text-bull" style="font-size: 13.5px;">
            ₹${netCreditPts.toFixed(2)} pts <span style="font-size: 11px; font-weight: 500;">(+₹${netCreditInr.toLocaleString('en-IN')})</span>
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">SAFETY CUSHION</div>
          <div class="strategy-param-val" style="font-size: 12px; color: #38bdf8;">
            ${strat.safety_cushion || 'At Support Wall'}
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">DAILY THETA DECAY</div>
          <div class="strategy-param-val text-bull" style="font-size: 12.5px;">
            +₹${dailyTheta.toLocaleString('en-IN')} / day
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">MAX RISK (DEFINED)</div>
          <div class="strategy-param-val text-bear" style="font-size: 12px;">
            ₹${maxRiskInr.toLocaleString('en-IN')} / lot
          </div>
        </div>
      </div>

      <!-- Execution Rules -->
      <div class="trade-rules-box">
        <div class="trade-rule-item">
          <span class="rule-icon">🎯</span>
          <span><strong>Target Exit:</strong> ${strat.target_rule || 'Exit at 70% decay'}</span>
        </div>
        <div class="trade-rule-item">
          <span class="rule-icon">🛑</span>
          <span><strong>Stop Loss:</strong> ${strat.stop_loss_rule || '1x Net Credit or Wall Breach'}</span>
        </div>
        <div class="trade-rule-item">
          <span class="rule-icon">💡</span>
          <span style="color: var(--text-secondary);">${strat.seller_rationale || 'High statistical edge.'}</span>
        </div>
      </div>
    </div>
  `;
}

function renderBuyerCard(strat, lotSize) {
  if (!strat || !strat.name) {
    return `<div class="strategy-card">Awaiting option chain feed to compute exact buyer strikes...</div>`;
  }

  const ltp = strat.ltp || 0;
  const rr = strat.risk_reward_ratio || '1 : 2.5';
  const delta = strat.delta !== undefined ? Math.abs(strat.delta) : 0.50;

  return `
    <div class="strategy-card buyer-card">
      <div class="strategy-title">
        <span>🚀</span>
        <span>${strat.name}</span>
        <span class="rr-pill">R : R = ${rr}</span>
      </div>

      <!-- Action -->
      <div class="strategy-legs" style="font-size: 13px; font-weight: 700; color: #38bdf8; line-height: 1.4;">
        ${strat.action}
      </div>

      <!-- 4-Grid Buyer Financial Metrics -->
      <div class="strategy-grid">
        <div class="strategy-param">
          <div class="strategy-param-lbl">ENTRY ZONE (LTP)</div>
          <div class="strategy-param-val" style="font-size: 13px; color: #ffffff;">
            ${strat.entry_zone || `₹${ltp.toFixed(2)}`}
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">DELTA RESPONSIVENESS</div>
          <div class="strategy-param-val" style="font-size: 13px; color: #38bdf8;">
            ${delta.toFixed(2)} <span style="font-size: 10px; color: var(--text-secondary);">(High Speed)</span>
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">TARGET 1 (1:1.5 RR)</div>
          <div class="strategy-param-val text-bull" style="font-size: 12px;">
            ${strat.target1 || '₹' + (ltp * 1.5).toFixed(1)}
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">STRICT STOP LOSS</div>
          <div class="strategy-param-val text-bear" style="font-size: 12px;">
            ${strat.stop_loss || '₹' + (ltp * 0.70).toFixed(1)}
          </div>
        </div>
      </div>

      <!-- Execution Rules & Catalyst -->
      <div class="trade-rules-box">
        <div class="trade-rule-item">
          <span class="rule-icon">🏁</span>
          <span><strong>Target 2 (Runner):</strong> ${strat.target2 || '₹' + (ltp * 2.2).toFixed(1)}</span>
        </div>
        <div class="trade-rule-item">
          <span class="rule-icon">⚡</span>
          <span><strong>Momentum Catalyst:</strong> ${strat.catalyst || 'Opposite writer unwinding'}</span>
        </div>
        <div class="trade-rule-item">
          <span class="rule-icon">💡</span>
          <span style="color: var(--text-secondary);">${strat.buyer_rationale || 'Delta expansion outpaces Theta.'}</span>
        </div>
      </div>
    </div>
  `;
}

/**
 * Institutional Smart Money & Defense Walls Component
 * Displays Simultaneous Dual Views:
 * - Default: NIFTY & BANKNIFTY side-by-side
 * - Secondary: FINNIFTY & MIDCPNIFTY side-by-side
 */
import { store } from '../state.js';

export function renderSmartMoney(container) {
  const state = store.getState();
  const s1 = state.symbol1;
  const s2 = state.symbol2;
  const sm1 = state.smartMoney1 || {};
  const sm2 = state.smartMoney2 || {};
  const oi1 = state.oiData1 || {};
  const oi2 = state.oiData2 || {};

  container.innerHTML = `
    <div class="dual-symbol-grid">
      <!-- COLUMN 1: SYMBOL 1 (NIFTY by default) -->
      <div class="symbol-column">
        ${renderSymbolSmartMoneyBlock(s1, sm1, oi1)}
      </div>

      <!-- COLUMN 2: SYMBOL 2 (BANKNIFTY by default) -->
      <div class="symbol-column">
        ${renderSymbolSmartMoneyBlock(s2, sm2, oi2)}
      </div>
    </div>
  `;
}

function renderSymbolSmartMoneyBlock(symbol, sm, oiData) {
  const walls = oiData.walls || {};
  const straddle = oiData.straddle || {};
  const spot = oiData.spot_price || 0;

  const conviction = sm.conviction_score || 50;
  const netFlow = sm.net_flow_cr || 0.0;
  const peFlow = sm.pe_flow_cr || 0.0;
  const ceFlow = sm.ce_flow_cr || 0.0;
  const bias = sm.bias || 'NEUTRAL';
  const label = sm.label || 'Balanced Institutional Positioning';

  const isBull = netFlow >= 0;

  return `
    <!-- Column Header -->
    <div class="symbol-col-header">
      <div class="symbol-col-title">
        <span>🌊</span>
        <span>${symbol} SMART MONEY FLOW</span>
        <span class="logo-badge" style="color: #10b981;">● LIVE</span>
      </div>
      <div class="symbol-col-spot">
        SPOT: ${spot ? spot.toLocaleString('en-IN', { minimumFractionDigits: 1 }) : '--'}
      </div>
    </div>

    <!-- Conviction Speedometer Card -->
    <div class="glass-panel confluence-box">
      <div class="panel-title" style="margin-bottom: 0;">
        <span>🎯</span>
        <span>INSTITUTIONAL CONVICTION</span>
      </div>

      <div class="confluence-radial">
        <svg width="140" height="140" viewBox="0 0 140 140">
          <circle cx="70" cy="70" r="54" fill="none" stroke="rgba(255,255,255,0.06)" stroke-width="12" />
          <circle 
            cx="70" cy="70" r="54" 
            fill="none" 
            stroke="${isBull ? '#10b981' : '#ef4444'}" 
            stroke-width="12"
            stroke-dasharray="339"
            stroke-dashoffset="${339 - (339 * conviction) / 100}"
            stroke-linecap="round"
            transform="rotate(-90 70 70)"
            style="transition: stroke-dashoffset 0.8s ease;"
          />
        </svg>
        <div style="position: absolute; display: flex; flex-direction: column; align-items: center;">
          <span class="radial-score" style="color: ${isBull ? '#10b981' : '#ef4444'}; font-size: 30px;">
            ${conviction}
          </span>
          <span class="radial-label">CONVICTION / 100</span>
        </div>
      </div>

      <div class="direction-badge ${isBull ? 'badge-bull-lg' : 'badge-bear-lg'}">
        ${bias}
      </div>

      <div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-secondary); text-align: center;">
        ${label}
      </div>
    </div>

    <!-- Institutional Capital Flow (ATM ± 5 Strikes) -->
    <div class="glass-panel" style="display: flex; flex-direction: column; gap: 12px;">
      <div class="panel-header" style="margin-bottom: 0;">
        <div class="panel-title" style="font-size: 11.5px;">
          <span>💰</span>
          <span>NET CAPITAL FLOW (ATM ± 5)</span>
        </div>
        <span class="logo-badge" style="color: ${isBull ? '#10b981' : '#ef4444'};">
          ${isBull ? '+₹' + netFlow.toFixed(2) : '-₹' + Math.abs(netFlow).toFixed(2)} CR NET
        </span>
      </div>

      <div class="strategy-grid">
        <div class="strategy-param">
          <div class="strategy-param-lbl">PE WRITING FLOW</div>
          <div class="strategy-param-val text-bull" style="font-size: 13px;">
            +₹${peFlow.toFixed(2)} Cr
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">CE WRITING FLOW</div>
          <div class="strategy-param-val text-bear" style="font-size: 13px;">
            +₹${ceFlow.toFixed(2)} Cr
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">INST. BIAS</div>
          <div class="strategy-param-val" style="color: ${isBull ? '#10b981' : '#ef4444'}; font-size: 13px;">
            ${isBull ? 'BULLISH' : 'BEARISH'}
          </div>
        </div>
      </div>
    </div>

    <!-- Defense Walls & Straddle Tracker -->
    <div class="glass-panel" style="display: flex; flex-direction: column; gap: 12px;">
      <div class="panel-header" style="margin-bottom: 0;">
        <div class="panel-title" style="font-size: 11.5px;">
          <span>🛡️</span>
          <span>DEFENSE WALLS & STRADDLE</span>
        </div>
        <span class="logo-badge" style="color: #f59e0b;">
          RANGE: ${walls.wall_range_pts || 0} PTS
        </span>
      </div>

      <div class="strategy-grid">
        <div class="strategy-param">
          <div class="strategy-param-lbl">PUT SUPPORT FLOOR</div>
          <div class="strategy-param-val text-bull" style="font-size: 13px;">
            ${walls.support_strike || '--'} PE
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">CALL RESISTANCE</div>
          <div class="strategy-param-val text-bear" style="font-size: 13px;">
            ${walls.resistance_strike || '--'} CE
          </div>
        </div>

        <div class="strategy-param">
          <div class="strategy-param-lbl">ATM STRADDLE</div>
          <div class="strategy-param-val text-orange" style="font-size: 13px;">
            ₹${straddle.combined_premium || '--'} (${straddle.decay_pct || 0}%)
          </div>
        </div>
      </div>
    </div>
  `;
}

/**
 * Smart OI Interrelated Multi-Pane Analytics View (StockMojo Style)
 * Synchronized Candlestick, Smart OI Delta Flow, Cumulative OI Change & Dual PCR
 */
import { store } from '../state.js';
import { ApiClient } from '../api.js?v=4.0.5';

// Defensive fallback in case browser has cached older api.js
if (!ApiClient.fetchSmartOITrend) {
  ApiClient.fetchSmartOITrend = function(symbol = 'NIFTY', interval = 5, date = null, range = 'ALL') {
    let url = `/api/smart-oi/trend/${symbol}?interval=${interval}&range_mode=${range}`;
    if (date) url += `&date=${encodeURIComponent(date)}`;
    return this.get(url);
  };
}
if (!ApiClient.fetchSmartOIDates) {
  ApiClient.fetchSmartOIDates = function(symbol = 'NIFTY') {
    return this.get(`/api/smart-oi/dates/${symbol}`);
  };
}

let activeSymbol = 'NIFTY';
let activeInterval = 5;
let activeDate = null;
let activeRange = 'ALL';
let activeMode = 'LIVE'; // 'LIVE' | 'HISTORICAL'
let activeExpiry = '';
let hoverIndex = -1;

// Curve visibility toggles
let showPutOI = true;
let showCallOI = true;
let showDiffOI = true;
let showOIPCR = true;
let showVolPCR = true;

let trendData = null;
let datesList = [];
let isFetching = false;

export async function renderSmartOIView(container) {
  if (!trendData && !isFetching) {
    container.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:center;height:60vh;flex-direction:column;gap:16px;">
        <div style="width:40px;height:40px;border:3px solid rgba(56,189,248,0.2);border-top-color:#38bdf8;border-radius:50%;animation:spin 0.8s linear infinite;"></div>
        <div style="color:#94a3b8;font-size:14px;font-weight:600;letter-spacing:0.5px;">Loading Smart OI Multi-Pane Dashboard...</div>
      </div>
    `;
    await fetchSmartOIData();
  }

  const existingWrapper = container.querySelector('.smart-oi-wrapper');
  if (existingWrapper && trendData) {
    if (typeof redrawAll === 'function') redrawAll();
    return;
  }

  container.innerHTML = `
    <div class="smart-oi-wrapper">
      <!-- TOP CONTROL & FILTER TOOLBAR -->
      <div class="smart-oi-toolbar">
        <div class="toolbar-left">
          <!-- Symbol Selector -->
          <div class="soi-symbol-pill-group">
            <span class="soi-label-badge">50</span>
            <select id="soi-symbol-select" class="soi-select-styled">
              <option value="NIFTY" ${activeSymbol === 'NIFTY' ? 'selected' : ''}>NIFTY</option>
              <option value="BANKNIFTY" ${activeSymbol === 'BANKNIFTY' ? 'selected' : ''}>BANKNIFTY</option>
              <option value="FINNIFTY" ${activeSymbol === 'FINNIFTY' ? 'selected' : ''}>FINNIFTY</option>
              <option value="MIDCPNIFTY" ${activeSymbol === 'MIDCPNIFTY' ? 'selected' : ''}>MIDCPNIFTY</option>
            </select>
          </div>

          <!-- Expiry Dropdown -->
          <div class="soi-control-item">
            <select id="soi-expiry-select" class="soi-select-styled">
              ${(trendData?.expiries || ['22 Sep 2026 (6d)']).map(exp => `
                <option value="${exp}" ${exp === activeExpiry ? 'selected' : ''}>${exp}</option>
              `).join('')}
            </select>
          </div>

          <!-- Timeframe Buttons -->
          <div class="soi-btn-group" id="soi-interval-group">
            ${[1, 3, 5, 15].map(iv => `
              <button class="soi-btn ${activeInterval === iv ? 'active' : ''}" data-interval="${iv}">${iv}m</button>
            `).join('')}
          </div>

          <!-- Live vs Historical Mode -->
          <div class="soi-btn-group">
            <button class="soi-btn ${activeMode === 'LIVE' ? 'active' : ''}" id="soi-mode-live">Live</button>
            <button class="soi-btn ${activeMode === 'HISTORICAL' ? 'active' : ''}" id="soi-mode-hist">Historical</button>
          </div>

          <!-- Historical Date Picker -->
          <div class="soi-control-item ${activeMode === 'HISTORICAL' ? '' : 'hidden'}" id="soi-date-picker-wrap">
            <select id="soi-date-select" class="soi-select-styled">
              ${(datesList.length > 0 ? datesList : [trendData?.trade_date || 'Today']).map(d => `
                <option value="${d}" ${d === activeDate ? 'selected' : ''}>${d}</option>
              `).join('')}
            </select>
          </div>

          <!-- Strike Range Filter -->
          <div class="soi-range-control">
            <span class="soi-range-label">Range:</span>
            <div class="soi-btn-group" id="soi-range-group">
              <button class="soi-btn ${activeRange === 'ALL' ? 'active' : ''}" data-range="ALL">All</button>
              <button class="soi-btn ${activeRange === '10' ? 'active' : ''}" data-range="10">±10</button>
              <button class="soi-btn ${activeRange === '5' ? 'active' : ''}" data-range="5">±5</button>
            </div>
            <span class="soi-bounds-badge">${trendData?.strike_bounds?.label || ''}</span>
          </div>
        </div>

        <div class="toolbar-right">
          <div class="soi-spot-chip">
            <span class="soi-spot-lbl">${activeSymbol} SPOT</span>
            <span class="soi-spot-val" id="soi-spot-display">
              ${trendData?.current_spot ? trendData.current_spot.toLocaleString('en-IN', { minimumFractionDigits: 1 }) : '--'}
            </span>
          </div>
          <button class="soi-btn" id="soi-refresh-btn" title="Refresh Data">⚡ Refresh</button>
        </div>
      </div>

      <!-- MAIN MULTI-PANE WORKSTATION -->
      <div class="smart-oi-grid">
        <!-- LEFT PANEL: Candlestick + Smart OI Flow + Volume -->
        <div class="soi-left-panel glass-panel">
          <!-- Pane Header & HUD -->
          <div class="soi-pane-header">
            <div class="soi-legend-tags">
              <span class="soi-tag-item"><span class="dot" style="background:#38bdf8;"></span> ${activeSymbol} OHLC</span>
              <span class="soi-tag-item"><span class="dot" style="background:#10b981;"></span> Smart OI Flow</span>
              <span class="soi-tag-item"><span class="dot" style="background:#64748b;"></span> Volume</span>
            </div>
            <div class="soi-hud-metrics" id="soi-left-hud">
              <span class="hud-item" id="hud-ohlc">O: -- H: -- L: -- C: --</span>
              <span class="hud-item" id="hud-smart-oi">Smart OI: --</span>
            </div>
          </div>

          <!-- Canvas Container (Synchronized Candlestick, Delta, Volume) -->
          <div class="soi-canvas-container" id="soi-left-canvas-wrap">
            <canvas id="soi-main-canvas"></canvas>
          </div>
        </div>

        <!-- RIGHT PANEL: Stacked Options Intelligence Panes -->
        <div class="soi-right-panel">
          <!-- TOP RIGHT: Cumulative OI Change (Day Trend) -->
          <div class="glass-panel soi-pane-block">
            <div class="soi-pane-header">
              <div class="soi-interactive-legends">
                <button class="soi-legend-toggle ${showPutOI ? 'active' : ''}" id="toggle-put-oi" style="--accent: #ef4444;">
                  <span>👁️ Put OI (Chg Day)</span>
                  <span class="soi-val-pill" id="val-put-oi-pill">--</span>
                </button>
                <button class="soi-legend-toggle ${showCallOI ? 'active' : ''}" id="toggle-call-oi" style="--accent: #10b981;">
                  <span>👁️ Call OI (Chg Day)</span>
                  <span class="soi-val-pill" id="val-call-oi-pill">--</span>
                </button>
                <button class="soi-legend-toggle ${showDiffOI ? 'active' : ''}" id="toggle-diff-oi" style="--accent: #a855f7;">
                  <span>👁️ PE-CE (Chg Day)</span>
                  <span class="soi-val-pill" id="val-diff-oi-pill">--</span>
                </button>
              </div>
            </div>
            <div class="soi-canvas-container" id="soi-oi-canvas-wrap">
              <canvas id="soi-oi-canvas"></canvas>
            </div>
          </div>

          <!-- BOTTOM RIGHT: Dual PCR (OI PCR & Volume PCR) -->
          <div class="glass-panel soi-pane-block">
            <div class="soi-pane-header">
              <div class="soi-interactive-legends">
                <button class="soi-legend-toggle ${showOIPCR ? 'active' : ''}" id="toggle-oi-pcr" style="--accent: #38bdf8;">
                  <span>👁️ OI PCR</span>
                  <span class="soi-val-pill" id="val-oi-pcr-pill">--</span>
                </button>
                <button class="soi-legend-toggle ${showVolPCR ? 'active' : ''}" id="toggle-vol-pcr" style="--accent: #f59e0b;">
                  <span>👁️ Vol PCR (Total)</span>
                  <span class="soi-val-pill" id="val-vol-pcr-pill">--</span>
                </button>
              </div>
              <div class="soi-pcr-guide">Neutral: 1.00</div>
            </div>
            <div class="soi-canvas-container" id="soi-pcr-canvas-wrap">
              <canvas id="soi-pcr-canvas"></canvas>
            </div>
          </div>
        </div>
      </div>

      <!-- Synchronized Floating Timestamp Indicator -->
      <div class="soi-time-footer" id="soi-sync-time">
        Hover over any chart to inspect synchronized multi-pane metrics
      </div>
    </div>
  `;

  // Wire event listeners
  attachToolbarListeners(container);
  setupCanvasRenderers(container);
}

async function fetchSmartOIData() {
  if (isFetching) return;
  isFetching = true;
  try {
    const data = await ApiClient.fetchSmartOITrend(activeSymbol, activeInterval, activeDate, activeRange);
    if (data) {
      trendData = data;
      if (data.available_dates && data.available_dates.length > 0) {
        datesList = data.available_dates;
      }
      if (!activeDate && data.trade_date) {
        activeDate = data.trade_date;
      }
      if (data.expiries && data.expiries.length > 0 && !activeExpiry) {
        activeExpiry = data.expiries[0];
      }
    }
  } catch (err) {
    console.error('Failed to fetch smart OI trend data:', err);
  } finally {
    isFetching = false;
  }
}

function attachToolbarListeners(container) {
  // Symbol change
  const symSelect = container.querySelector('#soi-symbol-select');
  if (symSelect) {
    symSelect.addEventListener('change', async (e) => {
      activeSymbol = e.target.value;
      await fetchSmartOIData();
      renderSmartOIView(container);
    });
  }

  // Expiry change
  const expSelect = container.querySelector('#soi-expiry-select');
  if (expSelect) {
    expSelect.addEventListener('change', (e) => {
      activeExpiry = e.target.value;
    });
  }

  // Interval buttons
  container.querySelectorAll('[data-interval]').forEach(btn => {
    btn.addEventListener('click', async () => {
      activeInterval = parseInt(btn.getAttribute('data-interval'), 10);
      await fetchSmartOIData();
      renderSmartOIView(container);
    });
  });

  // Range buttons
  container.querySelectorAll('[data-range]').forEach(btn => {
    btn.addEventListener('click', async () => {
      activeRange = btn.getAttribute('data-range');
      await fetchSmartOIData();
      renderSmartOIView(container);
    });
  });

  // Mode toggles
  const btnLive = container.querySelector('#soi-mode-live');
  const btnHist = container.querySelector('#soi-mode-hist');
  const dateWrap = container.querySelector('#soi-date-picker-wrap');
  const dateSelect = container.querySelector('#soi-date-select');

  if (btnLive) {
    btnLive.addEventListener('click', async () => {
      activeMode = 'LIVE';
      activeDate = null;
      if (dateWrap) dateWrap.classList.add('hidden');
      await fetchSmartOIData();
      renderSmartOIView(container);
    });
  }

  if (btnHist) {
    btnHist.addEventListener('click', () => {
      activeMode = 'HISTORICAL';
      if (dateWrap) dateWrap.classList.remove('hidden');
      btnLive.classList.remove('active');
      btnHist.classList.add('active');
    });
  }

  if (dateSelect) {
    dateSelect.addEventListener('change', async (e) => {
      activeDate = e.target.value;
      await fetchSmartOIData();
      renderSmartOIView(container);
    });
  }

  // Refresh button
  const refreshBtn = container.querySelector('#soi-refresh-btn');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', async () => {
      await fetchSmartOIData();
      renderSmartOIView(container);
    });
  }

  // Curve visibility toggles
  const btnPut = container.querySelector('#toggle-put-oi');
  if (btnPut) {
    btnPut.addEventListener('click', () => {
      showPutOI = !showPutOI;
      btnPut.classList.toggle('active', showPutOI);
      redrawAll();
    });
  }

  const btnCall = container.querySelector('#toggle-call-oi');
  if (btnCall) {
    btnCall.addEventListener('click', () => {
      showCallOI = !showCallOI;
      btnCall.classList.toggle('active', showCallOI);
      redrawAll();
    });
  }

  const btnDiff = container.querySelector('#toggle-diff-oi');
  if (btnDiff) {
    btnDiff.addEventListener('click', () => {
      showDiffOI = !showDiffOI;
      btnDiff.classList.toggle('active', showDiffOI);
      redrawAll();
    });
  }

  const btnOIPcr = container.querySelector('#toggle-oi-pcr');
  if (btnOIPcr) {
    btnOIPcr.addEventListener('click', () => {
      showOIPCR = !showOIPCR;
      btnOIPcr.classList.toggle('active', showOIPCR);
      redrawAll();
    });
  }

  const btnVolPcr = container.querySelector('#toggle-vol-pcr');
  if (btnVolPcr) {
    btnVolPcr.addEventListener('click', () => {
      showVolPCR = !showVolPCR;
      btnVolPcr.classList.toggle('active', showVolPCR);
      redrawAll();
    });
  }
}

// -------------------------------------------------------------
// HIGH-PRECISION CANVAS MULTI-PANE RENDERING & CROSSHAIR ENGINE
// -------------------------------------------------------------
let redrawAll = () => {};

function setupCanvasRenderers(container) {
  const mainCanvas = container.querySelector('#soi-main-canvas');
  const oiCanvas = container.querySelector('#soi-oi-canvas');
  const pcrCanvas = container.querySelector('#soi-pcr-canvas');

  if (!mainCanvas || !oiCanvas || !pcrCanvas || !trendData) return;

  const candles = trendData.candles || [];
  const oiTrend = trendData.oi_trend || [];
  const pcrTrend = trendData.pcr_trend || [];
  const numPoints = candles.length;

  if (numPoints === 0) {
    drawEmptyNotice(mainCanvas, "Awaiting Intraday Candles for " + activeSymbol);
    drawEmptyNotice(oiCanvas, "Awaiting OI Trend Data");
    drawEmptyNotice(pcrCanvas, "Awaiting PCR Trend Data");
    return;
  }

  // Set default hoverIndex to last point
  if (hoverIndex < 0 || hoverIndex >= numPoints) {
    hoverIndex = numPoints - 1;
  }

  const leftHUD = container.querySelector('#soi-left-hud');
  const hudOHLC = container.querySelector('#hud-ohlc');
  const hudSmartOI = container.querySelector('#hud-smart-oi');
  const pillPutOI = container.querySelector('#val-put-oi-pill');
  const pillCallOI = container.querySelector('#val-call-oi-pill');
  const pillDiffOI = container.querySelector('#val-diff-oi-pill');
  const pillOIPCR = container.querySelector('#val-oi-pcr-pill');
  const pillVolPCR = container.querySelector('#val-vol-pcr-pill');
  const syncTimeEl = container.querySelector('#soi-sync-time');

  function updateHUD(idx) {
    if (idx < 0 || idx >= numPoints) return;
    const c = candles[idx];
    const oi = oiTrend[idx] || {};
    const pcr = pcrTrend[idx] || {};

    if (hudOHLC && c) {
      hudOHLC.innerHTML = `O: <b style="color:#f8fafc;">${c.open.toFixed(1)}</b>  H: <b style="color:#10b981;">${c.high.toFixed(1)}</b>  L: <b style="color:#ef4444;">${c.low.toFixed(1)}</b>  C: <b style="color:#38bdf8;">${c.close.toFixed(1)}</b>`;
    }
    if (hudSmartOI && c) {
      const soi = c.smart_oi || 0;
      const soiStr = (soi > 0 ? '+' : '') + soi.toLocaleString('en-IN');
      hudSmartOI.innerHTML = `Smart OI: <b style="color:${soi >= 0 ? '#10b981' : '#ef4444'};">${soiStr}</b>`;
    }
    if (pillPutOI) pillPutOI.textContent = `${(oi.put_oi_chg || 0).toFixed(2)}Cr`;
    if (pillCallOI) pillCallOI.textContent = `${(oi.call_oi_chg || 0).toFixed(2)}Cr`;
    if (pillDiffOI) pillDiffOI.textContent = `${(oi.pe_minus_ce || 0).toFixed(2)}Cr`;
    if (pillOIPCR) pillOIPCR.textContent = (pcr.oi_pcr || 0).toFixed(3);
    if (pillVolPCR) pillVolPCR.textContent = (pcr.vol_pcr || 0).toFixed(3);

    if (syncTimeEl && c) {
      syncTimeEl.textContent = `Selected Candle: ${trendData.trade_date}  ●  ${c.time} IST  (Index: ${idx + 1}/${numPoints})`;
    }
  }

  // Crosshair pointer event handler
  function handlePointerMove(e, canvasEl) {
    const rect = canvasEl.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const padL = 50;
    const padR = 60;
    const chartW = rect.width - padL - padR;

    if (chartW <= 0) return;
    const frac = Math.max(0, Math.min(1, (x - padL) / chartW));
    const newIdx = Math.round(frac * (numPoints - 1));

    if (newIdx !== hoverIndex) {
      hoverIndex = newIdx;
      updateHUD(hoverIndex);
      drawAllCanvases();
    }
  }

  [mainCanvas, oiCanvas, pcrCanvas].forEach(c => {
    c.addEventListener('mousemove', (e) => handlePointerMove(e, c));
    c.addEventListener('touchmove', (e) => {
      if (e.touches && e.touches.length > 0) {
        handlePointerMove(e.touches[0], c);
      }
    }, { passive: true });
    c.addEventListener('mouseleave', () => {
      hoverIndex = numPoints - 1;
      updateHUD(hoverIndex);
      drawAllCanvases();
    });
  });

  function drawAllCanvases() {
    renderMainPane(mainCanvas, candles, hoverIndex);
    renderCumulativeOIPane(oiCanvas, oiTrend, hoverIndex);
    renderPCRPane(pcrCanvas, pcrTrend, hoverIndex);
  }

  redrawAll = drawAllCanvases;

  // Initial draw & HUD update
  requestAnimationFrame(() => {
    updateHUD(hoverIndex);
    drawAllCanvases();
  });

  // ResizeObserver for dynamic DPI-crisp scaling
  const ro = new ResizeObserver(() => {
    drawAllCanvases();
  });
  ro.observe(container);
}

function drawEmptyNotice(canvas, text) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.parentElement.clientWidth || 400;
  const h = canvas.parentElement.clientHeight || 200;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;
  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.fillStyle = '#64748b';
  ctx.font = '12px JetBrains Mono, monospace';
  ctx.textAlign = 'center';
  ctx.fillText(text, w / 2, h / 2);
}

// -------------------------------------------------------------
// PANE 1: Candlestick + Smart OI Flow + Volume
// -------------------------------------------------------------
function renderMainPane(canvas, candles, activeIdx) {
  const dpr = window.devicePixelRatio || 1;
  const parent = canvas.parentElement;
  if (!parent) return;
  const rect = parent.getBoundingClientRect();
  const w = rect.width || parent.clientWidth || 600;
  const h = Math.max(380, rect.height || parent.clientHeight || 450);
  if (w <= 0 || h <= 0) return;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;

  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);

  const padL = 45;
  const padR = 65;
  const padT = 15;
  const padB = 25;

  const chartW = w - padL - padR;
  const n = candles.length;
  const stepX = chartW / Math.max(1, n - 1);
  const candleW = Math.max(3, Math.min(18, stepX * 0.7));

  // Heights allocation: 60% Candles, 25% Smart OI Delta, 15% Volume
  const topChartH = (h - padT - padB) * 0.60;
  const deltaChartH = (h - padT - padB) * 0.25;
  const volChartH = (h - padT - padB) * 0.15;

  const deltaTop = padT + topChartH + 8;
  const volTop = deltaTop + deltaChartH + 8;

  // Find min/max for prices
  const highs = candles.map(c => c.high);
  const lows = candles.map(c => c.low);
  let minPrice = Math.min(...lows);
  let maxPrice = Math.max(...highs);
  if (minPrice === maxPrice) { minPrice -= 20; maxPrice += 20; }
  const priceRange = (maxPrice - minPrice) * 1.08;
  const adjMinPrice = minPrice - (priceRange * 0.04);
  const adjMaxPrice = maxPrice + (priceRange * 0.04);

  // Background grids
  ctx.strokeStyle = 'rgba(51, 65, 85, 0.4)';
  ctx.lineWidth = 1;
  ctx.setLineDash([3, 3]);

  // Horizontal price grid lines
  const steps = 5;
  for (let i = 0; i <= steps; i++) {
    const yVal = adjMinPrice + (priceRange * i) / steps;
    const yPix = padT + topChartH - ((yVal - adjMinPrice) / priceRange) * topChartH;

    ctx.beginPath();
    ctx.moveTo(padL, yPix);
    ctx.lineTo(padL + chartW, yPix);
    ctx.stroke();

    // Price label on right
    ctx.fillStyle = '#94a3b8';
    ctx.font = '10px JetBrains Mono, monospace';
    ctx.textAlign = 'left';
    ctx.fillText(yVal.toFixed(1), padL + chartW + 6, yPix + 3);
  }

  // Clip and Draw Candlesticks in top sub-pane
  ctx.save();
  ctx.beginPath();
  ctx.rect(padL, padT - 4, chartW, topChartH + 8);
  ctx.clip();

  candles.forEach((c, i) => {
    const cx = padL + i * stepX;
    const isBull = c.close >= c.open;
    const color = isBull ? '#10b981' : '#ef4444';

    const yHigh = padT + topChartH - ((c.high - adjMinPrice) / priceRange) * topChartH;
    const yLow = padT + topChartH - ((c.low - adjMinPrice) / priceRange) * topChartH;
    const yOpen = padT + topChartH - ((c.open - adjMinPrice) / priceRange) * topChartH;
    const yClose = padT + topChartH - ((c.close - adjMinPrice) / priceRange) * topChartH;

    // Wick
    ctx.strokeStyle = color;
    ctx.setLineDash([]);
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(cx, yHigh);
    ctx.lineTo(cx, yLow);
    ctx.stroke();

    // Body
    const bodyTop = Math.min(yOpen, yClose);
    const bodyH = Math.max(2, Math.abs(yClose - yOpen));
    ctx.fillStyle = color;
    ctx.fillRect(cx - candleW / 2, bodyTop, candleW, bodyH);
  });

  // Spot Price Guide Line
  const currentSpot = candles[candles.length - 1]?.close || 0;
  if (currentSpot > 0) {
    const spotY = padT + topChartH - ((currentSpot - adjMinPrice) / priceRange) * topChartH;
    ctx.strokeStyle = '#38bdf8';
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(padL, spotY);
    ctx.lineTo(padL + chartW, spotY);
    ctx.stroke();
  }
  ctx.restore();

  // Spot Badge on Axis
  if (currentSpot > 0) {
    const spotY = Math.max(padT + 8, Math.min(padT + topChartH, padT + topChartH - ((currentSpot - adjMinPrice) / priceRange) * topChartH));
    ctx.fillStyle = '#0284c7';
    ctx.fillRect(padL + chartW + 2, spotY - 8, 56, 16);
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 9.5px JetBrains Mono, monospace';
    ctx.fillText(currentSpot.toFixed(1), padL + chartW + 5, spotY + 4);
  }

  // Divider between Candles and Smart OI
  ctx.strokeStyle = 'rgba(71, 85, 105, 0.4)';
  ctx.setLineDash([]);
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padL, deltaTop - 4);
  ctx.lineTo(padL + chartW, deltaTop - 4);
  ctx.stroke();

  // -------------------------
  // PANE 2: Smart OI Delta Oscillator
  // -------------------------
  const deltas = candles.map(c => c.smart_oi || 0);
  const maxAbsDelta = Math.max(1, ...deltas.map(d => Math.abs(d)));
  const zeroY = deltaTop + deltaChartH / 2;

  // Zero Line
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.4)';
  ctx.setLineDash([]);
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(padL, zeroY);
  ctx.lineTo(padL + chartW, zeroY);
  ctx.stroke();

  // Smart OI label on side
  ctx.fillStyle = '#64748b';
  ctx.font = '9px Inter, sans-serif';
  ctx.fillText('Smart OI', padL + 4, deltaTop + 10);

  ctx.save();
  ctx.beginPath();
  ctx.rect(padL, deltaTop, chartW, deltaChartH);
  ctx.clip();

  deltas.forEach((d, i) => {
    const cx = padL + i * stepX;
    const barH = (Math.abs(d) / maxAbsDelta) * (deltaChartH / 2 - 4);
    const isPos = d >= 0;
    const color = isPos ? 'rgba(16, 185, 129, 0.85)' : 'rgba(239, 68, 68, 0.85)';
    const barTop = isPos ? zeroY - barH : zeroY;

    ctx.fillStyle = color;
    ctx.fillRect(cx - candleW / 2, barTop, candleW, Math.max(1.5, barH));
  });
  ctx.restore();

  // Current Smart OI Badge on right
  const currDelta = deltas[activeIdx >= 0 ? activeIdx : deltas.length - 1] || 0;
  const deltaBadgeColor = currDelta >= 0 ? '#10b981' : '#ef4444';
  ctx.fillStyle = deltaBadgeColor;
  ctx.fillRect(padL + chartW + 2, zeroY - 8, 58, 16);
  ctx.fillStyle = '#ffffff';
  ctx.font = 'bold 9px JetBrains Mono, monospace';
  const deltaTxt = (currDelta / 1000).toFixed(0) + 'k';
  ctx.fillText(deltaTxt, padL + chartW + 6, zeroY + 4);

  // Divider between Smart OI and Volume
  ctx.strokeStyle = 'rgba(71, 85, 105, 0.4)';
  ctx.beginPath();
  ctx.moveTo(padL, volTop - 4);
  ctx.lineTo(padL + chartW, volTop - 4);
  ctx.stroke();

  // -------------------------
  // PANE 3: Volume Histogram
  // -------------------------
  const volumes = candles.map(c => c.volume || 0);
  const maxVol = Math.max(1, ...volumes);

  ctx.save();
  ctx.beginPath();
  ctx.rect(padL, volTop, chartW, volChartH);
  ctx.clip();

  volumes.forEach((v, i) => {
    const cx = padL + i * stepX;
    const barH = (v / maxVol) * (volChartH - 4);
    const isBull = candles[i].close >= candles[i].open;
    ctx.fillStyle = isBull ? 'rgba(16, 185, 129, 0.45)' : 'rgba(239, 68, 68, 0.45)';
    ctx.fillRect(cx - candleW / 2, volTop + volChartH - barH, candleW, barH);
  });
  ctx.restore();

  // -------------------------
  // X-AXIS TIME TICKS
  // -------------------------
  ctx.fillStyle = '#64748b';
  ctx.font = '9.5px JetBrains Mono, monospace';
  ctx.textAlign = 'center';
  const tickInterval = Math.max(1, Math.floor(n / 6));

  for (let i = 0; i < n; i += tickInterval) {
    const cx = padL + i * stepX;
    ctx.fillText(candles[i].time, cx, h - 6);
  }

  // -------------------------
  // SYNCHRONIZED CROSSHAIR
  // -------------------------
  if (activeIdx >= 0 && activeIdx < n) {
    const crossX = padL + activeIdx * stepX;
    ctx.strokeStyle = '#f8fafc';
    ctx.setLineDash([3, 3]);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(crossX, padT);
    ctx.lineTo(crossX, h - padB + 2);
    ctx.stroke();

    // Time pill at bottom
    const tStr = candles[activeIdx].time;
    ctx.fillStyle = '#1e293b';
    ctx.fillRect(crossX - 25, h - padB + 4, 50, 16);
    ctx.strokeStyle = '#38bdf8';
    ctx.strokeRect(crossX - 25, h - padB + 4, 50, 16);
    ctx.fillStyle = '#38bdf8';
    ctx.font = 'bold 9px JetBrains Mono, monospace';
    ctx.fillText(tStr, crossX, h - padB + 16);
  }
}

// -------------------------------------------------------------
// PANE 2: Cumulative OI Change (Day Trend)
// -------------------------------------------------------------
function renderCumulativeOIPane(canvas, oiTrend, activeIdx) {
  const dpr = window.devicePixelRatio || 1;
  const parent = canvas.parentElement;
  if (!parent) return;
  const rect = parent.getBoundingClientRect();
  const w = rect.width || parent.clientWidth || 500;
  const h = Math.max(170, rect.height || parent.clientHeight || 180);
  if (w <= 0 || h <= 0) return;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;

  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);

  const padL = 35;
  const padR = 52;
  const padT = 15;
  const padB = 22;
  const chartW = w - padL - padR;
  const chartH = h - padT - padB;

  const n = oiTrend.length;
  if (n === 0) return;

  const stepX = chartW / Math.max(1, n - 1);

  // Determine scaling in Crores
  const allVals = [];
  if (showPutOI) allVals.push(...oiTrend.map(d => d.put_oi_chg || 0));
  if (showCallOI) allVals.push(...oiTrend.map(d => d.call_oi_chg || 0));
  if (showDiffOI) allVals.push(...oiTrend.map(d => d.pe_minus_ce || 0));

  let minV = allVals.length > 0 ? Math.min(0, ...allVals) : 0;
  let maxV = allVals.length > 0 ? Math.max(1, ...allVals) : 5;
  const range = (maxV - minV) * 1.15 || 1;
  const adjMin = minV - range * 0.05;

  // Grid lines
  ctx.strokeStyle = 'rgba(51, 65, 85, 0.4)';
  ctx.lineWidth = 1;
  ctx.setLineDash([3, 3]);

  const steps = 4;
  for (let i = 0; i <= steps; i++) {
    const val = adjMin + (range * i) / steps;
    const yPix = padT + chartH - ((val - adjMin) / range) * chartH;

    ctx.beginPath();
    ctx.moveTo(padL, yPix);
    ctx.lineTo(padL + chartW, yPix);
    ctx.stroke();

    ctx.fillStyle = '#94a3b8';
    ctx.font = '9.5px JetBrains Mono, monospace';
    ctx.textAlign = 'left';
    ctx.fillText(`${val.toFixed(1)}Cr`, padL + chartW + 4, yPix + 3);
  }

  function drawSeries(key, color, lineWidth = 2) {
    ctx.strokeStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.setLineDash([]);
    ctx.beginPath();

    oiTrend.forEach((d, i) => {
      const cx = padL + i * stepX;
      const cy = padT + chartH - (((d[key] || 0) - adjMin) / range) * chartH;
      if (i === 0) ctx.moveTo(cx, cy);
      else ctx.lineTo(cx, cy);
    });
    ctx.stroke();

    // Active hovered marker
    if (activeIdx >= 0 && activeIdx < n) {
      const hx = padL + activeIdx * stepX;
      const hy = padT + chartH - (((oiTrend[activeIdx][key] || 0) - adjMin) / range) * chartH;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(hx, hy, 3.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  if (showPutOI) drawSeries('put_oi_chg', '#ef4444', 2);
  if (showCallOI) drawSeries('call_oi_chg', '#10b981', 2);
  if (showDiffOI) drawSeries('pe_minus_ce', '#a855f7', 2.2);

  // Synchronized Crosshair
  if (activeIdx >= 0 && activeIdx < n) {
    const crossX = padL + activeIdx * stepX;
    ctx.strokeStyle = '#f8fafc';
    ctx.setLineDash([3, 3]);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(crossX, padT);
    ctx.lineTo(crossX, h - padB + 2);
    ctx.stroke();
  }
}

// -------------------------------------------------------------
// PANE 3: Dual PCR Oscillators (OI PCR vs Vol PCR)
// -------------------------------------------------------------
function renderPCRPane(canvas, pcrTrend, activeIdx) {
  const dpr = window.devicePixelRatio || 1;
  const parent = canvas.parentElement;
  if (!parent) return;
  const rect = parent.getBoundingClientRect();
  const w = rect.width || parent.clientWidth || 500;
  const h = Math.max(150, rect.height || parent.clientHeight || 160);
  if (w <= 0 || h <= 0) return;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  canvas.style.width = `${w}px`;
  canvas.style.height = `${h}px`;

  const ctx = canvas.getContext('2d');
  ctx.scale(dpr, dpr);

  const padL = 35;
  const padR = 52;
  const padT = 15;
  const padB = 22;
  const chartW = w - padL - padR;
  const chartH = h - padT - padB;

  const n = pcrTrend.length;
  if (n === 0) return;

  const stepX = chartW / Math.max(1, n - 1);

  // Find min/max PCR values
  const allVals = [];
  if (showOIPCR) allVals.push(...pcrTrend.map(d => d.oi_pcr || 1.0));
  if (showVolPCR) allVals.push(...pcrTrend.map(d => d.vol_pcr || 1.0));

  let minV = allVals.length > 0 ? Math.min(...allVals) : 0.7;
  let maxV = allVals.length > 0 ? Math.max(...allVals) : 1.3;
  minV = Math.min(minV, 0.8);
  maxV = Math.max(maxV, 1.2);
  const range = (maxV - minV) * 1.15 || 0.4;
  const adjMin = minV - range * 0.05;

  // Grid lines
  ctx.strokeStyle = 'rgba(51, 65, 85, 0.4)';
  ctx.lineWidth = 1;
  ctx.setLineDash([3, 3]);

  // Neutral 1.0 baseline
  const neutralY = padT + chartH - ((1.0 - adjMin) / range) * chartH;
  ctx.strokeStyle = 'rgba(245, 158, 11, 0.4)';
  ctx.beginPath();
  ctx.moveTo(padL, neutralY);
  ctx.lineTo(padL + chartW, neutralY);
  ctx.stroke();

  // Y-axis ticks
  const steps = 3;
  for (let i = 0; i <= steps; i++) {
    const val = adjMin + (range * i) / steps;
    const yPix = padT + chartH - ((val - adjMin) / range) * chartH;

    ctx.strokeStyle = 'rgba(51, 65, 85, 0.4)';
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(padL, yPix);
    ctx.lineTo(padL + chartW, yPix);
    ctx.stroke();

    ctx.fillStyle = '#94a3b8';
    ctx.font = '9.5px JetBrains Mono, monospace';
    ctx.textAlign = 'left';
    ctx.fillText(val.toFixed(2), padL + chartW + 4, yPix + 3);
  }

  function drawSeries(key, color, lineWidth = 2) {
    ctx.strokeStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.setLineDash([]);
    ctx.beginPath();

    pcrTrend.forEach((d, i) => {
      const cx = padL + i * stepX;
      const cy = padT + chartH - (((d[key] || 1.0) - adjMin) / range) * chartH;
      if (i === 0) ctx.moveTo(cx, cy);
      else ctx.lineTo(cx, cy);
    });
    ctx.stroke();

    if (activeIdx >= 0 && activeIdx < n) {
      const hx = padL + activeIdx * stepX;
      const hy = padT + chartH - (((pcrTrend[activeIdx][key] || 1.0) - adjMin) / range) * chartH;
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(hx, hy, 3.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  if (showOIPCR) drawSeries('oi_pcr', '#38bdf8', 2);
  if (showVolPCR) drawSeries('vol_pcr', '#f59e0b', 2);

  // Synchronized Crosshair
  if (activeIdx >= 0 && activeIdx < n) {
    const crossX = padL + activeIdx * stepX;
    ctx.strokeStyle = '#f8fafc';
    ctx.setLineDash([3, 3]);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(crossX, padT);
    ctx.lineTo(crossX, h - padB + 2);
    ctx.stroke();
  }
}

/**
 * Strike Buildup Lab Component (4-Quadrant Bubble Scatter Matrix)
 * Dual Side-by-Side:
 * - Column 1: Symbol 1 (NIFTY by default) ATM +- 5 Strikes
 * - Column 2: Symbol 2 (BANKNIFTY by default) ATM +- 5 Strikes
 * Features:
 * - Live vs Historical Available Data Toggle Button
 * - Historical Date Picker Dropdown
 * - ZERO Dummy Data Policy: 100% real market & database snapshots
 * - Real-Time Live Graph Updates During Market Hours (09:15 - 15:30 IST)
 * - Dynamic Quadrant Bubble Matrix (OI % vs Price %)
 * - Clear CE vs PE Badging and ATM Halo Highlights
 * - Intelligent Option Seller Implication Tooltips
 * - Interactive Intraday Time Scrubber & Auto-Playback
 */
import { store } from '../state.js';
import { ApiClient } from '../api.js';

let activeRange = 5; // 5, 7, 10
let activeFilter = 'ALL'; // 'ALL', 'CE', 'PE'
let activeMode = 'LIVE'; // 'LIVE' | 'HISTORICAL'
let activeDate = null;
let availableDates = [];
let isPlaybackMode = false;
let isPlaying = false;
let playTimer = null;
let currentScrubIndex = -1;
let timelineData1 = [];
let timelineData2 = [];
let liveData1 = null;
let liveData2 = null;

export async function renderStrikeBuildupLab(container) {
  const state = store.getState();
  const s1 = state.symbol1 || 'NIFTY';
  const s2 = state.symbol2 || 'BANKNIFTY';
  const isMarketOpen = Boolean(state.session?.is_market_open);

  // Load available dates once
  if (availableDates.length === 0) {
    try {
      const dRes = await ApiClient.fetchStrikeDates(s1);
      availableDates = dRes?.dates || [];
      if (!activeDate && availableDates.length > 0) {
        activeDate = availableDates[0];
      }
    } catch (e) {
      console.debug('Error fetching available strike dates:', e);
    }
  }

  // If market is closed, default to HISTORICAL mode so real recorded session is shown
  if (!isMarketOpen && activeMode === 'LIVE' && timelineData1.length === 0) {
    activeMode = 'HISTORICAL';
    isPlaybackMode = true;
  }

  // Pre-load data depending on active mode
  if (activeMode === 'HISTORICAL') {
    if (!activeDate && availableDates.length > 0) {
      activeDate = availableDates[0];
    }
    if (activeDate && timelineData1.length === 0) {
      await loadTimelines(s1, s2, activeDate);
      if (timelineData1.length > 0) {
        currentScrubIndex = timelineData1.length - 1;
      }
    }
  } else if (!liveData1) {
    await fetchLiveData(s1, s2);
  }

  const existingWrapper = container.querySelector('.strike-lab-wrapper');
  if (existingWrapper) {
    if (activeMode === 'LIVE') {
      await fetchLiveData(s1, s2);
      drawQuadrants();
    } else if (activeMode === 'HISTORICAL' && timelineData1.length === 0) {
      await loadTimelines(s1, s2, activeDate);
      drawQuadrants();
    }
    return;
  }

  const lastTime = (timelineData1.length > 0 && currentScrubIndex >= 0 && timelineData1[currentScrubIndex])
    ? timelineData1[currentScrubIndex].time
    : (activeMode === 'LIVE' ? 'LIVE' : '15:30');
  const initialBubble = (activeMode === 'LIVE') ? (isMarketOpen ? 'LIVE' : 'CLOSED') : lastTime;
  const initialScrub = (activeMode === 'LIVE') ? (isMarketOpen ? 'LIVE' : 'MARKET CLOSED') : `${activeDate || ''} ${lastTime}`;

  container.innerHTML = `
    <div class="strike-lab-wrapper">
      <!-- TOP CONTROLS & FILTER TOOLBAR -->
      <div class="strike-lab-toolbar">
        <div class="toolbar-left">
          <!-- Active Pair Display -->
          <div class="sl-pair-badge">
            <span class="sl-dot ${isMarketOpen ? 'live-pulse' : 'market-closed-dot'}"></span>
            <span class="sl-pair-text">${s1} & ${s2}</span>
            ${!isMarketOpen ? `<span class="sl-status-closed-tag">MARKET CLOSED</span>` : ''}
          </div>

          <!-- Live vs Historical Toggle Buttons -->
          <div class="sl-btn-group" id="sl-mode-group" title="Toggle Live Market vs Historical Data">
            <button class="sl-btn ${activeMode === 'LIVE' ? 'active' : ''}" id="sl-btn-mode-live">${isMarketOpen ? '⚡ Live' : '⚡ Live (Closed)'}</button>
            <button class="sl-btn ${activeMode === 'HISTORICAL' ? 'active' : ''}" id="sl-btn-mode-hist">📅 Historical</button>
          </div>

          <!-- Historical Date Selector Dropdown -->
          <div class="sl-control-item ${activeMode === 'HISTORICAL' ? '' : 'hidden'}" id="sl-date-picker-wrap">
            <select id="sl-date-select" class="sl-select-styled" title="Select Historical Date">
              ${(availableDates.length > 0 ? availableDates : ['No Dates Found']).map(d => `
                <option value="${d}" ${d === activeDate ? 'selected' : ''}>${d}</option>
              `).join('')}
            </select>
          </div>

          <!-- Strike Range Buttons -->
          <div class="sl-btn-group" id="sl-range-group" title="Select number of strikes around ATM">
            <button class="sl-btn ${activeRange === 5 ? 'active' : ''}" data-range="5">±5 Strikes</button>
            <button class="sl-btn ${activeRange === 7 ? 'active' : ''}" data-range="7">±7 Strikes</button>
            <button class="sl-btn ${activeRange === 10 ? 'active' : ''}" data-range="10">±10 Strikes</button>
          </div>

          <!-- CE / PE Filter -->
          <div class="sl-btn-group" id="sl-filter-group" title="Filter Option Contracts">
            <button class="sl-btn ${activeFilter === 'ALL' ? 'active' : ''}" data-filter="ALL">All (CE + PE)</button>
            <button class="sl-btn ${activeFilter === 'CE' ? 'active' : ''}" data-filter="CE">Calls (CE)</button>
            <button class="sl-btn ${activeFilter === 'PE' ? 'active' : ''}" data-filter="PE">Puts (PE)</button>
          </div>
        </div>

        <!-- Quadrant Legend & Live Counts -->
        <div class="toolbar-right">
          <div class="sl-legend-item legend-lb">
            <span class="sl-legend-dot" style="background:#10b981;"></span>
            <span class="sl-legend-label">Long Buildup</span>
            <span class="sl-legend-count" id="count-lb">0</span>
          </div>
          <div class="sl-legend-item legend-sb">
            <span class="sl-legend-dot" style="background:#ef4444;"></span>
            <span class="sl-legend-label">Short Buildup</span>
            <span class="sl-legend-count" id="count-sb">0</span>
          </div>
          <div class="sl-legend-item legend-sc">
            <span class="sl-legend-dot" style="background:#06b6d4;"></span>
            <span class="sl-legend-label">Short Covering</span>
            <span class="sl-legend-count" id="count-sc">0</span>
          </div>
          <div class="sl-legend-item legend-lu">
            <span class="sl-legend-dot" style="background:#f59e0b;"></span>
            <span class="sl-legend-label">Long Unwinding</span>
            <span class="sl-legend-count" id="count-lu">0</span>
          </div>
        </div>
      </div>

      <!-- DUAL SIDE-BY-SIDE QUADRANT MATRIX -->
      <div class="strike-lab-grid">
        <!-- COLUMN 1: SYMBOL 1 (NIFTY) -->
        <div class="strike-column" id="strike-col-1">
          <div class="strike-col-header">
            <div class="col-header-left">
              <span class="col-symbol-title">${s1} STRIKE QUADRANT</span>
              <span class="col-atm-badge" id="atm-badge-1">ATM: --</span>
            </div>
            <div class="col-header-right">
              <span class="col-spot-text" id="spot-text-1">Spot: --</span>
            </div>
          </div>
          <div class="quadrant-canvas-container" id="canvas-wrap-1">
            <!-- SVG rendered here -->
          </div>
        </div>

        <!-- COLUMN 2: SYMBOL 2 (BANKNIFTY) -->
        <div class="strike-column" id="strike-col-2">
          <div class="strike-col-header">
            <div class="col-header-left">
              <span class="col-symbol-title">${s2} STRIKE QUADRANT</span>
              <span class="col-atm-badge" id="atm-badge-2">ATM: --</span>
            </div>
            <div class="col-header-right">
              <span class="col-spot-text" id="spot-text-2">Spot: --</span>
            </div>
          </div>
          <div class="quadrant-canvas-container" id="canvas-wrap-2">
            <!-- SVG rendered here -->
          </div>
        </div>
      </div>

      <!-- BOTTOM TIME SCRUBBER & PLAYBACK CONTROLS -->
      <div class="strike-lab-playback">
        <div class="playback-controls">
          <button class="playback-btn" id="btn-play-pause" title="Play/Pause Replay">
            <span id="play-icon">▶</span>
            <span id="play-label">PLAY</span>
          </button>
          <button class="playback-btn live-btn ${activeMode === 'LIVE' && !isPlaybackMode ? 'active' : ''}" id="btn-live" title="Switch to Real-Time Live Feed">
            <span class="live-dot-mini"></span>
            <span>LIVE</span>
          </button>
        </div>

        <!-- Slider Bar with Time Markers -->
        <div class="slider-track-wrap">
          <span class="time-limit-label">09:16 AM</span>
          <div class="slider-container">
            <input type="range" min="0" max="100" value="100" class="time-slider" id="time-slider" />
            <div class="slider-bubble" id="slider-bubble">${initialBubble}</div>
          </div>
          <span class="time-limit-label">03:30 PM</span>
        </div>

        <!-- Current Scrubbed Time Display -->
        <div class="playback-time-badge" id="scrub-time-display">
          <span class="clock-icon">🕒</span>
          <span id="scrubbed-time-text">${initialScrub}</span>
        </div>
      </div>

      <!-- HUD Floating Tooltip -->
      <div class="strike-hud-tooltip hidden" id="strike-hud-tooltip"></div>
    </div>
  `;

  attachEventListeners(container, s1, s2);
  drawQuadrants();
}

async function fetchLiveData(s1, s2) {
  try {
    const [d1, d2] = await Promise.all([
      ApiClient.fetchStrikeBuildup(s1, activeRange),
      ApiClient.fetchStrikeBuildup(s2, activeRange)
    ]);
    liveData1 = d1;
    liveData2 = d2;
  } catch (err) {
    console.debug('Error fetching live strike buildup:', err);
  }
}

async function loadTimelines(s1, s2, date = null) {
  try {
    const [t1, t2] = await Promise.all([
      ApiClient.fetchStrikeTimeline(s1, activeRange, date),
      ApiClient.fetchStrikeTimeline(s2, activeRange, date)
    ]);
    timelineData1 = t1?.timeline || [];
    timelineData2 = t2?.timeline || [];
  } catch (err) {
    console.debug('Error fetching strike timelines:', err);
  }
}

function attachEventListeners(container, s1, s2) {
  // 1. Live vs Historical Mode Toggle
  const btnLive = container.querySelector('#sl-btn-mode-live');
  const btnHist = container.querySelector('#sl-btn-mode-hist');
  const datePickerWrap = container.querySelector('#sl-date-picker-wrap');
  const dateSelect = container.querySelector('#sl-date-select');
  const slider = container.querySelector('#time-slider');
  const sliderBubble = container.querySelector('#slider-bubble');
  const scrubTimeText = container.querySelector('#scrubbed-time-text');
  const liveBtnBottom = container.querySelector('#btn-live');

  if (btnLive) {
    btnLive.addEventListener('click', async () => {
      activeMode = 'LIVE';
      isPlaybackMode = false;
      pausePlayback();
      btnLive.classList.add('active');
      btnHist.classList.remove('active');
      liveBtnBottom.classList.add('active');
      if (datePickerWrap) datePickerWrap.classList.add('hidden');
      slider.value = 100;
      const isMarketLive = Boolean(store.getState()?.session?.is_market_open);
      sliderBubble.textContent = isMarketLive ? 'LIVE' : 'CLOSED';
      scrubTimeText.textContent = isMarketLive ? 'LIVE' : 'MARKET CLOSED';
      await fetchLiveData(s1, s2);
      drawQuadrants();
    });
  }

  if (btnHist) {
    btnHist.addEventListener('click', async () => {
      activeMode = 'HISTORICAL';
      isPlaybackMode = true;
      pausePlayback();
      btnHist.classList.add('active');
      btnLive.classList.remove('active');
      liveBtnBottom.classList.remove('active');
      if (datePickerWrap) datePickerWrap.classList.remove('hidden');

      if (availableDates.length === 0) {
        const dRes = await ApiClient.fetchStrikeDates(s1);
        availableDates = dRes?.dates || [];
        if (dateSelect) {
          dateSelect.innerHTML = (availableDates.length > 0 ? availableDates : ['No Dates Found']).map(d => `
            <option value="${d}" ${d === activeDate ? 'selected' : ''}>${d}</option>
          `).join('');
        }
      }
      if (!activeDate && availableDates.length > 0) {
        activeDate = availableDates[0];
      }

      await loadTimelines(s1, s2, activeDate);
      if (timelineData1.length > 0) {
        currentScrubIndex = timelineData1.length - 1;
        const lastTime = timelineData1[currentScrubIndex]?.time || '15:30';
        slider.value = 100;
        sliderBubble.textContent = lastTime;
        scrubTimeText.textContent = `${activeDate} ${lastTime}`;
      } else {
        currentScrubIndex = -1;
        slider.value = 0;
        sliderBubble.textContent = 'NO DATA';
        scrubTimeText.textContent = `${activeDate} (No Data)`;
      }
      drawQuadrants();
    });
  }

  // 2. Historical Date Selection Change
  if (dateSelect) {
    dateSelect.addEventListener('change', async (e) => {
      activeDate = e.target.value;
      pausePlayback();
      await loadTimelines(s1, s2, activeDate);
      if (timelineData1.length > 0) {
        currentScrubIndex = timelineData1.length - 1;
        const lastTime = timelineData1[currentScrubIndex]?.time || '15:30';
        slider.value = 100;
        sliderBubble.textContent = lastTime;
        scrubTimeText.textContent = `${activeDate} ${lastTime}`;
      } else {
        currentScrubIndex = -1;
        slider.value = 0;
        sliderBubble.textContent = 'NO DATA';
        scrubTimeText.textContent = `${activeDate} (No Data)`;
      }
      drawQuadrants();
    });
  }

  // 3. Strike Range
  container.querySelectorAll('#sl-range-group button').forEach(btn => {
    btn.addEventListener('click', async () => {
      activeRange = parseInt(btn.getAttribute('data-range'), 10);
      container.querySelectorAll('#sl-range-group button').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      if (activeMode === 'LIVE') {
        await fetchLiveData(s1, s2);
      } else {
        await loadTimelines(s1, s2, activeDate);
      }
      drawQuadrants();
    });
  });

  // 4. CE / PE Filter
  container.querySelectorAll('#sl-filter-group button').forEach(btn => {
    btn.addEventListener('click', () => {
      activeFilter = btn.getAttribute('data-filter');
      container.querySelectorAll('#sl-filter-group button').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      drawQuadrants();
    });
  });

  // 5. Play / Pause Button
  const playBtn = container.querySelector('#btn-play-pause');
  if (playBtn) {
    playBtn.addEventListener('click', async () => {
      if (activeMode === 'LIVE' && !isPlaybackMode) {
        isPlaybackMode = true;
        liveBtnBottom.classList.remove('active');
        if (timelineData1.length === 0) {
          await loadTimelines(s1, s2, activeDate);
        }
        if (currentScrubIndex < 0) currentScrubIndex = 0;
      }

      if (isPlaying) {
        pausePlayback();
      } else {
        startPlayback();
      }
    });
  }

  // 6. Bottom Live Button
  if (liveBtnBottom) {
    liveBtnBottom.addEventListener('click', async () => {
      pausePlayback();
      activeMode = 'LIVE';
      isPlaybackMode = false;
      liveBtnBottom.classList.add('active');
      if (btnLive) btnLive.classList.add('active');
      if (btnHist) btnHist.classList.remove('active');
      if (datePickerWrap) datePickerWrap.classList.add('hidden');
      slider.value = 100;
      sliderBubble.textContent = 'LIVE';
      scrubTimeText.textContent = 'LIVE';
      await fetchLiveData(s1, s2);
      drawQuadrants();
    });
  }

  // 7. Time Slider Scrubbing
  if (slider) {
    slider.addEventListener('input', async (e) => {
      const val = parseInt(e.target.value, 10);
      if (activeMode === 'LIVE' && !isPlaybackMode) {
        isPlaybackMode = true;
        liveBtnBottom.classList.remove('active');
        if (timelineData1.length === 0) {
          await loadTimelines(s1, s2, activeDate);
        }
      }
      pausePlayback();

      if (timelineData1.length > 0) {
        const idx = Math.min(
          timelineData1.length - 1,
          Math.floor((val / 100) * (timelineData1.length - 1))
        );
        currentScrubIndex = idx;
        const timeStr = timelineData1[idx]?.time || '09:16';
        sliderBubble.textContent = timeStr;
        scrubTimeText.textContent = activeMode === 'HISTORICAL' ? `${activeDate} ${timeStr}` : timeStr;
        drawQuadrants();
      }
    });
  }
}

function startPlayback() {
  if (!timelineData1 || timelineData1.length === 0) return;
  isPlaying = true;
  const playIcon = document.getElementById('play-icon');
  const playLabel = document.getElementById('play-label');
  if (playIcon) playIcon.textContent = '⏸';
  if (playLabel) playLabel.textContent = 'PAUSE';

  if (playTimer) clearInterval(playTimer);
  playTimer = setInterval(() => {
    if (!timelineData1 || timelineData1.length === 0) return;

    currentScrubIndex++;
    if (currentScrubIndex >= timelineData1.length) {
      currentScrubIndex = 0;
    }

    const slider = document.getElementById('time-slider');
    const sliderBubble = document.getElementById('slider-bubble');
    const scrubTimeText = document.getElementById('scrubbed-time-text');

    const pct = Math.round((currentScrubIndex / (timelineData1.length - 1)) * 100);
    if (slider) slider.value = pct;
    const timeStr = timelineData1[currentScrubIndex]?.time || '09:16';
    if (sliderBubble) sliderBubble.textContent = timeStr;
    if (scrubTimeText) scrubTimeText.textContent = activeMode === 'HISTORICAL' ? `${activeDate} ${timeStr}` : timeStr;

    drawQuadrants();
  }, 900);
}

function pausePlayback() {
  isPlaying = false;
  if (playTimer) clearInterval(playTimer);
  const playIcon = document.getElementById('play-icon');
  const playLabel = document.getElementById('play-label');
  if (playIcon) playIcon.textContent = '▶';
  if (playLabel) playLabel.textContent = 'PLAY';
}

function getActiveStrikes(colIdx) {
  if (activeMode === 'HISTORICAL' || isPlaybackMode) {
    const timeline = (colIdx === 1) ? timelineData1 : timelineData2;
    if (!timeline || timeline.length === 0 || currentScrubIndex < 0) return [];
    const slot = timeline[Math.max(0, Math.min(currentScrubIndex, timeline.length - 1))];
    return slot?.strikes || [];
  } else {
    const live = (colIdx === 1) ? liveData1 : liveData2;
    return live?.strikes || [];
  }
}

function getHeaderInfo(colIdx) {
  if (activeMode === 'HISTORICAL' || isPlaybackMode) {
    const timeline = (colIdx === 1) ? timelineData1 : timelineData2;
    const strikes = getActiveStrikes(colIdx);
    const atmObj = strikes.find(s => s.is_atm);
    const atm = atmObj ? atmObj.strike : (strikes.length > 0 ? strikes[Math.floor(strikes.length / 2)].strike : '--');
    const spot = atm !== '--' ? `≈ ₹${Number(atm).toLocaleString('en-IN')}` : '--';
    const timeVal = (timeline && currentScrubIndex >= 0 && timeline[currentScrubIndex]) ? timeline[currentScrubIndex].time : (activeDate || 'HISTORICAL');
    return {
      atm: atm,
      spot: spot,
      time: timeVal
    };
  } else {
    const live = (colIdx === 1) ? liveData1 : liveData2;
    return {
      atm: live?.atm_strike || '--',
      spot: live?.spot_price ? `₹${live.spot_price.toLocaleString('en-IN')}` : '--',
      time: live?.time || 'LIVE'
    };
  }
}

function drawQuadrants() {
  const strikes1 = filterStrikes(getActiveStrikes(1));
  const strikes2 = filterStrikes(getActiveStrikes(2));

  // Update header titles & badges
  const h1 = getHeaderInfo(1);
  const h2 = getHeaderInfo(2);

  const atmBadge1 = document.getElementById('atm-badge-1');
  const spotText1 = document.getElementById('spot-text-1');
  if (atmBadge1) atmBadge1.textContent = `ATM: ${h1.atm}`;
  if (spotText1) spotText1.textContent = `Spot: ${h1.spot}`;

  const atmBadge2 = document.getElementById('atm-badge-2');
  const spotText2 = document.getElementById('spot-text-2');
  if (atmBadge2) atmBadge2.textContent = `ATM: ${h2.atm}`;
  if (spotText2) spotText2.textContent = `Spot: ${h2.spot}`;

  // Update overall counts
  const allStrikes = [...strikes1, ...strikes2];
  let lb = 0, sb = 0, sc = 0, lu = 0;
  allStrikes.forEach(s => {
    const bType = s.buildup_type || (
      (s.price_pchange >= 0 && s.oi_pchange >= 0) ? 'LONG_BUILDUP' :
      (s.price_pchange < 0 && s.oi_pchange >= 0) ? 'SHORT_BUILDUP' :
      (s.price_pchange >= 0 && s.oi_pchange < 0) ? 'SHORT_COVERING' : 'LONG_UNWINDING'
    );
    if (bType === 'LONG_BUILDUP') lb++;
    else if (bType === 'SHORT_BUILDUP') sb++;
    else if (bType === 'SHORT_COVERING') sc++;
    else if (bType === 'LONG_UNWINDING') lu++;
  });

  const cLB = document.getElementById('count-lb');
  const cSB = document.getElementById('count-sb');
  const cSC = document.getElementById('count-sc');
  const cLU = document.getElementById('count-lu');
  if (cLB) cLB.textContent = lb;
  if (cSB) cSB.textContent = sb;
  if (cSC) cSC.textContent = sc;
  if (cLU) cLU.textContent = lu;

  // Render SVGs in both columns
  renderQuadrantSVG('canvas-wrap-1', strikes1, 1);
  renderQuadrantSVG('canvas-wrap-2', strikes2, 2);
}

function filterStrikes(strikes) {
  if (!strikes) return [];
  if (activeFilter === 'ALL') return strikes;
  return strikes.filter(s => s.option_type === activeFilter);
}

function renderQuadrantSVG(wrapId, strikes, colIdx) {
  const container = document.getElementById(wrapId);
  if (!container) return;

  const width = container.clientWidth || 550;
  const height = Math.max(380, container.clientHeight || 420);
  const margin = { top: 30, right: 35, bottom: 35, left: 45 };
  const innerW = width - margin.left - margin.right;
  const innerH = height - margin.top - margin.bottom;

  // If NO DATA: Display clean institutional zero-dummy message
  if (!strikes || strikes.length === 0) {
    const isHist = (activeMode === 'HISTORICAL');
    container.innerHTML = `
      <svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" class="quadrant-svg">
        <rect width="${width}" height="${height}" fill="#080b12" />
        <g transform="translate(${width / 2}, ${height / 2})">
          <circle cx="0" cy="-24" r="28" fill="rgba(56, 189, 248, 0.06)" stroke="rgba(56, 189, 248, 0.2)" stroke-width="1.5" />
          <text x="0" y="-18" text-anchor="middle" font-size="22" fill="#38bdf8">${isHist ? '📅' : '⚡'}</text>
          <text x="0" y="24" text-anchor="middle" fill="#94a3b8" font-family="var(--font-mono)" font-size="13" font-weight="700" letter-spacing="0.5">
            ${isHist ? 'NO HISTORICAL STRIKE SNAPSHOTS RECORDED' : 'WAITING FOR LIVE MARKET STREAM'}
          </text>
          <text x="0" y="44" text-anchor="middle" fill="#64748b" font-family="var(--font-sans)" font-size="11">
            ${isHist ? `No recorded strike snapshots exist for ${activeDate || 'this date'}` : 'Real-time strike graph updates automatically during NSE trading hours (09:15 - 15:30 IST)'}
          </text>
        </g>
      </svg>
    `;
    return;
  }

  // Calculate dynamic axis limits
  let maxAbsOI = 15;
  let maxAbsPrice = 25;

  strikes.forEach(s => {
    const absOI = Math.abs(s.oi_pchange || 0);
    const absP = Math.abs(s.price_pchange || 0);
    if (absOI > maxAbsOI) maxAbsOI = absOI;
    if (absP > maxAbsPrice) maxAbsPrice = absP;
  });

  maxAbsOI = Math.min(150, Math.ceil(maxAbsOI * 1.15 / 5) * 5);
  maxAbsPrice = Math.min(200, Math.ceil(maxAbsPrice * 1.15 / 10) * 10);

  const xScale = (val) => margin.left + ((val + maxAbsOI) / (2 * maxAbsOI)) * innerW;
  const yScale = (val) => margin.top + ((maxAbsPrice - val) / (2 * maxAbsPrice)) * innerH;

  const zeroX = xScale(0);
  const zeroY = yScale(0);

  const volumes = strikes.map(s => s.volume || 1);
  const minVol = Math.min(...volumes, 1);
  const maxVol = Math.max(...volumes, 100);

  const getRadius = (vol) => {
    const norm = (vol - minVol) / Math.max(1, maxVol - minVol);
    return Math.round(9 + norm * 15);
  };

  let svg = `
    <svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" class="quadrant-svg">
      <defs>
        <filter id="glow-lb" x="-30%" y="-30%" width="160%" height="160%">
          <feGaussianBlur stdDeviation="3" result="blur" />
          <feComposite in="SourceGraphic" in2="blur" operator="over" />
        </filter>
        <filter id="glow-sb" x="-30%" y="-30%" width="160%" height="160%">
          <feGaussianBlur stdDeviation="3" result="blur" />
          <feComposite in="SourceGraphic" in2="blur" operator="over" />
        </filter>
      </defs>

      <!-- QUADRANT BACKGROUND TINTS -->
      <rect x="${zeroX}" y="${margin.top}" width="${margin.left + innerW - zeroX}" height="${zeroY - margin.top}"
            fill="rgba(16, 185, 129, 0.04)" />
      <rect x="${margin.left}" y="${margin.top}" width="${zeroX - margin.left}" height="${zeroY - margin.top}"
            fill="rgba(6, 182, 212, 0.04)" />
      <rect x="${margin.left}" y="${zeroY}" width="${zeroX - margin.left}" height="${margin.top + innerH - zeroY}"
            fill="rgba(245, 158, 11, 0.04)" />
      <rect x="${zeroX}" y="${zeroY}" width="${margin.left + innerW - zeroX}" height="${margin.top + innerH - zeroY}"
            fill="rgba(239, 68, 68, 0.04)" />

      <!-- WATERMARK QUADRANT LABELS -->
      <text x="${margin.left + 12}" y="${margin.top + 20}" class="quadrant-watermark" fill="rgba(6, 182, 212, 0.35)">Short Covering</text>
      <text x="${margin.left + innerW - 12}" y="${margin.top + 20}" text-anchor="end" class="quadrant-watermark" fill="rgba(16, 185, 129, 0.35)">Long Buildup</text>
      <text x="${margin.left + 12}" y="${margin.top + innerH - 12}" class="quadrant-watermark" fill="rgba(245, 158, 11, 0.35)">Long Unwinding</text>
      <text x="${margin.left + innerW - 12}" y="${margin.top + innerH - 12}" text-anchor="end" class="quadrant-watermark" fill="rgba(239, 68, 68, 0.35)">Short Buildup</text>

      <!-- AXIS GRID LINES & TICKS -->
      ${[-maxAbsOI * 0.5, 0, maxAbsOI * 0.5].map(tick => {
        const xPos = xScale(tick);
        return `
          <line x1="${xPos}" y1="${margin.top}" x2="${xPos}" y2="${margin.top + innerH}"
                stroke="${tick === 0 ? 'rgba(255, 255, 255, 0.25)' : 'rgba(255, 255, 255, 0.06)'}"
                stroke-width="${tick === 0 ? '1.5' : '1'}"
                stroke-dasharray="${tick === 0 ? 'none' : '3,3'}" />
          <text x="${xPos}" y="${margin.top + innerH + 18}" text-anchor="middle" class="axis-tick-text">
            ${tick > 0 ? '+' : ''}${Math.round(tick)}%
          </text>
        `;
      }).join('')}

      ${[-maxAbsPrice * 0.5, 0, maxAbsPrice * 0.5].map(tick => {
        const yPos = yScale(tick);
        return `
          <line x1="${margin.left}" y1="${yPos}" x2="${margin.left + innerW}" y2="${yPos}"
                stroke="${tick === 0 ? 'rgba(255, 255, 255, 0.25)' : 'rgba(255, 255, 255, 0.06)'}"
                stroke-width="${tick === 0 ? '1.5' : '1'}"
                stroke-dasharray="${tick === 0 ? 'none' : '3,3'}" />
          <text x="${margin.left - 8}" y="${yPos + 4}" text-anchor="end" class="axis-tick-text">
            ${tick > 0 ? '+' : ''}${Math.round(tick)}%
          </text>
        `;
      }).join('')}

      <text x="${margin.left + innerW / 2}" y="${margin.top + innerH + 32}" text-anchor="middle" class="axis-title-text">
        OI Change % →
      </text>
      <text x="${12}" y="${margin.top + innerH / 2}" text-anchor="middle" transform="rotate(-90 12 ${margin.top + innerH / 2})" class="axis-title-text">
        Price Change % →
      </text>

      <!-- STRIKE BUBBLES -->
      <g class="bubbles-group">
        ${strikes.map((s, idx) => {
          const cx = xScale(s.oi_pchange || 0);
          const cy = yScale(s.price_pchange || 0);
          const r = getRadius(s.volume || 1);
          const isCE = s.option_type === 'CE';

          let fillColor = '#10b981';
          let strokeColor = '#34d399';
          let shadowFilter = 'url(#glow-lb)';

          if (s.buildup_type === 'SHORT_BUILDUP') {
            fillColor = '#ef4444';
            strokeColor = '#f87171';
            shadowFilter = 'url(#glow-sb)';
          } else if (s.buildup_type === 'SHORT_COVERING') {
            fillColor = '#06b6d4';
            strokeColor = '#38bdf8';
          } else if (s.buildup_type === 'LONG_UNWINDING') {
            fillColor = '#f59e0b';
            strokeColor = '#fbbf24';
          }

          const ringStroke = isCE ? '#38bdf8' : '#f43f5e';
          const strikeLabel = `${Math.round(s.strike)} ${isCE ? 'CE' : 'PE'}`;

          return `
            <g class="strike-bubble-node" data-idx="${idx}" data-col="${colIdx}" transform="translate(${cx}, ${cy})">
              ${s.is_atm ? `
                <circle cx="0" cy="0" r="${r + 5}" fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="3,2" class="atm-halo-ring">
                  <animateTransform attributeName="transform" type="rotate" from="0" to="360" dur="8s" repeatCount="indefinite" />
                </circle>
              ` : ''}

              <circle cx="0" cy="0" r="${r}" fill="${fillColor}" fill-opacity="0.82"
                      stroke="${s.is_atm ? '#fbbf24' : strokeColor}" stroke-width="${s.is_atm ? 2.5 : 1.5}"
                      style="cursor: pointer; transition: transform 0.2s;" />

              <circle cx="0" cy="0" r="${Math.max(4, r - 3)}" fill="none" stroke="${ringStroke}" stroke-width="1" stroke-opacity="0.6" />

              <g transform="translate(0, ${r + 13})">
                <rect x="-24" y="-9" width="48" height="13" rx="3" fill="rgba(6, 8, 13, 0.85)" stroke="rgba(255,255,255,0.15)" stroke-width="0.5" />
                <text x="0" y="0" text-anchor="middle" class="bubble-strike-label" fill="#ffffff">
                  ${strikeLabel}
                </text>
              </g>
            </g>
          `;
        }).join('')}
      </g>
    </svg>
  `;

  container.innerHTML = svg;

  container.querySelectorAll('.strike-bubble-node').forEach(node => {
    node.addEventListener('mouseenter', (e) => {
      const idx = parseInt(node.getAttribute('data-idx'), 10);
      const s = strikes[idx];
      if (s) showTooltip(e, s);
    });

    node.addEventListener('mousemove', (e) => {
      moveTooltip(e);
    });

    node.addEventListener('mouseleave', () => {
      hideTooltip();
    });
  });
}

function showTooltip(e, s) {
  const tooltip = document.getElementById('strike-hud-tooltip');
  if (!tooltip) return;

  const isCE = s.option_type === 'CE';
  const bType = s.buildup_type || (
    (s.price_pchange >= 0 && s.oi_pchange >= 0) ? 'LONG_BUILDUP' :
    (s.price_pchange < 0 && s.oi_pchange >= 0) ? 'SHORT_BUILDUP' :
    (s.price_pchange >= 0 && s.oi_pchange < 0) ? 'SHORT_COVERING' : 'LONG_UNWINDING'
  );
  const bColor = (bType === 'LONG_BUILDUP') ? '#10b981' :
                 (bType === 'SHORT_BUILDUP') ? '#ef4444' :
                 (bType === 'SHORT_COVERING') ? '#06b6d4' : '#f59e0b';

  const sentimentLabel = s.sentiment_label || (
    (isCE && bType === 'LONG_BUILDUP') ? 'Call Buying (Bullish Momentum)' :
    (isCE && bType === 'SHORT_BUILDUP') ? 'Call Writing (Bearish Resistance Wall)' :
    (isCE && bType === 'SHORT_COVERING') ? 'Call Short Squeeze (Bears Covering)' :
    (isCE && bType === 'LONG_UNWINDING') ? 'Call Longs Liquidating (Profit Taking)' :
    (!isCE && bType === 'LONG_BUILDUP') ? 'Put Buying (Bearish Downside Bet)' :
    (!isCE && bType === 'SHORT_BUILDUP') ? 'Put Writing (Bullish Support Cushion)' :
    (!isCE && bType === 'SHORT_COVERING') ? 'Put Short Squeeze (Downside Panic)' :
    'Put Longs Liquidating (Bulls Rebounding)'
  );

  tooltip.innerHTML = `
    <div class="hud-header">
      <div class="hud-strike-title">
        <span class="hud-badge ${isCE ? 'hud-ce' : 'hud-pe'}">${s.option_type}</span>
        <span class="hud-strike-val">${s.strike.toLocaleString('en-IN')}</span>
        ${s.is_atm ? '<span class="hud-atm-pill">ATM STRIKE</span>' : ''}
      </div>
      <div class="hud-buildup-tag" style="color:${bColor}; border-color:${bColor};">
        ${bType.replace('_', ' ')}
      </div>
    </div>

    <div class="hud-grid">
      <div class="hud-item">
        <span class="hud-k">LTP (Price)</span>
        <span class="hud-v mono">₹${(s.ltp || 0).toFixed(2)} (${s.price_pchange >= 0 ? '+' : ''}${s.price_pchange}%)</span>
      </div>
      <div class="hud-item">
        <span class="hud-k">Open Interest</span>
        <span class="hud-v mono">${((s.oi || 0) / 100000).toFixed(2)}L (${s.oi_pchange >= 0 ? '+' : ''}${s.oi_pchange}%)</span>
      </div>
      <div class="hud-item">
        <span class="hud-k">OI Change</span>
        <span class="hud-v mono">${s.oi_chg >= 0 ? '+' : ''}${((s.oi_chg || 0) / 100000).toFixed(2)}L</span>
      </div>
      <div class="hud-item">
        <span class="hud-k">Traded Volume</span>
        <span class="hud-v mono">${((s.volume || 0) / 100000).toFixed(2)}L</span>
      </div>
    </div>

    <div class="hud-insight">
      <div class="hud-insight-title">💡 TRADER SENTIMENT INSIGHT</div>
      <div class="hud-insight-text">${sentimentLabel}</div>
    </div>
  `;

  tooltip.classList.remove('hidden');
  moveTooltip(e);
}

function moveTooltip(e) {
  const tooltip = document.getElementById('strike-hud-tooltip');
  if (!tooltip) return;

  const pad = 16;
  let x = e.clientX + pad;
  let y = e.clientY + pad;

  if (x + 300 > window.innerWidth) {
    x = e.clientX - 310;
  }
  if (y + 200 > window.innerHeight) {
    y = e.clientY - 210;
  }

  tooltip.style.left = `${x}px`;
  tooltip.style.top = `${y}px`;
}

function hideTooltip() {
  const tooltip = document.getElementById('strike-hud-tooltip');
  if (tooltip) tooltip.classList.add('hidden');
}

/**
 * Index Overview Ticker Bar Component
 * FLICKER-FREE: card structure built once; price/pct/range patched in-place.
 */
import { store } from '../state.js';

let _tickerBuilt  = false;
let _lastSymbols  = '';        // "s1|s2" to detect active-pair highlight change
let _lastSymList  = '';        // symbol names fingerprint to detect structural change

const DEFAULT_LIST = [
  { symbol: 'NIFTY',      name: 'NIFTY 50',     last: 23240.80,  change: 104.90, percent_change: 0.45, low: 23116.1, high: 23281.15 },
  { symbol: 'BANKNIFTY',  name: 'BANK NIFTY',   last: 56171.85,  change: 339.05, percent_change: 0.61, low: 55800.0, high: 56350.0  },
  { symbol: 'FINNIFTY',   name: 'FIN NIFTY',    last: 25216.15,  change: 136.75, percent_change: 0.55, low: 25050.0, high: 25290.0  },
  { symbol: 'MIDCPNIFTY', name: 'MIDCAP NIFTY', last: 14283.05,  change:  14.70, percent_change: 0.10, low: 14200.0, high: 14320.0  },
];

export function renderTickerBar(container, onSelectSymbol) {
  const state   = store.getState();
  const indices = state.indices || [];
  const s1      = state.symbol1;
  const s2      = state.symbol2;
  const cards   = indices.length >= 4 ? indices : DEFAULT_LIST;

  const symKey  = `${s1}|${s2}`;
  const symList = cards.map(c => c.symbol).join(',');

  // ── Build DOM structure only once (or when symbol list changes) ──────────
  if (!_tickerBuilt || symList !== _lastSymList || !container.querySelector('.ticker-grid')) {
    _tickerBuilt = true;
    _lastSymList = symList;

    const cardHtml = cards.map(item => {
      const isActive = (item.symbol === s1 || item.symbol === s2);
      return [
        `<div class="ticker-card ${isActive ? 'active' : ''}" data-symbol="${item.symbol}">`,
        '  <div class="ticker-card-header">',
        `    <span class="ticker-name">${item.name || item.symbol}</span>`,
        `    <span class="ticker-badge badge-bull" data-badge="${item.symbol}">`,
        `      \u25b2 +${Math.abs(item.percent_change || 0).toFixed(2)}%`,
        '    </span>',
        '  </div>',
        '  <div class="ticker-price-row">',
        `    <span class="ticker-price" data-price="${item.symbol}">`,
        `      ${_fmtPrice(item.last)}`,
        '    </span>',
        `    <span class="ticker-change text-bull" data-change="${item.symbol}">`,
        `      +${(item.change || 0).toFixed(2)}`,
        '    </span>',
        '  </div>',
        `  <div class="ticker-range-bar" data-range-tip="${item.symbol}" title="">`,
        `    <div class="ticker-range-fill" data-range-fill="${item.symbol}" style="width:50%;"></div>`,
        '  </div>',
        '</div>',
      ].join('\n');
    }).join('\n');

    container.innerHTML = `<div class="ticker-grid">${cardHtml}</div>`;

    container.querySelectorAll('.ticker-card').forEach(card => {
      card.addEventListener('click', () => {
        const sym = card.getAttribute('data-symbol');
        if (onSelectSymbol) onSelectSymbol(sym);
      });
    });

    _lastSymbols = ''; // force active-pair highlight update after rebuild
  }

  // ── Patch values in-place every call ────────────────────────────────────
  cards.forEach(item => {
    const isBull   = (item.percent_change || 0) >= 0;
    const low      = item.low  || item.last * 0.995;
    const high     = item.high || item.last * 1.005;
    const rangeSpan = Math.max(1, high - low);
    const pct      = Math.min(100, Math.max(0, ((item.last - low) / rangeSpan) * 100));

    const badgeEl  = container.querySelector(`[data-badge="${item.symbol}"]`);
    const priceEl  = container.querySelector(`[data-price="${item.symbol}"]`);
    const changeEl = container.querySelector(`[data-change="${item.symbol}"]`);
    const fillEl   = container.querySelector(`[data-range-fill="${item.symbol}"]`);
    const tipEl    = container.querySelector(`[data-range-tip="${item.symbol}"]`);

    if (badgeEl) {
      const newBadge = `${isBull ? '\u25b2 +' : '\u25bc '}${Math.abs(item.percent_change).toFixed(2)}%`;
      badgeEl.className = `ticker-badge ${isBull ? 'badge-bull' : 'badge-bear'}`;
      _setText(badgeEl, newBadge);
    }
    if (priceEl)  _setText(priceEl,  _fmtPrice(item.last));
    if (changeEl) {
      const chgTxt = `${isBull ? '+' : ''}${(item.change || 0).toFixed(2)}`;
      changeEl.className = `ticker-change ${isBull ? 'text-bull' : 'text-bear'}`;
      _setText(changeEl, chgTxt);
    }
    if (fillEl) fillEl.style.width = `${pct}%`;
    if (tipEl)  tipEl.title = `Low: ${low.toFixed(1)} | High: ${high.toFixed(1)}`;
  });

  // Update active-pair highlight only when pair changes
  if (symKey !== _lastSymbols) {
    _lastSymbols = symKey;
    container.querySelectorAll('.ticker-card').forEach(card => {
      const sym = card.getAttribute('data-symbol');
      card.classList.toggle('active', sym === s1 || sym === s2);
    });
  }
}

function _fmtPrice(v) {
  return v ? v.toLocaleString('en-IN', { minimumFractionDigits: 1, maximumFractionDigits: 2 }) : '--';
}
function _setText(el, text) {
  if (el && el.textContent !== text) el.textContent = text;
}








/**
 * Institutional Smart Signal Tracker & Paper Trading Bot Component
 * Adheres to UI Design Agent & Institutional Terminal Guidelines:
 * - Real-time Marked-to-Market (MTM) Positions with MFE / MAE Excursion Tracking
 * - Separate Buying Profit & Selling Profit Deck (Gross vs Net after Rs 100 Brokerage)
 * - Trade Quality Score (TQS) Badges & Institutional Filters
 * - Circuit Breaker, Daily Loss Limit & Cooldown Risk Monitors
 * - Category-Wise P&L Breakdown (Symbol-wise and Session-wise)
 * - Bot Pause / Resume & Instant Manual Squareoff Controls
 */
import { ApiClient } from '../api.js';
import { renderAtmSignalsTable } from './atm_signals_table.js?v=4.4.0';

let trackerDashboardData = null;
let trackerHistoryData = null;

export async function renderTradeTracker(container) {
  // Fetch latest tracker data
  try {
    const [dashRes, histRes] = await Promise.all([
      ApiClient.get('/api/tracker/dashboard'),
      ApiClient.get('/api/tracker/history?limit=30')
    ]);
    trackerDashboardData = dashRes?.data || dashRes || {};
    trackerHistoryData = histRes?.data || histRes?.trades || [];
  } catch (err) {
    console.warn('Tracker fetch error:', err);
  }

  const d = trackerDashboardData || {};
  const isActive = d.is_active !== undefined ? d.is_active : true;
  const summary = d.summary || {};
  const byRole = summary.by_role || {};
  const bySymbol = summary.by_symbol || {};
  const bySession = summary.by_session || {};
  const openTrades = d.active_positions || [];
  const learning = d.learning || {};
  const risk = d.risk_status || {};
  const concurrency = d.concurrency || { active_count: 0, max_concurrent: 4 };

  const totalGrossRealized = summary.total_gross_realized_pnl_inr || 0;
  const totalNetRealized = summary.total_net_realized_pnl_inr || 0;
  const totalBrokerage = summary.total_brokerage_inr || 0;
  const totalNetUnrealized = summary.total_net_unrealized_pnl_inr || 0;
  const netCombined = summary.net_combined_pnl_inr || (totalNetRealized + totalNetUnrealized);
  const grossCombined = summary.gross_combined_pnl_inr || totalGrossRealized;
  const winRate = summary.overall_win_rate_pct || 0;
  const profitFactor = summary.profit_factor || 1.0;
  const totalTrades = summary.total_trades || 0;
  const rollingExpectancy = summary.rolling_expectancy_inr || 0;
  const maxDrawdown = summary.max_drawdown_inr || 0;

  const sellerStats = byRole.SELLER || { gross_pnl: 0, net_pnl: 0, brokerage: 0, trades: 0, win_rate: 0, profit_factor: 1.0 };
  const buyerStats = byRole.BUYER || { gross_pnl: 0, net_pnl: 0, brokerage: 0, trades: 0, win_rate: 0, profit_factor: 1.0 };

  const circuitBreakerTripped = risk.circuit_breaker_tripped || false;
  const todayLoss = risk.today_realized_pnl_inr || 0;
  const dailyLimit = risk.daily_loss_limit_inr || 3500;

  container.innerHTML = `
    <div class="tracker-container">
      <!-- Top Bot Control & Risk Circuit Breaker Bar -->
      <div class="tracker-top-bar glass-panel">
        <div class="bot-status-indicator">
          <span class="status-pulse ${circuitBreakerTripped ? 'pulse-bear' : (isActive ? 'pulse-green' : 'pulse-amber')}"></span>
          <div style="display: flex; flex-direction: column;">
            <div style="display: flex; align-items: center; gap: 8px;">
              <span class="bot-title">INSTITUTIONAL SMART TRADE BOT</span>
              <span class="bot-badge ${circuitBreakerTripped ? 'badge-paused' : (isActive ? 'badge-active' : 'badge-paused')}">
                ${circuitBreakerTripped ? '🚨 CIRCUIT BREAKER TRIPPED' : (isActive ? '● RUNNING' : '⏸ PAUSED')}
              </span>
            </div>
            <span class="bot-subtext">
              Hours: 09:15 - 15:40 IST | Auto-Squareoff: 15:35 IST | Brokerage: Flat ₹100/lot (₹50 buy + ₹50 sell)
            </span>
          </div>
        </div>

        <div class="bot-controls">
          <div class="concurrency-pill" style="border-color: ${circuitBreakerTripped ? '#ef4444' : 'rgba(255,255,255,0.1)'};">
            <span>DAY P&L:</span>
            <strong class="${todayLoss >= 0 ? 'text-bull' : 'text-bear'}">₹${todayLoss.toLocaleString('en-IN')}</strong>
            <span style="color: var(--text-muted); font-size: 10px;">/ Limit: ₹${dailyLimit.toLocaleString('en-IN')}</span>
          </div>
          <div class="concurrency-pill">
            <span>CONCURRENCY:</span>
            <strong>${concurrency.active_count} / ${concurrency.max_concurrent} ACTIVE</strong>
          </div>
          <button class="bot-toggle-btn ${isActive ? 'btn-pause' : 'btn-resume'}" id="bot-toggle-btn">
            ${isActive ? '⏸ Pause Bot' : '▶ Enable Bot'}
          </button>
        </div>
      </div>

      <!-- Portfolio KPI Dashboard Deck (Focused on Gross vs Net & Buyer vs Seller) -->
      <div class="tracker-kpi-deck">
        <!-- Net Combined P&L -->
        <div class="glass-panel kpi-card">
          <div class="kpi-lbl">NET COMBINED P&L (AFTER BROKERAGE)</div>
          <div class="kpi-val ${netCombined >= 0 ? 'text-bull' : 'text-bear'}">
            ₹${netCombined.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
          </div>
          <div class="kpi-sub">
            Gross: ₹${grossCombined.toLocaleString('en-IN')} | Brokerage: -₹${totalBrokerage.toLocaleString('en-IN')} | MTM: ₹${totalNetUnrealized.toLocaleString('en-IN')}
          </div>
        </div>

        <!-- Win Rate & Mathematical Expectancy -->
        <div class="glass-panel kpi-card">
          <div class="kpi-lbl">OVERALL WIN RATE & EXPECTANCY</div>
          <div class="kpi-val text-bull">
            ${winRate.toFixed(1)}%
          </div>
          <div class="kpi-sub">
            Expectancy: ₹${rollingExpectancy.toFixed(0)}/trade | PF: ${profitFactor} | Max DD: ₹${maxDrawdown.toLocaleString('en-IN')}
          </div>
        </div>

        <!-- 🚀 BUYER REGIME PROFIT (HIGHLIGHTED & PRIORITIZED) -->
        <div class="glass-panel kpi-card" style="border: 1px solid rgba(56, 189, 248, 0.35); background: linear-gradient(135deg, rgba(56, 189, 248, 0.08) 0%, rgba(15, 23, 42, 0.6) 100%);">
          <div class="kpi-lbl" style="color: #38bdf8; font-weight: 800;">🚀 BUYER REGIME PROFIT (MOMENTUM)</div>
          <div class="kpi-val ${buyerStats.net_pnl >= 0 ? 'text-bull' : 'text-bear'}">
            ₹${buyerStats.net_pnl.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
          </div>
          <div class="kpi-sub" style="color: #94a3b8;">
            Gross: ₹${buyerStats.gross_pnl.toLocaleString('en-IN')} | Brok: -₹${buyerStats.brokerage.toLocaleString('en-IN')} | ${buyerStats.trades} Trades (${buyerStats.win_rate}% Win)
          </div>
        </div>

        <!-- 🛡️ SELLER REGIME PROFIT -->
        <div class="glass-panel kpi-card">
          <div class="kpi-lbl">🛡️ SELLER REGIME PROFIT (THETA DECAY)</div>
          <div class="kpi-val ${sellerStats.net_pnl >= 0 ? 'text-bull' : 'text-bear'}">
            ₹${sellerStats.net_pnl.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
          </div>
          <div class="kpi-sub">
            Gross: ₹${sellerStats.gross_pnl.toLocaleString('en-IN')} | Brok: -₹${sellerStats.brokerage.toLocaleString('en-IN')} | ${sellerStats.trades} Trades (${sellerStats.win_rate}% Win)
          </div>
        </div>
      </div>

      <!-- Category-Wise Index Performance Breakdown -->
      <div class="glass-panel" style="padding: 14px;">
        <div class="panel-header" style="margin-bottom: 10px;">
          <div class="panel-title">
            <span>📊</span>
            <span>CATEGORY-WISE P&L BY INDEX (1 CONCURRENT TRADE PER SYMBOL)</span>
          </div>
          <span style="font-size: 11px; color: var(--text-muted);">
            Enforces strict concurrency: Max 1 active trade per index simultaneously
          </span>
        </div>
        <div class="symbol-pnl-grid">
          ${renderSymbolPnlCard('NIFTY', bySymbol.NIFTY, 75, openTrades, d.technical_indicators?.NIFTY)}
          ${renderSymbolPnlCard('BANKNIFTY', bySymbol.BANKNIFTY, 30, openTrades, d.technical_indicators?.BANKNIFTY)}
          ${renderSymbolPnlCard('FINNIFTY', bySymbol.FINNIFTY, 65, openTrades, d.technical_indicators?.FINNIFTY)}
          ${renderSymbolPnlCard('MIDCPNIFTY', bySymbol.MIDCPNIFTY, 120, openTrades, d.technical_indicators?.MIDCPNIFTY)}
        </div>
      </div>

      <!-- Time of Day Session Performance Breakdown -->
      <div class="glass-panel" style="padding: 14px;">
        <div class="panel-header" style="margin-bottom: 10px;">
          <div class="panel-title">
            <span>⏱️</span>
            <span>TIME-OF-DAY SESSION PERFORMANCE (NET P&L)</span>
          </div>
        </div>
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px;">
          <div class="session-box">
            <span class="session-title">🌅 MORNING (09:15 - 11:30)</span>
            <strong class="session-val ${(bySession.MORNING?.net_pnl || 0) >= 0 ? 'text-bull' : 'text-bear'}">
              ₹${(bySession.MORNING?.net_pnl || 0).toLocaleString('en-IN')}
            </strong>
            <span class="session-sub">${bySession.MORNING?.trades || 0} Trades | ${bySession.MORNING?.win_rate || 0}% Win Rate</span>
          </div>
          <div class="session-box">
            <span class="session-title">☕ MIDDAY (11:30 - 13:30)</span>
            <strong class="session-val ${(bySession.MIDDAY?.net_pnl || 0) >= 0 ? 'text-bull' : 'text-bear'}">
              ₹${(bySession.MIDDAY?.net_pnl || 0).toLocaleString('en-IN')}
            </strong>
            <span class="session-sub">${bySession.MIDDAY?.trades || 0} Trades | Strict Chop Filter</span>
          </div>
          <div class="session-box">
            <span class="session-title">⚡ AFTERNOON (13:30 - 15:35)</span>
            <strong class="session-val ${(bySession.AFTERNOON?.net_pnl || 0) >= 0 ? 'text-bull' : 'text-bear'}">
              ₹${(bySession.AFTERNOON?.net_pnl || 0).toLocaleString('en-IN')}
            </strong>
            <span class="session-sub">${bySession.AFTERNOON?.trades || 0} Trades | Momentum Expansion</span>
          </div>
        </div>
      </div>

      <!-- Continuous Live ATM +- 1 Signals Table (PineScript + Real Option Chain) -->
      <div id="bot-atm-signals-mount"></div>

      <!-- Active Open Positions with Live Excursion (MFE / MAE) Badges -->
      <div class="glass-panel" style="padding: 14px;">
        <div class="panel-header" style="margin-bottom: 12px;">
          <div class="panel-title">
            <span>⚡</span>
            <span>ACTIVE LIVE POSITIONS (${openTrades.length} / 4 CONCURRENT)</span>
          </div>
          <span style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted);">
            Auto-Updates Live with Real Option Chain Ticks & Trailing SL
          </span>
        </div>

        ${openTrades.length === 0 ? `
          <div class="no-positions-box">
            <span style="font-size: 28px;">🛡️</span>
            <div style="font-weight: 700; color: #f1f5f9;">No Active Positions Currently Open</div>
            <div style="font-size: 12px; color: var(--text-muted); max-width: 480px; text-align: center;">
              Bot evaluates live ticks with TQS >= 70, persistence checks, ATM/1-ITM preference, and rejects low-premium junk.
            </div>
          </div>
        ` : `
          <div class="active-positions-list">
            ${openTrades.map(tr => renderActivePositionCard(tr)).join('')}
          </div>
        `}
      </div>

      <!-- Self-Learning & Adaptive Intelligence Deck -->
      <div class="glass-panel learning-box">
        <div class="panel-header" style="margin-bottom: 8px;">
          <div class="panel-title" style="font-size: 12px;">
            <span>🧠</span>
            <span>ADAPTIVE LEARNING & INSTITUTIONAL QUALITY GATES</span>
          </div>
          <span class="pop-pill">ITERATION #${learning.learning_iterations || 0}</span>
        </div>
        <div class="learning-grid">
          <div class="learning-metric">
            <span class="l-lbl">Buyer Min TQS Score</span>
            <strong class="l-val text-accent">${(learning.buyer_min_tqs || 70).toFixed(0)} / 100</strong>
            <span class="l-sub">ATM/1-ITM + Momentum + Liquidity</span>
          </div>
          <div class="learning-metric">
            <span class="l-lbl">Seller Min TQS Score</span>
            <strong class="l-val text-bull">${(learning.seller_min_tqs || 66).toFixed(0)} / 100</strong>
            <span class="l-sub">Wall defense & Theta yield</span>
          </div>
          <div class="learning-metric">
            <span class="l-lbl">Daily Loss Circuit Breaker</span>
            <strong class="l-val" style="color: #ef4444;">-₹${(learning.daily_loss_limit_inr || 3500).toLocaleString('en-IN')}</strong>
            <span class="l-sub">Auto-halts bot if breached</span>
          </div>
          <div class="learning-metric">
            <span class="l-lbl">PineScript ADX Floor</span>
            <strong class="l-val" style="color: #38bdf8;">ADX ≥ 18.0</strong>
            <span class="l-sub">Filters low-volatility theta drag</span>
          </div>
          <div class="learning-metric">
            <span class="l-lbl">PineScript OTT Channel</span>
            <strong class="l-val" style="color: #c084fc;">VAR (CMO) + 0.3%</strong>
            <span class="l-sub">Blocks counter-trend false breakouts</span>
          </div>
        </div>
      </div>

      <!-- Closed Trades History / Journal with MFE / MAE Excursions -->
      <div class="glass-panel" style="padding: 14px;">
        <div class="panel-header" style="margin-bottom: 12px;">
          <div class="panel-title">
            <span>📜</span>
            <span>COMPLETED TRADES JOURNAL (GROSS VS NET AFTER ₹100 BROKERAGE)</span>
          </div>
        </div>

        <div class="table-container">
          <table class="journal-table">
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Role</th>
                <th>Strategy Name</th>
                <th>Time (In/Out)</th>
                <th style="text-align: right;">Entry ₹</th>
                <th style="text-align: right;">Exit ₹</th>
                <th style="text-align: center;">TQS</th>
                <th style="text-align: right;">Peak (MFE)</th>
                <th style="text-align: right;">Max DD (MAE)</th>
                <th style="text-align: right;">Gross P&L</th>
                <th style="text-align: right;">Brokerage</th>
                <th style="text-align: right;">Net P&L</th>
                <th>Exit Reason</th>
              </tr>
            </thead>
            <tbody>
              ${trackerHistoryData && trackerHistoryData.length ? trackerHistoryData.map(tr => renderJournalRow(tr)).join('') : `
                <tr>
                  <td colspan="13" style="text-align: center; color: var(--text-muted); padding: 24px;">
                    No closed trades recorded yet. As trades reach Target, Trailing SL, or EOD Close (15:35), they will appear here with full MFE/MAE analysis.
                  </td>
                </tr>
              `}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  // Attach Toggle Button Event
  const toggleBtn = container.querySelector('#bot-toggle-btn');
  if (toggleBtn) {
    toggleBtn.addEventListener('click', async () => {
      const nextState = !isActive;
      try {
        await ApiClient.post('/api/tracker/toggle', { active: nextState });
        renderTradeTracker(container);
      } catch (e) {
        alert('Failed to toggle bot state: ' + e.message);
      }
    });
  }

  // Attach Squareoff Buttons
  container.querySelectorAll('.btn-squareoff').forEach(btn => {
    btn.addEventListener('click', async () => {
      const tid = btn.getAttribute('data-trade-id');
      if (tid && confirm(`Are you sure you want to manually square off position ${tid}?`)) {
        try {
          await ApiClient.post(`/api/tracker/squareoff/${tid}`, {});
          renderTradeTracker(container);
        } catch (e) {
          alert('Squareoff failed: ' + e.message);
        }
      }
    });
  });

  // Mount Continuous Live ATM +- 1 Signals Table
  const atmMount = container.querySelector('#bot-atm-signals-mount');
  if (atmMount) {
    renderAtmSignalsTable(atmMount);
  }
}

function renderSymbolPnlCard(symbol, stats, lotSize, openTrades, tech) {
  const s = stats || { gross_pnl: 0, net_pnl: 0, brokerage: 0, trades: 0, win_rate: 0 };
  const isOpen = openTrades.some(t => t.symbol === symbol);
  const ottTrend = tech?.ott_trend || 'NEUTRAL';
  const adxVal = tech?.adx !== undefined ? tech.adx.toFixed(1) : '--';
  const isTrending = (tech?.adx || 0) >= 18.0;
  const isBull = ottTrend === 'BULLISH';
  const isBear = ottTrend === 'BEARISH';

  return `
    <div class="symbol-pnl-card">
      <div class="sym-pnl-header">
        <span class="sym-name">${symbol}</span>
        <div style="display: flex; gap: 4px; align-items: center;">
          <span class="sym-tech-tag ${isBull ? 'tech-bull' : (isBear ? 'tech-bear' : 'tech-neutral')}" title="PineScript OTT Trend Filter">
            ${isBull ? '▲ OTT BULL' : (isBear ? '▼ OTT BEAR' : '— OTT')}
          </span>
          <span class="sym-status-tag ${isOpen ? 'tag-open' : 'tag-idle'}">
            ${isOpen ? '● 1 OPEN' : 'IDLE'}
          </span>
        </div>
      </div>
      <div class="sym-pnl-val ${s.net_pnl >= 0 ? 'text-bull' : 'text-bear'}">
        ₹${s.net_pnl.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
      </div>
      <div class="sym-pnl-meta">
        <span>${s.trades} Trades | ${s.win_rate}% Win</span>
        <span style="font-weight: 700; color: ${isTrending ? '#38bdf8' : '#94a3b8'};">
          ADX ${adxVal} ${isTrending ? '🔥' : '💤'}
        </span>
      </div>
    </div>
  `;
}

function renderActivePositionCard(tr) {
  const isSeller = tr.role === 'SELLER';
  const grossPnl = tr.gross_unrealized_pnl_inr || 0;
  const netPnl = tr.unrealized_pnl_inr || (grossPnl - 100);
  const entry = tr.entry_net_price || 0;
  const curr = tr.current_net_price || entry;
  const target = tr.target_price || 0;
  const sl = tr.trailing_stop_price || tr.stop_loss_price || 0;
  const tqs = tr.tqs_score || 0;
  const mfe = tr.mfe_inr || 0;
  const mae = tr.mae_inr || 0;

  // Calculate target progress %
  let progressPct = 0;
  if (isSeller) {
    const totalDist = entry - target;
    const covered = entry - curr;
    progressPct = totalDist > 0 ? Math.min(100, Math.max(0, (covered / totalDist) * 100)) : 0;
  } else {
    const totalDist = target - entry;
    const covered = curr - entry;
    progressPct = totalDist > 0 ? Math.min(100, Math.max(0, (covered / totalDist) * 100)) : 0;
  }

  return `
    <div class="active-position-card ${isSeller ? 'card-seller' : 'card-buyer'}">
      <div class="pos-header">
        <div style="display: flex; align-items: center; gap: 8px;">
          <span class="pos-role-badge ${isSeller ? 'badge-seller' : 'badge-buyer'}">
            ${isSeller ? '🛡️ SELLER' : '🚀 BUYER'}
          </span>
          <span class="pos-sym">${tr.symbol}</span>
          <span class="pos-strat">${tr.strategy_type.replace(/_/g, ' ')}</span>
          <span style="font-size: 10px; font-weight: 800; padding: 1px 6px; border-radius: 4px; background: ${(tr.lots || 1) === 2 ? 'rgba(245,158,11,0.2)' : 'rgba(56,189,248,0.15)'}; color: ${(tr.lots || 1) === 2 ? '#fbbf24' : '#38bdf8'}; border: 1px solid ${(tr.lots || 1) === 2 ? '#fbbf24' : '#38bdf8'};">
            ${tr.lots || 1} LOT${(tr.lots || 1) > 1 ? 'S' : ''} (${tr.lot_size} Qty)
          </span>
          ${tqs > 0 ? `<span class="tqs-pill">TQS ${tqs.toFixed(0)}</span>` : ''}
        </div>
        <button class="btn-squareoff" data-trade-id="${tr.id}" title="Immediately exit at current market price">
          ⚡ Square Off
        </button>
      </div>

      <div class="pos-legs">
        ${(tr.legs || []).map(l => `
          <span class="pos-leg-pill">
            <strong>${l.action}</strong> ${l.strike} ${l.option_type} @ ₹${(l.current_ltp || l.entry_ltp || 0).toFixed(2)}
          </span>
        `).join('')}
      </div>

      ${tr.signal_details ? `
        <div style="font-size: 10px; color: #94a3b8; background: rgba(255,255,255,0.02); padding: 4px 8px; border-radius: 4px; margin-top: 6px; border-left: 2px solid #38bdf8; word-break: break-word;">
          🎯 ${tr.signal_details}
        </div>
      ` : ''}

      <div class="pos-metrics-grid">
        <div class="pos-param">
          <span class="p-lbl">ENTRY</span>
          <span class="p-val">₹${entry.toFixed(2)}</span>
        </div>
        <div class="pos-param">
          <span class="p-lbl">CURRENT CMP</span>
          <span class="p-val" style="color: #38bdf8;">₹${curr.toFixed(2)}</span>
        </div>
        <div class="pos-param">
          <span class="p-lbl">TARGET</span>
          <span class="p-val text-bull">₹${target.toFixed(2)}</span>
        </div>
        <div class="pos-param">
          <span class="p-lbl">TRAILING SL</span>
          <span class="p-val text-bear">₹${sl.toFixed(2)}</span>
        </div>
        <div class="pos-param">
          <span class="p-lbl">NET P&L (₹${(100 * (tr.lots || 1)).toFixed(0)} BROK)</span>
          <span class="p-val ${netPnl >= 0 ? 'text-bull' : 'text-bear'}" style="font-size: 14px; font-weight: 800;">
            ${netPnl >= 0 ? '+' : ''}₹${netPnl.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
          </span>
        </div>
      </div>

      <!-- Live Excursion Pill (MFE & MAE) -->
      <div style="display: flex; gap: 10px; margin-top: 8px; font-size: 11px;">
        <span style="color: #10b981; background: rgba(16, 185, 129, 0.1); padding: 2px 8px; border-radius: 4px;">
          📈 Peak Gain (MFE): +₹${mfe.toLocaleString('en-IN')}
        </span>
        <span style="color: #ef4444; background: rgba(239, 68, 68, 0.1); padding: 2px 8px; border-radius: 4px;">
          📉 Max Drawdown (MAE): -₹${Math.abs(mae).toLocaleString('en-IN')}
        </span>
      </div>

      <!-- Target Progress Bar -->
      <div class="pos-progress-wrapper" style="margin-top: 8px;">
        <div class="progress-bar-header">
          <span>PROGRESS TO TARGET</span>
          <span>${progressPct.toFixed(0)}%</span>
        </div>
        <div class="progress-bar-bg">
          <div class="progress-bar-fill ${netPnl >= 0 ? 'fill-bull' : 'fill-bear'}" style="width: ${progressPct}%;"></div>
        </div>
      </div>
    </div>
  `;
}

function renderJournalRow(tr) {
  const grossPnl = tr.gross_realized_pnl_inr || 0;
  const netPnl = tr.realized_pnl_inr || (grossPnl - 100);
  const brokerage = tr.brokerage_inr || (100.0 * (tr.lots || 1));
  const entryNet = tr.entry_net_price || 0;
  const exitNet = tr.exit_net_price || 0;
  const isSeller = tr.role === 'SELLER';
  const tqs = tr.tqs_score || 0;
  const mfe = tr.mfe_inr || 0;
  const mae = tr.mae_inr || 0;

  const entryTime = tr.entry_time ? tr.entry_time.slice(11, 16) : '--';
  const exitTime = tr.exit_time ? tr.exit_time.slice(11, 16) : '--';

  return `
    <tr>
      <td><strong>${tr.symbol}</strong></td>
      <td>
        <span class="${isSeller ? 'text-bull' : 'text-accent'}" style="font-weight: 700; font-size: 11px;">
          ${isSeller ? '🛡️ SELLER' : '🚀 BUYER'}
        </span>
      </td>
      <td style="font-size: 11px; max-width: 240px;">
        <div style="font-weight: 700; color: #f8fafc; display: flex; align-items: center; gap: 6px;">
          <span>${tr.strategy_type.replace(/_/g, ' ')}</span>
          <span style="font-size: 9px; padding: 1px 5px; border-radius: 3px; background: ${(tr.lots || 1) === 2 ? 'rgba(245,158,11,0.2)' : 'rgba(56,189,248,0.15)'}; color: ${(tr.lots || 1) === 2 ? '#fbbf24' : '#38bdf8'}; font-weight: 800;">
            ${tr.lots || 1} LOT${(tr.lots || 1) > 1 ? 'S' : ''}
          </span>
        </div>
        ${tr.signal_details ? `
          <div style="font-size: 9.5px; color: var(--text-muted); margin-top: 3px; line-height: 1.25; word-break: break-word;" title="${tr.signal_details}">
            ${tr.signal_details}
          </div>
        ` : ''}
      </td>
      <td style="font-family: var(--font-mono); font-size: 11px;">${entryTime} → ${exitTime}</td>
      <td style="text-align: right; font-family: var(--font-mono);">₹${entryNet.toFixed(1)}</td>
      <td style="text-align: right; font-family: var(--font-mono);">₹${exitNet.toFixed(1)}</td>
      <td style="text-align: center;">
        <span class="tqs-pill" style="font-size: 10px;">${tqs > 0 ? tqs.toFixed(0) : '--'}</span>
      </td>
      <td style="text-align: right; font-family: var(--font-mono); color: #10b981; font-size: 11px;">
        +₹${mfe.toLocaleString('en-IN', { maximumFractionDigits: 0 })}
      </td>
      <td style="text-align: right; font-family: var(--font-mono); color: #ef4444; font-size: 11px;">
        -₹${Math.abs(mae).toLocaleString('en-IN', { maximumFractionDigits: 0 })}
      </td>
      <td style="text-align: right; font-family: var(--font-mono); color: ${grossPnl >= 0 ? '#10b981' : '#ef4444'};">
        ₹${grossPnl.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
      </td>
      <td style="text-align: right; font-family: var(--font-mono); color: var(--text-muted); font-size: 11px;">
        -₹${brokerage.toFixed(0)}
      </td>
      <td style="text-align: right; font-family: var(--font-mono); font-weight: 800; color: ${netPnl >= 0 ? '#10b981' : '#ef4444'};">
        ${netPnl >= 0 ? '+' : ''}₹${netPnl.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
      </td>
      <td>
        <span class="reason-tag ${netPnl >= 0 ? 'reason-win' : 'reason-loss'}">
          ${tr.exit_reason || 'CLOSED'}
        </span>
      </td>
    </tr>
  `;
}
/**
 * API Client & Resilient WebSocket Streaming Manager
 */

export const ApiClient = {
  baseUrl: window.location.origin,

  async get(endpoint) {
    try {
      const res = await fetch(`${this.baseUrl}${endpoint}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`);
      return await res.json();
    } catch (err) {
      console.warn(`API GET error on ${endpoint}:`, err);
      return null;
    }
  },

  async post(endpoint, data) {
    try {
      const res = await fetch(`${this.baseUrl}${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${res.status}`);
      }
      return await res.json();
    } catch (err) {
      console.warn(`API POST error on ${endpoint}:`, err);
      throw err;
    }
  },

  // Endpoints
  fetchSession() {
    return this.get('/api/market/session');
  },

  fetchIndices() {
    return this.get('/api/market/indices');
  },

  fetchOIAnalytics(symbol = 'NIFTY') {
    return this.get(`/api/oi/analytics/${symbol}`);
  },

  async fetchSignals(symbol = 'NIFTY') {
    const res = await this.get(`/api/signals/decision/${symbol}`);
    return res?.data || res;
  },

  async fetchAtmSignals() {
    const res = await this.get('/api/signals/atm-signals');
    return res?.data || [];
  },

  async fetchOptionConfluence(symbol = 'NIFTY', range = 2) {
    const res = await this.get(`/api/confluence/${symbol}?range=${range}`);
    return res;
  },

  async fetchOptionChart(symbol = 'NIFTY', strike = null, optionType = 'CE') {
    let url = `/api/option-chart/candles/${symbol}?option_type=${optionType}`;
    if (strike) url += `&strike=${strike}`;
    const res = await this.get(url);
    return res?.data || null;
  },

  async fetchActiveOptionStrikes(symbol = 'NIFTY') {
    const res = await this.get(`/api/option-chart/active-strikes/${symbol}`);
    return res?.data || res;
  },

  fetchSmartMoney(symbol = 'NIFTY') {
    return this.get(`/api/signals/smart-money/${symbol}`);
  },

  fetchOptionChain(symbol = 'NIFTY') {
    return this.get(`/api/market/option-chain/${symbol}`);
  },

  fetchSmartOITrend(symbol = 'NIFTY', interval = 5, date = null, range = 'ALL') {
    let url = `/api/smart-oi/trend/${symbol}?interval=${interval}&range_mode=${range}`;
    if (date) url += `&date=${encodeURIComponent(date)}`;
    return this.get(url);
  },

  fetchSmartOIDates(symbol = 'NIFTY') {
    return this.get(`/api/smart-oi/dates/${symbol}`);
  },

  fetchStrikeBuildup(symbol = 'NIFTY', range = 5, timeStr = null, tradeDate = null) {
    let url = `/api/buildup-lab/strikes/${symbol}?range=${range}`;
    if (timeStr) url += `&time_str=${encodeURIComponent(timeStr)}`;
    if (tradeDate) url += `&trade_date=${encodeURIComponent(tradeDate)}`;
    return this.get(url);
  },

  fetchStrikeTimeline(symbol = 'NIFTY', range = 5, tradeDate = null) {
    let url = `/api/buildup-lab/timeline/${symbol}?range=${range}`;
    if (tradeDate) url += `&trade_date=${encodeURIComponent(tradeDate)}`;
    return this.get(url);
  },

  fetchStrikeDates(symbol = 'NIFTY') {
    return this.get(`/api/buildup-lab/dates/${symbol}`);
  },

  fetchPriceVsOIData(symbol = 'NIFTY', strike = null, date = null, interval = 1, mode = 'AUTO') {
    let url = `/api/price-vs-oi/data/${symbol}?interval=${interval}&mode=${mode}`;
    if (strike) url += `&strike=${encodeURIComponent(strike)}`;
    if (date) url += `&trade_date=${encodeURIComponent(date)}`;
    return this.get(url);
  },

  fetchPriceVsOIDates(symbol = 'NIFTY') {
    return this.get(`/api/price-vs-oi/dates/${symbol}`);
  },

  fetchFyersStatus() {
    return this.get('/api/fyers/status');
  },

  saveFyersToken(token) {
    return this.post('/api/fyers/token', { access_token: token });
  },

  saveFyersCredentials(clientId, secretKey, redirectUri) {
    return this.post('/api/fyers/credentials', {
      client_id: clientId,
      secret_key: secretKey,
      redirect_uri: redirectUri
    });
  }
};

/**
 * WebSocket Streaming Client with auto-reconnect
 */
export class StreamClient {
  constructor(onMessage, onStatusChange) {
    this.onMessage = onMessage;
    this.onStatusChange = onStatusChange;
    this.ws = null;
    this.activeSymbol = 'NIFTY';
    this.reconnectTimer = null;
  }

  connect() {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${proto}//${window.location.host}/ws/live`;

    try {
      this.ws = new WebSocket(wsUrl);

      this.ws.onopen = () => {
        if (this.onStatusChange) this.onStatusChange(true);
        this.subscribe(this.activeSymbol);
      };

      this.ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (this.onMessage) this.onMessage(data);
        } catch (e) {
          console.debug('WS parse error', e);
        }
      };

      this.ws.onclose = () => {
        if (this.onStatusChange) this.onStatusChange(false);
        this.scheduleReconnect();
      };

      this.ws.onerror = () => {
        this.ws.close();
      };
    } catch (e) {
      this.scheduleReconnect();
    }
  }

  subscribe(symbol) {
    this.activeSymbol = symbol;
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ action: 'subscribe', symbol: symbol }));
    }
  }

  scheduleReconnect() {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = setTimeout(() => this.connect(), 3000);
  }
}

/**
 * API Client & Resilient WebSocket Streaming Manager
 */

export const ApiClient = {
  baseUrl: window.location.origin,

  async get(endpoint) {
    try {
      const res = await fetch(`${this.baseUrl}${endpoint}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`);
      return await res.json();
    } catch (err) {
      console.warn(`API GET error on ${endpoint}:`, err);
      return null;
    }
  },

  async post(endpoint, data) {
    try {
      const res = await fetch(`${this.baseUrl}${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${res.status}`);
      }
      return await res.json();
    } catch (err) {
      console.warn(`API POST error on ${endpoint}:`, err);
      throw err;
    }
  },

  // Endpoints
  fetchSession() {
    return this.get('/api/market/session');
  },

  fetchIndices() {
    return this.get('/api/market/indices');
  },

  fetchOIAnalytics(symbol = 'NIFTY') {
    return this.get(`/api/oi/analytics/${symbol}`);
  },

  async fetchSignals(symbol = 'NIFTY') {
    const res = await this.get(`/api/signals/decision/${symbol}`);
    return res?.data || res;
  },

  async fetchAtmSignals() {
    const res = await this.get('/api/signals/atm-signals');
    return res?.data || [];
  },

  async fetchOptionConfluence(symbol = 'NIFTY', range = 2) {
    const res = await this.get(`/api/confluence/${symbol}?range=${range}`);
    return res;
  },

  async fetchOptionChart(symbol = 'NIFTY', strike = null, optionType = 'CE') {
    let url = `/api/option-chart/candles/${symbol}?option_type=${optionType}`;
    if (strike) url += `&strike=${strike}`;
    const res = await this.get(url);
    return res?.data || null;
  },

  async fetchActiveOptionStrikes(symbol = 'NIFTY') {
    const res = await this.get(`/api/option-chart/active-strikes/${symbol}`);
    return res?.data || res;
  },

  fetchSmartMoney(symbol = 'NIFTY') {
    return this.get(`/api/signals/smart-money/${symbol}`);
  },

  fetchOptionChain(symbol = 'NIFTY') {
    return this.get(`/api/market/option-chain/${symbol}`);
  },

  fetchSmartOITrend(symbol = 'NIFTY', interval = 5, date = null, range = 'ALL') {
    let url = `/api/smart-oi/trend/${symbol}?interval=${interval}&range_mode=${range}`;
    if (date) url += `&date=${encodeURIComponent(date)}`;
    return this.get(url);
  },

  fetchSmartOIDates(symbol = 'NIFTY') {
    return this.get(`/api/smart-oi/dates/${symbol}`);
  },

  fetchStrikeBuildup(symbol = 'NIFTY', range = 5, timeStr = null, tradeDate = null) {
    let url = `/api/buildup-lab/strikes/${symbol}?range=${range}`;
    if (timeStr) url += `&time_str=${encodeURIComponent(timeStr)}`;
    if (tradeDate) url += `&trade_date=${encodeURIComponent(tradeDate)}`;
    return this.get(url);
  },

  fetchStrikeTimeline(symbol = 'NIFTY', range = 5, tradeDate = null) {
    let url = `/api/buildup-lab/timeline/${symbol}?range=${range}`;
    if (tradeDate) url += `&trade_date=${encodeURIComponent(tradeDate)}`;
    return this.get(url);
  },

  fetchStrikeDates(symbol = 'NIFTY') {
    return this.get(`/api/buildup-lab/dates/${symbol}`);
  },

  fetchPriceVsOIData(symbol = 'NIFTY', strike = null, date = null, interval = 1, mode = 'AUTO') {
    let url = `/api/price-vs-oi/data/${symbol}?interval=${interval}&mode=${mode}`;
    if (strike) url += `&strike=${encodeURIComponent(strike)}`;
    if (date) url += `&trade_date=${encodeURIComponent(date)}`;
    return this.get(url);
  },

  fetchPriceVsOIDates(symbol = 'NIFTY') {
    return this.get(`/api/price-vs-oi/dates/${symbol}`);
  },

  fetchFyersStatus() {
    return this.get('/api/fyers/status');
  },

  saveFyersToken(token) {
    return this.post('/api/fyers/token', { access_token: token });
  },

  saveFyersCredentials(clientId, secretKey, redirectUri) {
    return this.post('/api/fyers/credentials', {
      client_id: clientId,
      secret_key: secretKey,
      redirect_uri: redirectUri
    });
  }
};

/**
 * WebSocket Streaming Client with auto-reconnect
 */
export class StreamClient {
  constructor(onMessage, onStatusChange) {
    this.onMessage = onMessage;
    this.onStatusChange = onStatusChange;
    this.ws = null;
    this.activeSymbol = 'NIFTY';
    this.reconnectTimer = null;
  }

  connect() {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${proto}//${window.location.host}/ws/live`;

    try {
      this.ws = new WebSocket(wsUrl);

      this.ws.onopen = () => {
        if (this.onStatusChange) this.onStatusChange(true);
        this.subscribe(this.activeSymbol);
      };

      this.ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (this.onMessage) this.onMessage(data);
        } catch (e) {
          console.debug('WS parse error', e);
        }
      };

      this.ws.onclose = () => {
        if (this.onStatusChange) this.onStatusChange(false);
        this.scheduleReconnect();
      };

      this.ws.onerror = () => {
        this.ws.close();
      };
    } catch (e) {
      this.scheduleReconnect();
    }
  }

  subscribe(symbol) {
    this.activeSymbol = symbol;
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ action: 'subscribe', symbol: symbol }));
    }
  }

  scheduleReconnect() {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = setTimeout(() => this.connect(), 3000);
  }
}

/**
 * API Client & Resilient WebSocket Streaming Manager
 */

export const ApiClient = {
  baseUrl: window.location.origin,

  async get(endpoint) {
    try {
      const res = await fetch(`${this.baseUrl}${endpoint}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`);
      return await res.json();
    } catch (err) {
      console.warn(`API GET error on ${endpoint}:`, err);
      return null;
    }
  },

  async post(endpoint, data) {
    try {
      const res = await fetch(`${this.baseUrl}${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
      });
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || `HTTP ${res.status}`);
      }
      return await res.json();
    } catch (err) {
      console.warn(`API POST error on ${endpoint}:`, err);
      throw err;
    }
  },

  // Endpoints
  fetchSession() {
    return this.get('/api/market/session');
  },

  fetchIndices() {
    return this.get('/api/market/indices');
  },

  fetchOIAnalytics(symbol = 'NIFTY') {
    return this.get(`/api/oi/analytics/${symbol}`);
  },

  async fetchSignals(symbol = 'NIFTY') {
    const res = await this.get(`/api/signals/decision/${symbol}`);
    return res?.data || res;
  },

  async fetchAtmSignals() {
    const res = await this.get('/api/signals/atm-signals');
    return res?.data || [];
  },

  async fetchOptionConfluence(symbol = 'NIFTY', range = 2) {
    const res = await this.get(`/api/confluence/${symbol}?range=${range}`);
    return res;
  },

  async fetchOptionChart(symbol = 'NIFTY', strike = null, optionType = 'CE') {
    let url = `/api/option-chart/candles/${symbol}?option_type=${optionType}`;
    if (strike) url += `&strike=${strike}`;
    const res = await this.get(url);
    return res?.data || null;
  },

  async fetchActiveOptionStrikes(symbol = 'NIFTY') {
    const res = await this.get(`/api/option-chart/active-strikes/${symbol}`);
    return res?.data || res;
  },

  fetchSmartMoney(symbol = 'NIFTY') {
    return this.get(`/api/signals/smart-money/${symbol}`);
  },

  fetchOptionChain(symbol = 'NIFTY') {
    return this.get(`/api/market/option-chain/${symbol}`);
  },

  fetchSmartOITrend(symbol = 'NIFTY', interval = 5, date = null, range = 'ALL') {
    let url = `/api/smart-oi/trend/${symbol}?interval=${interval}&range_mode=${range}`;
    if (date) url += `&date=${encodeURIComponent(date)}`;
    return this.get(url);
  },

  fetchSmartOIDates(symbol = 'NIFTY') {
    return this.get(`/api/smart-oi/dates/${symbol}`);
  },

  fetchStrikeBuildup(symbol = 'NIFTY', range = 5, timeStr = null, tradeDate = null) {
    let url = `/api/buildup-lab/strikes/${symbol}?range=${range}`;
    if (timeStr) url += `&time_str=${encodeURIComponent(timeStr)}`;
    if (tradeDate) url += `&trade_date=${encodeURIComponent(tradeDate)}`;
    return this.get(url);
  },

  fetchStrikeTimeline(symbol = 'NIFTY', range = 5, tradeDate = null) {
    let url = `/api/buildup-lab/timeline/${symbol}?range=${range}`;
    if (tradeDate) url += `&trade_date=${encodeURIComponent(tradeDate)}`;
    return this.get(url);
  },

  fetchStrikeDates(symbol = 'NIFTY') {
    return this.get(`/api/buildup-lab/dates/${symbol}`);
  },

  fetchPriceVsOIData(symbol = 'NIFTY', strike = null, date = null, interval = 1, mode = 'AUTO') {
    let url = `/api/price-vs-oi/data/${symbol}?interval=${interval}&mode=${mode}`;
    if (strike) url += `&strike=${encodeURIComponent(strike)}`;
    if (date) url += `&trade_date=${encodeURIComponent(date)}`;
    return this.get(url);
  },

  fetchPriceVsOIDates(symbol = 'NIFTY') {
    return this.get(`/api/price-vs-oi/dates/${symbol}`);
  },

  fetchFyersStatus() {
    return this.get('/api/fyers/status');
  },

  saveFyersToken(token) {
    return this.post('/api/fyers/token', { access_token: token });
  },

  saveFyersCredentials(clientId, secretKey, redirectUri) {
    return this.post('/api/fyers/credentials', {
      client_id: clientId,
      secret_key: secretKey,
      redirect_uri: redirectUri
    });
  }
};

/**
 * WebSocket Streaming Client with auto-reconnect
 */
export class StreamClient {
  constructor(onMessage, onStatusChange) {
    this.onMessage = onMessage;
    this.onStatusChange = onStatusChange;
    this.ws = null;
    this.activeSymbol = 'NIFTY';
    this.reconnectTimer = null;
  }

  connect() {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${proto}//${window.location.host}/ws/live`;

    try {
      this.ws = new WebSocket(wsUrl);

      this.ws.onopen = () => {
        if (this.onStatusChange) this.onStatusChange(true);
        this.subscribe(this.activeSymbol);
      };

      this.ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (this.onMessage) this.onMessage(data);
        } catch (e) {
          console.debug('WS parse error', e);
        }
      };

      this.ws.onclose = () => {
        if (this.onStatusChange) this.onStatusChange(false);
        this.scheduleReconnect();
      };

      this.ws.onerror = () => {
        this.ws.close();
      };
    } catch (e) {
      this.scheduleReconnect();
    }
  }

  subscribe(symbol) {
    this.activeSymbol = symbol;
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ action: 'subscribe', symbol: symbol }));
    }
  }

  scheduleReconnect() {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = setTimeout(() => this.connect(), 3000);
  }
}
/**
 * Master Application Orchestrator
 * Supports Simultaneous Dual-View Architecture:
 * - Pair 1 (Default): NIFTY & BANKNIFTY simultaneously
 * - Pair 2: FINNIFTY & MIDCPNIFTY simultaneously
 * Binds State, Components, Real-Time Polling, and WebSocket Feeds.
 *
 * FLICKER-FREE: render() is guarded with prev-state comparisons so that
 * header, ticker bar, and content mount are only touched when their
 * relevant state slice actually changes.
 */
import { store } from './state.js';
import { ApiClient, StreamClient } from './api.js?v=4.2.0';
import { renderHeader }            from './components/header.js?v=4.6.0';
import { renderTickerBar }         from './components/ticker_bar.js?v=4.6.0';
import { renderOICharts }          from './components/oi_charts.js?v=4.2.0';
import { renderSignalRadar }       from './components/signal_radar.js?v=4.2.0';
import { renderChainTable }        from './components/chain_table.js?v=4.5.0';
import { renderSmartMoney }        from './components/smart_money.js?v=4.2.0';
import { renderSmartOIView }       from './components/smart_oi_view.js?v=4.2.0';
import { renderStrikeBuildupLab }  from './components/strike_lab.js?v=4.2.0';
import { renderPriceVsOIMatrix }   from './components/price_vs_oi.js?v=4.2.0';
import { renderTradeTracker }      from './components/trade_tracker.js?v=4.2.0';
import { renderOptionChart }       from './components/option_chart.js?v=4.7.0';
import { renderIndexChart }        from './components/index_chart.js?v=1.0.0';
import { renderAtmSignalsTable }   from './components/atm_signals_table.js?v=4.5.0';
import { renderOptionConfluence }  from './components/option_confluence.js?v=1.0.0';
import { renderAuthModal }         from './components/auth_modal.js?v=4.2.0';

// ─── State slices used by render guards ──────────────────────────────────────
// These track what was previously rendered so we skip unnecessary work.
let _prevHeaderKey  = '';   // session_state + fyers_token + dataSource + activePair
let _prevTickerKey  = '';   // indices fingerprint (last prices)
let _prevTab        = '';   // last rendered tab
let _contentMounted = false; // whether current tab content has been mounted

// Keys whose change should trigger a header repaint
function _headerKey(s) {
  return [
    s.session?.session_state,
    s.session?.current_time_ist,
    s.fyersStatus?.has_token,
    s.dataSource,
    s.activePair,
    s.viewMode,
  ].join('|');
}

// Keys whose change should trigger a ticker repaint
function _tickerKey(s) {
  return (s.indices || []).map(i => `${i.symbol}:${i.last}`).join(',')
       + `|${s.symbol1}|${s.symbol2}`;
}

// Keys that indicate new data is available for the current tab
function _contentDataKey(s) {
  switch (s.activeTab) {
    case 'oi-analytics': return JSON.stringify([s.oiData1?.timestamp,  s.oiData2?.timestamp]);
    case 'signals':      return JSON.stringify([s.signals1?.timestamp, s.signals2?.timestamp]);
    case 'smart-money':  return JSON.stringify([s.smartMoney1?.timestamp, s.smartMoney2?.timestamp]);
    case 'chain':        return JSON.stringify([s.optionChain1?.timestamp, s.optionChain2?.timestamp]);
    default:             return s.lastUpdated?.toISOString() || '';
  }
}

class TerminalApp {
  constructor() {
    this.headerMount  = document.getElementById('header-mount');
    this.tickerMount  = document.getElementById('ticker-mount');
    this.contentMount = document.getElementById('content-mount');
    this.modalMount   = document.getElementById('modal-mount');

    this.streamClient = null;
    this.pollingTimer = null;

    // Track previous content data key to avoid duplicate tab re-renders
    this._prevContentKey = '';
  }

  async init() {
    console.log('Initializing NSE Options Terminal V4 — Flicker-Free Mode');

    store.subscribe((state) => this.render(state));

    document.querySelectorAll('.tab-btn').forEach(btn => {
      btn.addEventListener('click', () => {
        const tab = btn.getAttribute('data-tab');
        this.switchTab(tab);
      });
    });

    await this.fetchDualPairData();

    this.streamClient = new StreamClient(
      (msg) => this.handleStreamMessage(msg),
      (connected) => console.log(`WebSocket connected: ${connected}`)
    );
    this.streamClient.connect();

    this.startPolling();
  }

  async fetchDualPairData() {
    const state = store.getState();
    const s1 = state.symbol1;
    const s2 = state.symbol2;

    try {
      const [
        session, indices, fyersStatus,
        oiData1, oiData2,
        signals1, signals2,
        smartMoney1, smartMoney2,
        chain1, chain2
      ] = await Promise.all([
        ApiClient.fetchSession(),
        ApiClient.fetchIndices(),
        ApiClient.fetchFyersStatus(),
        ApiClient.fetchOIAnalytics(s1),
        ApiClient.fetchOIAnalytics(s2),
        ApiClient.fetchSignals(s1),
        ApiClient.fetchSignals(s2),
        ApiClient.fetchSmartMoney(s1),
        ApiClient.fetchSmartMoney(s2),
        ApiClient.fetchOptionChain(s1),
        ApiClient.fetchOptionChain(s2)
      ]);

      store.setState({
        session:       session || store.getState().session,
        indices:       indices?.indices || [],
        vix:           indices?.vix || { current: 13.5, change: 0.0 },
        breadth:       indices?.breadth || { advances: 30, declines: 20 },
        dataSource:    indices?.source || oiData1?.source || 'FYERS_LIVE',
        fyersStatus:   fyersStatus || { is_configured: false, has_token: false },
        oiData1:       oiData1 || null,
        oiData2:       oiData2 || null,
        signals1:      signals1 || null,
        signals2:      signals2 || null,
        smartMoney1:   smartMoney1 || null,
        smartMoney2:   smartMoney2 || null,
        optionChain1:  chain1 || null,
        optionChain2:  chain2 || null,
        lastUpdated:   new Date()
      });
    } catch (e) {
      console.error('Error in dual data fetch:', e);
    }
  }

  async switchPair(pairName) {
    let s1 = 'NIFTY', s2 = 'BANKNIFTY';
    if (pairName === 'FINNIFTY_MIDCPNIFTY') { s1 = 'FINNIFTY'; s2 = 'MIDCPNIFTY'; }

    store.setState({
      activePair: pairName, viewMode: 'PAIR',
      symbol1: s1, symbol2: s2,
      activeSymbol: s1, activeChainSymbol: s1
    });

    if (this.streamClient) this.streamClient.subscribe(s1);
    await this.fetchDualPairData();
  }

  handleSymbolClick(sym) {
    if (sym === 'NIFTY' || sym === 'BANKNIFTY') this.switchPair('NIFTY_BANKNIFTY');
    else this.switchPair('FINNIFTY_MIDCPNIFTY');
    store.setState({ activeChainSymbol: sym, activeSymbol: sym });
  }

  startPolling() {
    if (this.pollingTimer) clearInterval(this.pollingTimer);

    this.pollingTimer = setInterval(async () => {
      const state = store.getState();
      const s1 = state.symbol1;
      const s2 = state.symbol2;

      try {
        // Always refresh index ticks (drives ticker bar + header time)
        const indices = await ApiClient.fetchIndices();
        if (indices) {
          store.setState({
            indices:    indices.indices || state.indices,
            vix:        indices.vix || state.vix,
            dataSource: indices.source || state.dataSource
          });
        }

        // Refresh only the data for the active tab
        if (state.activeTab === 'oi-analytics') {
          const [d1, d2] = await Promise.all([
            ApiClient.fetchOIAnalytics(s1), ApiClient.fetchOIAnalytics(s2)
          ]);
          store.setState({ oiData1: d1 || state.oiData1, oiData2: d2 || state.oiData2 });

        } else if (state.activeTab === 'signals') {
          const [sig1, sig2] = await Promise.all([
            ApiClient.fetchSignals(s1), ApiClient.fetchSignals(s2)
          ]);
          store.setState({ signals1: sig1 || state.signals1, signals2: sig2 || state.signals2 });

        } else if (state.activeTab === 'smart-money') {
          const [sm1, sm2, d1, d2] = await Promise.all([
            ApiClient.fetchSmartMoney(s1), ApiClient.fetchSmartMoney(s2),
            ApiClient.fetchOIAnalytics(s1), ApiClient.fetchOIAnalytics(s2)
          ]);
          store.setState({
            smartMoney1: sm1 || state.smartMoney1, smartMoney2: sm2 || state.smartMoney2,
            oiData1: d1 || state.oiData1, oiData2: d2 || state.oiData2
          });

        } else if (state.activeTab === 'chain') {
          const [c1, c2] = await Promise.all([
            ApiClient.fetchOptionChain(s1), ApiClient.fetchOptionChain(s2)
          ]);
          store.setState({ optionChain1: c1 || state.optionChain1, optionChain2: c2 || state.optionChain2 });

        } else if (state.activeTab === 'strike-lab') {
          renderStrikeBuildupLab(this.contentMount);
        } else if (state.activeTab === 'price-vs-oi') {
          renderPriceVsOIMatrix(this.contentMount);
        }
        // option-chart and atm-signals manage their own internal polling
      } catch (err) {
        console.debug('Polling tick error', err);
      }
    }, 3000);
  }

  handleStreamMessage(msg) {
    if (msg.type === 'heartbeat') {
      store.setState({
        session:     msg.session,
        fyersStatus: { ...store.getState().fyersStatus, has_token: msg.fyers_active }
      });
    }
  }

  switchTab(tab) {
    // Clear content mount ONLY on tab switch (not on data updates)
    if (_prevTab !== tab) {
      if (this.contentMount) this.contentMount.innerHTML = '';
      _contentMounted           = false;
      this._prevContentKey      = '';
    }
    store.setState({ activeTab: tab });
    document.querySelectorAll('.tab-btn').forEach(btn => {
      btn.classList.toggle('active', btn.getAttribute('data-tab') === tab);
    });
  }

  render(state) {
    // ── 1. Header — update only when header-relevant state changes ──────────
    const hKey = _headerKey(state);
    if (hKey !== _prevHeaderKey) {
      _prevHeaderKey = hKey;
      renderHeader(
        this.headerMount,
        (pair) => this.switchPair(pair),
        (sym)  => this.handleSymbolClick(sym),
        ()     => renderAuthModal(this.modalMount),
        ()     => this.fetchDualPairData()
      );
    }

    // ── 2. Ticker Bar — update only when index prices change ────────────────
    const tKey = _tickerKey(state);
    if (tKey !== _prevTickerKey) {
      _prevTickerKey = tKey;
      renderTickerBar(this.tickerMount, (sym) => this.handleSymbolClick(sym));
    }

    // ── 3. Tab content ───────────────────────────────────────────────────────
    const tab     = state.activeTab;
    const tabChanged = tab !== _prevTab;
    if (tabChanged) _prevTab = tab;

    // Self-polling tabs (index-chart, option-chart, atm-signals): mount ONCE, let them self-update
    if (tab === 'index-chart') {
      if (!_contentMounted || tabChanged) {
        _contentMounted = true;
        renderIndexChart(this.contentMount);
      }
      return;
    }
    if (tab === 'option-chart') {
      if (!_contentMounted || tabChanged) {
        _contentMounted = true;
        renderOptionChart(this.contentMount);
      }
      return;
    }
    if (tab === 'atm-signals') {
      if (!_contentMounted || tabChanged) {
        _contentMounted = true;
        renderAtmSignalsTable(this.contentMount);
      }
      return;
    }
    if (tab === 'option-confluence') {
      if (!_contentMounted || tabChanged) {
        _contentMounted = true;
        renderOptionConfluence(this.contentMount);
      }
      return;
    }

    // Data-driven tabs: re-render when their data slice changes
    const cKey = _contentDataKey(state);
    const dataChanged = cKey !== this._prevContentKey;
    if (!_contentMounted || tabChanged || dataChanged) {
      _contentMounted      = true;
      this._prevContentKey = cKey;

      if (tab === 'oi-analytics') {
        renderOICharts(
          this.contentMount,
          (m1)  => store.setState({ chartMode1: m1 }),
          (m2)  => store.setState({ chartMode2: m2 }),
          (sm1) => store.setState({ strikeChartMode1: sm1 }),
          (sm2) => store.setState({ strikeChartMode2: sm2 })
        );
      } else if (tab === 'signals') {
        renderSignalRadar(this.contentMount);
      } else if (tab === 'chain') {
        renderChainTable(this.contentMount, (chainSym) => store.setState({ activeChainSymbol: chainSym }));
      } else if (tab === 'smart-oi') {
        renderSmartOIView(this.contentMount);
      } else if (tab === 'strike-lab') {
        renderStrikeBuildupLab(this.contentMount);
      } else if (tab === 'price-vs-oi') {
        renderPriceVsOIMatrix(this.contentMount);
      } else if (tab === 'smart-money') {
        renderSmartMoney(this.contentMount);
      } else if (tab === 'trade-tracker') {
        renderTradeTracker(this.contentMount);
      }
    }
  }
}

// Bootstrap on DOM Ready
document.addEventListener('DOMContentLoaded', () => {
  const app = new TerminalApp();
  app.init();
});

/**
 * Reactive State Store for NSE Options Terminal
 * Supports Simultaneous Dual-Symbol Pairs:
 * - Pair 1: NIFTY & BANKNIFTY (Default)
 * - Pair 2: FINNIFTY & MIDCPNIFTY
 */

class AppStore {
  constructor() {
    this.state = {
      // Dual Pair View: 'NIFTY_BANKNIFTY' (default) | 'FINNIFTY_MIDCPNIFTY' | 'SINGLE'
      viewMode: 'PAIR', 
      activePair: 'NIFTY_BANKNIFTY',
      symbol1: 'NIFTY',
      symbol2: 'BANKNIFTY',
      activeSymbol: 'NIFTY', // for single views or quick selection
      activeChainSymbol: 'NIFTY',
      chainRange: 10, // Default ATM ± 10 strikes
      
      activeTab: 'oi-analytics', // 'oi-analytics' | 'signals' | 'chain' | 'smart-money'
      
      // Chart Modes per symbol
      chartMode1: 'total', // 'total' | 'change' | 'diff'
      chartMode2: 'total',
      strikeChartMode1: 'composite', // 'composite' (Change + Total) | 'change' | 'total'
      strikeChartMode2: 'composite',
      strikeRange1: 15, // 10 | 15 | 20 strikes from ATM
      strikeRange2: 15,

      session: {
        session_state: 'INITIALIZING',
        is_market_open: false,
        current_time_ist: '--:--:--'
      },
      indices: [],
      vix: { current: 0.0, change: 0.0 },
      breadth: { advances: 0, declines: 0 },

      // Datasets for Symbol 1
      oiData1: null,
      signals1: null,
      smartMoney1: null,
      optionChain1: null,

      // Datasets for Symbol 2
      oiData2: null,
      signals2: null,
      smartMoney2: null,
      optionChain2: null,

      fyersStatus: { is_configured: false, has_token: false },
      lastUpdated: null,
      dataSource: 'FYERS_LIVE',
      isLoading: false
    };

    this.subscribers = new Set();
  }

  getState() {
    return this.state;
  }

  setState(updates) {
    this.state = { ...this.state, ...updates };
    this.notify();
  }

  subscribe(listener) {
    this.subscribers.add(listener);
    return () => this.subscribers.delete(listener);
  }

  notify() {
    for (const listener of this.subscribers) {
      try {
        listener(this.state);
      } catch (e) {
        console.error('State subscriber error', e);
      }
    }
  }
}

export const store = new AppStore();




