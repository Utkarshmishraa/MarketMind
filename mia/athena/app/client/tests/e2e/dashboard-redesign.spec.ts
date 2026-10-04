import {test, expect, type Page} from '@playwright/test';

// SIMULATED fixture data for layout verification only — never shown to users.
const SECTORS: Record<string, string[]> = {
  'Financial Services': ['HDFCBANK', 'ICICIBANK', 'SBIN', 'KOTAKBANK', 'AXISBANK', 'BAJFINANCE', 'BAJAJFINSV', 'SHRIRAMFIN', 'HDFCLIFE', 'SBILIFE', 'INDUSINDBK', 'JIOFIN'],
  'Information Technology': ['TCS', 'INFY', 'HCLTECH', 'WIPRO', 'TECHM', 'LTIM'],
  'Oil Gas & Consumable Fuels': ['RELIANCE', 'ONGC', 'BPCL', 'COALINDIA'],
  'Fast Moving Consumer Goods': ['HINDUNILVR', 'ITC', 'NESTLEIND', 'BRITANNIA', 'TATACONSUM'],
  'Automobile and Auto Components': ['MARUTI', 'TATAMOTORS', 'M&M', 'BAJAJ-AUTO', 'EICHERMOT', 'HEROMOTOCO'],
  'Healthcare': ['SUNPHARMA', 'CIPLA', 'DRREDDY', 'APOLLOHOSP'],
  'Metals & Mining': ['TATASTEEL', 'JSWSTEEL', 'HINDALCO', 'ADANIENT'],
  'Construction': ['LT'], 'Power': ['NTPC', 'POWERGRID'], 'Telecommunication': ['BHARTIARTL'],
  'Consumer Durables': ['TITAN', 'ASIANPAINT'], 'Construction Materials': ['ULTRACEMCO', 'GRASIM'], 'Services': ['ADANIPORTS'],
};
const MEMBERS = Object.entries(SECTORS).flatMap(([sector, symbols]) => symbols.map(symbol => ({symbol, name: `${symbol} Ltd. (fixture)`, sector, provider_symbol: `NSE:${symbol}`})));
const change = (symbol: string) => { let h = 0; for (const c of symbol) h = (h * 31 + c.charCodeAt(0)) % 997; return Number(((h / 997) * 6 - 3.1).toFixed(2)); };

async function fixtures(page: Page, {quotesDown = false} = {}) {
  const now = new Date().toISOString();
  const json = (body: unknown, status = 200) => ({status, contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify(body)});
  await page.route('**/broker/kite/dashboard/**', async route => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith('/indices')) return route.fulfill(json({mode: 'SIMULATED_TEST_ONLY', indices: ['NIFTY 50', 'NIFTY BANK', 'NIFTY NEXT 50', 'NIFTY 100', 'NIFTY IT'].map((s, i) => ({instrument_token: i + 1, provider_symbol: `NSE:${s}`, symbol: s, display_name: s}))}));
    if (url.pathname.endsWith('/members')) return route.fulfill(json({status: 'AVAILABLE', source: 'fixture', members: MEMBERS}));
    if (quotesDown) return route.fulfill(json({detail: 'Kite access token rejected'}, 503));
    return route.fulfill(json({quotes: url.searchParams.getAll('symbols').map(instrument => {
      const symbol = instrument.replace('NSE:', '');
      return {instrument, last_price: symbol.startsWith('NIFTY') ? 22421.95 : 1000 + symbol.length * 137, change_pct: symbol === 'NIFTY 50' ? -0.88 : change(symbol), status: symbol === 'WIPRO' ? 'STALE' : 'VALID', timestamp: now};
    })}));
  });
  await page.route('**/api/providers/fyers/market/indices', route => route.fulfill(json({source: 'NSE_LIVE', indices: [
    {symbol: 'NIFTY', name: 'NIFTY 50', last: 22421.95, change: -198.5, percent_change: -0.88, open: 22543.7, high: 22610.6, low: 22217.3, previous_close: 22620.45, timestamp: ''},
    {symbol: 'BANKNIFTY', name: 'NIFTY BANK', last: 54450.75, change: -182.3, percent_change: -0.33, open: 54583.05, high: 55091.45, low: 54066.6, previous_close: 54633.05, timestamp: ''},
    {symbol: 'FINNIFTY', name: 'NIFTY FINANCIAL SERVICES', last: 24556.1, change: -93.4, percent_change: -0.38, open: 24611.9, high: 24812.9, low: 24358.5, previous_close: 24649.5, timestamp: ''},
    {symbol: 'MIDCPNIFTY', name: 'NIFTY MIDCAP SELECT', last: 13562.75, change: -168.45, percent_change: -1.23, open: 13707.35, high: 13754.8, low: 13427.75, previous_close: 13731.2, timestamp: ''},
  ], vix: {current: 14.44, change: 0.95, percent_change: 7.04}, breadth: {advances: 32, declines: 18, ratio: 1.78}})));
  await page.route('**/api/orchestrator/ideas/top**', route => route.fulfill(json({as_of: now, buy: [
    {symbol: 'INFY', status: 'APPROACHING', trigger: 1512.4, stop: 1490, targets: [1540], family: 'BREAKOUT', reasons: ['Fixture reason'], levels_if_triggered: {stop: 1490, target: 1540}, entry_at: now},
    {symbol: 'TCS', status: 'TRIGGERED', entry: 3810, stop: 3770, targets: [3880], family: 'PULLBACK', reasons: ['Fixture reason'], entry_at: now},
  ], sell: [{symbol: 'TATASTEEL', status: 'APPROACHING', trigger: 141.2, stop: 144, targets: [137], family: 'BREAKDOWN', reasons: ['Fixture reason'], levels_if_triggered: {stop: 144, target: 137}, entry_at: now}]})));
  await page.route('**/health', route => route.fulfill(json({athena: 'healthy', orchestrator: 'healthy', tracker: 'healthy', insight: 'healthy', zerodha: 'connected', notifier: 'deferred'})));
  await page.route('**/news?**', route => route.fulfill(json({items: [{id: 'n1', title: 'Fixture headline: markets close lower as metals drag', source: 'Fixture wire', publishedAt: now}]})));
  await page.route('**/tickers/scan/status', route => route.fulfill(json({running: false})));
  await page.route('**/broker/kite/trade-journal**', route => route.fulfill(json({status: 'AVAILABLE', items: [], wins: 0, losses: 0, flat: 0})));
  await page.route('**/api/operations/events', route => route.fulfill(json({ok: true})));
  await page.route('**/knowledge/**', route => route.fulfill(json({answer: 'Fixture research', citations: []})));
}

