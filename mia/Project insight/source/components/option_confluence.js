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
