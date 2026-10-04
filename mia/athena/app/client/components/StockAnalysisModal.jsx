'use client';
import { backendFetch } from '@/lib/api-client';

import dynamic from 'next/dynamic';
import { useEffect, useRef, useState } from 'react';
import { RSIPanel, MACDPanel, VolumePanel } from '@/components/holdings/IndicatorChart';
import StrategyPanel from '@/components/holdings/StrategyPanel';
import PeerTable from '@/components/holdings/PeerTable';
import StockDecisionPanel from '@/components/StockDecisionPanel';

const CandleChart = dynamic(() => import('@/components/holdings/CandleChart'), { ssr: false });

// ── composite rating engine ────────────────────────────────────────────────
function computeCompositeRating(data, holdingRow) {
  const { summary = {}, strategies = [] } = data;

  const rsi    = summary.currentRsi;
  const macdH  = summary.currentMacdHist;
  const st     = summary.supertrend;
  const lc     = summary.lastClose;
  const ema200 = summary.ema200;
  const ema50  = summary.ema50;

  let score = 0;
  const factors = [];
  const votes = { BUY: 0, SELL: 0, HOLD: 0 };

  // ── strategy contributions ─────────────────────────────────────────────
  for (const strat of strategies) {
    const sigs = strat.signals || [];
    const bt   = strat.backtest || {};
    const winRate = (bt.winRate || 50) / 100;

    if (!sigs.length) { votes.HOLD++; continue; }

    const lastSig = sigs[sigs.length - 1];
    const sigDate = new Date(lastSig.date);
    const daysAgo = Math.max(0, Math.floor((Date.now() - sigDate.getTime()) / 86_400_000));
    const recencyW = daysAgo <= 30 ? 1.0 : daysAgo <= 90 ? 0.6 : daysAgo <= 180 ? 0.35 : 0.15;
    const wrW      = 0.5 + winRate;
    const weight   = recencyW * wrW;

    if (lastSig.signal === 'BUY') {
      score += weight;
      votes.BUY++;
      factors.push({ label: strat.name, dir: 'BUY', note: `last signal ${daysAgo}d ago · ${bt.winRate ?? 0}% win rate` });
    } else if (lastSig.signal === 'SELL') {
      score -= weight;
      votes.SELL++;
      factors.push({ label: strat.name, dir: 'SELL', note: `last signal ${daysAgo}d ago · ${bt.winRate ?? 0}% win rate` });
    } else {
      votes.HOLD++;
    }
  }

  // ── indicator contributions ─────────────────────────────────────────────
  if (rsi != null) {
    if (rsi < 35)      { score += 0.6; factors.push({ label: 'RSI', dir: 'BUY',  note: `${rsi.toFixed(1)} — oversold zone` }); }
    else if (rsi > 65) { score -= 0.6; factors.push({ label: 'RSI', dir: 'SELL', note: `${rsi.toFixed(1)} — overbought zone` }); }
    else               { factors.push({ label: 'RSI', dir: 'NEUTRAL', note: `${rsi.toFixed(1)} — neutral` }); }
  }
  if (macdH != null) {
    if (macdH > 0)  { score += 0.4; factors.push({ label: 'MACD', dir: 'BUY',  note: `histogram +${macdH.toFixed(2)} (positive)` }); }
    else            { score -= 0.4; factors.push({ label: 'MACD', dir: 'SELL', note: `histogram ${macdH.toFixed(2)} (negative)` }); }
  }
  if (st === 'bullish') { score += 0.7; factors.push({ label: 'Supertrend', dir: 'BUY',  note: 'trend bullish' }); }
  else if (st === 'bearish') { score -= 0.7; factors.push({ label: 'Supertrend', dir: 'SELL', note: 'trend bearish' }); }

  if (ema200 && lc) {
    if (lc > ema200) { score += 0.4; factors.push({ label: 'EMA 200', dir: 'BUY',  note: `price ₹${lc?.toFixed(2)} above EMA200 ₹${ema200?.toFixed(2)}` }); }
    else             { score -= 0.4; factors.push({ label: 'EMA 200', dir: 'SELL', note: `price ₹${lc?.toFixed(2)} below EMA200 ₹${ema200?.toFixed(2)}` }); }
  }
  if (ema50 && lc) {
    if (lc > ema50) { score += 0.3; factors.push({ label: 'EMA 50', dir: 'BUY',  note: `price above EMA50 ₹${ema50?.toFixed(2)}` }); }
    else            { score -= 0.3; factors.push({ label: 'EMA 50', dir: 'SELL', note: `price below EMA50 ₹${ema50?.toFixed(2)}` }); }
  }

  // ── final rating ───────────────────────────────────────────────────────
  let rating, ratingColor, ratingBg;
  if      (score >= 3.5)  { rating = 'STRONG BUY';  ratingColor = '#26a69a'; ratingBg = 'rgba(38,166,154,0.18)'; }
  else if (score >= 1.5)  { rating = 'BUY';         ratingColor = '#54d18a'; ratingBg = 'rgba(84,209,138,0.15)'; }
  else if (score >= -1.5) { rating = 'HOLD';        ratingColor = '#ffd700'; ratingBg = 'rgba(255,215,0,0.13)'; }
  else if (score >= -3.5) { rating = 'SELL';        ratingColor = '#ff9500'; ratingBg = 'rgba(255,149,0,0.15)'; }
  else                    { rating = 'STRONG SELL'; ratingColor = '#ef5350'; ratingBg = 'rgba(239,83,80,0.15)'; }

  // ── confidence ────────────────────────────────────────────────────────
  const totalVotes = votes.BUY + votes.SELL + votes.HOLD;
  const dominantVotes = Math.max(votes.BUY, votes.SELL, votes.HOLD);
  const agreement = totalVotes > 0 ? dominantVotes / totalVotes : 0;
  let confidence = 40 + agreement * 38 + Math.min(14, Math.abs(score) * 2.8);
  confidence = Math.min(93, Math.max(35, Math.round(confidence)));

  // ── holding P&L ───────────────────────────────────────────────────────
  let holdingPnl = null;
  if (holdingRow?.avgCost && lc) {
    const qty  = holdingRow.qty || 0;
    const pct  = ((lc - holdingRow.avgCost) / holdingRow.avgCost) * 100;
    const abs  = (lc - holdingRow.avgCost) * qty;
    holdingPnl = { pct: pct.toFixed(2), abs: abs.toFixed(0), entry: holdingRow.avgCost, current: lc, qty };
  }

  return { rating, ratingColor, ratingBg, score: Number(score).toFixed(2), confidence, votes, factors, holdingPnl };
}

// ── small helpers ──────────────────────────────────────────────────────────
function fmt(v, d = 2) { return Number(v || 0).toFixed(d); }