test('dashboard shows full heatmap, top-10 movers and hover detail without pagination', async ({page}, info) => {
  await fixtures(page);
  await page.goto('/dashboard');
  const heatmap = page.getByRole('region', {name: /NIFTY 50 heatmap/});
  await expect(heatmap.getByRole('button', {name: /^HDFCBANK/})).toBeVisible();
  await expect(heatmap.getByRole('button', {name: /Open research\.$/})).toHaveCount(MEMBERS.length);
  await expect(page.getByRole('button', {name: /^(Next|Previous)$/})).toHaveCount(0);

  const movers = page.getByRole('region', {name: 'Top movers'});
  await expect(movers.locator('ol').first().locator('li')).toHaveCount(10);
  await expect(movers.locator('ol').nth(1).locator('li')).toHaveCount(10);

  await expect(page.getByRole('region', {name: 'Index levels'})).toContainText('22,421.95');
  await expect(page.getByRole('group', {name: 'Session summary'})).toContainText('Sectors');

  if (!info.project.use.isMobile) {
    await heatmap.getByRole('button', {name: /^HDFCBANK/}).hover();
    await expect(page.getByRole('tooltip')).toContainText('not a recommendation');
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight)).toBe(true);
  }
  await page.mouse.move(0, 0);
  await page.screenshot({path: `test-results/redesign/dashboard-${info.project.name}.png`, fullPage: false});

  await heatmap.getByRole('button', {name: /^TCS/}).click();
  await expect(page.getByRole('dialog')).toBeVisible();
});

