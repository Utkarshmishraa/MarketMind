'use client';
import { backendFetch } from '@/lib/api-client';

import dynamic from 'next/dynamic';
import { useEffect, useRef, useState } from 'react';
import StrategyPanel from '@/components/holdings/StrategyPanel';
import PeerTable from '@/components/holdings/PeerTable';
import StockDecisionPanel from '@/components/StockDecisionPanel';
import { computeIndicatorTally } from '@/lib/indicator-tally';
import {fixed, sentenceMoney} from '@/lib/ui-core/money.js';

const CandleChart = dynamic(() => import('@/components/holdings/CandleChart'), {ssr: false,
  loading: () => <div className="candle-chart-wrap" aria-busy="true"><div className="chart-overlay-bar" aria-hidden="true"><span className="overlay-btn">EMA 9</span></div><div style={{height: 480}} /></div>});
const indicatorPlaceholder = (label, height) => () => <div className="indicator-panel" aria-busy="true"><div className="indicator-label">{label}</div><div style={{height}} /></div>;
const RSIPanel = dynamic(() => import('@/components/holdings/IndicatorChart').then(mod => mod.RSIPanel), {
  ssr: false, loading: indicatorPlaceholder('RSI 14 (Daily)', 150)});
const MACDPanel = dynamic(() => import('@/components/holdings/IndicatorChart').then(mod => mod.MACDPanel), {
  ssr: false, loading: indicatorPlaceholder('MACD (12, 26, 9)', 150)});
const VolumePanel = dynamic(() => import('@/components/holdings/IndicatorChart').then(mod => mod.VolumePanel), {
  ssr: false, loading: indicatorPlaceholder('Volume', 130)});

// ── small helpers ──────────────────────────────────────────────────────────

function decisionTone(value) {
  const key = String(value || '').toUpperCase();
  if (/SELL|EXIT|ROTATE/.test(key)) return 'var(--sell-text)';
  if (/BUY|ADD/.test(key)) return 'var(--buy-text)';
  return 'var(--watch-text)';
}

function StatRow({ label, value, color }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid var(--border)' }}>
      <span style={{ fontSize: 12, color: 'var(--muted)' }}>{label}</span>
      <span style={{ fontSize: 12, fontWeight: 600, color: color || 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{value}</span>
    </div>
  );
}

function FactorRow({ factor }) {
  const dirColor = factor.dir === 'BUY' ? 'var(--buy-text)' : factor.dir === 'SELL' ? 'var(--sell-text)' : 'var(--muted)';
  const dirBg    = factor.dir === 'BUY' ? 'color-mix(in srgb, var(--buy-text) 10%, transparent)' : factor.dir === 'SELL' ? 'color-mix(in srgb, var(--sell-text) 10%, transparent)' : 'var(--surface-soft)';
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 0', borderBottom: '1px solid var(--border)' }}>
      <span style={{ minWidth: 70, fontSize: 10, fontWeight: 700, padding: '2px 7px', borderRadius: 999, background: dirBg, color: dirColor, fontFamily: "'IBM Plex Mono',monospace", textAlign: 'center' }}>
        {factor.dir}
      </span>
      <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text)', minWidth: 120 }}>{factor.label}</span>
      <span title={factor.ageTitle} style={{ fontSize: 11, color: 'var(--muted)', flex: 1 }}>{factor.note}</span>
    </div>
  );
}

function reliabilityFromTrades(totalTrades) {
  const trades = Number(totalTrades || 0);
  if (trades >= 30) return { label: 'HIGH', color: 'var(--buy-text)' };
  if (trades >= 10) return { label: 'MEDIUM', color: 'var(--watch-text)' };
  return { label: 'LOW', color: 'var(--sell-text)' };
}

// ── Position Intelligence — portfolio-manager decision card ─────────────────
const SCORE_LABELS = {
  overall: 'Overall', technical: 'Technical', momentum: 'Momentum',
  fundamental: 'Fundamental', valuation: 'Valuation', sector: 'Sector',
  market: 'Market', risk: 'Technical risk',
};

function scoreColor(v) {
  if (v == null) return 'var(--muted)';
  if (v >= 70) return 'var(--buy-text)';
  if (v >= 55) return 'var(--buy-text)';
  if (v >= 45) return 'var(--watch-text)';
  if (v >= 30) return 'var(--watch-text)';
  return 'var(--sell-text)';
}

function ScoreDial({ label, value }) {
  const color = scoreColor(value);
  const display = value == null ? 'N/A' : Math.round(value);
  return (
    <div style={{ textAlign: 'center', padding: '10px 8px', background: 'var(--surface-soft)', borderRadius: 10, border: `1px solid color-mix(in srgb, ${color} 20.00%, transparent)` }}>
      <div style={{ fontSize: 20, fontWeight: 800, color, fontFamily: "'IBM Plex Mono',monospace" }}>{display}</div>
      <div style={{ fontSize: 9, color: 'var(--muted)', marginTop: 2 }}>{label}</div>
    </div>
  );
}

function ScenarioBar({ scenarios }) {
  const seg = [
    ['Bull', scenarios.bullish, 'var(--buy-text)'],
    ['Base', scenarios.neutral, 'var(--watch-text)'],
    ['Bear', scenarios.bearish, 'var(--sell-text)'],
  ];
  return (
    <div>
      <div style={{ display: 'flex', height: 10, borderRadius: 6, overflow: 'hidden', border: '1px solid var(--surface-soft)' }}>
        {seg.map(([l, v, c]) => (
          <div key={l} title={`${l} ${v}%`} style={{ width: `${v}%`, background: c }} />
        ))}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 6, fontSize: 11 }}>
        {seg.map(([l, v, c]) => (
          <span key={l} style={{ color: c, fontWeight: 700 }}>{l} {v}%</span>
        ))}
      </div>
    </div>
  );
}

const CHECK_VERDICT_STYLE = {
  bullish: { c: 'var(--buy-text)', bg: 'color-mix(in srgb, var(--buy-text) 12%, transparent)', t: 'BULLISH' },
  positive: { c: 'var(--buy-text)', bg: 'color-mix(in srgb, var(--buy-text) 12%, transparent)', t: 'POSITIVE' },
  bearish: { c: 'var(--sell-text)', bg: 'color-mix(in srgb, var(--sell-text) 12%, transparent)', t: 'BEARISH' },
  negative: { c: 'var(--sell-text)', bg: 'color-mix(in srgb, var(--sell-text) 12%, transparent)', t: 'NEGATIVE' },
  caution: { c: 'var(--watch-text)', bg: 'color-mix(in srgb, var(--watch-text) 12%, transparent)', t: 'CAUTION' },
  neutral: { c: 'var(--muted)', bg: 'var(--border)', t: 'NEUTRAL' },
  na: { c: 'var(--muted)', bg: 'var(--surface-soft)', t: 'N/A' },
};

