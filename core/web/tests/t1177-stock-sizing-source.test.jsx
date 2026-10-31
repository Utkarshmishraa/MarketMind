import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import StockDecisionPanel, { DESK_SIZING } from '../components/StockDecisionPanel.jsx';
import { getTickerAnalysis } from '../lib/api-client.js';

// T-1177 (owner 21 Oct, "one engine one role"): the Orchestrator (Desk) is the only risk and sizing authority. The
// Portfolio stock panel no longer sizes a position from a capital / max-loss form (the server sizing engine is
// retired); it names the Desk as the sizing source. SIMULATED fixture values only.
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');

const ANALYSIS = {
  signal: 'BREAKOUT',
  price: { current: 100, pctChange: 4 },
  indicators: { rsi: 55 },
  decisionEnvelope: {
    scope: 'technical_trigger_only',
    plan: { status: 'actionable', atrStop: 92, technicalStop: 94, referenceEntry: 100, effectiveStop: 94, targets: [] },
    positionSizing: { status: 'desk', source: 'Orchestrator (Desk)', reason: 'Sizing comes from the Desk.' },
  },
};

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('T-1177 stock panel sizing source', () => {
  it('shows "Sizing comes from the Desk" with its source and no local sizing form', () => {
    const html = renderToStaticMarkup(<StockDecisionPanel symbol="RELIANCE" initialAnalysis={ANALYSIS} />);
    const body = text(html);
    expect(DESK_SIZING).toBe('Sizing comes from the Desk');
    expect(html).toContain('data-testid="stock-sizing-source"');
    expect(body).toContain('Sizing comes from the Desk');
    expect(body).toContain('Source: ideas service (Desk)');
    expect(body).toContain('Personal limits are advisory');
    // the old local engine's form and figures are gone
    for (const gone of ['Capital (₹)', 'Max loss (%)', 'Calculate', 'Whole shares', 'Risk budget', 'RISK-BASED POSITION SIZE']) {
      expect(body).not.toContain(gone);
    }
  });

  it('asks the server for analysis only, never with capital or loss inputs', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ANALYSIS })));
    await getTickerAnalysis('RELIANCE', 'NSE', true);
    const [url] = fetch.mock.calls[0];
    expect(String(url)).toContain('/tickers/RELIANCE/analysis?exchange=NSE&force=true');
    expect(String(url)).not.toMatch(/account_value|risk_percent/);
  });
});
