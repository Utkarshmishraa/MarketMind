'use client';

import { useCallback, useEffect, useState } from 'react';
import { getTickerAnalysis } from '@/lib/api-client';
import { coverageDisplayStatus } from '@/lib/decision-envelope';
import {
  resolveEntryMetric,
  resolveInvestmentView,
  resolvePortfolioAction,
} from '@/lib/stock-decision';

function fmtPrice(value) {
  if (value == null || Number.isNaN(Number(value))) return '—';
  return `₹${Number(value).toFixed(2)}`;
}

function Metric({ label, value, color }) {
  return (
    <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px', background: '#0c1814' }}>
      <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 3 }}>{label}</div>
      <div style={{ fontSize: 13, fontWeight: 700, color: color || '#d4f5e7' }}>{String(value)}</div>
    </div>
  );
}

function contextForLayer(contexts, layer) {
  const key = {
    'Market context': 'market',
    'Sector relative strength': 'sector',
    Fundamentals: 'fundamentals',
    News: 'news',
    'Historical validation': 'historical',
    Ownership: 'ownership',
    Governance: 'governance',
    'Management commentary': 'management',
  }[layer];
  return key ? contexts?.[key] : null;
}

export default function StockDecisionPanel({ symbol, exchange = '', initialAnalysis = null }) {
  const [analysis, setAnalysis] = useState(initialAnalysis);
  const [loading, setLoading] = useState(!initialAnalysis);
  const [error, setError] = useState('');
  const [accountValue, setAccountValue] = useState('100000');
  const [riskPercent, setRiskPercent] = useState('1');
  const [sizingBusy, setSizingBusy] = useState(false);

  const fetchAnalysis = useCallback((sizing = null, force = false) => {
    setLoading(true);
    setError('');
    return getTickerAnalysis(symbol, exchange, sizing || undefined, force)
      .then(setAnalysis)
      .catch(() => setError('Market analysis is temporarily unavailable. Refresh to retry.'))
      .finally(() => setLoading(false));
  }, [exchange, symbol]);

  useEffect(() => {
    if (!initialAnalysis) fetchAnalysis();
  }, [fetchAnalysis, initialAnalysis]);

  const calculateSizing = async () => {
    const capital = Number(accountValue);
    const risk = Number(riskPercent);
    if (!Number.isFinite(capital) || capital <= 0 || !Number.isFinite(risk) || risk <= 0 || risk > 10) {
      setError('Enter positive capital and a maximum loss between 0% and 10%.');
      return;
    }
    setSizingBusy(true);
    await fetchAnalysis({ accountValue: capital, riskPercent: risk });
    setSizingBusy(false);
  };

  if (loading && !analysis) return <div className="data-state">Fetching unified stock intelligence…</div>;
  if (error && !analysis) return <div className="data-state error">{error}</div>;
  if (analysis?.error) {
    return (
      <div className="data-state error">
        {analysis.error === 'insufficient_data'
          ? `Not enough market data for ${symbol} on configured providers.`
          : 'Market analysis is temporarily unavailable. Refresh to retry.'}
      </div>
    );
  }
  if (!analysis) return null;

  const indicators = analysis.indicators || {};
  const price = analysis.price || {};
  const levels = analysis.levels || {};
  const envelope = analysis.decisionEnvelope || {};
  const plan = envelope.plan || {};
  const risk = envelope.risk || {};
  const sizing = envelope.positionSizing || {};
  const readiness = envelope.investmentReadiness || {};
  const contexts = envelope.evidenceContexts || {};
  const liquidity = analysis.liquidity || {};
  const rsi = indicators.rsi;
  const rsiContexts = analysis.rsiContexts || {};
  const rsiDaily = rsiContexts.daily?.value ?? rsi;
  const rsiWeekly = rsiContexts.weekly?.value ?? indicators.rsiWeekly;
  const hasPositionContext = analysis.positionDecision?.hasActivePosition === true;
  const portfolioAction = resolvePortfolioAction({
    positionDecision: analysis.positionDecision,
    technicalSignal: analysis.signal,
    plan,
    hasActivePosition: hasPositionContext,
    formatPrice: fmtPrice,
  });
  const triggerConfidence = envelope.confidence?.value ?? Math.round(Number(analysis.confidence || 0) * 100);
  const evidenceCoverage = Number(readiness.value ?? 0);
  const decisionConfidence = Number.isFinite(Number(analysis.positionDecision?.confidence))
    ? Number(analysis.positionDecision.confidence)
    : Math.round(triggerConfidence * (evidenceCoverage / 100));
  const investmentView = resolveInvestmentView(analysis.positionDecision, hasPositionContext);
  const entryMetric = resolveEntryMetric({
    hasActivePosition: hasPositionContext,
    positionDecision: analysis.positionDecision,
    plan,
    formatPrice: fmtPrice,
  });

  return (
    <div style={{ display: 'grid', gap: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
          <div style={{ fontSize: 10, color: '#8ab5a0', fontWeight: 800 }}>UNIFIED DECISION ANALYSIS</div>
          {analysis?._fromCache && analysis._snapshotAge != null && (
            <div style={{ fontSize: 9, color: '#6a8c7c', fontFamily: 'IBM Plex Mono, monospace' }}>
              ⚡ Snapshot · {analysis._snapshotAge}s ago · same data as alert card
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={() => fetchAnalysis(null, true)}
          disabled={loading}
          style={{ fontSize: 10, color: '#54d18a', border: '1px solid rgba(84,209,138,0.3)', borderRadius: 6, padding: '4px 9px', background: 'transparent', cursor: loading ? 'wait' : 'pointer' }}
        >
          {loading ? 'Refreshing…' : '↺ Refresh scan'}
        </button>
      </div>

      {error && <div className="data-state error">{error}</div>}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8 }}>
        <Metric label="Technical signal" value={analysis.signal || 'WATCH'} color="#9ff2ba" />
        <Metric label="Position status" value={hasPositionContext ? 'HELD' : 'NOT HELD'} color="#fbbf24" />
        <Metric label="Investment view" value={investmentView} color="#fbbf24" />
        <Metric label="Portfolio action" value={portfolioAction.label} color="#7dd3fc" />
        <Metric label={entryMetric.label} value={entryMetric.value} color="#7dd3fc" />
        <Metric label="Trigger score (uncalibrated, not a probability)" value={`${triggerConfidence}`} />
        <Metric label="Decision score (uncalibrated, not a probability)" value={`${decisionConfidence}`} color="#7dd3fc" />
        <Metric label="LTP" value={fmtPrice(price.current)} />
        <Metric label="Day H/L" value={`${fmtPrice(price.dayHigh)} / ${fmtPrice(price.dayLow)}`} />
        <Metric label="1D change" value={`${Number(price.pctChange || 0) >= 0 ? '+' : ''}${price.pctChange ?? 0}%`} color={Number(price.pctChange || 0) >= 0 ? '#54d18a' : '#ff7373'} />
        <Metric label="RSI 14 (Daily)" value={rsiDaily ?? '—'} color={rsiDaily == null ? '#9ab5a7' : rsiDaily > 70 ? '#ff7373' : rsiDaily < 30 ? '#54d18a' : '#fbbf24'} />
        <Metric label="RSI 14 (Weekly)" value={rsiWeekly ?? '—'} color={rsiWeekly == null ? '#9ab5a7' : rsiWeekly > 70 ? '#ff7373' : rsiWeekly < 30 ? '#54d18a' : '#fbbf24'} />
        <Metric label="MACD histogram" value={indicators.macd?.histogram ?? '—'} color={Number(indicators.macd?.histogram || 0) >= 0 ? '#54d18a' : '#ff7373'} />
        <Metric label="Volume" value={indicators.volumeRatio == null ? '—' : `${indicators.volumeRatio}×`} />
        <Metric label="SMA 20" value={fmtPrice(indicators.sma20)} />
        <Metric label="SMA 200" value={fmtPrice(indicators.sma200)} />
        <Metric label="52W H/L" value={`${fmtPrice(price.high52w)} / ${fmtPrice(price.low52w)}`} />
        <Metric label="Support / resistance" value={`${fmtPrice(levels.support)} / ${fmtPrice(levels.resistance)}`} />
      </div>

      {(rsiContexts.daily?.asOf || rsiContexts.weekly?.asOf) && (
        <div style={{ fontSize: 10, color: '#7fa392', marginTop: -4 }}>
          RSI sources: Daily ({rsiContexts.daily?.source || 'scan'}) and Weekly ({rsiContexts.weekly?.source || 'scan'}) as of {rsiContexts.daily?.asOf || rsiContexts.weekly?.asOf}
        </div>
      )}

      <div style={{ border: '1px solid rgba(125,211,252,0.25)', borderRadius: 9, background: 'rgba(125,211,252,0.06)', padding: '9px 12px' }}>
        <div style={{ fontSize: 10, color: '#7dd3fc', fontWeight: 800, marginBottom: 3 }}>
          {hasPositionContext ? 'SINGULAR ACTION FOR THIS POSITION' : 'SINGULAR ACTION FOR THIS TICKER'}
        </div>
        <div style={{ fontSize: 11, color: '#c7deee', lineHeight: 1.6 }}>
          <strong style={{ color: '#7dd3fc' }}>{portfolioAction.label}</strong> · {portfolioAction.note}
        </div>
      </div>

      {/* Adverse day banner — shown when BUY/BREAKOUT on a day the stock is down ≥ 2% */}
      {(() => {
        const sig = String(analysis.signal || '').toUpperCase();
        const pctChange = Number(price.pctChange || 0);
        if (['BUY', 'BREAKOUT', 'BUY WATCH'].includes(sig) && pctChange <= -2.0) {
          return (
            <div style={{ border: '1px solid rgba(251,191,36,0.35)', borderRadius: 9, background: 'rgba(251,191,36,0.06)', padding: '9px 12px', display: 'flex', gap: 10, alignItems: 'flex-start' }}>
              <span style={{ fontSize: 14, flexShrink: 0 }}>⚠️</span>
              <div>
                <div style={{ fontSize: 10, color: '#fbbf24', fontWeight: 800, marginBottom: 3 }}>ADVERSE ENTRY DAY ({pctChange.toFixed(2)}%)</div>
                <div style={{ fontSize: 10, color: '#d4be8a', lineHeight: 1.55 }}>
                  The stock is down <strong style={{ color: '#fbbf24' }}>{pctChange.toFixed(2)}%</strong> today while the technical trigger points bullish.
                  Wait for the day to close near its high or for the next session to confirm direction before entering.
                  A falling day on entry raises slippage risk and can signal institutional distribution. This signal has been automatically downgraded where possible.
                </div>
              </div>
            </div>
          );
        }
        return null;
      })()}

      {envelope.scope && (
        <>
          <div style={{ border: '1px solid rgba(56,189,248,0.28)', borderRadius: 10, background: 'rgba(56,189,248,0.06)', padding: 12 }}>
            <div style={{ fontSize: 10, color: '#7dd3fc', fontWeight: 800, marginBottom: 5 }}>TECHNICAL DECISION ENVELOPE</div>
            <div style={{ fontSize: 11, color: '#c4ddd2', lineHeight: 1.55 }}>{envelope.summary}</div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(135px, 1fr))', gap: 8 }}>
            <Metric label="Investment readiness" value={`${readiness.value ?? 0}% evidence coverage`} />
            <Metric label="Technical risk" value={`${risk.score ?? '—'}/100 · ${risk.band || '—'}`} />
            <Metric label="ATR" value={risk.atr == null ? '—' : `${fmtPrice(risk.atr)} · ${risk.atrPct}%`} />
            <Metric label="Plan status" value={String(plan.status || '—').toUpperCase()} />
            <Metric label="Horizon" value={plan.horizon || '—'} />
            <Metric label="Risk / reward" value={plan.riskReward == null ? 'Not established' : `1:${plan.riskReward}`} />
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(270px, 1fr))', gap: 10 }}>
            <div style={{ border: '1px solid var(--border)', borderRadius: 9, padding: 10 }}>
              <div style={{ fontSize: 10, color: '#8ab5a0', fontWeight: 700, marginBottom: 7 }}>HOW THIS TRIGGER SCORE IS BUILT (UNCALIBRATED)</div>
              {(envelope.confidence?.evidence || []).map((item) => (
                <div key={item.factor} style={{ display: 'grid', gridTemplateColumns: '82px 62px 1fr', gap: 7, fontSize: 10, padding: '4px 0', borderBottom: '1px solid rgba(138,181,160,0.08)' }}>
                  <strong style={{ color: '#c7e6d8' }}>{item.factor}</strong>
                  <span style={{ color: item.verdict === 'positive' ? '#54d18a' : item.verdict === 'negative' ? '#ff7373' : '#fbbf24', textTransform: 'uppercase', fontSize: 9 }}>{item.verdict}</span>
                  <span style={{ color: '#88a99a' }}>{item.evidence}</span>
                </div>
              ))}
              {(envelope.confidence?.components || []).map((component) => (
                <div key={component.factor} style={{ display: 'grid', gridTemplateColumns: '1fr 48px', gap: 8, fontSize: 10, padding: '2px 0' }}>
                  <span style={{ color: '#a9c8ba' }}>{component.factor}</span>
                  <strong style={{ color: component.points > 0 ? '#54d18a' : component.points < 0 ? '#ff7373' : '#94a3b8', textAlign: 'right' }}>{component.points > 0 ? '+' : ''}{component.points}</strong>
                </div>
              ))}
            </div>

            <div style={{ border: '1px solid var(--border)', borderRadius: 9, padding: 10 }}>
              <div style={{ fontSize: 10, color: '#8ab5a0', fontWeight: 700, marginBottom: 7 }}>TECHNICAL RISK BREAKDOWN</div>
              {(risk.factors || []).map((factor) => (
                <div key={factor.factor} style={{ display: 'grid', gridTemplateColumns: '1fr 54px', gap: 8, fontSize: 10, padding: '3px 0' }}>
                  <span style={{ color: '#a9c8ba' }}>{factor.factor}</span>
                  <strong style={{ color: '#fbbf24', textAlign: 'right' }}>+{factor.points}</strong>
                </div>
              ))}
            </div>
          </div>

          {plan.status === 'actionable' && !hasPositionContext && (
            <div style={{ border: '1px solid rgba(84,209,138,0.25)', borderRadius: 9, padding: 10 }}>
              <div style={{ fontSize: 10, color: '#8ee5b1', fontWeight: 700, marginBottom: 7 }}>CONDITIONAL TRADE PLAN</div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(135px, 1fr))', gap: 8 }}>
                <Metric label="Aggressive entry" value={plan.aggressiveEntry ? `${fmtPrice(plan.aggressiveEntry.low)} – ${fmtPrice(plan.aggressiveEntry.high)}` : '—'} />
                <Metric label="Conservative entry" value={plan.conservativeEntry ? `${fmtPrice(plan.conservativeEntry.low)} – ${fmtPrice(plan.conservativeEntry.high)}` : '—'} />
                <Metric label="ATR stop" value={fmtPrice(plan.atrStop)} />
                <Metric label="Technical stop" value={fmtPrice(plan.technicalStop)} />
                {(plan.targets || []).map((target) => <Metric key={target.label} label={target.label} value={fmtPrice(target.value)} />)}
              </div>
              {(plan.entryRationale || []).length > 0 && (
                <div style={{ marginTop: 8 }}>
                  <div style={{ fontSize: 10, color: '#8ee5b1', fontWeight: 700, marginBottom: 4 }}>WHY THESE LEVELS?</div>
                  {(plan.entryRationale || []).map((reason) => (
                    <div key={reason} style={{ fontSize: 10, color: '#9bcab7', lineHeight: 1.5, marginBottom: 2 }}>• {reason}</div>
                  ))}
                </div>
              )}
              {plan.riskRewardBreakdown && (
                <div style={{ marginTop: 8, borderTop: '1px solid rgba(84,209,138,0.2)', paddingTop: 7 }}>
                  <div style={{ fontSize: 10, color: '#8ee5b1', fontWeight: 700, marginBottom: 4 }}>RISK/REWARD CALCULATION</div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 7 }}>
                    <Metric label="Reference entry" value={fmtPrice(plan.riskRewardBreakdown.referenceEntry)} />
                    <Metric label="Stop" value={fmtPrice(plan.riskRewardBreakdown.effectiveStop)} />
                    <Metric label="Risk/share" value={fmtPrice(plan.riskRewardBreakdown.riskPerShare)} color="#ffb4b4" />
                    <Metric label="Target" value={fmtPrice(plan.riskRewardBreakdown.target)} />
                    <Metric label="Reward/share" value={fmtPrice(plan.riskRewardBreakdown.rewardPerShare)} color="#9ff2ba" />
                    <Metric label="R:R" value={`1:${plan.riskRewardBreakdown.ratio}`} color="#7dd3fc" />
                  </div>
                </div>
              )}
            </div>
          )}

          {plan.status === 'actionable' && hasPositionContext && (
            <div style={{ border: '1px solid rgba(125,211,252,0.25)', borderRadius: 9, padding: 10, background: 'rgba(125,211,252,0.06)' }}>
              <div style={{ fontSize: 10, color: '#7dd3fc', fontWeight: 700, marginBottom: 6 }}>POSITION MANAGEMENT PLAN</div>
              <div style={{ fontSize: 10, color: '#9bcab7', lineHeight: 1.55 }}>
                Entry-zone planning is suppressed for held positions. Use Position Intelligence levels (add zone, exit level, and targets) to manage the current holding.
              </div>
            </div>
          )}

          {plan.status === 'actionable' && !hasPositionContext && (
            <div style={{ border: '1px solid rgba(56,189,248,0.28)', borderRadius: 9, padding: 10 }}>
              <div style={{ fontSize: 10, color: '#7dd3fc', fontWeight: 700, marginBottom: 7 }}>RISK-BASED POSITION SIZE</div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 7, alignItems: 'end' }}>
                <label style={{ fontSize: 9, color: '#719b89' }}>Capital (₹)<input type="number" min="1" value={accountValue} onChange={(event) => setAccountValue(event.target.value)} style={{ width: '100%', marginTop: 3, background: '#0c1814', color: '#dff5ea', border: '1px solid var(--border)', borderRadius: 6, padding: '6px 7px' }} /></label>
                <label style={{ fontSize: 9, color: '#719b89' }}>Max loss (%)<input type="number" min="0.1" max="10" step="0.1" value={riskPercent} onChange={(event) => setRiskPercent(event.target.value)} style={{ width: '100%', marginTop: 3, background: '#0c1814', color: '#dff5ea', border: '1px solid var(--border)', borderRadius: 6, padding: '6px 7px' }} /></label>
                <button type="button" onClick={calculateSizing} disabled={sizingBusy} style={{ border: '1px solid rgba(56,189,248,0.38)', borderRadius: 6, background: 'rgba(56,189,248,0.08)', color: '#bae6fd', padding: '6px 9px', cursor: sizingBusy ? 'wait' : 'pointer' }}>{sizingBusy ? 'Calculating…' : 'Calculate'}</button>
              </div>
              {sizing.status === 'calculated' ? (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))', gap: 7, marginTop: 9 }}>
                  <Metric label="Whole shares" value={sizing.shares} />
                  <Metric label="Position value" value={fmtPrice(sizing.positionValue)} />
                  <Metric label="Risk budget" value={fmtPrice(sizing.riskBudget)} />
                  <Metric label="Max loss at stop" value={fmtPrice(sizing.maxLossAtStop)} />
                  <Metric label="Capital used" value={`${sizing.capitalUsedPct}%`} />
                </div>
              ) : <div style={{ fontSize: 9, color: '#7fa392', marginTop: 7 }}>{sizing.reason}</div>}
              <div style={{ fontSize: 9, color: '#6f9383', marginTop: 7 }}>Sizing is capped by the selected loss budget and available capital. It is not an order.</div>
            </div>
          )}

          <div style={{ border: '1px solid var(--border)', borderRadius: 9, padding: 10 }}>
            <div style={{ fontSize: 10, color: '#8ab5a0', fontWeight: 700, marginBottom: 7 }}>DYNAMIC LEVELS</div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {[...(envelope.levels?.supports || []), ...(envelope.levels?.resistances || [])].map((level) => (
                <span key={`${level.label}-${level.value}`} style={{ fontSize: 10, color: '#a7f3c8' }}>{level.label}: {fmtPrice(level.value)}</span>
              ))}
              {envelope.levels?.priceDiscovery && <span style={{ fontSize: 10, color: '#7dd3fc' }}>Price discovery: no confirmed overhead resistance</span>}
            </div>
          </div>

          {liquidity.liquidity_score != null && (
            <div style={{ border: '1px solid rgba(154,181,167,0.25)', borderRadius: 9, padding: 10 }}>
              <div style={{ fontSize: 10, color: '#8ab5a0', fontWeight: 700, marginBottom: 9 }}>LIQUIDITY &amp; TRADABILITY</div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(130px, 1fr))', gap: 8, marginBottom: 10 }}>
                <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px', background: '#0c1814' }}>
                  <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 4 }}>Liquidity Score</div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                    <div style={{ flex: 1, height: 5, borderRadius: 999, background: 'rgba(148,163,184,0.15)', overflow: 'hidden' }}>
                      <div style={{ width: `${liquidity.liquidity_score}%`, height: '100%', background: liquidity.liquidity_score >= 55 ? '#54d18a' : liquidity.liquidity_score >= 40 ? '#fbbf24' : '#ff7373', borderRadius: 999 }} />
                    </div>
                    <span style={{ fontSize: 13, fontWeight: 700, color: '#d4f5e7', fontFamily: 'IBM Plex Mono, monospace' }}>{liquidity.liquidity_score}</span>
                  </div>
                </div>
                <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px', background: '#0c1814' }}>
                  <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 3 }}>Class</div>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#d4f5e7' }}>{liquidity.tradability_class || '—'}</div>
                </div>
                <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px', background: '#0c1814' }}>
                  <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 3 }}>Rating</div>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#fbbf24' }}>{'★'.repeat(liquidity.stars || 0)}{'☆'.repeat(5 - (liquidity.stars || 0))}</div>
                </div>
                <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px', background: '#0c1814' }}>
                  <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 3 }}>ADTV</div>
                  <div style={{ fontSize: 13, fontWeight: 700, color: '#d4f5e7' }}>{liquidity.adtv_cr != null ? `₹${Number(liquidity.adtv_cr).toFixed(1)} Cr` : '—'}</div>
                </div>
                <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px', background: '#0c1814' }}>
                  <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 3 }}>Exit Risk</div>
                  <div style={{ fontSize: 13, fontWeight: 700, color: (liquidity.exit_risk || 0) >= 60 ? '#ff7373' : (liquidity.exit_risk || 0) >= 35 ? '#fbbf24' : '#54d18a' }}>{liquidity.exit_risk ?? '—'}/100</div>
                </div>
                <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px', background: '#0c1814' }}>
                  <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 3 }}>Investability</div>
                  <div style={{ fontSize: 11, fontWeight: 700, color: '#d4f5e7' }}>{liquidity.investability_class || '—'}</div>
                </div>
              </div>
              {(liquidity.penny_flags || []).length > 0 && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {liquidity.penny_flags.map((flag) => (
                    <span key={flag} style={{ fontSize: 9, color: '#fbbf24', border: '1px solid rgba(251,191,36,0.35)', borderRadius: 999, padding: '2px 8px', background: 'rgba(251,191,36,0.07)' }}>⚠ {flag}</span>
                  ))}
                </div>
              )}
              {liquidity.score_components && (
                <div style={{ marginTop: 9, borderTop: '1px solid rgba(154,181,167,0.18)', paddingTop: 7 }}>
                  <div style={{ fontSize: 9, color: '#9ab5a7', marginBottom: 4 }}>Why this score</div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(145px, 1fr))', gap: 6 }}>
                    <div style={{ fontSize: 9, color: '#a9c8ba' }}>ADTV: ₹{Number(liquidity.score_components.adtv?.value || 0).toFixed(2)} Cr/day ({liquidity.score_components.adtv?.points ?? 0}/{liquidity.score_components.adtv?.maxPoints ?? 50})</div>
                    <div style={{ fontSize: 9, color: '#a9c8ba' }}>Price: ₹{Number(liquidity.score_components.price?.value || 0).toFixed(2)} ({liquidity.score_components.price?.points ?? 0}/{liquidity.score_components.price?.maxPoints ?? 15})</div>
                    <div style={{ fontSize: 9, color: '#a9c8ba' }}>ATR %: {Number(liquidity.score_components.volatility?.value || 0).toFixed(2)} ({liquidity.score_components.volatility?.points ?? 0}/{liquidity.score_components.volatility?.maxPoints ?? 20})</div>
                    <div style={{ fontSize: 9, color: '#a9c8ba' }}>History: {liquidity.score_components.history?.value ?? 0} sessions ({liquidity.score_components.history?.points ?? 0}/{liquidity.score_components.history?.maxPoints ?? 15})</div>
                  </div>
                </div>
              )}
            </div>
          )}

          <div style={{ border: '1px solid var(--border)', borderRadius: 9, padding: 10 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 8 }}>
              <div style={{ fontSize: 10, color: '#8ab5a0', fontWeight: 700 }}>RECOMMENDATION EVIDENCE</div>
              <div style={{ fontSize: 10, color: '#7dd3fc', fontWeight: 700 }}>{readiness.value ?? 0}% ready</div>
            </div>
            {(envelope.coverage || []).map((layer) => {
              const context = contextForLayer(contexts, layer.layer);
              return (
                <div key={layer.layer} style={{ marginTop: 7 }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '145px 1fr 82px', gap: 7, alignItems: 'center' }}>
                    <span style={{ fontSize: 9, color: '#a9c8ba' }}>{layer.layer}</span>
                    <div style={{ height: 5, borderRadius: 999, background: 'rgba(148,163,184,0.15)', overflow: 'hidden' }}><div style={{ width: `${layer.completion || 0}%`, height: '100%', background: layer.completion ? '#54d18a' : '#566b61' }} /></div>
                    <span style={{ fontSize: 9, color: layer.completion ? '#9ff2ba' : '#94a3b8', textAlign: 'right' }}>{coverageDisplayStatus(layer)}</span>
                  </div>
                  {context && (
                    <div style={{ margin: '3px 0 0 145px', fontSize: 9, color: '#78988a', lineHeight: 1.45 }}>
                      <strong style={{ color: '#a9c8ba' }}>{context.label}</strong>{context.note ? ` — ${context.note}` : ''}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <div style={{ border: '1px solid rgba(167,243,200,0.18)', borderRadius: 9, padding: 10, background: 'rgba(84,209,138,0.04)' }}>
            <div style={{ fontSize: 10, color: '#8ee5b1', fontWeight: 700, marginBottom: 5 }}>EVIDENCE-BASED INTERPRETATION</div>
            <div style={{ fontSize: 11, color: '#c4ddd2', lineHeight: 1.6 }}>{envelope.explanation || envelope.summary}</div>
          </div>
        </>
      )}
    </div>
  );
}