function StatRow({ label, value, color }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid rgba(35,59,51,0.4)' }}>
      <span style={{ fontSize: 12, color: '#9ab5a7' }}>{label}</span>
      <span style={{ fontSize: 12, fontWeight: 600, color: color || '#d2e9da', fontFamily: "'IBM Plex Mono',monospace" }}>{value}</span>
    </div>
  );
}

function FactorRow({ factor }) {
  const dirColor = factor.dir === 'BUY' ? '#54d18a' : factor.dir === 'SELL' ? '#ef5350' : '#9ab5a7';
  const dirBg    = factor.dir === 'BUY' ? 'rgba(84,209,138,0.1)' : factor.dir === 'SELL' ? 'rgba(239,83,80,0.1)' : 'rgba(154,181,167,0.08)';
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 0', borderBottom: '1px solid rgba(35,59,51,0.35)' }}>
      <span style={{ minWidth: 70, fontSize: 10, fontWeight: 700, padding: '2px 7px', borderRadius: 999, background: dirBg, color: dirColor, fontFamily: "'IBM Plex Mono',monospace", textAlign: 'center' }}>
        {factor.dir}
      </span>
      <span style={{ fontSize: 12, fontWeight: 600, color: '#d2e9da', minWidth: 120 }}>{factor.label}</span>
      <span style={{ fontSize: 11, color: '#9ab5a7', flex: 1 }}>{factor.note}</span>
    </div>
  );
}

function ConfidenceMeter({ value, color }) {
  return (
    <div style={{ marginTop: 4 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: '#9ab5a7', marginBottom: 4 }}>
        <span>Analysis Confidence</span>
        <span style={{ color, fontWeight: 700 }}>{value}%</span>
      </div>
      <div style={{ height: 6, background: 'rgba(255,255,255,0.08)', borderRadius: 4 }}>
        <div style={{ width: `${value}%`, height: '100%', borderRadius: 4, background: `linear-gradient(90deg, ${color}99, ${color})`, transition: 'width 0.6s ease' }} />
      </div>
    </div>
  );
}

function reliabilityFromTrades(totalTrades) {
  const trades = Number(totalTrades || 0);
  if (trades >= 30) return { label: 'HIGH', color: '#26a69a' };
  if (trades >= 10) return { label: 'MEDIUM', color: '#fbbf24' };
  return { label: 'LOW', color: '#ef5350' };
}

// ── Position Intelligence — portfolio-manager decision card ─────────────────
const SCORE_LABELS = {
  overall: 'Overall', technical: 'Technical', momentum: 'Momentum',
  fundamental: 'Fundamental', valuation: 'Valuation', sector: 'Sector',
  market: 'Market', risk: 'Technical risk',
};

function scoreColor(v) {
  if (v == null) return '#6b8f82';
  if (v >= 70) return '#26a69a';
  if (v >= 55) return '#54d18a';
  if (v >= 45) return '#ffd700';
  if (v >= 30) return '#f0a020';
  return '#ef5350';
}

function ScoreDial({ label, value }) {
  const color = scoreColor(value);
  const display = value == null ? 'N/A' : Math.round(value);
  return (
    <div style={{ textAlign: 'center', padding: '10px 8px', background: 'rgba(0,0,0,0.22)', borderRadius: 10, border: `1px solid ${color}33` }}>
      <div style={{ fontSize: 20, fontWeight: 800, color, fontFamily: "'IBM Plex Mono',monospace" }}>{display}</div>
      <div style={{ fontSize: 9, color: '#9ab5a7', marginTop: 2 }}>{label}</div>
    </div>
  );
}