function PositionIntelligenceCard({ pi }) {
  const [showChecks, setShowChecks] = useState(false);
  const color = decisionTone(pi.recommendation);
  const pos = pi.position;
  const hs = pi.healthScores || {};
  const hasActivePosition = pi.hasActivePosition === true;
  const decisionHeading = hasActivePosition ? 'POSITION INTELLIGENCE' : 'TRADE DECISION';
  const planHeading = hasActivePosition ? 'TRADE PLAN' : 'ENTRY PLAN';
  const zoneLabel = hasActivePosition ? 'Add more at' : 'Ideal pullback zone';


  return (
    <div style={{ marginBottom: 18, border: `1px solid color-mix(in srgb, ${color} 33.33%, transparent)`, borderRadius: 14, background: 'linear-gradient(180deg, var(--surface-soft), var(--surface-soft))', overflow: 'hidden' }}>
      {/* Header band */}
      <div style={{ padding: '14px 18px', background: `color-mix(in srgb, ${color} 9.41%, transparent)`, borderBottom: `1px solid color-mix(in srgb, ${color} 20.00%, transparent)`, display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
        <div>
          <div style={{ fontSize: 10, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", letterSpacing: '0.08em' }}>{decisionHeading}</div>
          <div style={{ fontSize: 28, fontWeight: 900, color, letterSpacing: '0.01em', lineHeight: 1.15 }}>{pi.recommendationLabel}</div>
          <div style={{ fontSize: 12, color: 'var(--text)' }}>{pi.suggestedAction}</div>
        </div>
        <div style={{ marginLeft: 'auto', textAlign: 'right', minWidth: 150 }}>
          <div style={{ fontSize: 10, color: 'var(--muted)' }}>Checks scored</div>
          <div style={{ fontSize: 26, fontWeight: 800, color }}>{pi.checksGraded}/{pi.checksTotal}</div>
          <div style={{ fontSize: 10, color: 'var(--muted)' }}>Score is shown once in the header (uncalibrated)</div>
        </div>
      </div>

      <div style={{ padding: '16px 18px', display: 'grid', gap: 16 }}>
        {/* Position snapshot */}
        {pos && (
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {[
              ['Your Avg', sentenceMoney(Number(pos.avgPrice) || 0)],
              ['Current', sentenceMoney(Number(pos.ltp) || 0)],
              ['P&L', pos.pnlPct == null ? '—' : `${pos.pnlPct >= 0 ? '+' : ''}${pos.pnlPct}%`, pos.pnlPct >= 0 ? 'var(--buy-text)' : 'var(--sell-text)'],
              ['Position Size', sentenceMoney(Number(pos.holdingValue) || 0)],
              ['Weight', pos.portfolioWeightPct == null ? '—' : `${pos.portfolioWeightPct}%`, pos.portfolioWeightPct > 35 ? 'var(--watch-text)' : 'var(--text)'],
            ].map(([l, v, c]) => (
              <div key={l} style={{ flex: '1 1 90px', textAlign: 'center', padding: '8px 10px', background: 'var(--surface-soft)', borderRadius: 8, border: '1px solid var(--border)' }}>
                <div style={{ fontSize: 10, color: 'var(--muted)' }}>{l}</div>
                <div style={{ fontSize: 15, fontWeight: 700, color: c || 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{v}</div>
              </div>
            ))}
          </div>
        )}
        {!hasActivePosition && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 10 }}>
            <div style={{ padding: '10px 12px', background: 'var(--surface-soft)', borderRadius: 8, border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: 'var(--muted)' }}>Position status</div>
              <div style={{ fontSize: 15, fontWeight: 700, color: 'var(--buy-text)', fontFamily: "'IBM Plex Mono',monospace" }}>NOT HELD</div>
            </div>
            <div style={{ padding: '10px 12px', background: 'var(--surface-soft)', borderRadius: 8, border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: 'var(--muted)' }}>Decision scope</div>
              <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text)' }}>Fresh entry / watchlist setup</div>
            </div>
          </div>
        )}

        {/* Reasons + trade plan */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 16 }}>
          <div>
            <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>REASONING</div>
            <ul style={{ margin: 0, paddingLeft: 16, display: 'grid', gap: 5 }}>
              {(pi.reasons || []).map((r, i) => (
                <li key={i} style={{ fontSize: 12.5, color: 'var(--text)', lineHeight: 1.45 }}>{r}</li>
              ))}
            </ul>
          </div>
          <div>
            <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>{planHeading}</div>
            <div style={{ display: 'grid', gap: 6 }}>
              {pi.addMoreZone && (
                <PlanRow label={zoneLabel} value={`₹${pi.addMoreZone.low} – ₹${pi.addMoreZone.high}`} color="var(--buy-text)" />
              )}
              {pi.exitLevel != null && (
                <PlanRow label={hasActivePosition ? 'Exit if below' : 'Invalidate below'} value={`₹${pi.exitLevel}`} color="var(--sell-text)" />
              )}
              {pi.targets && pi.targets.length > 0 && (
                <PlanRow label={hasActivePosition ? 'Targets' : 'Technical targets'} value={pi.targets.map(t => `₹${t}`).join('  →  ')} color="var(--buy-text)" />
              )}
              {pi.riskReward != null && (
                <PlanRow label="Risk / Reward" value={`1 : ${pi.riskReward}`} color={pi.riskReward >= 2 ? 'var(--buy-text)' : 'var(--watch-text)'} />
              )}
            </div>
          </div>
        </div>

        {/* Scenarios */}
        <div>
          <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>1-YEAR SCENARIO PROBABILITIES</div>
          <ScenarioBar scenarios={pi.scenarios || { bullish: 33, neutral: 34, bearish: 33 }} />
        </div>

        {/* Health scores */}
        <div>
          <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>POSITION HEALTH SCORES</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(76px, 1fr))', gap: 8 }}>
            <ScoreDial label={SCORE_LABELS.overall} value={hs.overall} />
            <ScoreDial label={SCORE_LABELS.technical} value={hs.technical} />
            <ScoreDial label={SCORE_LABELS.momentum} value={hs.momentum} />
            <ScoreDial label={SCORE_LABELS.fundamental} value={hs.fundamental} />
            <ScoreDial label={SCORE_LABELS.valuation} value={hs.valuation} />
            <ScoreDial label={SCORE_LABELS.risk} value={hs.risk} />
            <ScoreDial label={SCORE_LABELS.sector} value={hs.sector} />
          </div>
        </div>

        {pi.confidenceModel?.components?.length > 0 && (
          <div style={{ border: '1px solid color-mix(in srgb, var(--buy-text) 28%, transparent)', borderRadius: 10, padding: '10px 12px', background: 'color-mix(in srgb, var(--buy-text) 6%, transparent)' }}>
            <div style={{ fontSize: 10, color: 'var(--buy-text)', fontWeight: 800, marginBottom: 6 }}>RECOMMENDATION CONFIDENCE MODEL</div>
            <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 7 }}>
              Weighted model · readiness multiplier {pi.confidenceModel.readinessMultiplier}
            </div>
            <div style={{ display: 'grid', gap: 4 }}>
              {pi.confidenceModel.components.map((component) => (
                <div key={component.name} style={{ display: 'grid', gridTemplateColumns: '1fr 58px 58px', gap: 8, fontSize: 10 }}>
                  <span style={{ color: 'var(--text)' }}>{component.name}</span>
                  <span style={{ color: 'var(--muted)', textAlign: 'right' }}>{component.weight}%</span>
                  <span style={{ color: 'var(--text)', textAlign: 'right' }}>{component.score == null ? 'N/A' : Math.round(component.score)}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Averaging + partial exit */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
          {pi.averaging && (
            <div style={{ padding: '10px 14px', borderRadius: 10, background: 'var(--surface-soft)', border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 4 }}>{hasActivePosition ? 'EVIDENCE FOR ADDING' : 'EVIDENCE FOR AN ENTRY'}</div>
              <div style={{ fontSize: 14, fontWeight: 800, color: pi.averaging.verdict === 'yes' ? 'var(--buy-text)' : pi.averaging.verdict === 'no' ? 'var(--sell-text)' : 'var(--watch-text)' }}>
                {hasActivePosition
                  ? (pi.averaging.verdict === 'yes' ? 'CHECKS POSITIVE' : pi.averaging.verdict === 'no' ? 'CHECKS WEAK' : 'MIXED')
                  : (pi.averaging.verdict === 'yes' ? 'CHECKS POSITIVE' : pi.averaging.verdict === 'no' ? 'CHECKS WEAK' : 'ENTRY ZONE LOWER')}
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--text)', marginTop: 3 }}>{pi.averaging.note}</div>
            </div>
          )}
          {hasActivePosition && pi.partialExit && (
            <div style={{ padding: '10px 14px', borderRadius: 10, background: 'var(--surface-soft)', border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 4 }}>GAIN AND STRETCH</div>
              <div style={{ fontSize: 14, fontWeight: 800, color: pi.partialExit.bookPct > 0 ? 'var(--buy-text)' : 'var(--buy-text)' }}>
                {pi.partialExit.bookPct > 0 ? 'GAIN LOOKS STRETCHED' : 'NO SIGN OF STRETCH'}
              </div>
              <div style={{ fontSize: 11.5, color: 'var(--text)', marginTop: 3 }}>{pi.partialExit.note}</div>
            </div>
          )}
        </div>

        {/* Checks toggle */}
        <div>
          <button onClick={() => setShowChecks(s => !s)} style={{
            background: 'var(--surface-soft)', border: '1px solid var(--border)', color: 'var(--muted)',
            borderRadius: 8, padding: '7px 12px', cursor: 'pointer', fontSize: 12, fontWeight: 600,
          }}>
            {showChecks ? '▾ Hide' : '▸ Show'} all {pi.checksTotal} institutional checks
          </button>
          {showChecks && (
            <div style={{ marginTop: 10, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 6 }}>
              {(pi.checks || []).map((c) => {
                const st = CHECK_VERDICT_STYLE[c.verdict] || CHECK_VERDICT_STYLE.na;
                return (
                  <div key={c.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 8px', borderRadius: 7, background: 'var(--surface-soft)', border: '1px solid var(--border)', opacity: c.verdict === 'na' ? 0.55 : 1 }}>
                    <span style={{ minWidth: 58, fontSize: 8.5, fontWeight: 700, padding: '2px 5px', borderRadius: 999, background: st.bg, color: st.c, textAlign: 'center', fontFamily: "'IBM Plex Mono',monospace" }}>{st.t}</span>
                    <span style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--text)', minWidth: 96 }}>{c.label}</span>
                    <span style={{ fontSize: 10.5, color: 'var(--muted)', flex: 1 }}>{c.note}</span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function PlanRow({ label, value, color }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '6px 10px', background: 'var(--surface-soft)', borderRadius: 7, border: '1px solid var(--border)' }}>
      <span style={{ fontSize: 11.5, color: 'var(--muted)' }}>{label}</span>
      <span style={{ fontSize: 12.5, fontWeight: 700, color: color || 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{value}</span>
    </div>
  );
}

function SectionAnchor({ title, children, sectionRef }) {
  return (
    <section ref={sectionRef} style={{ display: 'grid', gap: 12, scrollMarginTop: 12 }}>
      <div style={{ fontSize: 10, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", letterSpacing: '0.08em' }}>{title}</div>
      {children}
    </section>
  );
}


// ── main modal ─────────────────────────────────────────────────────────────
export default function StockAnalysisModal({
  symbol: initialSymbol,
  aiOff = false,
  exchange = '',
  companyName = '',
  holdingRow,
  alert = null,
  positionContext = null,
  onClose,
  onSymbolUpdate,
}) {
  const [data, setData]       = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError]     = useState('');
  const [tab, setTab]         = useState('decision');
  const [activeStrat, setActiveStrat] = useState(null);
  const [symbol, setSymbol]   = useState(initialSymbol);
  const [overrideInput, setOverrideInput] = useState('');
  const [refreshTick, setRefreshTick] = useState(0);
  const overlayRef = useRef(null);
  const bodyRef = useRef(null);
  const sectionRefs = useRef({});
  const aiOffRef = useRef(aiOff);
  aiOffRef.current = aiOff;

  // close on Escape
  useEffect(() => {
    const handler = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', handler);
    document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', handler); document.body.style.overflow = ''; };
  }, [onClose]);

  // fetch analysis
  useEffect(() => {
    if (!symbol) return;
    setLoading(true); setError(''); setData(null);
    setActiveStrat(null);
    setTab('decision');
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
    const params = new URLSearchParams({ t: String(refreshTick) });
    if (exchange) params.set('exchange', exchange);
    if (companyName) params.set('name', companyName);
    if (positionContext) {
      Object.entries(positionContext).forEach(([k, v]) => {
        if (v != null && v !== '') params.set(k, String(v));
      });
    }
    backendFetch(`/api/zerodha/holdings/${encodeURIComponent(symbol)}/analysis?${params.toString()}`, { cache: 'no-store' })
      .then(async r => {
        const body = await r.json();
        if (!r.ok) throw new Error(body?.detail || `server returned ${r.status}`);
        return body;
      })
      .then(d => {
        if (d?.error || d?.noData) { setError(d.error || d.detail || 'No candle data available for this symbol.'); }
        else { setData(d); setActiveStrat(d.strategies?.[0]); }
      })
      .catch(error => setError(aiOffRef.current ? 'AI is off: start it on System'
        : `Could not load analysis: ${error instanceof Error && error.message !== 'Failed to fetch' ? error.message : 'the server did not respond'}`))
      .finally(() => setLoading(false));
  }, [companyName, exchange, symbol, refreshTick, positionContext]);

  const handleRetryWithOverride = () => {
    const sym = overrideInput.trim().toUpperCase();
    if (!sym) return;
    setOverrideInput('');
    setSymbol(sym);
    setRefreshTick(t => t + 1);
    // Notify portfolio page to update the stored symbol for this holding
    onSymbolUpdate?.(sym);
  };

  const handleRefreshAnalysis = () => {
    setRefreshTick(t => t + 1);
  };

  const rating = data ? computeIndicatorTally(data, holdingRow) : null;
  const summary = data?.summary || {};
  const candles = data?.candles || [];
  const srLevels = data?.srLevels || [];
  const strategies = data?.strategies || [];

  const TABS = ['decision', 'overview', 'chart', 'indicators', 'strategies', 'fundamentals', 'peers'];
  const tabLabel = {
    decision: 'Decision',
    overview: 'Position',
    chart: 'Price Chart',
    indicators: 'Indicators',
    strategies: 'Strategies',
    fundamentals: 'Fundamentals',
    peers: 'Peers',
  };

  // Prefer the Position Intelligence decision for the header; fall back to composite rating.
  const pi = data?.positionIntelligence || null;
  const hasActivePosition = pi?.hasActivePosition === true;
  const headerLabel = pi?.recommendationLabel || null;
  // D-008: a bare number is shown only as an uncalibrated score, never as a confidence/probability.
  const headerConfidence = pi?.confidence ?? null;
  const headerColor = decisionTone(pi?.recommendation || rating?.rating);
  const decisionPrice = data?.decisionPanelAnalysis?.price || {};
  const availableFundamentalChecks = (pi?.checks || []).filter(
    check => ['fundamental', 'valuation'].includes(check.category) && check.verdict !== 'na'
  );
  const analystCoverage = data?.positionIntelligence?.analystCoverage || null;
  const technicalTarget = pi?.targets?.length ? Number(pi.targets[pi.targets.length - 1]) : null;
  const analystTarget = analystCoverage?.targetMean == null ? null : Number(analystCoverage.targetMean);
  const lastClose = Number(summary.lastClose || 0);
  const marketSnapshotPrice = Number((holdingRow?.ltp ?? decisionPrice.current ?? summary.lastClose) || 0);
  const showsDistinctAnalysisClose = marketSnapshotPrice > 0
    && lastClose > 0
    && Math.abs(marketSnapshotPrice - lastClose) >= 0.01;
  const targetGapPct = technicalTarget != null && analystTarget != null && lastClose > 0
    ? Math.round(Math.abs(technicalTarget - analystTarget) / lastClose * 100)
    : null;

  const scrollToSection = (nextTab) => {
    setTab(nextTab);
    const body = bodyRef.current;
    const node = sectionRefs.current[nextTab];
    if (!body || !node) return;
    body.scrollTo({
      top: Math.max(0, node.offsetTop - 12),
      behavior: 'smooth',
    });
  };

  const handleBodyScroll = () => {
    const body = bodyRef.current;
    if (!body) return;
    let active = TABS[0];
    let bestDistance = Number.POSITIVE_INFINITY;
    for (const candidate of TABS) {
      const node = sectionRefs.current[candidate];
      if (!node) continue;
      const distance = Math.abs(node.offsetTop - body.scrollTop - 12);
      if (distance < bestDistance) {
        bestDistance = distance;
        active = candidate;
      }
    }
    setTab((current) => (current === active ? current : active));
  };

  return (
    <div
      ref={overlayRef}
      onClick={e => { if (e.target === overlayRef.current) onClose(); }}
      style={{
        position: 'fixed', inset: 0, zIndex: 2147483000,
        background: 'color-mix(in srgb, var(--surface) 82%, transparent)',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: 16,
      }}
    >
      <div style={{
        width: '100%', maxWidth: 1100, maxHeight: '92vh',
        background: 'var(--surface-soft)',
        border: `1px solid color-mix(in srgb, ${headerColor} 33.33%, transparent)`,
        borderRadius: 16, display: 'flex', flexDirection: 'column',
        overflow: 'hidden',
        boxShadow: `0 0 60px color-mix(in srgb, ${headerColor} 13.33%, transparent), 0 4px 40px color-mix(in srgb, var(--surface) 60%, transparent)`,
      }}>

        {/* ── sticky header ─────────────────────────────────────────────── */}
        <div style={{
          padding: '14px 20px', borderBottom: '1px solid var(--border)',
          background: 'var(--surface-soft)', flexShrink: 0,
          display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap',
        }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <span style={{ fontSize: 20, fontWeight: 800, color: 'var(--text)', fontFamily: "'IBM Plex Mono',monospace", letterSpacing: '0.04em' }}>
                {companyName || symbol}
              </span>
              {headerLabel && (
                <span style={{
                  padding: '4px 14px', borderRadius: 999, fontSize: 13, fontWeight: 800,
                  background: `color-mix(in srgb, ${headerColor} 13.33%, transparent)`, color: headerColor,
                  border: `1px solid color-mix(in srgb, ${headerColor} 33.33%, transparent)`,
                  fontFamily: "'IBM Plex Mono',monospace",
                }}>
                  {headerLabel}
                </span>
              )}
              {headerConfidence != null && (
                <span style={{ fontSize: 11, color: 'var(--muted)' }}>
                  {hasActivePosition ? 'Position Intelligence' : 'Trade decision'} · Score (uncalibrated, not a probability): <strong style={{ color: headerColor }}>{Math.round(headerConfidence)}</strong>
                </span>
              )}
            </div>
            {marketSnapshotPrice > 0 && (
              <div style={{ marginTop: 4, fontSize: 12, color: 'var(--muted)' }}>
                Market snapshot ₹{fixed(Number(marketSnapshotPrice) || 0)}
                {showsDistinctAnalysisClose ? ` · Analysis close ₹${fixed(Number(summary.lastClose) || 0)}` : ''}
                {' · '}52W {fixed(Number(summary.low52w) || 0)} – {fixed(Number(summary.high52w) || 0)} · Drawdown {summary.drawdownFromHighPct}%
              </div>
            )}
            {companyName && companyName !== symbol && (
              <div style={{ marginTop: 2, fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>
                {symbol}{exchange ? ` · ${exchange}` : ''}
              </div>
            )}
            {alert?.message && (
              <div style={{ marginTop: 4, fontSize: 11, color: 'var(--muted)' }}>{alert.message}</div>
            )}
          </div>

          {holdingRow && rating?.holdingPnl && (
            <div style={{ textAlign: 'right', minWidth: 120 }}>
              <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 2, fontFamily: "'IBM Plex Mono',monospace" }}>YOUR HOLDING P&L</div>
              <div style={{ fontSize: 16, fontWeight: 800, color: Number(rating.holdingPnl.abs) >= 0 ? 'var(--buy-text)' : 'var(--sell-text)' }}>
                {Number(rating.holdingPnl.abs) >= 0 ? '+' : ''}₹{Math.abs(Number(rating.holdingPnl.abs)).toLocaleString('en-IN')}
              </div>
              <div style={{ fontSize: 11, color: Number(rating.holdingPnl.pct) >= 0 ? 'var(--buy-text)' : 'var(--sell-text)' }}>
                {Number(rating.holdingPnl.pct) >= 0 ? '+' : ''}{rating.holdingPnl.pct}% since ₹{fixed(Number(holdingRow.avgCost) || 0)}
              </div>
            </div>
          )}

          <button aria-label="Close stock analysis" onClick={onClose} style={{
            background: 'var(--surface-soft)', border: '1px solid var(--border)',
            color: 'var(--muted)', borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 18,
            flexShrink: 0,
          }}>✕</button>

          <button onClick={handleRefreshAnalysis} style={{
            background: 'color-mix(in srgb, var(--buy-text) 14%, transparent)', border: '1px solid color-mix(in srgb, var(--buy-text) 35%, transparent)',
            color: 'var(--buy-text)', borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 12,
            fontWeight: 700, flexShrink: 0,
          }}>Refresh scan</button>
        </div>

        {/* ── tabs ──────────────────────────────────────────────────────── */}
        <div style={{
          display: 'flex', gap: 4, padding: '10px 20px 0',
          borderBottom: '1px solid var(--border)', background: 'var(--surface-soft)', flexShrink: 0,
        }}>
          {TABS.map(t => (
            <button key={t} onClick={() => scrollToSection(t)} style={{
              padding: '7px 16px', borderRadius: '8px 8px 0 0', border: 'none',
              cursor: 'pointer', fontSize: 12, fontWeight: 600,
              background: tab === t ? 'var(--surface-soft)' : 'transparent',
              color: tab === t ? headerColor : 'var(--muted)',
              borderBottom: tab === t ? `2px solid ${headerColor}` : '2px solid transparent',
            }}>{tabLabel[t]}</button>
          ))}
        </div>

        {/* ── body ─────────────────────────────────────────────────────── */}
        <div ref={bodyRef} onScroll={handleBodyScroll} style={{ flex: 1, overflowY: 'auto', padding: '18px 20px' }}>

          {loading && (
            <div style={{ textAlign: 'center', color: 'var(--muted)', padding: '60px 0', fontSize: 14 }}>
              ⟳ Loading analysis for {symbol}…
            </div>
          )}

          {/* ── Error banner (non-blocking — each tab still renders below) ── */}
          {!loading && error && (
            <div style={{ padding: '12px 14px', marginBottom: 16, borderRadius: 8, background: 'color-mix(in srgb, var(--sell-text) 8%, transparent)', border: '1px solid color-mix(in srgb, var(--sell-text) 30%, transparent)', fontSize: 12 }}>
              <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, marginBottom: 10 }}>
                <span style={{ color: 'var(--sell-text)', fontSize: 16, lineHeight: 1 }}>⚠</span>
                <div>
                  <div style={{ color: 'var(--danger)', marginBottom: 3 }}>{error}</div>
                  <div style={{ color: 'var(--muted)' }}>
                    Could not find candle data for <strong style={{ color: 'var(--text)' }}>{symbol}</strong>.
                    If this is a wrong or partial symbol, enter the correct NSE ticker below and retry.
                  </div>
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <input
                  aria-label="NSE symbol to retry candle lookup"
                  value={overrideInput}
                  onChange={e => setOverrideInput(e.target.value.toUpperCase())}
                  onKeyDown={e => e.key === 'Enter' && handleRetryWithOverride()}
                  placeholder="NSE symbol, e.g. COCHINSHIP"
                  style={{
                    flex: 1, padding: '7px 10px', borderRadius: 6, fontSize: 12, fontFamily: "'IBM Plex Mono',monospace",
                    background: 'var(--surface-soft)', border: '1px solid color-mix(in srgb, var(--sell-text) 40%, transparent)',
                    color: 'var(--text)', letterSpacing: '0.04em',
                  }}
                />
                <button
                  onClick={handleRetryWithOverride}
                  disabled={!overrideInput.trim()}
                  style={{
                    padding: '7px 14px', borderRadius: 6, fontSize: 12, fontWeight: 600, cursor: 'pointer',
                    background: overrideInput.trim() ? 'color-mix(in srgb, var(--buy-text) 15%, transparent)' : 'var(--surface-soft)',
                    color: overrideInput.trim() ? 'var(--buy-text)' : 'var(--muted)',
                    border: `1px solid ${overrideInput.trim() ? 'color-mix(in srgb, var(--buy-text) 35%, transparent)' : 'var(--border)'}`,
                  }}
                >
                  Retry ↻
                </button>
              </div>
            </div>
          )}

          {/* ── Per-tab content — renders independently of error state ── */}
          {!loading && (
            <div style={{ display: 'grid', gap: 24 }}>
              <SectionAnchor title={tabLabel.decision} sectionRef={(node) => { sectionRefs.current.decision = node; }}>
                <StockDecisionPanel
                  symbol={symbol}
                  exchange={exchange}
                  initialAnalysis={data?.decisionPanelAnalysis || null}
                />
              </SectionAnchor>

              <SectionAnchor title={tabLabel.overview} sectionRef={(node) => { sectionRefs.current.overview = node; }}>
                <>
                  {/* Position Intelligence — portfolio-manager decision engine */}
                  {data?.positionIntelligence && (
                    <PositionIntelligenceCard pi={data.positionIntelligence} />
                  )}

                  {/* Holding snapshot — always shown when holdingRow is present */}
                  {holdingRow && !data && (
                    <div style={{ padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)', marginBottom: 16 }}>
                      <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>YOUR POSITION</div>
                      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                        {[
                          ['Qty', holdingRow.qty],
                          ['Avg Cost', `₹${fixed(Number(holdingRow.avgCost) || 0)}`],
                          ['LTP', `₹${fixed(Number(holdingRow.ltp) || 0)}`],
                          ['Invested', `₹${Number(holdingRow.invested || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`],
                          ['P&L', `${(holdingRow.pnl >= 0 ? '+' : '')}₹${fixed(Number(holdingRow.pnl) || 0)}`],
                          ['Return', `${holdingRow.netChg >= 0 ? '+' : ''}${fixed(Number(holdingRow.netChg) || 0)}%`],
                          ['Day', `${holdingRow.dayChg >= 0 ? '+' : ''}${fixed(Number(holdingRow.dayChg) || 0)}%`],
                        ].map(([l, v]) => (
                          <div key={l} style={{ textAlign: 'center', padding: '8px 14px', background: 'var(--surface-soft)', borderRadius: 8, border: '1px solid var(--border)' }}>
                            <div style={{ fontSize: 10, color: 'var(--muted)' }}>{l}</div>
                            <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{v}</div>
                          </div>
                        ))}
                      </div>
                      <div style={{ marginTop: 12, fontSize: 12, color: 'var(--muted)' }}>
                        Full technical analysis will appear here once candle data is available. Install yfinance and restart the server to enable auto-fetch.
                      </div>
                    </div>
                  )}

                  {/* Full analysis — when data loaded */}
                  {data && rating && (
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 16 }}>

                      {/* Composite rating card — primary when no PI, supporting data when PI present */}
                      {pi ? (
                        // When PI is present, show as de-emphasised technical input data only
                        <div style={{ padding: '14px 16px', borderRadius: 12, background: 'var(--surface-soft)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 10, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8, letterSpacing: '0.06em' }}>TECHNICAL SIGNAL INPUTS</div>
                          <div style={{ fontSize: 11, color: 'var(--muted)', marginBottom: 10 }}>
                            Count of rule-based factors by direction ({rating.total} factors; unproven)
                          </div>
                          <div style={{ display: 'flex', gap: 8 }}>
                            {[['BUY', 'var(--buy-text)'], ['HOLD', 'var(--watch-text)'], ['SELL', 'var(--sell-text)']].map(([v, c]) => (
                              <div key={v} style={{ flex: 1, textAlign: 'center', padding: '6px 4px', borderRadius: 7, background: 'var(--surface-soft)', border: `1px solid color-mix(in srgb, ${c} 13.33%, transparent)` }}>
                                <div style={{ fontSize: 10, color: 'var(--muted)' }}>{v}</div>
                                <div style={{ fontSize: 16, fontWeight: 700, color: c }}>{rating.votes[v]}</div>
                                <div style={{ fontSize: 9, color: 'var(--muted)' }}>votes</div>
                              </div>
                            ))}
                          </div>
                          <div style={{ marginTop: 10, fontSize: 10, color: 'var(--muted)', lineHeight: 1.5 }}>
                            ↑ These counts are one input to {hasActivePosition ? 'Position Intelligence' : 'the trade decision'} above. Rule-based and unproven.
                          </div>
                        </div>
                      ) : (
                        // No PI — show as the primary recommendation
                        <div style={{ padding: '16px 18px', borderRadius: 12, background: 'var(--surface-soft)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>INDICATOR TALLY (RULE-BASED, UNPROVEN)</div>
                          <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--text)', marginBottom: 12 }}>
                            {rating.rating}
                          </div>
                          <div style={{ display: 'flex', gap: 10, marginTop: 12 }}>
                            {[['BUY', 'var(--buy-text)'], ['HOLD', 'var(--watch-text)'], ['SELL', 'var(--sell-text)']].map(([v, c]) => (
                              <div key={v} style={{ flex: 1, textAlign: 'center', padding: '6px', borderRadius: 7, background: 'var(--surface-soft)' }}>
                                <div style={{ fontSize: 11, color: 'var(--muted)' }}>{v}</div>
                                <div style={{ fontSize: 18, fontWeight: 800, color: c }}>{rating.votes[v]}</div>
                                <div style={{ fontSize: 9, color: 'var(--muted)' }}>signals</div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Key stats */}
                      <div style={{ padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                        <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>KEY STATS</div>
                        <StatRow label="Market snapshot" value={`₹${fixed(Number(marketSnapshotPrice || summary.lastClose) || 0)}`} />
                        {showsDistinctAnalysisClose && (
                          <StatRow label="Analysis close" value={`₹${fixed(Number(summary.lastClose) || 0)}`} color="var(--muted)" />
                        )}
                        <StatRow label="52W High"      value={`₹${fixed(Number(summary.high52w) || 0)}`} color="var(--buy-text)" />
                        <StatRow label="52W Low"       value={`₹${fixed(Number(summary.low52w) || 0)}`}  color="var(--sell-text)" />
                        <StatRow label="Drawdown (52W)" value={`${summary.drawdownFromHighPct}%`} color={summary.drawdownFromHighPct < -15 ? 'var(--sell-text)' : 'var(--watch-text)'} />
                        <StatRow label="RSI 14 (Daily)" value={`${fixed(Number(summary.rsiContexts?.daily?.value ?? summary.currentRsi) || 0, 1)} — ${summary.rsiLabel}`} color={summary.rsiLabel === 'oversold' ? 'var(--buy-text)' : summary.rsiLabel === 'overbought' ? 'var(--sell-text)' : 'var(--watch-text)'} />
                        <StatRow label="RSI 14 (Weekly)" value={summary.rsiContexts?.weekly?.value == null ? 'N/A' : fixed(Number(summary.rsiContexts?.weekly?.value) || 0, 1)} color={summary.rsiContexts?.weekly?.value == null ? 'var(--muted)' : (summary.rsiContexts?.weekly?.value > 70 ? 'var(--sell-text)' : summary.rsiContexts?.weekly?.value < 30 ? 'var(--buy-text)' : 'var(--watch-text)')} />
                        <StatRow label="Supertrend"    value={summary.supertrend} color={summary.supertrend === 'bullish' ? 'var(--buy-text)' : 'var(--sell-text)'} />
                        <StatRow label="ATR (14)"      value={`₹${fixed(Number(summary.atr) || 0)}`} />
                        <StatRow label="Avg Vol (20d)" value={Number(summary.avgVolume20d || 0).toLocaleString('en-IN')} />
                        <StatRow label="EMA 50"        value={`₹${fixed(Number(summary.ema50) || 0)}`} color={summary.lastClose >= summary.ema50 ? 'var(--buy-text)' : 'var(--sell-text)'} />
                        <StatRow label="EMA 200"       value={`₹${fixed(Number(summary.ema200) || 0)}`} color={summary.lastClose >= summary.ema200 ? 'var(--buy-text)' : 'var(--sell-text)'} />
                      </div>

                      {/* Holding P&L card */}
                      {holdingRow && (
                        <div style={{ padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>YOUR POSITION</div>
                          <StatRow label="Qty held"    value={`${holdingRow.qty} shares`} />
                          <StatRow label="Avg cost"    value={`₹${fixed(Number(holdingRow.avgCost) || 0)}`} />
                          <StatRow label="Current LTP" value={`₹${fixed(Number(holdingRow.ltp) || 0)}`} />
                          <StatRow label="Invested"    value={`₹${Number(holdingRow.invested).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`} />
                          <StatRow label="Current val" value={`₹${Number(holdingRow.curVal).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`} />
                          <StatRow label="Unrealised P&L"
                            value={`${holdingRow.pnl >= 0 ? '+' : ''}₹${Number(holdingRow.pnl).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`}
                            color={holdingRow.pnl >= 0 ? 'var(--buy-text)' : 'var(--sell-text)'} />
                          <StatRow label="Net return"  value={`${holdingRow.netChg >= 0 ? '+' : ''}${fixed(Number(holdingRow.netChg) || 0)}%`} color={holdingRow.netChg >= 0 ? 'var(--buy-text)' : 'var(--sell-text)'} />
                          <StatRow label="Day change"  value={`${holdingRow.dayChg >= 0 ? '+' : ''}${fixed(Number(holdingRow.dayChg) || 0)}%`} color={holdingRow.dayChg >= 0 ? 'var(--buy-text)' : 'var(--sell-text)'} />
                        </div>
                      )}

                      {/* Factor breakdown */}
                      <div style={{ gridColumn: '1 / -1', padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                        <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>
                          {pi
                            ? 'SIGNAL BREAKDOWN — technical factors analyzed'
                            : 'SIGNAL BREAKDOWN — the factors counted in the tally'}
                        </div>
                        {rating.factors.map((f, i) => <FactorRow key={i} factor={f} />)}
                      </div>

                      {/* S/R levels */}
                      {srLevels.length > 0 && (
                        <div style={{ gridColumn: '1 / -1', padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>
                            SUPPORT &amp; RESISTANCE LEVELS (nearest 8)
                          </div>
                          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                            {[...srLevels]
                              .map(l => ({ ...l, dist: Math.abs(l.price - summary.lastClose) }))
                              .sort((a, b) => a.dist - b.dist)
                              .slice(0, 8)
                              .map((l, i) => {
                                const isAbove = l.price > summary.lastClose;
                                const color = l.type === 'resistance' ? 'var(--sell-text)' : 'var(--buy-text)';
                                return (
                                  <div key={i} style={{ padding: '6px 12px', borderRadius: 8, background: `color-mix(in srgb, ${color} 7.84%, transparent)`, border: `1px solid color-mix(in srgb, ${color} 20.00%, transparent)` }}>
                                    <div style={{ fontSize: 9, color, fontFamily: "'IBM Plex Mono',monospace", fontWeight: 700 }}>{l.type.toUpperCase()}</div>
                                    <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>₹{fixed(Number(l.price) || 0)}</div>
                                    <div style={{ fontSize: 10, color: 'var(--muted)' }}>{isAbove ? '▲' : '▼'} {(Math.abs(l.price - summary.lastClose) / summary.lastClose * 100).toFixed(1)}%</div>
                                  </div>
                                );
                              })}
                          </div>
                        </div>
                      )}

                      {/* Strategy summary table */}
                      <div style={{ gridColumn: '1 / -1', padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                        <div style={{ fontSize: 11, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>
                          STRATEGY SCORECARD (all 6)
                        </div>
                        <div style={{ overflowX: 'auto' }}>
                          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                            <thead>
                              <tr style={{ borderBottom: '1px solid var(--border)' }}>
                                {['Strategy', 'Last Signal', 'Win Rate', 'Trades', 'Reliability', 'Total Return', 'Profit Factor', 'Expectancy', 'Max DD', 'Sharpe', 'Open P&L'].map(h => (
                                  <th key={h} style={{ padding: '7px 10px', textAlign: 'left', fontSize: 10, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", fontWeight: 700 }}>{h}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {strategies.map(s => {
                                const sigs = s.signals || [];
                                const last = sigs[sigs.length - 1];
                                const bt   = s.backtest || {};
                                const reliability = bt.reliability
                                  ? { label: String(bt.reliability).toUpperCase(), color: bt.reliability === 'HIGH' ? 'var(--buy-text)' : bt.reliability === 'MEDIUM' ? 'var(--watch-text)' : 'var(--sell-text)' }
                                  : reliabilityFromTrades(bt.totalTrades);
                                const sigCol = last?.signal === 'BUY' ? 'var(--buy-text)' : last?.signal === 'SELL' ? 'var(--sell-text)' : 'var(--muted)';
                                const wrCol  = bt.winRate >= 55 ? 'var(--buy-text)' : bt.winRate >= 45 ? 'var(--watch-text)' : 'var(--sell-text)';
                                return (
                                  <tr key={s.id} style={{ borderBottom: '1px solid var(--border)' }}>
                                    <td style={{ padding: '8px 10px', color: 'var(--text)', fontWeight: 600 }}>{s.name}</td>
                                    <td style={{ padding: '8px 10px' }}>
                                      {last ? (
                                        <span style={{ color: sigCol, fontWeight: 700, fontFamily: "'IBM Plex Mono',monospace" }}>
                                          {last.signal} <span style={{ color: 'var(--muted)', fontWeight: 400 }}>₹{fixed(Number(last.price) || 0)}</span>
                                        </span>
                                      ) : <span style={{ color: 'var(--muted)' }}>—</span>}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: wrCol, fontFamily: "'IBM Plex Mono',monospace" }}>{bt.winRate ?? 0}%</td>
                                    <td style={{ padding: '8px 10px', color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{bt.totalTrades ?? 0}</td>
                                    <td style={{ padding: '8px 10px', color: reliability.color, fontFamily: "'IBM Plex Mono',monospace", fontWeight: 700 }}>
                                      {reliability.label}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: bt.totalReturnPct >= 0 ? 'var(--buy-text)' : 'var(--sell-text)', fontFamily: "'IBM Plex Mono',monospace', fontWeight: 600" }}>
                                      {bt.totalReturnPct >= 0 ? '+' : ''}{bt.totalReturnPct ?? 0}%
                                    </td>
                                    <td style={{ padding: '8px 10px', color: (bt.profitFactor ?? 0) >= 1 ? 'var(--buy-text)' : 'var(--sell-text)', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.profitFactor != null ? bt.profitFactor : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: (bt.expectancyPct ?? 0) >= 0 ? 'var(--buy-text)' : 'var(--sell-text)', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.expectancyPct != null ? `${bt.expectancyPct >= 0 ? '+' : ''}${bt.expectancyPct}%` : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: 'var(--sell-text)', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.maxDrawdownPct != null ? `-${Math.abs(bt.maxDrawdownPct).toFixed(2)}%` : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: (bt.sharpe ?? 0) >= 1 ? 'var(--buy-text)' : (bt.sharpe ?? 0) >= 0 ? 'var(--watch-text)' : 'var(--sell-text)', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.sharpe != null ? bt.sharpe : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: bt.openTradePnlPct >= 0 ? 'var(--buy-text)' : bt.openTradePnlPct == null ? 'var(--muted)' : 'var(--sell-text)', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.openTradePnlPct != null ? `${bt.openTradePnlPct >= 0 ? '+' : ''}${bt.openTradePnlPct}%` : '—'}
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </div>
                  )}
                </>
              </SectionAnchor>

              <SectionAnchor title={tabLabel.chart} sectionRef={(node) => { sectionRefs.current.chart = node; }}>
                {data ? (
                  <div>
                    <CandleChart
                      candles={candles}
                      signals={strategies.find(s => s.id === 'ema_cross')?.signals || []}
                      srLevels={srLevels}
                      height={480}
                    />
                    <div style={{ marginTop: 10, fontSize: 11, color: 'var(--muted)' }}>
                      Buy/Sell markers shown from EMA Crossover strategy. Toggle indicators using the buttons above the chart.
                    </div>
                  </div>
                ) : (
                  <div style={{ textAlign: 'center', padding: '60px 20px', color: 'var(--muted)' }}>
                    <div style={{ fontSize: 32, marginBottom: 12 }}>📈</div>
                    <div style={{ fontSize: 14, marginBottom: 6 }}>Price chart unavailable</div>
                    <div style={{ fontSize: 12 }}>Candle data could not be loaded for <strong style={{ color: 'var(--text)' }}>{symbol}</strong>.</div>
                  </div>
                )}
              </SectionAnchor>

              <SectionAnchor title={tabLabel.indicators} sectionRef={(node) => { sectionRefs.current.indicators = node; }}>
                {data ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                    <RSIPanel    candles={candles} height={150} />
                    <MACDPanel   candles={candles} height={150} />
                    <VolumePanel candles={candles} height={130} />
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12, marginTop: 4 }}>
                      {[
                        { label: 'RSI 14 (Daily)', value: fixed(Number(summary.rsiContexts?.daily?.value ?? summary.currentRsi) || 0, 1), note: `${summary.rsiLabel} · ${summary.rsiContexts?.daily?.source || 'daily candles'}`, noteColor: summary.rsiLabel === 'oversold' ? 'var(--buy-text)' : summary.rsiLabel === 'overbought' ? 'var(--sell-text)' : 'var(--watch-text)' },
                        { label: 'RSI 14 (Weekly)', value: summary.rsiContexts?.weekly?.value == null ? 'N/A' : fixed(Number(summary.rsiContexts?.weekly?.value) || 0, 1), note: summary.rsiContexts?.weekly?.source || 'weekly aggregation unavailable', noteColor: summary.rsiContexts?.weekly?.value == null ? 'var(--muted)' : 'var(--buy-text)' },
                        { label: 'MACD Histogram', value: fixed(Number(summary.currentMacdHist) || 0), note: summary.currentMacdHist >= 0 ? 'positive (bullish)' : 'negative (bearish)', noteColor: summary.currentMacdHist >= 0 ? 'var(--buy-text)' : 'var(--sell-text)' },
                        { label: 'Supertrend', value: summary.supertrend, note: 'ATR-based trend', noteColor: summary.supertrend === 'bullish' ? 'var(--buy-text)' : 'var(--sell-text)' },
                        { label: 'ATR (14)', value: `₹${fixed(Number(summary.atr) || 0)}`, note: 'average true range (volatility)', noteColor: 'var(--muted)' },
                      ].map(item => (
                        <div key={item.label} style={{ padding: '12px 14px', borderRadius: 10, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 11, color: 'var(--muted)', marginBottom: 4 }}>{item.label}</div>
                          <div style={{ fontSize: 20, fontWeight: 700, color: 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{item.value}</div>
                          <div style={{ fontSize: 11, color: item.noteColor, marginTop: 2 }}>{item.note}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div style={{ textAlign: 'center', padding: '60px 20px', color: 'var(--muted)' }}>
                    <div style={{ fontSize: 32, marginBottom: 12 }}>📉</div>
                    <div style={{ fontSize: 14, marginBottom: 6 }}>Indicators unavailable</div>
                    <div style={{ fontSize: 12 }}>Candle data could not be loaded for <strong style={{ color: 'var(--text)' }}>{symbol}</strong>.</div>
                  </div>
                )}
              </SectionAnchor>

              <SectionAnchor title={tabLabel.strategies} sectionRef={(node) => { sectionRefs.current.strategies = node; }}>
                {data ? (
                  <StrategyPanel
                    strategies={strategies}
                    activeSignals={activeStrat?.signals}
                    formatPrice={fmt}
                    onStrategyChange={setActiveStrat}
                  />
                ) : (
                  <div style={{ textAlign: 'center', padding: '60px 20px', color: 'var(--muted)' }}>
                    <div style={{ fontSize: 32, marginBottom: 12 }}>🧮</div>
                    <div style={{ fontSize: 14, marginBottom: 6 }}>Strategy analysis unavailable</div>
                    <div style={{ fontSize: 12 }}>Candle data could not be loaded for <strong style={{ color: 'var(--text)' }}>{symbol}</strong>.</div>
                  </div>
                )}
              </SectionAnchor>

              <SectionAnchor title={tabLabel.fundamentals} sectionRef={(node) => { sectionRefs.current.fundamentals = node; }}>
                {data ? (
                  <div style={{ display: 'grid', gap: 8 }}>
                    {analystCoverage && (
                      <div style={{ border: '1px solid color-mix(in srgb, var(--buy-text) 30%, transparent)', borderRadius: 10, padding: 11, background: 'color-mix(in srgb, var(--buy-text) 6%, transparent)' }}>
                        <div style={{ fontSize: 10, color: 'var(--buy-text)', fontWeight: 800, marginBottom: 7 }}>ANALYST COVERAGE</div>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 8 }}>
                          <PlanRow label="Coverage" value={`${analystCoverage.analystCount ?? 0} analysts`} color="var(--text)" />
                          <PlanRow label="Consensus" value={analystCoverage.recommendationKey ? String(analystCoverage.recommendationKey).replaceAll('_', ' ').toUpperCase() : 'N/A'} color="var(--watch-text)" />
                          <PlanRow label="Mean target" value={analystCoverage.targetMean == null ? 'N/A' : `₹${fixed(Number(analystCoverage.targetMean) || 0)}`} color="var(--buy-text)" />
                          <PlanRow label="Upside" value={analystCoverage.upsidePct == null ? 'N/A' : `${analystCoverage.upsidePct >= 0 ? '+' : ''}${analystCoverage.upsidePct}%`} color={analystCoverage.upsidePct >= 0 ? 'var(--buy-text)' : 'var(--sell-text)'} />
                        </div>
                      </div>
                    )}

                    {technicalTarget != null && analystTarget != null && targetGapPct != null && (
                      <div style={{ border: '1px solid color-mix(in srgb, var(--watch-text) 25%, transparent)', borderRadius: 10, padding: 11, background: 'color-mix(in srgb, var(--watch-text) 6%, transparent)' }}>
                        <div style={{ fontSize: 10, color: 'var(--watch-text)', fontWeight: 800, marginBottom: 7 }}>TARGET CONTEXT</div>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 8, marginBottom: 8 }}>
                          <PlanRow label="Technical view" value={`₹${fixed(Number(technicalTarget) || 0)}`} color="var(--buy-text)" />
                          <PlanRow label="Analyst view" value={`₹${fixed(Number(analystTarget) || 0)}`} color="var(--buy-text)" />
                          <PlanRow label="Gap" value={`${targetGapPct}%`} color={targetGapPct >= 20 ? 'var(--sell-text)' : 'var(--watch-text)'} />
                        </div>
                        <div style={{ fontSize: 10.5, color: 'var(--watch-text)', lineHeight: 1.55 }}>
                          Technical targets reflect chart momentum and price-structure continuation levels. Analyst targets reflect 12-month fundamental consensus and can lag recent price moves, especially after strong breakouts or earnings resets.
                        </div>
                        {((analystCoverage?.analystCount ?? 0) < 3 || (analystCoverage?.upsidePct ?? 0) <= -20) && (
                          <div style={{ fontSize: 10, color: 'var(--sell-text)', marginTop: 7 }}>
                            Review analyst-target freshness before treating the mean target as fair value. A deeply negative upside or thin analyst coverage can indicate stale consensus.
                          </div>
                        )}
                      </div>
                    )}

                    {availableFundamentalChecks.map(check => (
                      <div key={check.id} style={{ border: '1px solid var(--border)', borderRadius: 9, padding: 10, background: 'var(--surface-soft)' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                          <strong style={{ fontSize: 11, color: 'var(--text)' }}>{check.label}</strong>
                          <span style={{
                            fontSize: 9,
                            textTransform: 'uppercase',
                            color: check.verdict === 'positive' || check.verdict === 'bullish'
                              ? 'var(--buy-text)'
                              : check.verdict === 'negative' || check.verdict === 'caution'
                                ? 'var(--sell-text)'
                                : 'var(--muted)',
                          }}>{check.verdict}</span>
                        </div>
                        <div style={{ fontSize: 10, color: 'var(--muted)', marginTop: 4 }}>{check.note}</div>
                      </div>
                    ))}
                    {!availableFundamentalChecks.length && (
                      <div className="data-state">Measured fundamentals are unavailable for this instrument from the configured sources.</div>
                    )}
                  </div>
                ) : <div className="data-state">Fundamentals unavailable.</div>}
              </SectionAnchor>

              <SectionAnchor title={tabLabel.peers} sectionRef={(node) => { sectionRefs.current.peers = node; }}>
                {data && data.peers?.length
                  ? <PeerTable
                      peers={data.peers}
                      holding={hasActivePosition ? (holdingRow || { symbol, ltp: marketSnapshotPrice }) : { symbol, ltp: marketSnapshotPrice }}
                      isOwned={hasActivePosition}
                    />
                  : <div className="data-state">No measured sector peers are available for this instrument.</div>}
              </SectionAnchor>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
