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

    const tabs = document.querySelector('.terminal-tabs');
    tabs?.addEventListener('wheel', (event) => {
      if (event.deltaX !== 0 || event.deltaY === 0) return;

      const maxScrollLeft = tabs.scrollWidth - tabs.clientWidth;
      const nextScrollLeft = tabs.scrollLeft + event.deltaY;
      if (maxScrollLeft > 0 && nextScrollLeft >= 0 && nextScrollLeft <= maxScrollLeft) {
        event.preventDefault();
        tabs.scrollLeft = nextScrollLeft;
      }
    }, { passive: false });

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
