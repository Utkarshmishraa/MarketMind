/**
 * API Client & Resilient WebSocket Streaming Manager
 * T-143: same-origin — server.cjs proxies /api and /ws to MIA's Kite-backed Insight data service (:8004).
 * The original (remote server) version is kept in mia/insight-reference for comparison.
 */

export const ApiClient = {
  baseUrl: '',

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

  // Credentials are never entered in Insight: the Kite session is managed in MIA Settings (T-143).
  saveFyersToken() {
    return Promise.reject(new Error('Kite login is in MIA Settings'));
  },

  saveFyersCredentials() {
    return Promise.reject(new Error('Kite login is in MIA Settings'));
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