test('trades review opens the latest captured session with round trips and per-fill review', async ({page}, info) => {
  await fixtures(page);
  const at = (h: number, m: number) => new Date(Date.UTC(2026, 9, 1, h - 5, m - 30)).toISOString();
  const fill = (id: string, symbol: string, side: string, quantity: number, price: number, time: string) => ({trade_id: id, order_id: `o${id}`, symbol, exchange: 'NSE', product: 'MIS', side, quantity, price, at: time});
  const journal = {
    status: 'AVAILABLE', session_date: '2026-10-01', available_sessions: ['2026-10-01', '2026-09-30'],
    items: [fill('1', 'INFY', 'BUY', 10, 1500, at(9, 30)), fill('2', 'INFY', 'SELL', 10, 1512.5, at(10, 15)), fill('3', 'SBIN', 'BUY', 20, 800, at(11, 0)), fill('4', 'SBIN', 'SELL', 20, 795, at(13, 5))],
    pairs: [
      {symbol: 'INFY', quantity: 10, entry_at: at(9, 30), exit_at: at(10, 15), gross_pnl: 125, costs: null, entry_trade_id: '1', exit_trade_id: '2'},
      {symbol: 'SBIN', quantity: 20, entry_at: at(11, 0), exit_at: at(13, 5), gross_pnl: -100, costs: null, entry_trade_id: '3', exit_trade_id: '4'}],
    wins: 1, losses: 1, flat: 0, gross_pnl: 25, notes: {}, report: {reviewed_fills: 0}, limitations: ['Fixture limitation'],
  };
  const sessions: string[] = [];
  await page.route('**/broker/kite/trade-journal**', route => {
    const day = new URL(route.request().url()).searchParams.get('session_date') || '';
    sessions.push(day);
    return route.fulfill({contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify(day ? journal : {...journal, session_date: '2026-10-03', items: [], pairs: [], wins: 0, losses: 0, gross_pnl: 0})});
  });
  await page.goto('/dashboard');
  const opener = page.getByRole('button', {name: 'Trades & session review'});
  await opener.click();
  const dialog = page.getByRole('dialog', {name: 'My trades'});
  const focusable = dialog.locator('button:not([disabled]),a[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])');
  const first = focusable.first(), last = focusable.last();
  await last.focus();
  await page.keyboard.press('Tab');
  await expect(first).toBeFocused();
  await page.keyboard.press('Shift+Tab');
  await expect(last).toBeFocused();
  await expect(dialog.getByRole('region', {name: 'Session summary'})).toContainText('₹25');
  expect(sessions).toContain('2026-10-01');
  await expect(dialog.getByRole('region', {name: 'Round trips'}).locator('tbody tr')).toHaveCount(2);
  await expect(dialog.getByRole('region', {name: 'Round trips'})).toContainText('₹1,500 → ₹1,512.5');
  await expect(dialog.getByRole('region', {name: 'Session summary'})).toContainText('50%');
  await dialog.getByRole('button', {name: 'Add review'}).first().click();
  await expect(dialog.getByRole('form')).toContainText('INFY · BUY 10');
  await page.screenshot({path: `test-results/redesign/trades-${info.project.name}.png`});
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(opener).toBeFocused();
});

test('trade session selection ignores an older response that arrives last', async ({page}) => {
  await fixtures(page);
  const latestSession = '2026-10-03';
  const olderSession = '2026-10-02';
  const journalFor = (session_date: string, gross_pnl: number) => ({
    status: 'AVAILABLE', session_date, available_sessions: [latestSession, olderSession], items: [], pairs: [],
    wins: 0, losses: 0, flat: 0, gross_pnl, notes: {}, report: {reviewed_fills: 0},
  });
  const response = (body: unknown) => ({contentType: 'application/json', headers: {'access-control-allow-origin': '*'}, body: JSON.stringify(body)});
  await page.route('**/broker/kite/trade-journal**', async route => {
    const day = new URL(route.request().url()).searchParams.get('session_date') || '';
    if (day === olderSession) await new Promise(resolve => setTimeout(resolve, 350));
    return route.fulfill(response(journalFor(day === olderSession ? olderSession : latestSession, day === olderSession ? 100 : 200)));
  });
  await page.goto('/dashboard');
  await page.getByRole('button', {name: 'Trades & session review'}).click();
  const dialog = page.getByRole('dialog', {name: 'My trades'});
  await expect(dialog.getByRole('region', {name: 'Session summary'})).toContainText('₹200');
  const olderRequest = page.waitForRequest(request => new URL(request.url()).searchParams.get('session_date') === olderSession);
  await dialog.getByRole('button', {name: /2 Oct/}).click();
  await olderRequest;
  await dialog.getByRole('button', {name: /3 Oct/}).click();
  await expect(dialog.getByRole('region', {name: 'Session summary'})).toContainText('₹200');
  await page.waitForTimeout(450);
  await expect(dialog.getByRole('region', {name: 'Session summary'})).toContainText('₹200');
});

test('dashboard stays informative when Kite quotes are down', async ({page}, info) => {
  await fixtures(page, {quotesDown: true});
  await page.goto('/dashboard');
  await expect(page.getByText('Quotes offline')).toBeVisible();
  await expect(page.getByRole('status').filter({hasText: 'Kite session needs a refresh'})).toBeVisible();
  await expect(page.getByRole('region', {name: 'Index levels'})).toContainText('India VIX');
  await expect(page.getByRole('region', {name: /heatmap/}).getByRole('button', {name: /no quote/}).first()).toBeVisible();
  await page.screenshot({path: `test-results/redesign/dashboard-kite-down-${info.project.name}.png`});
});