function ScenarioBar({ scenarios }) {
  const seg = [
    ['Bull', scenarios.bullish, '#26a69a'],
    ['Base', scenarios.neutral, '#ffd700'],
    ['Bear', scenarios.bearish, '#ef5350'],
  ];
  return (
    <div>
      <div style={{ display: 'flex', height: 10, borderRadius: 6, overflow: 'hidden', border: '1px solid rgba(0,0,0,0.3)' }}>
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
  bullish: { c: '#54d18a', bg: 'rgba(84,209,138,0.12)', t: 'BULLISH' },
  positive: { c: '#54d18a', bg: 'rgba(84,209,138,0.12)', t: 'POSITIVE' },
  bearish: { c: '#ef5350', bg: 'rgba(239,83,80,0.12)', t: 'BEARISH' },
  negative: { c: '#ef5350', bg: 'rgba(239,83,80,0.12)', t: 'NEGATIVE' },
  caution: { c: '#f0a020', bg: 'rgba(240,160,32,0.12)', t: 'CAUTION' },
  neutral: { c: '#9ab5a7', bg: 'rgba(154,181,167,0.1)', t: 'NEUTRAL' },
  na: { c: '#6b8f82', bg: 'rgba(107,143,130,0.08)', t: 'N/A' },
};

function PositionIntelligenceCard({ pi }) {
  const [showChecks, setShowChecks] = useState(false);
  const color = pi.recommendationColor || '#ffd700';
  const pos = pi.position;
  const hs = pi.healthScores || {};
  const hasActivePosition = pi.hasActivePosition === true;
  const decisionHeading = hasActivePosition ? 'POSITION INTELLIGENCE' : 'TRADE DECISION';
  const planHeading = hasActivePosition ? 'TRADE PLAN' : 'ENTRY PLAN';
  const zoneLabel = hasActivePosition ? 'Add more at' : 'Ideal pullback zone';

  const money = (n) => `₹${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;

  return (
    <div style={{ marginBottom: 18, border: `1px solid ${color}55`, borderRadius: 14, background: 'linear-gradient(180deg, rgba(255,255,255,0.02), rgba(0,0,0,0.15))', overflow: 'hidden' }}>
      {/* Header band */}
      <div style={{ padding: '14px 18px', background: `${color}18`, borderBottom: `1px solid ${color}33`, display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
        <div>
          <div style={{ fontSize: 10, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", letterSpacing: '0.08em' }}>{decisionHeading}</div>
          <div style={{ fontSize: 28, fontWeight: 900, color, letterSpacing: '0.01em', lineHeight: 1.15 }}>{pi.recommendationLabel}</div>
          <div style={{ fontSize: 12, color: '#c8ded2' }}>{pi.suggestedAction}</div>
        </div>
        <div style={{ marginLeft: 'auto', textAlign: 'right', minWidth: 150 }}>
          <div style={{ fontSize: 10, color: '#9ab5a7' }}>Checks scored</div>
          <div style={{ fontSize: 26, fontWeight: 800, color }}>{pi.checksGraded}/{pi.checksTotal}</div>
          <div style={{ fontSize: 10, color: '#6b8f82' }}>Confidence is shown once in the header</div>
        </div>
      </div>

      <div style={{ padding: '16px 18px', display: 'grid', gap: 16 }}>
        {/* Position snapshot */}
        {pos && (
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {[
              ['Your Avg', money(pos.avgPrice)],
              ['Current', money(pos.ltp)],
              ['P&L', pos.pnlPct == null ? '—' : `${pos.pnlPct >= 0 ? '+' : ''}${pos.pnlPct}%`, pos.pnlPct >= 0 ? '#26a69a' : '#ef5350'],
              ['Position Size', money(pos.holdingValue)],
              ['Weight', pos.portfolioWeightPct == null ? '—' : `${pos.portfolioWeightPct}%`, pos.portfolioWeightPct > 35 ? '#f0a020' : '#d2e9da'],
            ].map(([l, v, c]) => (
              <div key={l} style={{ flex: '1 1 90px', textAlign: 'center', padding: '8px 10px', background: 'rgba(0,0,0,0.2)', borderRadius: 8, border: '1px solid var(--border)' }}>
                <div style={{ fontSize: 10, color: '#9ab5a7' }}>{l}</div>
                <div style={{ fontSize: 15, fontWeight: 700, color: c || '#d2e9da', fontFamily: "'IBM Plex Mono',monospace" }}>{v}</div>
              </div>
            ))}
          </div>
        )}
        {!hasActivePosition && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 10 }}>
            <div style={{ padding: '10px 12px', background: 'rgba(0,0,0,0.2)', borderRadius: 8, border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: '#9ab5a7' }}>Position status</div>
              <div style={{ fontSize: 15, fontWeight: 700, color: '#7dd3fc', fontFamily: "'IBM Plex Mono',monospace" }}>NOT HELD</div>
            </div>
            <div style={{ padding: '10px 12px', background: 'rgba(0,0,0,0.2)', borderRadius: 8, border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: '#9ab5a7' }}>Decision scope</div>
              <div style={{ fontSize: 13, fontWeight: 700, color: '#d2e9da' }}>Fresh entry / watchlist setup</div>
            </div>
          </div>
        )}

        {/* Reasons + trade plan */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 16 }}>
          <div>
            <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>REASONING</div>
            <ul style={{ margin: 0, paddingLeft: 16, display: 'grid', gap: 5 }}>
              {(pi.reasons || []).map((r, i) => (
                <li key={i} style={{ fontSize: 12.5, color: '#d2e9da', lineHeight: 1.45 }}>{r}</li>
              ))}
            </ul>
          </div>
          <div>
            <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>{planHeading}</div>
            <div style={{ display: 'grid', gap: 6 }}>
              {pi.addMoreZone && (
                <PlanRow label={zoneLabel} value={`₹${pi.addMoreZone.low} – ₹${pi.addMoreZone.high}`} color="#54d18a" />
              )}
              {pi.exitLevel != null && (
                <PlanRow label={hasActivePosition ? 'Exit if below' : 'Invalidate below'} value={`₹${pi.exitLevel}`} color="#ef5350" />
              )}
              {pi.targets && pi.targets.length > 0 && (
                <PlanRow label={hasActivePosition ? 'Targets' : 'Technical targets'} value={pi.targets.map(t => `₹${t}`).join('  →  ')} color="#26a69a" />
              )}
              {pi.riskReward != null && (
                <PlanRow label="Risk / Reward" value={`1 : ${pi.riskReward}`} color={pi.riskReward >= 2 ? '#26a69a' : '#ffd700'} />
              )}
            </div>
          </div>
        </div>

        {/* Scenarios */}
        <div>
          <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>1-YEAR SCENARIO PROBABILITIES</div>
          <ScenarioBar scenarios={pi.scenarios || { bullish: 33, neutral: 34, bearish: 33 }} />
        </div>

        {/* Health scores */}
        <div>
          <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>POSITION HEALTH SCORES</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(76px, 1fr))', gap: 8 }}>
            <ScoreDial label={SCORE_LABELS.overall} value={hs.overall} />
            <ScoreDial label={SCORE_LABELS.technical} value={hs.technical} />
            <ScoreDial label={SCORE_LABELS.momentum} value={hs.momentum} />
            <ScoreDial label={SCORE_LABELS.fundamental} value={hs.fundamental} />
            <ScoreDial label={SCORE_LABELS.valuation} value={hs.valuation} />
            <ScoreDial label={SCORE_LABELS.risk} value={hs.risk} />
            <ScoreDial label={SCORE_LABELS.sector} value={hs.sector} />
            <ScoreDial label={SCORE_LABELS.market} value={hs.market} />
          </div>
        </div>

        {pi.confidenceModel?.components?.length > 0 && (
          <div style={{ border: '1px solid rgba(125,211,252,0.28)', borderRadius: 10, padding: '10px 12px', background: 'rgba(125,211,252,0.06)' }}>
            <div style={{ fontSize: 10, color: '#7dd3fc', fontWeight: 800, marginBottom: 6 }}>RECOMMENDATION CONFIDENCE MODEL</div>
            <div style={{ fontSize: 10, color: '#9ab5a7', marginBottom: 7 }}>
              Weighted model · readiness multiplier {pi.confidenceModel.readinessMultiplier}
            </div>
            <div style={{ display: 'grid', gap: 4 }}>
              {pi.confidenceModel.components.map((component) => (
                <div key={component.name} style={{ display: 'grid', gridTemplateColumns: '1fr 58px 58px', gap: 8, fontSize: 10 }}>
                  <span style={{ color: '#c8ded2' }}>{component.name}</span>
                  <span style={{ color: '#9ab5a7', textAlign: 'right' }}>{component.weight}%</span>
                  <span style={{ color: '#d8ecff', textAlign: 'right' }}>{component.score == null ? 'N/A' : Math.round(component.score)}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Averaging + partial exit */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 }}>
          {pi.averaging && (
            <div style={{ padding: '10px 14px', borderRadius: 10, background: 'rgba(0,0,0,0.2)', border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: '#9ab5a7', marginBottom: 4 }}>{hasActivePosition ? 'AVERAGING DECISION' : 'ENTRY DISCIPLINE'}</div>
              <div style={{ fontSize: 14, fontWeight: 800, color: pi.averaging.verdict === 'yes' ? '#26a69a' : pi.averaging.verdict === 'no' ? '#ef5350' : '#ffd700' }}>
                {hasActivePosition
                  ? (pi.averaging.verdict === 'yes' ? 'AVERAGE — YES' : pi.averaging.verdict === 'no' ? 'DO NOT AVERAGE' : 'WAIT')
                  : (pi.averaging.verdict === 'yes' ? 'ENTRY FAVOURABLE' : pi.averaging.verdict === 'no' ? 'AVOID ENTRY' : 'WAIT FOR PULLBACK')}
              </div>
              <div style={{ fontSize: 11.5, color: '#c8ded2', marginTop: 3 }}>{pi.averaging.note}</div>
            </div>
          )}
          {hasActivePosition && pi.partialExit && (
            <div style={{ padding: '10px 14px', borderRadius: 10, background: 'rgba(0,0,0,0.2)', border: '1px solid var(--border)' }}>
              <div style={{ fontSize: 10, color: '#9ab5a7', marginBottom: 4 }}>PARTIAL EXIT</div>
              <div style={{ fontSize: 14, fontWeight: 800, color: pi.partialExit.bookPct > 0 ? '#4aa3df' : '#26a69a' }}>
                {pi.partialExit.bookPct > 0 ? `BOOK ${pi.partialExit.bookPct}% · RIDE ${pi.partialExit.ridePct}%` : 'RIDE FULL POSITION'}
              </div>
              <div style={{ fontSize: 11.5, color: '#c8ded2', marginTop: 3 }}>{pi.partialExit.note}</div>
            </div>
          )}
        </div>

        {/* Checks toggle */}
        <div>
          <button onClick={() => setShowChecks(s => !s)} style={{
            background: 'rgba(255,255,255,0.05)', border: '1px solid var(--border)', color: '#9ab5a7',
            borderRadius: 8, padding: '7px 12px', cursor: 'pointer', fontSize: 12, fontWeight: 600,
          }}>
            {showChecks ? '▾ Hide' : '▸ Show'} all {pi.checksTotal} institutional checks
          </button>
          {showChecks && (
            <div style={{ marginTop: 10, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 6 }}>
              {(pi.checks || []).map((c) => {
                const st = CHECK_VERDICT_STYLE[c.verdict] || CHECK_VERDICT_STYLE.na;
                return (
                  <div key={c.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 8px', borderRadius: 7, background: 'rgba(0,0,0,0.18)', border: '1px solid var(--border)', opacity: c.verdict === 'na' ? 0.55 : 1 }}>
                    <span style={{ minWidth: 58, fontSize: 8.5, fontWeight: 700, padding: '2px 5px', borderRadius: 999, background: st.bg, color: st.c, textAlign: 'center', fontFamily: "'IBM Plex Mono',monospace" }}>{st.t}</span>
                    <span style={{ fontSize: 11.5, fontWeight: 600, color: '#d2e9da', minWidth: 96 }}>{c.label}</span>
                    <span style={{ fontSize: 10.5, color: '#9ab5a7', flex: 1 }}>{c.note}</span>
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
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '6px 10px', background: 'rgba(0,0,0,0.2)', borderRadius: 7, border: '1px solid var(--border)' }}>
      <span style={{ fontSize: 11.5, color: '#9ab5a7' }}>{label}</span>
      <span style={{ fontSize: 12.5, fontWeight: 700, color: color || '#d2e9da', fontFamily: "'IBM Plex Mono',monospace" }}>{value}</span>
    </div>
  );
}

function SectionAnchor({ title, children, sectionRef }) {
  return (
    <section ref={sectionRef} style={{ display: 'grid', gap: 12, scrollMarginTop: 12 }}>
      <div style={{ fontSize: 10, color: '#6b8f82', fontFamily: "'IBM Plex Mono',monospace", letterSpacing: '0.08em' }}>{title}</div>
      {children}
    </section>
  );
}


// ── main modal ─────────────────────────────────────────────────────────────
export default function StockAnalysisModal({
  symbol: initialSymbol,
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
      .then(r => r.json())
      .then(d => {
        if (d?.error || d?.noData) { setError(d.error || d.detail || 'No candle data available for this symbol.'); }
        else { setData(d); setActiveStrat(d.strategies?.[0]); }
      })
      .catch(() => setError('Failed to fetch analysis. Make sure the AI server is running.'))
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

  const rating = data ? computeCompositeRating(data, holdingRow) : null;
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
  const headerLabel = pi?.recommendationLabel || rating?.rating || null;
  const headerConfidence = pi?.confidence ?? rating?.confidence ?? null;
  const headerColor = pi?.recommendationColor || rating?.ratingColor || '#54d18a';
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
        background: 'rgba(0,0,0,0.82)',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        padding: 16,
      }}
    >
      <div style={{
        width: '100%', maxWidth: 1100, maxHeight: '92vh',
        background: '#0d1a16',
        border: `1px solid ${headerColor}55`,
        borderRadius: 16, display: 'flex', flexDirection: 'column',
        overflow: 'hidden',
        boxShadow: `0 0 60px ${headerColor}22, 0 4px 40px rgba(0,0,0,0.6)`,
      }}>

        {/* ── sticky header ─────────────────────────────────────────────── */}
        <div style={{
          padding: '14px 20px', borderBottom: '1px solid rgba(35,59,51,0.7)',
          background: '#0b1512', flexShrink: 0,
          display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap',
        }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <span style={{ fontSize: 20, fontWeight: 800, color: '#d2e9da', fontFamily: "'IBM Plex Mono',monospace", letterSpacing: '0.04em' }}>
                {companyName || symbol}
              </span>
              {headerLabel && (
                <span style={{
                  padding: '4px 14px', borderRadius: 999, fontSize: 13, fontWeight: 800,
                  background: `${headerColor}22`, color: headerColor,
                  border: `1px solid ${headerColor}55`,
                  fontFamily: "'IBM Plex Mono',monospace",
                }}>
                  {headerLabel}
                </span>
              )}
              {headerConfidence != null && (
                <span style={{ fontSize: 11, color: '#9ab5a7' }}>
                  {pi ? (hasActivePosition ? 'Position Intelligence' : 'Trade decision') : `Score: ${rating.score}`} · Confidence: <strong style={{ color: headerColor }}>{headerConfidence}%</strong>
                </span>
              )}
            </div>
            {marketSnapshotPrice > 0 && (
              <div style={{ marginTop: 4, fontSize: 12, color: '#9ab5a7' }}>
                Market snapshot ₹{fmt(marketSnapshotPrice)}
                {showsDistinctAnalysisClose ? ` · Analysis close ₹${fmt(summary.lastClose)}` : ''}
                {' · '}52W {fmt(summary.low52w)} – {fmt(summary.high52w)} · Drawdown {summary.drawdownFromHighPct}%
              </div>
            )}
            {companyName && companyName !== symbol && (
              <div style={{ marginTop: 2, fontSize: 11, color: '#6b8f82', fontFamily: "'IBM Plex Mono',monospace" }}>
                {symbol}{exchange ? ` · ${exchange}` : ''}
              </div>
            )}
            {alert?.message && (
              <div style={{ marginTop: 4, fontSize: 11, color: '#9ab5a7' }}>{alert.message}</div>
            )}
          </div>

          {holdingRow && rating?.holdingPnl && (
            <div style={{ textAlign: 'right', minWidth: 120 }}>
              <div style={{ fontSize: 10, color: '#9ab5a7', marginBottom: 2, fontFamily: "'IBM Plex Mono',monospace" }}>YOUR HOLDING P&L</div>
              <div style={{ fontSize: 16, fontWeight: 800, color: Number(rating.holdingPnl.abs) >= 0 ? '#26a69a' : '#ef5350' }}>
                {Number(rating.holdingPnl.abs) >= 0 ? '+' : ''}₹{Math.abs(Number(rating.holdingPnl.abs)).toLocaleString('en-IN')}
              </div>
              <div style={{ fontSize: 11, color: Number(rating.holdingPnl.pct) >= 0 ? '#54d18a' : '#ef5350' }}>
                {Number(rating.holdingPnl.pct) >= 0 ? '+' : ''}{rating.holdingPnl.pct}% since ₹{fmt(holdingRow.avgCost)}
              </div>
            </div>
          )}

          <button onClick={onClose} style={{
            background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.12)',
            color: '#9ab5a7', borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 18,
            flexShrink: 0,
          }}>✕</button>

          <button onClick={handleRefreshAnalysis} style={{
            background: 'rgba(56,126,209,0.14)', border: '1px solid rgba(56,126,209,0.35)',
            color: '#98c8f5', borderRadius: 8, padding: '6px 12px', cursor: 'pointer', fontSize: 12,
            fontWeight: 700, flexShrink: 0,
          }}>Refresh scan</button>
        </div>

        {/* ── tabs ──────────────────────────────────────────────────────── */}
        <div style={{
          display: 'flex', gap: 4, padding: '10px 20px 0',
          borderBottom: '1px solid rgba(35,59,51,0.5)', background: '#0b1512', flexShrink: 0,
        }}>
          {TABS.map(t => (
            <button key={t} onClick={() => scrollToSection(t)} style={{
              padding: '7px 16px', borderRadius: '8px 8px 0 0', border: 'none',
              cursor: 'pointer', fontSize: 12, fontWeight: 600,
              background: tab === t ? '#0d1a16' : 'transparent',
              color: tab === t ? headerColor : '#9ab5a7',
              borderBottom: tab === t ? `2px solid ${headerColor}` : '2px solid transparent',
            }}>{tabLabel[t]}</button>
          ))}
        </div>

        {/* ── body ─────────────────────────────────────────────────────── */}
        <div ref={bodyRef} onScroll={handleBodyScroll} style={{ flex: 1, overflowY: 'auto', padding: '18px 20px' }}>

          {loading && (
            <div style={{ textAlign: 'center', color: '#9ab5a7', padding: '60px 0', fontSize: 14 }}>
              ⟳ Loading analysis for {symbol}…
            </div>
          )}

          {/* ── Error banner (non-blocking — each tab still renders below) ── */}
          {!loading && error && (
            <div style={{ padding: '12px 14px', marginBottom: 16, borderRadius: 8, background: 'rgba(239,83,80,0.08)', border: '1px solid rgba(239,83,80,0.3)', fontSize: 12 }}>
              <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, marginBottom: 10 }}>
                <span style={{ color: '#ef9f9f', fontSize: 16, lineHeight: 1 }}>⚠</span>
                <div>
                  <div style={{ color: '#ef9f9f', marginBottom: 3 }}>{error}</div>
                  <div style={{ color: '#9ab5a7' }}>
                    Could not find candle data for <strong style={{ color: '#d2e9da' }}>{symbol}</strong>.
                    If this is a wrong or partial symbol, enter the correct NSE ticker below and retry.
                  </div>
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <input
                  value={overrideInput}
                  onChange={e => setOverrideInput(e.target.value.toUpperCase())}
                  onKeyDown={e => e.key === 'Enter' && handleRetryWithOverride()}
                  placeholder="NSE symbol, e.g. COCHINSHIP"
                  style={{
                    flex: 1, padding: '7px 10px', borderRadius: 6, fontSize: 12, fontFamily: "'IBM Plex Mono',monospace",
                    background: 'rgba(255,255,255,0.07)', border: '1px solid rgba(239,83,80,0.4)',
                    color: '#d2e9da', outline: 'none', letterSpacing: '0.04em',
                  }}
                />
                <button
                  onClick={handleRetryWithOverride}
                  disabled={!overrideInput.trim()}
                  style={{
                    padding: '7px 14px', borderRadius: 6, fontSize: 12, fontWeight: 600, cursor: 'pointer',
                    background: overrideInput.trim() ? 'rgba(84,209,138,0.15)' : 'rgba(255,255,255,0.05)',
                    color: overrideInput.trim() ? '#54d18a' : '#6b8f82',
                    border: `1px solid ${overrideInput.trim() ? 'rgba(84,209,138,0.35)' : 'rgba(255,255,255,0.1)'}`,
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
                      <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>YOUR POSITION</div>
                      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                        {[
                          ['Qty', holdingRow.qty],
                          ['Avg Cost', `₹${fmt(holdingRow.avgCost)}`],
                          ['LTP', `₹${fmt(holdingRow.ltp)}`],
                          ['Invested', `₹${Number(holdingRow.invested || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`],
                          ['P&L', `${(holdingRow.pnl >= 0 ? '+' : '')}₹${fmt(holdingRow.pnl)}`],
                          ['Return', `${holdingRow.netChg >= 0 ? '+' : ''}${fmt(holdingRow.netChg)}%`],
                          ['Day', `${holdingRow.dayChg >= 0 ? '+' : ''}${fmt(holdingRow.dayChg)}%`],
                        ].map(([l, v]) => (
                          <div key={l} style={{ textAlign: 'center', padding: '8px 14px', background: 'rgba(255,255,255,0.03)', borderRadius: 8, border: '1px solid var(--border)' }}>
                            <div style={{ fontSize: 10, color: '#9ab5a7' }}>{l}</div>
                            <div style={{ fontSize: 14, fontWeight: 700, color: '#d2e9da', fontFamily: "'IBM Plex Mono',monospace" }}>{v}</div>
                          </div>
                        ))}
                      </div>
                      <div style={{ marginTop: 12, fontSize: 12, color: '#6b8f82' }}>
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
                        <div style={{ padding: '14px 16px', borderRadius: 12, background: 'rgba(0,0,0,0.18)', border: '1px solid rgba(154,181,167,0.2)' }}>
                          <div style={{ fontSize: 10, color: '#6b8f82', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8, letterSpacing: '0.06em' }}>TECHNICAL SIGNAL INPUTS</div>
                          <div style={{ fontSize: 11, color: '#9ab5a7', marginBottom: 10 }}>
                            Raw vote across 6 strategies + 5 indicators — score <strong style={{ color: '#d2e9da' }}>{rating.score}</strong>
                          </div>
                          <div style={{ display: 'flex', gap: 8 }}>
                            {[['BUY', '#54d18a'], ['HOLD', '#ffd700'], ['SELL', '#ef5350']].map(([v, c]) => (
                              <div key={v} style={{ flex: 1, textAlign: 'center', padding: '6px 4px', borderRadius: 7, background: 'rgba(0,0,0,0.2)', border: `1px solid ${c}22` }}>
                                <div style={{ fontSize: 10, color: '#9ab5a7' }}>{v}</div>
                                <div style={{ fontSize: 16, fontWeight: 700, color: c }}>{rating.votes[v]}</div>
                                <div style={{ fontSize: 9, color: '#6b8f82' }}>votes</div>
                              </div>
                            ))}
                          </div>
                          <div style={{ marginTop: 10, fontSize: 10, color: '#6b8f82', lineHeight: 1.5 }}>
                            ↑ These raw technical votes are one input to {hasActivePosition ? 'Position Intelligence' : 'the trade decision'} above. The context-aware decision takes precedence.
                          </div>
                        </div>
                      ) : (
                        // No PI — show as the primary recommendation
                        <div style={{ padding: '16px 18px', borderRadius: 12, background: rating.ratingBg, border: `1px solid ${rating.ratingColor}44` }}>
                          <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>COMPOSITE SIGNAL RATING</div>
                          <div style={{ fontSize: 36, fontWeight: 900, color: rating.ratingColor, letterSpacing: '0.02em', marginBottom: 4 }}>
                            {rating.rating}
                          </div>
                          <div style={{ fontSize: 12, color: '#9ab5a7', marginBottom: 12 }}>
                            Weighted score across 6 strategies + 5 indicators = <strong style={{ color: rating.ratingColor }}>{rating.score}</strong>
                          </div>
                          <ConfidenceMeter value={rating.confidence} color={rating.ratingColor} />
                          <div style={{ display: 'flex', gap: 10, marginTop: 12 }}>
                            {[['BUY', '#54d18a'], ['HOLD', '#ffd700'], ['SELL', '#ef5350']].map(([v, c]) => (
                              <div key={v} style={{ flex: 1, textAlign: 'center', padding: '6px', borderRadius: 7, background: 'rgba(0,0,0,0.2)' }}>
                                <div style={{ fontSize: 11, color: '#9ab5a7' }}>{v}</div>
                                <div style={{ fontSize: 18, fontWeight: 800, color: c }}>{rating.votes[v]}</div>
                                <div style={{ fontSize: 9, color: '#6b8f82' }}>signals</div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Key stats */}
                      <div style={{ padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                        <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>KEY STATS</div>
                        <StatRow label="Market snapshot" value={`₹${fmt(marketSnapshotPrice || summary.lastClose)}`} />
                        {showsDistinctAnalysisClose && (
                          <StatRow label="Analysis close" value={`₹${fmt(summary.lastClose)}`} color="#9ab5a7" />
                        )}
                        <StatRow label="52W High"      value={`₹${fmt(summary.high52w)}`} color="#26a69a" />
                        <StatRow label="52W Low"       value={`₹${fmt(summary.low52w)}`}  color="#ef5350" />
                        <StatRow label="Drawdown (52W)" value={`${summary.drawdownFromHighPct}%`} color={summary.drawdownFromHighPct < -15 ? '#ef5350' : '#ffd700'} />
                        <StatRow label="RSI 14 (Daily)" value={`${fmt(summary.rsiContexts?.daily?.value ?? summary.currentRsi, 1)} — ${summary.rsiLabel}`} color={summary.rsiLabel === 'oversold' ? '#26a69a' : summary.rsiLabel === 'overbought' ? '#ef5350' : '#ffd700'} />
                        <StatRow label="RSI 14 (Weekly)" value={summary.rsiContexts?.weekly?.value == null ? 'N/A' : fmt(summary.rsiContexts?.weekly?.value, 1)} color={summary.rsiContexts?.weekly?.value == null ? '#6b8f82' : (summary.rsiContexts?.weekly?.value > 70 ? '#ef5350' : summary.rsiContexts?.weekly?.value < 30 ? '#26a69a' : '#ffd700')} />
                        <StatRow label="Supertrend"    value={summary.supertrend} color={summary.supertrend === 'bullish' ? '#26a69a' : '#ef5350'} />
                        <StatRow label="ATR (14)"      value={`₹${fmt(summary.atr)}`} />
                        <StatRow label="Avg Vol (20d)" value={Number(summary.avgVolume20d || 0).toLocaleString('en-IN')} />
                        <StatRow label="EMA 50"        value={`₹${fmt(summary.ema50)}`} color={summary.lastClose >= summary.ema50 ? '#26a69a' : '#ef5350'} />
                        <StatRow label="EMA 200"       value={`₹${fmt(summary.ema200)}`} color={summary.lastClose >= summary.ema200 ? '#26a69a' : '#ef5350'} />
                      </div>

                      {/* Holding P&L card */}
                      {holdingRow && (
                        <div style={{ padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>YOUR POSITION</div>
                          <StatRow label="Qty held"    value={`${holdingRow.qty} shares`} />
                          <StatRow label="Avg cost"    value={`₹${fmt(holdingRow.avgCost)}`} />
                          <StatRow label="Current LTP" value={`₹${fmt(holdingRow.ltp)}`} />
                          <StatRow label="Invested"    value={`₹${Number(holdingRow.invested).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`} />
                          <StatRow label="Current val" value={`₹${Number(holdingRow.curVal).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`} />
                          <StatRow label="Unrealised P&L"
                            value={`${holdingRow.pnl >= 0 ? '+' : ''}₹${Number(holdingRow.pnl).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`}
                            color={holdingRow.pnl >= 0 ? '#26a69a' : '#ef5350'} />
                          <StatRow label="Net return"  value={`${holdingRow.netChg >= 0 ? '+' : ''}${fmt(holdingRow.netChg)}%`} color={holdingRow.netChg >= 0 ? '#26a69a' : '#ef5350'} />
                          <StatRow label="Day change"  value={`${holdingRow.dayChg >= 0 ? '+' : ''}${fmt(holdingRow.dayChg)}%`} color={holdingRow.dayChg >= 0 ? '#26a69a' : '#ef5350'} />
                        </div>
                      )}

                      {/* Factor breakdown */}
                      <div style={{ gridColumn: '1 / -1', padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                        <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>
                          {pi
                            ? 'SIGNAL BREAKDOWN — technical factors analyzed'
                            : `SIGNAL BREAKDOWN — what drove the ${rating.rating} rating`}
                        </div>
                        {rating.factors.map((f, i) => <FactorRow key={i} factor={f} />)}
                      </div>

                      {/* S/R levels */}
                      {srLevels.length > 0 && (
                        <div style={{ gridColumn: '1 / -1', padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>
                            SUPPORT &amp; RESISTANCE LEVELS (nearest 8)
                          </div>
                          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                            {[...srLevels]
                              .map(l => ({ ...l, dist: Math.abs(l.price - summary.lastClose) }))
                              .sort((a, b) => a.dist - b.dist)
                              .slice(0, 8)
                              .map((l, i) => {
                                const isAbove = l.price > summary.lastClose;
                                const color = l.type === 'resistance' ? '#ef5350' : '#26a69a';
                                return (
                                  <div key={i} style={{ padding: '6px 12px', borderRadius: 8, background: `${color}14`, border: `1px solid ${color}33` }}>
                                    <div style={{ fontSize: 9, color, fontFamily: "'IBM Plex Mono',monospace", fontWeight: 700 }}>{l.type.toUpperCase()}</div>
                                    <div style={{ fontSize: 13, fontWeight: 700, color: '#d2e9da', fontFamily: "'IBM Plex Mono',monospace" }}>₹{fmt(l.price)}</div>
                                    <div style={{ fontSize: 10, color: '#9ab5a7' }}>{isAbove ? '▲' : '▼'} {(Math.abs(l.price - summary.lastClose) / summary.lastClose * 100).toFixed(1)}%</div>
                                  </div>
                                );
                              })}
                          </div>
                        </div>
                      )}

                      {/* Strategy summary table */}
                      <div style={{ gridColumn: '1 / -1', padding: '16px 18px', borderRadius: 12, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                        <div style={{ fontSize: 11, color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 10 }}>
                          STRATEGY SCORECARD (all 6)
                        </div>
                        <div style={{ overflowX: 'auto' }}>
                          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                            <thead>
                              <tr style={{ borderBottom: '1px solid rgba(35,59,51,0.6)' }}>
                                {['Strategy', 'Last Signal', 'Win Rate', 'Trades', 'Reliability', 'Total Return', 'Profit Factor', 'Expectancy', 'Max DD', 'Sharpe', 'Open P&L'].map(h => (
                                  <th key={h} style={{ padding: '7px 10px', textAlign: 'left', fontSize: 10, color: '#6b8f82', fontFamily: "'IBM Plex Mono',monospace", fontWeight: 700 }}>{h}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {strategies.map(s => {
                                const sigs = s.signals || [];
                                const last = sigs[sigs.length - 1];
                                const bt   = s.backtest || {};
                                const reliability = bt.reliability
                                  ? { label: String(bt.reliability).toUpperCase(), color: bt.reliability === 'HIGH' ? '#26a69a' : bt.reliability === 'MEDIUM' ? '#fbbf24' : '#ef5350' }
                                  : reliabilityFromTrades(bt.totalTrades);
                                const sigCol = last?.signal === 'BUY' ? '#54d18a' : last?.signal === 'SELL' ? '#ef5350' : '#9ab5a7';
                                const wrCol  = bt.winRate >= 55 ? '#26a69a' : bt.winRate >= 45 ? '#ffd700' : '#ef5350';
                                return (
                                  <tr key={s.id} style={{ borderBottom: '1px solid rgba(35,59,51,0.35)' }}>
                                    <td style={{ padding: '8px 10px', color: '#d2e9da', fontWeight: 600 }}>{s.name}</td>
                                    <td style={{ padding: '8px 10px' }}>
                                      {last ? (
                                        <span style={{ color: sigCol, fontWeight: 700, fontFamily: "'IBM Plex Mono',monospace" }}>
                                          {last.signal} <span style={{ color: '#6b8f82', fontWeight: 400 }}>₹{fmt(last.price)}</span>
                                        </span>
                                      ) : <span style={{ color: '#6b8f82' }}>—</span>}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: wrCol, fontFamily: "'IBM Plex Mono',monospace" }}>{bt.winRate ?? 0}%</td>
                                    <td style={{ padding: '8px 10px', color: '#9ab5a7', fontFamily: "'IBM Plex Mono',monospace" }}>{bt.totalTrades ?? 0}</td>
                                    <td style={{ padding: '8px 10px', color: reliability.color, fontFamily: "'IBM Plex Mono',monospace", fontWeight: 700 }}>
                                      {reliability.label}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: bt.totalReturnPct >= 0 ? '#26a69a' : '#ef5350', fontFamily: "'IBM Plex Mono',monospace', fontWeight: 600" }}>
                                      {bt.totalReturnPct >= 0 ? '+' : ''}{bt.totalReturnPct ?? 0}%
                                    </td>
                                    <td style={{ padding: '8px 10px', color: (bt.profitFactor ?? 0) >= 1 ? '#26a69a' : '#ef5350', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.profitFactor != null ? bt.profitFactor : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: (bt.expectancyPct ?? 0) >= 0 ? '#26a69a' : '#ef5350', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.expectancyPct != null ? `${bt.expectancyPct >= 0 ? '+' : ''}${bt.expectancyPct}%` : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: '#ef5350', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.maxDrawdownPct != null ? `-${Math.abs(bt.maxDrawdownPct).toFixed(2)}%` : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: (bt.sharpe ?? 0) >= 1 ? '#26a69a' : (bt.sharpe ?? 0) >= 0 ? '#fbbf24' : '#ef5350', fontFamily: "'IBM Plex Mono',monospace" }}>
                                      {bt.sharpe != null ? bt.sharpe : '—'}
                                    </td>
                                    <td style={{ padding: '8px 10px', color: bt.openTradePnlPct >= 0 ? '#26a69a' : bt.openTradePnlPct == null ? '#6b8f82' : '#ef5350', fontFamily: "'IBM Plex Mono',monospace" }}>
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
                    <div style={{ marginTop: 10, fontSize: 11, color: '#6b8f82' }}>
                      Buy/Sell markers shown from EMA Crossover strategy. Toggle indicators using the buttons above the chart.
                    </div>
                  </div>
                ) : (
                  <div style={{ textAlign: 'center', padding: '60px 20px', color: '#9ab5a7' }}>
                    <div style={{ fontSize: 32, marginBottom: 12 }}>📈</div>
                    <div style={{ fontSize: 14, marginBottom: 6 }}>Price chart unavailable</div>
                    <div style={{ fontSize: 12 }}>Candle data could not be loaded for <strong style={{ color: '#d2e9da' }}>{symbol}</strong>.</div>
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
                        { label: 'RSI 14 (Daily)', value: fmt(summary.rsiContexts?.daily?.value ?? summary.currentRsi, 1), note: `${summary.rsiLabel} · ${summary.rsiContexts?.daily?.source || 'daily candles'}`, noteColor: summary.rsiLabel === 'oversold' ? '#26a69a' : summary.rsiLabel === 'overbought' ? '#ef5350' : '#ffd700' },
                        { label: 'RSI 14 (Weekly)', value: summary.rsiContexts?.weekly?.value == null ? 'N/A' : fmt(summary.rsiContexts?.weekly?.value, 1), note: summary.rsiContexts?.weekly?.source || 'weekly aggregation unavailable', noteColor: summary.rsiContexts?.weekly?.value == null ? '#6b8f82' : '#7dd3fc' },
                        { label: 'MACD Histogram', value: fmt(summary.currentMacdHist), note: summary.currentMacdHist >= 0 ? 'positive (bullish)' : 'negative (bearish)', noteColor: summary.currentMacdHist >= 0 ? '#26a69a' : '#ef5350' },
                        { label: 'Supertrend', value: summary.supertrend, note: 'ATR-based trend', noteColor: summary.supertrend === 'bullish' ? '#26a69a' : '#ef5350' },
                        { label: 'ATR (14)', value: `₹${fmt(summary.atr)}`, note: 'average true range (volatility)', noteColor: '#9ab5a7' },
                      ].map(item => (
                        <div key={item.label} style={{ padding: '12px 14px', borderRadius: 10, background: 'var(--surface)', border: '1px solid var(--border)' }}>
                          <div style={{ fontSize: 11, color: '#6b8f82', marginBottom: 4 }}>{item.label}</div>
                          <div style={{ fontSize: 20, fontWeight: 700, color: '#d2e9da', fontFamily: "'IBM Plex Mono',monospace" }}>{item.value}</div>
                          <div style={{ fontSize: 11, color: item.noteColor, marginTop: 2 }}>{item.note}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : (
                  <div style={{ textAlign: 'center', padding: '60px 20px', color: '#9ab5a7' }}>
                    <div style={{ fontSize: 32, marginBottom: 12 }}>📉</div>
                    <div style={{ fontSize: 14, marginBottom: 6 }}>Indicators unavailable</div>
                    <div style={{ fontSize: 12 }}>Candle data could not be loaded for <strong style={{ color: '#d2e9da' }}>{symbol}</strong>.</div>
                  </div>
                )}
              </SectionAnchor>

              <SectionAnchor title={tabLabel.strategies} sectionRef={(node) => { sectionRefs.current.strategies = node; }}>
                {data ? (
                  <StrategyPanel
                    strategies={strategies}
                    activeSignals={activeStrat?.signals}
                    onStrategyChange={setActiveStrat}
                  />
                ) : (
                  <div style={{ textAlign: 'center', padding: '60px 20px', color: '#9ab5a7' }}>
                    <div style={{ fontSize: 32, marginBottom: 12 }}>🧮</div>
                    <div style={{ fontSize: 14, marginBottom: 6 }}>Strategy analysis unavailable</div>
                    <div style={{ fontSize: 12 }}>Candle data could not be loaded for <strong style={{ color: '#d2e9da' }}>{symbol}</strong>.</div>
                  </div>
                )}
              </SectionAnchor>

              <SectionAnchor title={tabLabel.fundamentals} sectionRef={(node) => { sectionRefs.current.fundamentals = node; }}>
                {data ? (
                  <div style={{ display: 'grid', gap: 8 }}>
                    {analystCoverage && (
                      <div style={{ border: '1px solid rgba(125,211,252,0.3)', borderRadius: 10, padding: 11, background: 'rgba(125,211,252,0.06)' }}>
                        <div style={{ fontSize: 10, color: '#7dd3fc', fontWeight: 800, marginBottom: 7 }}>ANALYST COVERAGE</div>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 8 }}>
                          <PlanRow label="Coverage" value={`${analystCoverage.analystCount ?? 0} analysts`} color="#d8ecff" />
                          <PlanRow label="Consensus" value={analystCoverage.recommendationKey ? String(analystCoverage.recommendationKey).replaceAll('_', ' ').toUpperCase() : 'N/A'} color="#fbbf24" />
                          <PlanRow label="Mean target" value={analystCoverage.targetMean == null ? 'N/A' : `₹${fmt(analystCoverage.targetMean)}`} color="#9ff2ba" />
                          <PlanRow label="Upside" value={analystCoverage.upsidePct == null ? 'N/A' : `${analystCoverage.upsidePct >= 0 ? '+' : ''}${analystCoverage.upsidePct}%`} color={analystCoverage.upsidePct >= 0 ? '#9ff2ba' : '#ffb4b4'} />
                        </div>
                      </div>
                    )}

                    {technicalTarget != null && analystTarget != null && targetGapPct != null && (
                      <div style={{ border: '1px solid rgba(251,191,36,0.25)', borderRadius: 10, padding: 11, background: 'rgba(251,191,36,0.06)' }}>
                        <div style={{ fontSize: 10, color: '#fbbf24', fontWeight: 800, marginBottom: 7 }}>TARGET CONTEXT</div>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 8, marginBottom: 8 }}>
                          <PlanRow label="Technical view" value={`₹${fmt(technicalTarget)}`} color="#26a69a" />
                          <PlanRow label="Analyst view" value={`₹${fmt(analystTarget)}`} color="#7dd3fc" />
                          <PlanRow label="Gap" value={`${targetGapPct}%`} color={targetGapPct >= 20 ? '#ef5350' : '#fbbf24'} />
                        </div>
                        <div style={{ fontSize: 10.5, color: '#d9c990', lineHeight: 1.55 }}>
                          Technical targets reflect chart momentum and price-structure continuation levels. Analyst targets reflect 12-month fundamental consensus and can lag recent price moves, especially after strong breakouts or earnings resets.
                        </div>
                        {((analystCoverage?.analystCount ?? 0) < 3 || (analystCoverage?.upsidePct ?? 0) <= -20) && (
                          <div style={{ fontSize: 10, color: '#ffb4b4', marginTop: 7 }}>
                            Review analyst-target freshness before treating the mean target as fair value. A deeply negative upside or thin analyst coverage can indicate stale consensus.
                          </div>
                        )}
                      </div>
                    )}

                    {availableFundamentalChecks.map(check => (
                      <div key={check.id} style={{ border: '1px solid var(--border)', borderRadius: 9, padding: 10, background: '#0c1814' }}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                          <strong style={{ fontSize: 11, color: '#d2e9da' }}>{check.label}</strong>
                          <span style={{
                            fontSize: 9,
                            textTransform: 'uppercase',
                            color: check.verdict === 'positive' || check.verdict === 'bullish'
                              ? '#54d18a'
                              : check.verdict === 'negative' || check.verdict === 'caution'
                                ? '#ef5350'
                                : '#9ab5a7',
                          }}>{check.verdict}</span>
                        </div>
                        <div style={{ fontSize: 10, color: '#9ab5a7', marginTop: 4 }}>{check.note}</div>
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
