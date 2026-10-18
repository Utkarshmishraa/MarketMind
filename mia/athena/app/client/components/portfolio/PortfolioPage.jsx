'use client';

import { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import dynamic from 'next/dynamic';
import PageFrame from '@/components/sections/PageFrame';
import Icon from '@/components/ui/Icon';
import { randomId } from '@/lib/uuid';
import styles from '@/app/portfolio/portfolio.module.css';
import { backendFetch, getPortfolioInsights, getLivePrices, getKiteConnection, getKiteHoldingsResult, getManualHoldings, importManualHoldings, replaceManualHoldings, subscribeLivePricesStream } from '@/lib/api-client';
import {defaultRange, getPersonalTrades} from '@/lib/personal-trades';
import PnlContractFigures from '@/components/personal/PnlContractFigures';
import { brokerHoldingsState } from '@/lib/portfolio-broker';
import { useTrustedAppAccess } from '@/lib/app-access';
import { marketSession } from '@/lib/trading-window';
import { fetchShellContext } from '@/lib/use-shell-status';
import {
  holdingDecisionMissingLayers,
  holdingDecisionReadiness,
} from '@/lib/holding-decision';

const STORE_KEY = 'athena_portfolio_holdings';
const StockAnalysisModal = dynamic(() => import('@/components/StockAnalysisModal'), {
  ssr: false,
});

// ── helpers ─────────────────────────────────────────────────────────────────
function n(v) { return isNaN(Number(v)) ? 0 : Number(v); }
function holdingDecisionTone(recommendation) {
  const key = String(recommendation || '').toUpperCase();
  if (['EXIT', 'ROTATE'].includes(key)) return 'var(--sell-text)';
  if (['ADD_AGGRESSIVE', 'ADD_ON_DIPS'].includes(key)) return 'var(--buy-text)';
  return 'var(--watch-text)';
}
function fmt(v, d = 2) { return n(v).toFixed(d); }
function fmtCur(v) {
  const abs = Math.abs(n(v));
  if (abs >= 1e7) return `₹${(n(v) / 1e7).toFixed(2)}Cr`;
  if (abs >= 1e5) return `₹${(n(v) / 1e5).toFixed(2)}L`;
  if (abs >= 1e3) return `₹${(n(v) / 1e3).toFixed(1)}K`;
  return `₹${fmt(v)}`;
}
const HIDDEN = '—';
/** The currency formatter for this browser: fmtCur on this PC, a dash elsewhere (and before mount). */
export function rupeeFormatter(showRupees) {
  return showRupees ? fmtCur : () => HIDDEN;
}
function pnlColor(v) { return n(v) >= 0 ? 'var(--buy-text)' : 'var(--sell-text)'; }
// T-913: live prices stream while the exchange session runs, by the one client session check (lib/trading-window
// marketSession over the schedule + holiday calendar of GET /api/shell/context). It was a weekday clock 09:15-15:30, so
// it streamed on holidays and stopped before the closing auction ended. An unknown session (schedule unreadable) keeps
// reading: a read-only GET, and prices never freeze silently.
export function isIndiaMarketOpen(config, now = Date.now()) {
  return marketSession(config, now).state !== 'closed';
}

// ── CSV / XLSX parsing ───────────────────────────────────────────────────────

// Robust cell-to-number: handles ₹, $, commas, parentheses, % suffix
function parseCell(v) {
  if (v === null || v === undefined || v === '') return 0;
  if (typeof v === 'number') return isNaN(v) ? 0 : v;
  const s = String(v).trim()
    .replace(/[₹$€£\s]/g, '')        // strip currency symbols & whitespace
    .replace(/,/g, '')                 // strip thousand-separators
    .replace(/\(([^)]+)\)/, '-$1')    // (1,234.56) → -1234.56  (bracket negatives)
    .replace(/%$/, '');               // strip trailing %
  const x = parseFloat(s);
  return isNaN(x) ? 0 : x;
}

// Column alias table — maps every known broker column header to a canonical field
const COL_ALIASES = {
  instrument: [
    'instrument', 'tradingsymbol', 'trading symbol', 'trading_symbol',
    'symbol', 'ticker', 'stock', 'scrip', 'scrip name', 'scripname',
    'stock name', 'stockname', 'company', 'company name', 'companyname',
    'name', 'instrument name', 'share', 'security', 'scrip code',
  ],
  qty: [
    'qty', 'qty.', 'quantity', 'shares', 'no. of shares', 'no of shares',
    'units', 'balance', 'free balance', 'free qty', 'available qty',
  ],
  avgCost: [
    'avg. cost', 'avg cost', 'avg_cost', 'average cost', 'average price',
    'avg. price', 'avg price', 'average_price', 'buy price', 'purchase price',
    'cost price',
  ],
  ltp: [
    'ltp', 'last price', 'cmp', 'current price', 'market price',
    'close price', 'last_price', 'nse ltp',
  ],
  invested: [
    'invested', 'investment', 'cost value', 'cost', 'total cost',
    'purchase value', 'invested value', 'buy value', 'cost amount',
  ],
  curVal: [
    'cur. val', 'cur val', 'current value', 'market value', 'present value',
    'current_value', 'closing value', 'close value', 'mkt value',
    'current market value', 'portfolio value', 'ltp value',
  ],
  pnl: [
    'p&l', 'pnl', 'profit/loss', 'gain/loss', 'unrealised p&l',
    'unrealized p&l', 'profit & loss', 'total p&l', 'unrealised gain',
    'unrealised profit', 'net p&l',
  ],
  netChg: [
    'net chg.', 'net chg', 'net change', 'return %', 'returns %', 'gain %',
    'total returns (%)', 'total return %', '% return', 'total p&l %',
    '% unrealised p&l', 'unrealised p&l %', '% p&l', '% change',
    'unrealised gain %', '% profit/loss',
  ],
  dayChg: [
    'day chg.', 'day chg', 'day change', '1d %', 'today %',
    'day change %', 'day_change_percentage',
  ],
  isin:  ['isin', 'isin no', 'isin number', 'isin no.', 'isin code'],
  assetType: ['type', 'asset type', 'instrument type', 'category', 'fund type', 'scheme type'],
};

// How many points each matched column contributes (instrument MUST be present)
const COL_WEIGHT = {
  instrument: 10, qty: 8, avgCost: 8, ltp: 5, curVal: 5,
  invested: 4, pnl: 4, netChg: 3, dayChg: 2, isin: 1, assetType: 1,
};

function resolveHeader(header) {
  const h = header.toLowerCase().trim();
  for (const [key, aliases] of Object.entries(COL_ALIASES)) {
    if (aliases.some(a => h === a)) return key;         // exact match wins
    if (aliases.some(a => h.startsWith(a + ' '))) return key; // prefix match with word boundary
    if (aliases.some(a => h === a.replace(/[. ]/g, ''))) return key; // normalised (no dots/spaces)
  }
  return null;
}

// Known broker-report metadata labels — rows matching these are skipped as data
const META_ROW = /^(unique client|client code|holdings statement|holdings for|summary|invested value|closing value|unrealised|unrealized|subtotal|sub-total|grand total|as on|statement of|portfolio report|date:|note:|disclaimer|account |tel:|email:|address:)/i;

function parseCSV(text) {
  const lines = text.replace(/\r/g, '').split('\n').filter(l => l.trim());
  if (lines.length < 2) throw new Error('CSV must have at least a header row and one data row.');

  const raw = lines.map(l =>
    l.split(',').map(c => c.trim().replace(/^"(.*)"$/, '$1').trim())
  );

  const headers = raw[0].map(resolveHeader);
  const colIdx = {};
  headers.forEach((key, i) => { if (key) colIdx[key] = i; });

  if (!('instrument' in colIdx)) {
    const detected = raw[0].join(', ');
    throw new Error(`No stock symbol column found in CSV. Detected headers: "${detected}". Expected one of: Instrument, Symbol, Tradingsymbol, Stock, Company Name, etc.`);
  }

  const rows = [];
  for (let i = 1; i < raw.length; i++) {
    const row = raw[i];
    const sym = row[colIdx.instrument]?.trim();
    if (!sym || META_ROW.test(sym) || /^total/i.test(sym)) continue;

    const qty     = parseCell(row[colIdx.qty]);
    const avgCost = parseCell(row[colIdx.avgCost]);
    const ltp     = parseCell(row[colIdx.ltp]);
    const invested = 'invested' in colIdx ? parseCell(row[colIdx.invested]) : qty * avgCost;
    const curVal   = 'curVal'   in colIdx ? parseCell(row[colIdx.curVal])   : qty * ltp;
    const pnl      = 'pnl'      in colIdx ? parseCell(row[colIdx.pnl])      : curVal - invested;
    const netChg   = 'netChg'   in colIdx ? parseCell(row[colIdx.netChg])   : invested > 0 ? (pnl / invested) * 100 : 0;
    const dayChg   = 'dayChg'   in colIdx ? parseCell(row[colIdx.dayChg])   : 0;

    rows.push({ id: randomId(), instrument: sym.toUpperCase(), qty, avgCost, ltp, invested, curVal, pnl, netChg, dayChg });
  }
  if (!rows.length) throw new Error('No valid data rows found in CSV.');
  return rows;
}

// ── XLSX parsing — handles Zerodha, Groww, Upstox, Paytm, Smallcase ─────────
export async function parseXLSX(arrayBuffer) {
  const XLSX = (await import('xlsx')).default || (await import('xlsx'));

  // raw:true → numeric cells stay as JS numbers (not formatted strings)
  const wb = XLSX.read(arrayBuffer, { type: 'array', cellDates: false, cellText: false });

  // Try each sheet; pick the one with the highest-scoring header row
  let bestSheet = null;
  let bestScore = 0;
  let bestHeaderIdx = -1;
  let bestColIdx = {};

  for (const sheetName of wb.SheetNames) {
    const ws = wb.Sheets[sheetName];
    const allRows = XLSX.utils.sheet_to_json(ws, { header: 1, defval: null, raw: true });

    for (let i = 0; i < Math.min(allRows.length, 40); i++) {
      const row = allRows[i];
      if (!row) continue;

      const tempIdx = {};
      let score = 0;
      row.forEach((cell, j) => {
        if (cell === null || cell === undefined) return;
        const key = resolveHeader(String(cell));
        if (key && !(key in tempIdx)) {
          tempIdx[key] = j;
          score += COL_WEIGHT[key] || 1;
        }
      });

      // Valid header MUST have instrument + at least one numeric column (qty or avgCost or curVal)
      const hasNumeric = ('qty' in tempIdx) || ('avgCost' in tempIdx) || ('curVal' in tempIdx) || ('pnl' in tempIdx);
      if ('instrument' in tempIdx && hasNumeric && score > bestScore) {
        bestScore = score;
        bestHeaderIdx = i;
        bestColIdx = tempIdx;
        bestSheet = allRows;
      }
    }
  }

  if (!bestSheet || bestHeaderIdx === -1) {
    const firstSheet = wb.Sheets[wb.SheetNames[0]];
    const sample = (XLSX.utils.sheet_to_json(firstSheet, { header: 1, defval: null, raw: true })[0] || [])
      .filter(Boolean).slice(0, 8).join(', ');
    throw new Error(
      `No holdings data table found in Excel. First row sample: "${sample || '(empty)'}". ` +
      `Expected column headers like: Stock Name / Symbol, Qty, Avg Cost, Closing Value, P&L.`
    );
  }

  const allRows = bestSheet;
  const colIdx = bestColIdx;
  const rows = [];
  const skippedMF = [];

  for (let i = bestHeaderIdx + 1; i < allRows.length; i++) {
    const row = allRows[i];
    if (!row) continue;

    const rawSym = String(row[colIdx.instrument] ?? '').trim();
    if (!rawSym) continue;
    if (META_ROW.test(rawSym)) continue;
    if (/^total|^grand total|^sub.?total/i.test(rawSym)) continue;

    // ── MF detection ──────────────────────────────────────────────────────
    const isin     = 'isin'      in colIdx ? String(row[colIdx.isin]      ?? '').trim().toUpperCase() : '';
    const assetTyp = 'assetType' in colIdx ? String(row[colIdx.assetType] ?? '').trim().toLowerCase() : '';

    if (isin.startsWith('INF')) { skippedMF.push(rawSym); continue; }  // regular MF (not ETF)
    if (/mutual fund|^mf$|direct plan|regular plan/i.test(assetTyp)) { skippedMF.push(rawSym); continue; }

    // ── Parse numbers (handles ₹, commas, parentheses) ───────────────────
    const qty        = parseCell(row[colIdx.qty]);
    const rawAvgCost = parseCell(row[colIdx.avgCost]);
    const rawLTP     = parseCell(row[colIdx.ltp]);
    const rawCurV    = 'curVal'   in colIdx ? parseCell(row[colIdx.curVal])   : 0;
    const rawPnl     = 'pnl'      in colIdx ? parseCell(row[colIdx.pnl])      : null;
    const rawInv     = 'invested' in colIdx ? parseCell(row[colIdx.invested]) : null;

    // Derive totals — prefer explicit columns; fall back to algebra
    const curVal   = rawCurV  || qty * rawLTP;
    const pnl      = rawPnl   ?? (curVal - (rawInv != null ? rawInv : qty * rawAvgCost));
    const invested = rawInv   ?? ((curVal - pnl) || qty * rawAvgCost);
    const ltp      = rawLTP   || (qty > 0 ? curVal / qty : 0);
    // avgCost: use explicit column first, then derive from invested ÷ qty
    const avgCost  = rawAvgCost || (qty > 0 && invested > 0 ? invested / qty : 0);
    const netChg   = 'netChg'  in colIdx ? parseCell(row[colIdx.netChg]) : invested > 0 ? (pnl / invested) * 100 : 0;
    const dayChg   = 'dayChg'  in colIdx ? parseCell(row[colIdx.dayChg]) : 0;

    // ── Skip if this looks like a stray metadata row (all zeros + non-symbol name) ──
    if (qty === 0 && avgCost === 0 && curVal === 0 && pnl === 0 && rawSym.includes(' ') && rawSym.length > 30) continue;

    // ── Normalise symbol ──────────────────────────────────────────────────
    // Company names from broker statements (e.g. "HINDUSTAN AERONAUTICS LTD")
    // are stored as-is; the backend's yfinance search resolves them at analysis time.
    const instrument = extractBestSymbol(rawSym);

    rows.push({ id: randomId(), instrument, name: rawSym !== instrument ? rawSym : undefined, isin: isin || undefined, qty, avgCost, ltp, invested, curVal, pnl, netChg, dayChg });
  }

  if (!rows.length) throw new Error('No valid holdings found in the Excel file. Check that the file contains a holdings table with Qty and Cost columns.');
  return { rows, skippedMF };
}

// Extract the best NSE symbol guess from a broker company name
// Common legal/generic suffixes that are NEVER valid NSE symbols on their own
const LEGAL_SUFFIXES = new Set([
  'LIMITED', 'LTD', 'CORPORATION', 'CORP', 'INCORPORATED', 'INC',
  'PRIVATE', 'PVT', 'PUBLIC', 'CO', 'COMPANY', 'ENTERPRISES', 'ENTERPRISE',
  'INDUSTRIES', 'INDUSTRY', 'SERVICES', 'SERVICE', 'SOLUTIONS', 'SOLUTION',
  'TECHNOLOGIES', 'TECHNOLOGY', 'TECH', 'SYSTEMS', 'SYSTEM',
  'HOLDINGS', 'HOLDING', 'GROUP', 'VENTURES', 'VENTURE',
  'INTERNATIONAL', 'INDIA', 'GLOBAL', 'NATIONAL', 'FINANCE', 'FINANCIAL',
  'ETF', 'FUND', 'GR', 'COL', 'IND', 'PLC', 'NV', 'SA',
]);

function extractBestSymbol(rawName) {
  // Already looks like an NSE symbol (uppercase, no spaces, ≤20 chars)
  if (!/\s/.test(rawName) && rawName.length <= 20 && /^[A-Z0-9&.-]+$/.test(rawName)) return rawName;

  // ETF scheme pattern "NIPPONAMC - NETFSILVER" or "TATAAML-TATAGOLD" → part after last dash
  const dashPart = rawName.match(/[-–]\s*([A-Z][A-Z0-9]{2,19})\s*$/);
  if (dashPart && !LEGAL_SUFFIXES.has(dashPart[1])) return dashPart[1];

  // Strip trailing legal suffixes; if the result is a single clean token use it
  const stripped = rawName
    .replace(/\bLIMITED\.?\b/gi, '').replace(/\bLTD\.?\b/gi, '')
    .replace(/\bCORPORATION\.?\b/gi, '').replace(/\bCORP\.?\b/gi, '')
    .replace(/\bINCORPORATED\.?\b/gi, '').replace(/\bINC\.?\b/gi, '')
    .replace(/\bPRIVATE\.?\b/gi, '').replace(/\bPVT\.?\b/gi, '')
    .replace(/\bCOMPANY\.?\b/gi, '').replace(/\bCO\.?\b/gi, '')
    .replace(/\bINDUSTRIES\.?\b/gi, '').replace(/\bINDUSTRY\.?\b/gi, '')
    .replace(/\bTECHNOLOGIES\.?\b/gi, '').replace(/\bTECHNOLOGY\.?\b/gi, '')
    .replace(/\bSOLUTIONS\.?\b/gi, '').replace(/\bSERVICES\.?\b/gi, '')
    .replace(/\bHOLDINGS\.?\b/gi, '').replace(/\bHOLDING\.?\b/gi, '')
    .trim().replace(/\s+/g, ' ');

  // Single token after stripping → likely a real symbol (e.g. "ETERNAL" from "ETERNAL LIMITED")
  if (stripped && !/\s/.test(stripped) && stripped.length <= 20) return stripped.toUpperCase();

  // Multi-word company name — keep as-is; backend resolves via yfinance search
  return rawName.toUpperCase();
}

// ── summary stats ────────────────────────────────────────────────────────────
function computeSummary(rows) {
  const totalInvested = rows.reduce((s, r) => s + r.invested, 0);
  const totalCurVal   = rows.reduce((s, r) => s + r.curVal,   0);
  const totalPnl      = totalCurVal - totalInvested;
  const totalPnlPct   = totalInvested > 0 ? (totalPnl / totalInvested) * 100 : 0;
  const dayGain       = rows.reduce((s, r) => s + (r.dayChg / 100) * r.curVal, 0);
  const winners       = rows.filter(r => r.pnl >= 0).length;
  const losers        = rows.length - winners;
  return { totalInvested, totalCurVal, totalPnl, totalPnlPct, dayGain, winners, losers };
}

// ── components ───────────────────────────────────────────────────────────────
function SummaryCard({ label, value, sub, tone }) {
  const c = tone === 'green' ? 'var(--buy-text)' : tone === 'red' ? 'var(--sell-text)' : 'var(--buy-text)';
  return (
    <div style={{
      flex: '1 1 160px', padding: '14px 16px', borderRadius: 12,
      background: 'var(--surface)', border: '1px solid var(--border)',
      display: 'flex', flexDirection: 'column', gap: 4,
    }}>
      <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{label}</div>
      <div style={{ fontSize: 18, fontWeight: 700, color: c }}>{value}</div>
      {sub && <div style={{ fontSize: 12, color: 'var(--muted)' }}>{sub}</div>}
    </div>
  );
}

function SignalBadge({ value }) {
  const v = n(value);
  const bg = v >= 0 ? 'var(--buy-bg)' : 'var(--sell-bg)';
  const c  = v >= 0 ? 'var(--buy-text)' : 'var(--sell-text)';
  return (
    <span style={{
      padding: '2px 7px', borderRadius: 999, fontSize: 12, fontWeight: 700,
      background: bg, color: c, fontFamily: "'IBM Plex Mono',monospace", whiteSpace: 'nowrap',
    }}>
      {v >= 0 ? '+' : ''}{fmt(v)}%
    </span>
  );
}

function PortfolioDecisionCard({ decision, onOpen, showRupees = false }) {
  const cur = rupeeFormatter(showRupees);
  if (decision.status !== 'available') {
    return (
      <div style={{ padding: 12, borderRadius: 10, border: '1px solid var(--border)', background: 'var(--surface-soft)' }}>
        <div style={{ fontSize: 13, fontWeight: 800, color: 'var(--text)' }}>{decision.symbol}</div>
        <div style={{ marginTop: 5, fontSize: 12, color: 'var(--sell-text)' }}>{decision.reason || 'Decision unavailable.'}</div>
      </div>
    );
  }

  const tone = holdingDecisionTone(decision.recommendation);
  const readiness = holdingDecisionReadiness(decision);
  const missingLayers = holdingDecisionMissingLayers(decision);
  const health = decision.healthScores?.overall;
  const position = decision.position || {};
  const addZone = decision.addMoreZone;

  return (
    <button
      type="button"
      onClick={onOpen}
      style={{
        padding: 0, borderRadius: 12, border: `1px solid color-mix(in srgb, ${tone} 33.33%, transparent)`, borderLeft: `4px solid ${tone}`,
        background: `color-mix(in srgb, ${tone} 4.71%, transparent)`, color: 'inherit', textAlign: 'left', cursor: onOpen ? 'pointer' : 'default',
        overflow: 'hidden',
      }}
    >
      <div style={{ padding: '12px 13px' }}>
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 10 }}>
          <div>
            <div style={{ fontSize: 14, fontWeight: 800, color: 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{decision.symbol}</div>
            <div style={{ marginTop: 3, fontSize: 12, color: 'var(--muted)' }}>
              {position.pnlPct == null ? 'Position context available' : `${position.pnlPct >= 0 ? '+' : ''}${fmt(position.pnlPct)}% since entry`}
            </div>
          </div>
          <span style={{
            padding: '3px 8px', borderRadius: 999, border: `1px solid color-mix(in srgb, ${tone} 40.00%, transparent)`,
            background: `color-mix(in srgb, ${tone} 10.98%, transparent)`, color: tone, fontSize: 12, fontWeight: 800,
            fontFamily: "'IBM Plex Mono',monospace",
          }}>{decision.recommendationLabel || decision.recommendation}</span>
        </div>

        <div style={{ marginTop: 9, fontSize: 12, color: 'var(--text)', lineHeight: 1.45 }}>{decision.suggestedAction}</div>
        <div style={{ marginTop: 6, fontSize: 12, color: 'var(--muted)', lineHeight: 1.45 }}>
          {(decision.reasons || []).slice(0, 2).join(' · ')}
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6, marginTop: 10 }}>
          {[
            ['Evidence agreement', `${Math.round(n(decision.confidence))}%`],
            ['Readiness', `${readiness}%`],
            ['Health', health == null ? '—' : `${fmt(health, 0)}/100`],
          ].map(([label, value]) => (
            <div key={label} style={{ padding: '6px 7px', borderRadius: 7, background: 'var(--surface-soft)', border: '1px solid var(--surface-soft)' }}>
              <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{label}</div>
              <div style={{ marginTop: 2, fontSize: 12, color: 'var(--text)', fontWeight: 700 }}>{value}</div>
            </div>
          ))}
        </div>

        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 9 }}>
          {showRupees && decision.actionLevel != null && <span style={{ fontSize: 12, color: 'var(--sell-text)' }}>Action near {cur(decision.actionLevel)}</span>}
          {showRupees && addZone && <span style={{ fontSize: 12, color: 'var(--buy-text)' }}>Add zone {cur(addZone.low)}-{cur(addZone.high)}</span>}
          {showRupees && decision.exitLevel != null && <span style={{ fontSize: 12, color: 'var(--watch-text)' }}>Protect below {cur(decision.exitLevel)}</span>}
        </div>

        {Object.entries(decision.evidenceContexts || {}).some(([, context]) => context) && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 5, marginTop: 9 }}>
            {[
              ['Market', decision.evidenceContexts?.market],
              ['Sector', decision.evidenceContexts?.sector],
              ['News', decision.evidenceContexts?.news],
              ['History', decision.evidenceContexts?.historical],
            ].filter(([, context]) => context).map(([label, context]) => (
              <div key={label} title={context.note} style={{ padding: '5px 6px', borderRadius: 6, background: 'var(--surface-soft)', border: '1px solid var(--surface-soft)', minWidth: 0 }}>
                <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{label} · {Math.round(n(context.score))}/100</div>
                <div style={{ marginTop: 2, fontSize: 12, color: 'var(--text)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{context.label}</div>
              </div>
            ))}
          </div>
        )}

        {missingLayers.length > 0 && (
          <div style={{ marginTop: 8, fontSize: 12, color: 'var(--muted)' }}>
            Pending evidence: {missingLayers.slice(0, 4).join(', ')}
          </div>
        )}
      </div>
    </button>
  );
}

// The trusted local and private Tailscale app locations show the same sourced portfolio figures.
export function HoldingsSummary({ summary, showRupees = false }) {
  const dayBase = summary.totalCurVal - summary.dayGain;
  const dayGainPct = dayBase > 0 ? (summary.dayGain / dayBase) * 100 : 0;
  return (
    <div className={styles.metrics}>
      {!showRupees && <p role="note" style={{ flexBasis: '100%', margin: 0, fontSize: 12, color: 'var(--muted)' }}>Rupee figures appear after the trusted app location is confirmed.</p>}
      {showRupees && <SummaryCard label="INVESTED" value={fmtCur(summary.totalInvested)} tone="muted" />}
      {showRupees && <SummaryCard
        label="CURRENT VALUE"
        value={fmtCur(summary.totalCurVal)}
        tone={summary.totalPnl >= 0 ? 'green' : 'red'}
      />}
      <SummaryCard
        label="TOTAL P&L"
        value={showRupees
          ? `${summary.totalPnl >= 0 ? '+' : ''}${fmtCur(summary.totalPnl)}`
          : `${summary.totalPnlPct >= 0 ? '+' : ''}${fmt(summary.totalPnlPct)}%`}
        sub={showRupees ? `${summary.totalPnlPct >= 0 ? '+' : ''}${fmt(summary.totalPnlPct)}% overall` : 'overall'}
        tone={summary.totalPnl >= 0 ? 'green' : 'red'}
      />
      <SummaryCard
        label="DAY GAIN"
        value={showRupees
          ? `${summary.dayGain >= 0 ? '+' : ''}${fmtCur(summary.dayGain)}`
          : `${dayGainPct >= 0 ? '+' : ''}${fmt(dayGainPct)}%`}
        tone={summary.dayGain >= 0 ? 'green' : 'red'}
      />
      <SummaryCard
        label="WINNERS / LOSERS"
        value={`${summary.winners} ↑  ${summary.losers} ↓`}
        tone={summary.winners >= summary.losers ? 'green' : 'red'}
      />
    </div>
  );
}

// D-31: the holdings table. On the LAN the rupee columns (avg cost, LTP, invested, current value, P&L) are left out;
// quantity, net change % and day change % stay.
export function HoldingsTable({ rows: sorted, showRupees = false, sortBy, sortDir, onSort, decisionsBySymbol = new Map(), onAnalyse, onDelete }) {
  const thStyle = (col) => ({
    padding: '9px 10px', textAlign: 'right', fontSize: 12, color: 'var(--muted)',
    fontFamily: "'IBM Plex Mono',monospace", cursor: 'pointer', whiteSpace: 'nowrap',
    background: sortBy === col ? 'color-mix(in srgb, var(--buy-text) 6%, transparent)' : 'transparent',
    userSelect: 'none',
  });
  const thLeft   = (col) => ({ ...thStyle(col), textAlign: 'left' });
  const thCenter  = (col) => ({ ...thStyle(col), textAlign: 'center' });
  const sortArrow = (col) => sortBy === col ? (sortDir === 'asc' ? ' ↑' : ' ↓') : '';
  return (
    <div className={styles.tableWrap} tabIndex={0} role="region" aria-label="Holdings table; scroll to see all columns">
      <table className={styles.holdingsTable}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface)' }}>
            <th onClick={() => onSort('instrument')} style={{ ...thLeft('instrument'), paddingLeft: 14 }}>
              INSTRUMENT{sortArrow('instrument')}
            </th>
            <th onClick={() => onSort('qty')} style={thStyle('qty')}>QTY{sortArrow('qty')}</th>
            {showRupees && <th onClick={() => onSort('avgCost')} style={thStyle('avgCost')}>AVG COST{sortArrow('avgCost')}</th>}
            {showRupees && <th onClick={() => onSort('ltp')} style={thStyle('ltp')}>LTP{sortArrow('ltp')}</th>}
            {showRupees && <th onClick={() => onSort('invested')} style={thStyle('invested')}>INVESTED{sortArrow('invested')}</th>}
            {showRupees && <th onClick={() => onSort('curVal')} style={thStyle('curVal')}>CUR. VAL{sortArrow('curVal')}</th>}
            {showRupees && <th onClick={() => onSort('pnl')} style={thStyle('pnl')}>P&amp;L{sortArrow('pnl')}</th>}
            <th onClick={() => onSort('netChg')} style={thStyle('netChg')}>NET CHG%{sortArrow('netChg')}</th>
            <th onClick={() => onSort('dayChg')} style={thStyle('dayChg')}>DAY CHG%{sortArrow('dayChg')}</th>
            <th style={{ ...thCenter('_'), cursor: 'default' }}>POSITION ACTION</th>
            <th style={{ ...thStyle('_'), cursor: 'default' }}></th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((row, i) => {
            const isLast = i === sorted.length - 1;
            const rowBorder = isLast ? 'none' : '1px solid var(--border)';
            const rowBg = i % 2 === 0 ? 'transparent' : 'var(--surface-soft)';
            const td = {
              padding: '10px 10px', borderBottom: rowBorder, textAlign: 'right',
              background: rowBg, fontFamily: "'IBM Plex Mono',monospace",
            };
            const tdL = { ...td, textAlign: 'left', paddingLeft: 14 };
            return (
              <tr key={row.id} style={{ transition: 'background 0.15s' }}
                onMouseEnter={e => e.currentTarget.style.background = 'color-mix(in srgb, var(--buy-text) 4%, transparent)'}
                onMouseLeave={e => e.currentTarget.style.background = ''}
              >
                <td style={tdL}>
                  <div style={{ fontWeight: 700, color: 'var(--text)', letterSpacing: '0.03em' }}>
                    {row.instrument}
                  </div>
                  {row.name && (
                    <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2, maxWidth: 160, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                      title={row.name}>
                      {row.name}
                    </div>
                  )}
                </td>
                <td style={td}>{fmt(row.qty, 0)}</td>
                {showRupees && <td style={td}>₹{fmt(row.avgCost)}</td>}
                {showRupees && <td style={{ ...td, color: row.ltp >= row.avgCost ? 'var(--buy-text)' : 'var(--sell-text)', fontWeight: 600 }}>
                  ₹{fmt(row.ltp)}
                </td>}
                {showRupees && <td style={td}>{fmtCur(row.invested)}</td>}
                {showRupees && <td style={{ ...td, color: row.curVal >= row.invested ? 'var(--buy-text)' : 'var(--sell-text)' }}>
                  {fmtCur(row.curVal)}
                </td>}
                {showRupees && <td style={{ ...td, color: pnlColor(row.pnl), fontWeight: 700 }}>
                  {row.pnl >= 0 ? '+' : ''}{fmtCur(row.pnl)}
                </td>}
                <td style={{ ...td, paddingRight: 8 }}>
                  <SignalBadge value={row.netChg} />
                </td>
                <td style={{ ...td, paddingRight: 8 }}>
                  <SignalBadge value={row.dayChg} />
                </td>
                <td style={{ ...td, textAlign: 'center', paddingRight: 4 }}>
                  {(() => {
                    const decision = decisionsBySymbol.get(row.instrument);
                    if (!decision || decision.status !== 'available') {
                      return (
                        <span style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", whiteSpace: 'nowrap' }}>
                          NOT ANALYZED
                        </span>
                      );
                    }
                    const health = decision.healthScores?.overall;
                    const readiness = decision.investmentReadiness?.value;
                    return (
                      <div title={(decision.reasons || []).join(' · ')} style={{ lineHeight: 1.35 }}>
                        <div style={{
                          fontSize: 12, fontWeight: 800,
                          color: holdingDecisionTone(decision.recommendation),
                          fontFamily: "'IBM Plex Mono',monospace", whiteSpace: 'nowrap',
                        }}>
                          {decision.recommendationLabel || decision.recommendation}
                        </div>
                        <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", whiteSpace: 'nowrap' }}>
                          {health == null ? 'Health —' : `Health ${Math.round(health)}`} · {readiness == null ? 'Readiness —' : `${Math.round(readiness)}% ready`}
                        </div>
                      </div>
                    );
                  })()}
                </td>
                <td style={{ ...td, paddingRight: 8, textAlign: 'center' }}>
                  <div style={{ display: 'flex', gap: 5, justifyContent: 'center' }}>
                    <button
                      onClick={() => onAnalyse(row)}
                      title={`Open detailed analysis for ${row.instrument}`}
                      aria-label={`Analyze ${row.instrument}`}
                      style={{
                        padding: '3px 9px', borderRadius: 5, cursor: 'pointer', fontSize: 12, fontWeight: 700,
                        background: 'color-mix(in srgb, var(--buy-text) 12%, transparent)', color: 'var(--buy-text)',
                        border: '1px solid color-mix(in srgb, var(--buy-text) 30%, transparent)',
                      }}
                    >⚡ AI</button>
                    <button
                      onClick={() => onDelete(row.id)}
                      title={`Remove ${row.instrument} from this tracker`}
                      aria-label={`Remove ${row.instrument} from this tracker`}
                      style={{
                        background: 'none', border: 'none', cursor: 'pointer',
                        color: 'var(--muted)', fontSize: 13, padding: '1px 4px',
                      }}
                    >✕</button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

const holdingValue = value => value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value)) ? Number(value) : null;
const holdingNumber = value => holdingValue(value) == null ? '—' : fmt(holdingValue(value), 0);
const holdingRupees = value => holdingValue(value) == null ? '—' : `₹${fmt(holdingValue(value))}`;
const holdingQuantity = row => {
  const settled = holdingValue(row.settledQuantity);
  const t1 = holdingValue(row.t1Quantity);
  // The API's quantity is already settled + T1; use its parts when present, otherwise keep the API total.
  return settled !== null ? settled + (t1 ?? 0) : holdingValue(row.quantity);
};

/** Kite's read-only holding snapshot; kept separate from the user's locally imported holdings list. */
export function KiteHoldingsTable({rows = [], showRupees = false}) {
  if (!Array.isArray(rows) || rows.length === 0) return null;
  return (
    <div style={{ margin: '0 0 16px', border: '1px solid var(--border)', borderRadius: 10, overflow: 'hidden' }}>
      <div style={{ padding: '10px 12px', color: 'var(--text)', fontSize: 12, fontWeight: 700, background: 'var(--surface-soft)' }}>
        Kite holdings · from Kite
      </div>
      <div style={{ overflowX: 'auto' }}>
        <table aria-label="Kite holdings from Kite" style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead><tr>
            <th scope="col" style={{ textAlign: 'left', padding: 9 }}>INSTRUMENT</th>
            <th scope="col" style={{ textAlign: 'right', padding: 9 }}>QTY</th>
            {showRupees && <th scope="col" style={{ textAlign: 'right', padding: 9 }}>AVG COST</th>}
            {showRupees && <th scope="col" style={{ textAlign: 'right', padding: 9 }}>LTP</th>}
            {showRupees && <th scope="col" style={{ textAlign: 'right', padding: 9 }}>P&amp;L</th>}
            <th scope="col" style={{ textAlign: 'right', padding: 9 }}>DAY CHG%</th>
          </tr></thead>
          <tbody>{rows.map((row, i) => <tr key={`${row.symbol || row.tradingsymbol || 'holding'}-${i}`}>
            <td style={{ textAlign: 'left', padding: 9 }}>{row.symbol || row.tradingsymbol || 'UNKNOWN'}</td>
            <td style={{ textAlign: 'right', padding: 9 }}>
              {holdingNumber(holdingQuantity(row))}
              {holdingValue(row.t1Quantity) > 0 && <small style={{ display: 'block', color: 'var(--muted)' }}>T1 {holdingNumber(row.t1Quantity)}</small>}
              {holdingValue(row.pledgedQuantity) > 0 && <small style={{ display: 'block', color: 'var(--muted)' }}>pledged {holdingNumber(row.pledgedQuantity)}</small>}
            </td>
            {showRupees && <td style={{ textAlign: 'right', padding: 9 }}>{holdingRupees(row.avgPrice)}</td>}
            {showRupees && <td style={{ textAlign: 'right', padding: 9 }}>{holdingRupees(row.ltp)}</td>}
            {showRupees && <td style={{ textAlign: 'right', padding: 9 }}>{holdingValue(row.pnl) == null ? '—' : `${Number(row.pnl) >= 0 ? '+' : ''}${holdingRupees(row.pnl)}`}</td>}
            <td style={{ textAlign: 'right', padding: 9 }}>{holdingValue(row.dayChangePct) == null ? '—' : `${Number(row.dayChangePct) >= 0 ? '+' : ''}${fmt(row.dayChangePct)}%`}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </div>
  );
}

const ALLOCATION_COLORS = ['var(--buy-text)', 'var(--muted)', 'var(--buy-text)', 'var(--watch-text)', 'var(--sell-text)', 'var(--buy-text)'];
export function KiteHoldingsVisual({rows = [], broker = null, showRupees = false, className = ''}) {
  const valued = rows.map(row => {
    const qty = holdingQuantity(row), ltp = holdingValue(row.ltp);
    return {...row, marketValue: qty !== null && ltp !== null && qty > 0 && ltp > 0 ? qty * ltp : null};
  });
  const allocation = valued.filter(row => row.marketValue !== null);
  const total = allocation.reduce((sum, row) => sum + row.marketValue, 0);
  let cursor = 0;
  const slices = allocation.map((row, i) => {
    const start = cursor, pct = total > 0 ? row.marketValue / total * 100 : 0;
    cursor += pct;
    return {row, pct, color: ALLOCATION_COLORS[i % ALLOCATION_COLORS.length], start, end: cursor};
  });
  const largestPnl = Math.max(0, ...valued.map(row => Math.abs(holdingValue(row.pnl) ?? 0)));
  const gradient = slices.map(x => `${x.color} ${x.start}% ${x.end}%`).join(', ');
  return (
    <aside className={`${styles.kiteVisual} ${className}`} aria-label="Kite holdings overview">
      <div className={styles.kiteVisualHead}><h3>Kite holdings</h3><span>from Kite · read-only</span></div>
      {broker && <div className={styles.kiteBroker} role="status" data-state={broker.state}><b>{broker.title}</b><span>{broker.detail}</span></div>}
      {valued.length ? <>
        <div className={styles.kiteCards} data-testid="kite-holding-tiles">
          {valued.map((row, i) => {
            const pnl = holdingValue(row.pnl), qty = holdingQuantity(row);
            const pnlPct = pnl !== null && qty && holdingValue(row.avgPrice) ? pnl / (qty * holdingValue(row.avgPrice)) * 100 : null;
            const day = holdingValue(row.dayChangePct);
            return <article className={styles.kiteTile} data-testid="kite-holding-tile" key={`${row.symbol || row.tradingsymbol || 'holding'}-${i}`}>
              <b>{row.symbol || row.tradingsymbol || 'UNKNOWN'}</b>
              {showRupees && row.marketValue !== null ? <>
                <strong>{holdingRupees(row.marketValue)}</strong>
                <span>{holdingNumber(qty)} shares</span>
              </> : <strong>{holdingNumber(qty)} shares</strong>}
              {(holdingValue(row.t1Quantity) > 0 || holdingValue(row.pledgedQuantity) > 0) && <span className={styles.kiteQuantityTags}>
                {holdingValue(row.t1Quantity) > 0 && <small>T1 {holdingNumber(row.t1Quantity)}</small>}
                {holdingValue(row.pledgedQuantity) > 0 && <small>pledged {holdingNumber(row.pledgedQuantity)}</small>}
              </span>}
              <span data-dir={day === null ? undefined : day >= 0 ? 'up' : 'down'}>Day {day === null ? '—' : `${day >= 0 ? '+' : ''}${fmt(day)}%`}</span>
              <span className={styles.pnlTrack} aria-label={pnlPct === null ? 'P&L unavailable' : `P&L ${pnlPct >= 0 ? 'up' : 'down'} ${Math.abs(pnlPct).toFixed(2)} percent`}>
                {pnlPct !== null && <i data-dir={pnlPct >= 0 ? 'up' : 'down'} style={{width: `${largestPnl ? Math.max(2, Math.abs(pnl) / largestPnl * 100) : 2}%`}} />}
              </span>
              {showRupees && pnl !== null && <small>{pnl >= 0 ? '+' : ''}{holdingRupees(pnl)}</small>}
            </article>;
          })}
        </div>
        <div className={styles.allocation}>
          {total > 0 ? <div className={styles.donut} role="img" aria-label={`Allocation of ${allocation.length} Kite holdings with reported market values`} style={{background: `conic-gradient(${gradient})`}}><span>{allocation.length}<small>quoted</small></span></div>
            : <div className={styles.donutUnavailable} role="status">Allocation UNAVAILABLE · no quoted market values</div>}
          <div className={styles.allocationLegend}>
            {slices.slice(0, 6).map(x => <div key={x.row.symbol || x.row.tradingsymbol}><i style={{background: x.color}} /><span>{x.row.symbol || x.row.tradingsymbol}</span><b>{x.pct.toFixed(1)}%</b></div>)}
            {rows.length > allocation.length && <small>{rows.length - allocation.length} holding(s) excluded: value unavailable</small>}
          </div>
        </div>
        <p className={styles.kitePositionsNote}>Bought today (CNC) and F&amp;O positions: <a href="/personal-trades">Personal trades (T-391)</a>.</p>
      </> : <p className={styles.kiteUnavailable}>Kite holdings are unavailable or empty. No substitute values are shown.</p>}
    </aside>
  );
}

const EMPTY_ROW = { instrument: '', qty: '', avgCost: '', ltp: '', dayChg: '' };

function AddRowForm({ onAdd }) {
  const [form, setForm] = useState(EMPTY_ROW);
  const [err, setErr] = useState('');

  const handle = (field) => (e) => setForm(f => ({ ...f, [field]: e.target.value }));

  const submit = (e) => {
    e.preventDefault();
    if (!form.instrument.trim()) { setErr('Instrument is required.'); return; }
    if (!form.qty || n(form.qty) <= 0) { setErr('Qty must be > 0.'); return; }
    if (!form.avgCost || n(form.avgCost) <= 0) { setErr('Avg Cost must be > 0.'); return; }
    setErr('');

    const qty     = n(form.qty);
    const avgCost = n(form.avgCost);
    const ltp     = n(form.ltp) || avgCost;
    const invested = qty * avgCost;
    const curVal   = qty * ltp;
    const pnl      = curVal - invested;
    const netChg   = invested > 0 ? (pnl / invested) * 100 : 0;
    const dayChg   = n(form.dayChg);

    onAdd({ id: randomId(), instrument: form.instrument.trim().toUpperCase(), qty, avgCost, ltp, invested, curVal, pnl, netChg, dayChg });
    setForm(EMPTY_ROW);
  };

  const inp = {
    padding: '6px 9px', borderRadius: 7, border: '1px solid var(--border)',
    background: 'var(--surface-soft)', color: 'var(--text)', fontSize: 12, outline: 'none',
    fontFamily: "'IBM Plex Mono',monospace",
  };

  return (
    <form onSubmit={submit} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label htmlFor="holding-instrument" style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>INSTRUMENT *</label>
        <input id="holding-instrument" value={form.instrument} onChange={handle('instrument')} placeholder="e.g. SBIN" style={{ ...inp, width: 120, textTransform: 'uppercase' }} />
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label htmlFor="holding-qty" style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>QTY *</label>
        <input id="holding-qty" type="number" value={form.qty} onChange={handle('qty')} placeholder="0" style={{ ...inp, width: 80 }} min="0" />
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label htmlFor="holding-avgCost" style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>AVG COST *</label>
        <input id="holding-avgCost" type="number" value={form.avgCost} onChange={handle('avgCost')} placeholder="0.00" style={{ ...inp, width: 100 }} min="0" step="0.01" />
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label htmlFor="holding-ltp" style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>LTP</label>
        <input id="holding-ltp" type="number" value={form.ltp} onChange={handle('ltp')} placeholder="0.00" style={{ ...inp, width: 100 }} min="0" step="0.01" />
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label htmlFor="holding-dayChg" style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>DAY CHG %</label>
        <input id="holding-dayChg" type="number" value={form.dayChg} onChange={handle('dayChg')} placeholder="0.00" style={{ ...inp, width: 90 }} step="0.01" />
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        {err && <span style={{ fontSize: 12, color: 'var(--danger)' }}>{err}</span>}
        <button type="submit" style={{
          padding: '7px 16px', borderRadius: 7, border: 'none', cursor: 'pointer',
          background: 'color-mix(in srgb, var(--buy-text) 20%, var(--surface))', color: 'var(--text)', fontWeight: 700, fontSize: 12,
        }}>+ Add</button>
      </div>
    </form>
  );
}

// ── main page ────────────────────────────────────────────────────────────────
export default function PortfolioPage() {
  const [rows, setRows]       = useState([]);
  const [manualStoreReady, setManualStoreReady] = useState(false);
  const [manualStoreMsg, setManualStoreMsg] = useState('');
  const [sortBy, setSortBy]   = useState('pnl');
  const [sortDir, setSortDir] = useState('desc');
  const [filter, setFilter]   = useState('');
  const [viewMode, setViewMode] = useState('all');
  const [csvErr, setCsvErr]   = useState('');
  const [csvWarn, setCsvWarn]  = useState('');  // non-error notice (e.g. MFs skipped)
  const [analysisTarget, setAnalysisTarget] = useState(null); // { symbol, row }
  const [insights, setInsights]             = useState(null);
  const [insightsLoading, setInsightsLoading] = useState(false);
  const [insightsErr, setInsightsErr]         = useState('');
  const [personalTrades, setPersonalTrades] = useState([]);
  const [personalTradesError, setPersonalTradesError] = useState('');
  const [lastUpdated, setLastUpdated] = useState(null);
  const [showAddForm, setShowAddForm] = useState(false);
  const [liveSyncing, setLiveSyncing] = useState(false);
  const [liveSyncMsg, setLiveSyncMsg] = useState('');
  const [liveSyncMsgType, setLiveSyncMsgType] = useState('info'); // 'success' | 'info' | 'warn'
  const [broker, setBroker] = useState(null); // T-256: true Kite state, shown above the table
  const [kiteRows, setKiteRows] = useState([]);
  // null until mounted, then true only on this PC: rupee values stay hidden until the browser is known to be local.
  const showRupees = useTrustedAppAccess();
  const cur = rupeeFormatter(showRupees);
  const fileRef = useRef(null);
  const rowsRef = useRef([]);
  const savedRowsRef = useRef([]);
  const manualLoadPromiseRef = useRef(null);
  const manualSaveQueueRef = useRef(Promise.resolve());
  const manualSaveSequenceRef = useRef(0);
  // T-913: the session schedule + holiday calendar (undefined while loading, null when unreadable)
  const [sessionConfig, setSessionConfig] = useState(undefined);
  const sessionConfigRef = useRef(null);
  useEffect(() => {
    let active = true;
    fetchShellContext().catch(() => null).then(ctx => {
      if (!active) return;
      sessionConfigRef.current = ctx || null;
      setSessionConfig(ctx || null);
    });
    return () => { active = false; };
  }, []);
  const decisionsBySymbol = useMemo(
    () => new Map((insights?.holdingDecisions || []).map(decision => [decision.symbol, decision])),
    [insights],
  );

  useEffect(() => {
    let active = true;
    getPersonalTrades(defaultRange(), backendFetch)
      .then(body => { if (active) { setPersonalTrades(Array.isArray(body?.items) ? body.items : []); setPersonalTradesError(''); } })
      .catch(error => { if (active) setPersonalTradesError(error?.message || 'Tracker trades unavailable'); });
    return () => { active = false; };
  }, []);

  // Migrate the old browser copy only after the server confirms that it has it.
  useEffect(() => {
    let active = true;
    if (!manualLoadPromiseRef.current) {
      manualLoadPromiseRef.current = (async () => {
        let saved = null;
        try { saved = localStorage.getItem(STORE_KEY); } catch { /* browser storage may be unavailable */ }
        let legacyRows = [];
        if (saved !== null) {
          try {
            const parsed = JSON.parse(saved);
            const data = Array.isArray(parsed) ? parsed : Array.isArray(parsed?.rows) ? parsed.rows : [];
            legacyRows = data.map(row => {
              if (!row?.name) return row;
              const better = extractBestSymbol(row.name);
              return better && !/\s/.test(better) && better !== row.instrument ? { ...row, instrument: better } : row;
            });
          } catch { legacyRows = []; }
        }
        try {
          const server = await getManualHoldings();
          const result = saved === null ? server : await importManualHoldings(legacyRows);
          if (saved !== null) localStorage.removeItem(STORE_KEY);
          return { rows: result.rows, error: '' };
        } catch {
          return { rows: legacyRows, error: 'Manual holdings could not be loaded. Your saved browser copy is still available.' };
        }
      })();
    }
    manualLoadPromiseRef.current.then(result => {
      if (!active) return;
      const loadedRows = Array.isArray(result.rows) ? result.rows : [];
      rowsRef.current = loadedRows;
      savedRowsRef.current = loadedRows;
      setRows(loadedRows);
      setManualStoreMsg(result.error);
      setManualStoreReady(!result.error);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([getKiteConnection(), getKiteHoldingsResult()])
      .then(([kite, result]) => {
        if (!active) return;
        setBroker(brokerHoldingsState(kite, result));
        setKiteRows(result?.ok && Array.isArray(result.rows) ? result.rows : []);
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    rowsRef.current = rows;
  }, [rows]);

  const persist = useCallback((updated) => {
    if (!manualStoreReady) {
      setManualStoreMsg('Holdings are still loading. Please try again shortly.');
      return;
    }
    const sequence = ++manualSaveSequenceRef.current;
    rowsRef.current = updated;
    setRows(updated);
    setLastUpdated(new Date());
    setManualStoreMsg('Saving holdings…');
    manualSaveQueueRef.current = manualSaveQueueRef.current.catch(() => {}).then(async () => {
      const saved = await replaceManualHoldings(updated);
      const confirmedRows = Array.isArray(saved.rows) ? saved.rows : updated;
      savedRowsRef.current = confirmedRows;
      if (sequence === manualSaveSequenceRef.current) {
        rowsRef.current = confirmedRows;
        setRows(confirmedRows);
        setManualStoreMsg('');
      }
    }).catch(() => {
      if (sequence === manualSaveSequenceRef.current) {
        rowsRef.current = savedRowsRef.current;
        setRows(savedRowsRef.current);
        setManualStoreMsg('Holdings could not be saved. Your previous saved list is shown.');
      }
    });
  }, [manualStoreReady]);

  // File upload (CSV or XLSX)
  const handleFileChange = useCallback((e) => {
    setCsvErr('');
    setCsvWarn('');
    const file = e.target.files?.[0];
    if (!file) return;

    const isExcel = /\.(xlsx|xls)$/i.test(file.name);
    const reader  = new FileReader();

    reader.onload = async (ev) => {
      try {
        if (isExcel) {
          const { rows: parsed, skippedMF } = await parseXLSX(ev.target.result);
          persist(parsed);
          if (skippedMF?.length) {
            const names = skippedMF.slice(0, 3).join(', ');
            const extra = skippedMF.length > 3 ? ` and ${skippedMF.length - 3} more` : '';
            setCsvWarn(`ℹ ${skippedMF.length} Mutual Fund entry(s) skipped (not equity/ETF): ${names}${extra}`);
          }
        } else {
          persist(parseCSV(ev.target.result));
        }
      } catch (err) {
        setCsvErr(err.message);
      }
    };

    if (isExcel) {
      reader.readAsArrayBuffer(file);
    } else {
      reader.readAsText(file);
    }

    e.target.value = '';
  }, [persist]);

  const handleAddRow = useCallback((row) => {
    persist([...rows, row]);
    setShowAddForm(false);
  }, [rows, persist]);

  const handleDelete = useCallback((id) => {
    persist(rows.filter(r => r.id !== id));
  }, [rows, persist]);

  const handleClear = useCallback(() => {
    if (!confirm('Clear all holdings from this tracker?')) return;
    persist([]);
  }, [persist]);

  // Sorting
  const toggleSort = (col) => {
    if (sortBy === col) setSortDir(d => d === 'asc' ? 'desc' : 'asc');
    else { setSortBy(col); setSortDir('desc'); }
  };

  const filtered = rows.filter((r) => {
    const matchesText = !filter || r.instrument.includes(filter.toUpperCase());
    if (!matchesText) return false;
    if (viewMode === 'winners') return n(r.netChg) >= 0;
    if (viewMode === 'losers') return n(r.netChg) < 0;
    return true;
  });
  const sorted = [...filtered].sort((a, b) => {
    const av = n(a[sortBy]), bv = n(b[sortBy]);
    const sv = typeof av === 'string' ? av.localeCompare(bv) : av - bv;
    return sortDir === 'asc' ? sv : -sv;
  });

  const summary = computeSummary(rows);

  const openAnalysis = useCallback((row) => {
    setAnalysisTarget({ symbol: row.instrument, row });
  }, []);

  const fetchInsights = useCallback(async (currentRows) => {
    if (!currentRows.length) return;
    setInsightsLoading(true); setInsightsErr(''); setInsights(null);
    try {
      const payload = currentRows.map(r => ({
        symbol: r.instrument,
        name: r.name,
        quantity: r.qty,
        avgPrice: r.avgCost,
        invested: r.invested,
        curVal: r.curVal,
        ltp: r.ltp,
      }));
      const data = await getPortfolioInsights(payload);
      setInsights(data);
    } catch (e) {
      setInsightsErr(e.message || 'Could not fetch insights');
    } finally {
      setInsightsLoading(false);
    }
  }, []);

  const refreshLivePrices = useCallback(async (currentRows) => {
    if (!currentRows?.length) return;
    setLiveSyncing(true);
    setLiveSyncMsg('');
    try {
      const symbols = currentRows
        .map(r => String(r.instrument || '').trim().toUpperCase())
        .filter(Boolean);
      const live = await getLivePrices(symbols);
      const liveMap = new Map((live?.prices || []).map(p => [String(p.symbol || '').toUpperCase(), p]));
      const freshCount = (live?.prices || []).filter(p => Number(p?.ltp || 0) > 0 && p?.ohlcFresh).length;
      const snapshotCount = (live?.prices || []).filter(p => Number(p?.ltp || 0) > 0 && !p?.ohlcFresh).length;

      const marketOpen = live?.marketOpen ?? false;

      if (!liveMap.size || live?.source === 'none') {
        if (!marketOpen) {
          setLiveSyncMsgType('info');
          setLiveSyncMsg('Market is closed — showing last trading session prices.');
        } else {
          const errs = Array.isArray(live?.errors) && live.errors.length ? ` (${live.errors.join(', ')})` : '';
          setLiveSyncMsgType('warn');
          setLiveSyncMsg(`Could not fetch live prices${errs}. Showing last cached values.`);
        }
        return;
      }

      const updated = currentRows.map((r) => {
        const p = liveMap.get(String(r.instrument || '').toUpperCase());
        if (!p || !Number(p.ltp || 0)) return r;
        const qty = n(r.qty);
        const invested = n(r.invested);
        const ltp = n(p.ltp);
        const curVal = qty * ltp;
        const pnl = curVal - invested;
        const netChg = invested > 0 ? (pnl / invested) * 100 : 0;
        const dayChg = Number.isFinite(Number(p.changePercent)) ? n(p.changePercent) : n(r.dayChg);
        return { ...r, ltp, curVal, pnl, netChg, dayChg };
      });

      persist(updated);
      if (freshCount > 0) {
        const source = live?.source && live.source !== 'none' ? live.source : 'live feed';
        setLiveSyncMsgType('success');
        setLiveSyncMsg(`Live prices updated via ${source}.`);
      } else if (snapshotCount > 0) {
        if (!marketOpen) {
          setLiveSyncMsgType('info');
          setLiveSyncMsg('Market is closed — showing last trading session prices.');
        } else {
          setLiveSyncMsgType('warn');
          setLiveSyncMsg('Showing last cached prices — live feed not available right now.');
        }
      }
    } catch (e) {
      setLiveSyncMsgType('warn');
      setLiveSyncMsg(e?.message || 'Failed to refresh live prices.');
    } finally {
      setLiveSyncing(false);
    }
  }, [persist]);

  // SSE live price stream — updates rows in background during market hours
  useEffect(() => {
    let sub = null;

    const connect = (currentRows) => {
      if (!currentRows?.length) return;
      const symbols = currentRows.map(r => String(r.instrument || '').toUpperCase()).filter(Boolean);
      sub = subscribeLivePricesStream((payload) => {
        if (payload?.ws?.connected === false) {
          setLiveSyncMsgType('warn');
          setLiveSyncMsg('Kite WebSocket is disconnected — holding prices may be stale until it reconnects.');
          return;
        }
        if (payload?.ws?.connected === true && !payload?.prices?.length) {
          setLiveSyncMsgType('info');
          setLiveSyncMsg('Kite WebSocket connected — waiting for fresh ticks.');
          return;
        }
        if (!payload?.prices?.length) return;
        const priceMap = new Map(payload.prices.map(p => [p.symbol.toUpperCase(), p]));
        setRows(prev => {
          if (!prev?.length) return prev;
          return prev.map(r => {
            const p = priceMap.get(String(r.instrument || '').toUpperCase());
            if (!p || !Number(p.ltp || 0)) return r;
            const qty = n(r.qty);
            const invested = n(r.invested);
            const ltp = n(p.ltp);
            const curVal = qty * ltp;
            const pnl = curVal - invested;
            const netChg = invested > 0 ? (pnl / invested) * 100 : 0;
            const dayChg = Number.isFinite(Number(p.changePercent)) ? n(p.changePercent) : n(r.dayChg);
            return { ...r, ltp, curVal, pnl, netChg, dayChg };
          });
        });
        setLastUpdated(new Date());
        const src = payload.source && payload.source !== 'none' ? payload.source : null;
        if (src) setLiveSyncMsg('');
      }, symbols);
    };

    const schedule = () => {
      if (isIndiaMarketOpen(sessionConfigRef.current)) {
        if (!sub) connect(rowsRef.current);
      } else {
        if (sub) { sub.close(); sub = null; }
      }
    };

    if (sessionConfig === undefined) return undefined;   // wait for the schedule (a failed read gives null: unknown)
    schedule();
    const interval = setInterval(schedule, 60000);
    return () => { clearInterval(interval); if (sub) sub.close(); };
  }, [rows.length, sessionConfig]);

  useEffect(() => {
    if (!rows.length) return undefined;

    let cancelled = false;

    // Always load on mount (gets last-close snapshot when market is closed)
    if (!cancelled && rowsRef.current.length) refreshLivePrices(rowsRef.current);

    const sync = () => {
      if (cancelled || !rowsRef.current.length || !isIndiaMarketOpen(sessionConfigRef.current)) return;
      refreshLivePrices(rowsRef.current);
    };

    const interval = setInterval(sync, 60000);
    const handleFocus = () => {
      if (!rowsRef.current.length) return;
      refreshLivePrices(rowsRef.current);
    };
    const handleVisibility = () => {
      if (document.visibilityState === 'visible' && rowsRef.current.length) {
        refreshLivePrices(rowsRef.current);
      }
    };

    window.addEventListener('focus', handleFocus);
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      cancelled = true;
      clearInterval(interval);
      window.removeEventListener('focus', handleFocus);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [rows.length, refreshLivePrices]);

  return (
    <PageFrame
      title="Portfolio"
      purpose="Your holdings and how they are doing. Check the summary figures first; per-stock detail follows."
      lastUpdated={lastUpdated}
      onRefresh={() => refreshLivePrices(rows)}
      initialSection="Holdings"
      className={styles.oneScreen}
    >

      <section className={`${styles.section} ${styles.oneScreenSection}`} aria-label="Holdings">
        <h2 className={styles.heading}>Holdings</h2>
      <details data-testid="portfolio-pnl-contract">
        <summary>Personal trade P&amp;L · Trade Tracker contract</summary>
        {personalTradesError ? <p role="status">Trade Tracker: UNAVAILABLE · {personalTradesError}</p> : null}
        {personalTrades.length ? personalTrades.map((trade, index) => <div key={trade.id || index}>
          <b>{trade.display_name || trade.tradingsymbol || 'Personal trade'}</b>
          <PnlContractFigures items={trade} testid="pnl-contract" />
          <PnlContractFigures items={trade} scope="today" testid="pnl-contract-today" />
        </div>) : !personalTradesError ? <p>Loading Trade Tracker P&amp;L contract…</p> : null}
      </details>
      {/* ── Summary ──────────────────────────────── */}
      {rows.length > 0 && <HoldingsSummary summary={summary} showRupees={showRupees} />}

      {/* ── Toolbar ──────────────────────────────── */}
      <div className={styles.toolbar}>
        {rows.length > 0 && (
          <button
            onClick={() => refreshLivePrices(rows)}
            disabled={liveSyncing}
            style={{
              padding: '8px 16px', borderRadius: 8, border: '1px solid color-mix(in srgb, var(--buy-text) 35%, transparent)',
              cursor: liveSyncing ? 'not-allowed' : 'pointer',
              background: liveSyncing ? 'color-mix(in srgb, var(--buy-text) 8%, transparent)' : 'color-mix(in srgb, var(--buy-text) 16%, transparent)',
              color: 'var(--buy-text)', fontWeight: 700, fontSize: 12,
            }}
          >
            {liveSyncing ? '⟳ Refreshing Live…' : '↻ Refresh Live Prices'}
          </button>
        )}
        <button
          onClick={() => fileRef.current?.click()}
          style={{
            padding: '8px 16px', borderRadius: 8, border: 'none', cursor: 'pointer',
            background: 'color-mix(in srgb, var(--buy-text) 20%, var(--surface))', color: 'var(--text)', fontWeight: 700, fontSize: 12,
          }}
        >
          ↑ Upload CSV / Excel
        </button>
        <input ref={fileRef} type="file" accept=".csv,.xlsx,.xls,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" style={{ display: 'none' }} onChange={handleFileChange} />

        <button
          onClick={() => setShowAddForm(v => !v)}
          style={{
            padding: '8px 16px', borderRadius: 8, cursor: 'pointer', fontWeight: 700, fontSize: 12,
            background: showAddForm ? 'color-mix(in srgb, var(--buy-text) 20%, transparent)' : 'color-mix(in srgb, var(--buy-text) 12%, transparent)',
            color: 'var(--buy-text)', border: '1px solid color-mix(in srgb, var(--buy-text) 35%, transparent)',
          }}
        >
          {showAddForm ? '✕ Cancel' : '+ Add Stock'}
        </button>

        {rows.length > 0 && (
          <input
            value={filter}
            onChange={e => setFilter(e.target.value)}
            aria-label="Filter holdings by ticker"
            placeholder="Filter by ticker…"
            style={{
              padding: '7px 10px', borderRadius: 7, border: '1px solid var(--border)',
              background: 'var(--surface-soft)', color: 'var(--text)', fontSize: 12, outline: 'none',
              fontFamily: "'IBM Plex Mono',monospace", width: 160,
            }}
          />
        )}

        {rows.length > 0 && (
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <button
              aria-pressed={viewMode === 'all'}
              onClick={() => setViewMode('all')}
              style={{
                padding: '6px 10px', borderRadius: 8, border: '1px solid var(--border)',
                background: viewMode === 'all' ? 'color-mix(in srgb, var(--buy-text) 18%, transparent)' : 'color-mix(in srgb, var(--buy-text) 8%, transparent)',
                color: 'var(--text)', cursor: 'pointer', fontSize: 12, fontWeight: 700,
              }}
            >All</button>
            <button
              aria-pressed={viewMode === 'winners'}
              onClick={() => setViewMode('winners')}
              style={{
                padding: '6px 10px', borderRadius: 8, border: '1px solid color-mix(in srgb, var(--buy-text) 45%, transparent)',
                background: viewMode === 'winners' ? 'color-mix(in srgb, var(--buy-text) 20%, transparent)' : 'color-mix(in srgb, var(--buy-text) 8%, transparent)',
                color: 'var(--buy-text)', cursor: 'pointer', fontSize: 12, fontWeight: 700,
              }}
            >Winners</button>
            <button
              aria-pressed={viewMode === 'losers'}
              onClick={() => setViewMode('losers')}
              style={{
                padding: '6px 10px', borderRadius: 8, border: '1px solid color-mix(in srgb, var(--sell-text) 45%, transparent)',
                background: viewMode === 'losers' ? 'color-mix(in srgb, var(--sell-text) 20%, transparent)' : 'color-mix(in srgb, var(--sell-text) 8%, transparent)',
                color: 'var(--sell-text)', cursor: 'pointer', fontSize: 12, fontWeight: 700,
              }}
            >Losers</button>
          </div>
        )}

        {rows.length > 0 && (
          <button
            onClick={handleClear}
            style={{
              marginLeft: 'auto', padding: '7px 14px', borderRadius: 7, cursor: 'pointer',
              background: 'color-mix(in srgb, var(--sell-text) 12%, transparent)', color: 'var(--sell-text)',
              border: '1px solid color-mix(in srgb, var(--sell-text) 25%, transparent)', fontWeight: 600, fontSize: 12,
            }}
          >
            Clear All
          </button>
        )}
      </div>

      <div className={styles.portfolioContent}>
      <KiteHoldingsVisual rows={kiteRows} broker={broker} showRupees={showRupees} />
      <div className={styles.importedPanel}>

      {manualStoreMsg && (
        <div role="status" aria-live="polite" style={{
          marginBottom: 14, padding: '9px 12px', borderRadius: 8, fontSize: 12,
          background: 'color-mix(in srgb, var(--watch-text) 8%, transparent)', color: 'var(--watch-text)', border: '1px solid color-mix(in srgb, var(--watch-text) 25%, transparent)',
        }}>
          {manualStoreMsg}
        </div>
      )}

      {csvErr && (
        <div style={{
          marginBottom: 14, padding: '9px 12px', borderRadius: 8, fontSize: 12,
          background: 'color-mix(in srgb, var(--sell-text) 12%, transparent)', color: 'var(--sell-text)', border: '1px solid color-mix(in srgb, var(--sell-text) 25%, transparent)',
        }}>
          ⚠ CSV Error: {csvErr}
        </div>
      )}

      {csvWarn && (
        <div style={{
          marginBottom: 14, padding: '9px 12px', borderRadius: 8, fontSize: 12,
          background: 'color-mix(in srgb, var(--watch-text) 12%, transparent)', color: 'var(--watch-text)', border: '1px solid color-mix(in srgb, var(--watch-text) 30%, transparent)',
          display: 'flex', alignItems: 'center', gap: 8,
        }}>
          <span style={{ flex: 1 }}>{csvWarn}</span>
          <button aria-label="Dismiss import notice" title="Dismiss import notice" onClick={() => setCsvWarn('')} style={{ background: 'none', border: 'none', color: 'var(--watch-text)', cursor: 'pointer', fontSize: 14, lineHeight: 1 }}>✕</button>
        </div>
      )}

      {liveSyncMsg && (
        <div style={{
          marginBottom: 14, padding: '9px 12px', borderRadius: 8, fontSize: 12,
          ...(liveSyncMsgType === 'success'
            ? { background: 'color-mix(in srgb, var(--buy-text) 8%, transparent)', color: 'var(--buy-text)', border: '1px solid color-mix(in srgb, var(--buy-text) 25%, transparent)' }
            : liveSyncMsgType === 'warn'
              ? { background: 'color-mix(in srgb, var(--watch-text) 8%, transparent)', color: 'var(--watch-text)', border: '1px solid color-mix(in srgb, var(--watch-text) 25%, transparent)' }
              : { background: 'color-mix(in srgb, var(--muted) 8%, transparent)', color: 'var(--muted)', border: '1px solid color-mix(in srgb, var(--muted) 20%, transparent)' }),
        }}>
          {liveSyncMsg}
        </div>
      )}

      {rows.length > 0 && (
        <div style={{ marginBottom: 12, color: 'var(--muted)', fontSize: 12, fontFamily: "'IBM Plex Mono',monospace" }}>
          Showing {sorted.length} of {rows.length} holdings · View: {viewMode.toUpperCase()} · Sort: {sortBy.toUpperCase()} ({sortDir})
        </div>
      )}

      {/* ── CSV format hint ──────────────────────── */}
      {rows.length === 0 && !showAddForm && <div className={styles.emptyLine} data-testid="portfolio-empty-import">
        <span>No imported holdings yet. Kite holdings stay separate.</span>
        <button type="button" onClick={() => fileRef.current?.click()}>Upload CSV / Excel</button>
      </div>}

      {/* ── Add row form ─────────────────────────── */}
      {showAddForm && (
        <div style={{
          border: '1px solid color-mix(in srgb, var(--buy-text) 30%, transparent)', borderRadius: 12, padding: '16px 18px',
          background: 'color-mix(in srgb, var(--buy-text) 4%, transparent)', marginBottom: 16,
        }}>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 12 }}>
            Enter ticker + qty + avg cost. LTP defaults to avg cost if left blank.
          </div>
          <AddRowForm onAdd={handleAddRow} />
        </div>
      )}

      {/* ── Holdings table ───────────────────────── */}
      {sorted.length > 0 && (
        <HoldingsTable
          rows={sorted}
          showRupees={showRupees}
          sortBy={sortBy}
          sortDir={sortDir}
          onSort={toggleSort}
          decisionsBySymbol={decisionsBySymbol}
          onAnalyse={openAnalysis}
          onDelete={handleDelete}
        />
      )}
      </div>
      </div>

      {/* ── Footer note ─────────────────────────── */}
      <div className={styles.portfolioFooterNote} style={{ marginTop: 20, fontSize: 12, color: 'var(--muted)', lineHeight: 1.6 }}>
        Data is stored locally in your browser. Use <strong style={{ color: 'var(--buy-text)' }}>↻ Refresh Live Prices</strong> to pull live LTP/day-change from Kite for your tracked symbols.
        If a symbol has no live feed match, the last saved CSV value is retained.
      </div>

      </section>
      <section className={styles.section} aria-label="Insights">
        <h2 className={styles.heading}>Insights</h2>
        {rows.length === 0 && <p className={styles.empty}>Add or upload holdings in the Holdings view to run position insights.</p>}
      {/* ── Portfolio Insights ───────────────────── */}
      {rows.length > 0 && (
        <div style={{
          marginBottom: 20, borderRadius: 14, border: '1px solid var(--border)',
          background: 'var(--surface)', overflow: 'hidden',
        }}>
          <div style={{
            padding: '12px 16px', borderBottom: '1px solid var(--border)',
            display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10,
          }}>
            <div>
              <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text)' }}>Portfolio Decision Intelligence</div>
              <div style={{ fontSize: 12, color: 'var(--muted)' }}>Deterministic position actions · evidence readiness · health · fundamentals</div>
            </div>
            <button
              onClick={() => fetchInsights(rows)}
              disabled={insightsLoading}
              style={{
                padding: '7px 16px', borderRadius: 8, border: 'none', cursor: insightsLoading ? 'not-allowed' : 'pointer',
                background: insightsLoading ? 'color-mix(in srgb, var(--buy-text) 12%, transparent)' : 'color-mix(in srgb, var(--buy-text) 20%, var(--surface))',
                color: insightsLoading ? 'var(--muted)' : 'var(--text)', fontWeight: 700, fontSize: 12,
              }}
            >
              {insightsLoading ? '⟳ Fetching…' : '⚡ Run Insights'}
            </button>
          </div>

          {insightsErr && (
            <div style={{ padding: '10px 16px', fontSize: 12, color: 'var(--sell-text)' }}>⚠ {insightsErr}</div>
          )}

          {!insights && !insightsLoading && !insightsErr && (
            <div style={{ padding: '18px 16px', fontSize: 12, color: 'var(--muted)' }}>
              Click <strong style={{ color: 'var(--buy-text)' }}>⚡ Run Insights</strong> to calculate current per-position actions, evidence readiness, health, fundamentals, and risk flags for all {rows.length} stocks.
            </div>
          )}

          {insights && (
            <div style={{ padding: '14px 16px' }}>
              {/* Top-level portfolio metrics */}
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 16 }}>
                {[
                  {
                    label: 'Beta (β)',
                    value: insights.portfolioBeta != null ? insights.portfolioBeta : '—',
                    sub: insights.portfolioBeta != null ? `Your portfolio moves ${insights.portfolioBeta}× with the market` : 'Data unavailable',
                    badge: insights.riskLabel,
                    badgeColor: insights.riskLabel === 'HIGH RISK' ? 'var(--sell-text)' : insights.riskLabel === 'MEDIUM RISK' ? 'var(--watch-text)' : 'var(--buy-text)',
                  },
                  {
                    label: 'PE Ratio',
                    value: insights.portfolioPe != null ? insights.portfolioPe : '—',
                    sub: 'Holdings-weighted consolidated PE',
                    badge: insights.portfolioPe > 50 ? 'HIGH' : insights.portfolioPe > 25 ? 'FAIR' : insights.portfolioPe > 0 ? 'CHEAP' : '',
                    badgeColor: insights.portfolioPe > 50 ? 'var(--sell-text)' : insights.portfolioPe > 25 ? 'var(--watch-text)' : 'var(--buy-text)',
                  },
                  {
                    label: 'Price Forecast',
                    value: insights.portfolioForecast != null ? `${insights.portfolioForecast > 0 ? '+' : ''}${fmt(insights.portfolioForecast)}%` : '—',
                    sub: 'Analyst consensus upside/downside',
                    badge: insights.portfolioForecast > 10 ? 'BULLISH' : insights.portfolioForecast > 0 ? 'MILD' : insights.portfolioForecast < 0 ? 'BEARISH' : '',
                    badgeColor: insights.portfolioForecast > 10 ? 'var(--buy-text)' : insights.portfolioForecast > 0 ? 'var(--buy-text)' : 'var(--sell-text)',
                  },
                  {
                    label: 'Red flags',
                    value: `${insights.stocksWithFlags} stock${insights.stocksWithFlags !== 1 ? 's' : ''}`,
                    sub: `${insights.totalRedFlagCount} issue${insights.totalRedFlagCount !== 1 ? 's' : ''} detected`,
                    badge: insights.stocksWithFlags > 2 ? 'ALERT' : insights.stocksWithFlags > 0 ? 'WATCH' : 'CLEAN',
                    badgeColor: insights.stocksWithFlags > 2 ? 'var(--sell-text)' : insights.stocksWithFlags > 0 ? 'var(--watch-text)' : 'var(--buy-text)',
                  },
                ].map(item => (
                  <div key={item.label} style={{
                    flex: '1 1 180px', padding: '12px 14px', borderRadius: 10,
                    background: 'var(--surface-soft)', border: '1px solid var(--border)',
                  }}>
                    <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 4 }}>{item.label}</div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 3 }}>
                      <span style={{ fontSize: 22, fontWeight: 800, color: 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{item.value}</span>
                      {item.badge && (
                        <span style={{
                          fontSize: 12, fontWeight: 700, padding: '2px 6px', borderRadius: 999,
                          background: `color-mix(in srgb, ${item.badgeColor} 13.33%, transparent)`, color: item.badgeColor,
                          border: `1px solid color-mix(in srgb, ${item.badgeColor} 26.67%, transparent)`, fontFamily: "'IBM Plex Mono',monospace",
                        }}>{item.badge}</span>
                      )}
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--muted)' }}>{item.sub}</div>
                  </div>
                ))}
              </div>

              {insights.decisionSummary && (
                <div style={{
                  display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(150px, 1fr))',
                  gap: 8, marginBottom: 16, padding: 10, borderRadius: 10,
                  background: 'color-mix(in srgb, var(--buy-text) 4%, transparent)', border: '1px solid color-mix(in srgb, var(--buy-text) 16%, transparent)',
                }}>
                  {[
                    ['Positions analyzed', insights.decisionSummary.analyzed],
                    ['Urgent review', insights.decisionSummary.urgentReview],
                    ['Average health', insights.decisionSummary.averageHealth == null ? '—' : `${fmt(insights.decisionSummary.averageHealth, 0)}/100`],
                    ['Evidence readiness', `${insights.decisionSummary.averageReadiness}%`],
                  ].map(([label, value]) => (
                    <div key={label}>
                      <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{label}</div>
                      <div style={{ marginTop: 2, fontSize: 16, color: 'var(--text)', fontWeight: 800 }}>{value}</div>
                    </div>
                  ))}
                  <div style={{ gridColumn: '1 / -1', fontSize: 12, color: 'var(--muted)' }}>
                    Readiness measures evidence coverage. Evidence agreement is not calibrated return probability.
                  </div>
                </div>
              )}

              {Array.isArray(insights.holdingDecisions) && insights.holdingDecisions.length > 0 && (
                <div style={{ marginBottom: 16 }}>
                  <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>
                    CURRENT POSITION ACTIONS
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 280px), 1fr))', gap: 9 }}>
                    {insights.holdingDecisions.map(decision => {
                      const row = rows.find(item => item.instrument === decision.symbol);
                      return (
                        <PortfolioDecisionCard
                          key={decision.symbol}
                          decision={decision}
                          onOpen={row ? () => openAnalysis(row) : undefined}
                          showRupees={showRupees}
                        />
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Red flags per stock */}
              {insights.redFlags.length > 0 && (
                <div>
                  <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 8 }}>
                    RED FLAG DETAILS
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {insights.redFlags.map(rf => (
                      <div key={rf.symbol} style={{
                        padding: '8px 12px', borderRadius: 8,
                        background: 'color-mix(in srgb, var(--sell-text) 7%, transparent)', border: '1px solid color-mix(in srgb, var(--sell-text) 20%, transparent)',
                        display: 'flex', gap: 12, alignItems: 'flex-start', flexWrap: 'wrap',
                      }}>
                        <span style={{ fontWeight: 700, color: 'var(--text)', fontSize: 12, minWidth: 80, fontFamily: "'IBM Plex Mono',monospace" }}>{rf.symbol}</span>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          {rf.flags.map((f, i) => (
                            <span key={i} style={{
                              fontSize: 12, padding: '2px 8px', borderRadius: 999,
                              background: 'color-mix(in srgb, var(--sell-text) 12%, transparent)', color: 'var(--sell-text)',
                              border: '1px solid color-mix(in srgb, var(--sell-text) 25%, transparent)',
                            }}>{f}</span>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Per-stock analyst table */}
              <details style={{ marginTop: 14 }}>
                <summary style={{ fontSize: 12, color: 'var(--muted)', cursor: 'pointer', fontFamily: "'IBM Plex Mono',monospace" }}>
                  Show per-stock analyst data ▸
                </summary>
                <div style={{ overflowX: 'auto', marginTop: 10 }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                    <thead>
                      <tr style={{ borderBottom: '1px solid var(--border)' }}>
                        {['Stock', 'Beta', 'PE', showRupees ? 'Target ₹' : 'Target', 'Forecast', 'Drawdown', 'Analyst', 'Weight'].map(h => (
                          <th key={h} style={{ padding: '6px 10px', textAlign: 'left', fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {insights.stocks.filter(s => !s.error).map(s => (
                        <tr key={s.symbol} style={{ borderBottom: '1px solid var(--border)' }}>
                          <td style={{ padding: '7px 10px', fontWeight: 700, color: 'var(--text)', fontFamily: "'IBM Plex Mono',monospace" }}>{s.symbol}</td>
                          <td style={{ padding: '7px 10px', color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{s.beta ?? '—'}</td>
                          <td style={{ padding: '7px 10px', color: s.pe > 50 ? 'var(--sell-text)' : 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{s.pe ?? '—'}</td>
                          <td style={{ padding: '7px 10px', color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{s.targetPrice && showRupees ? `₹${s.targetPrice}` : '—'}</td>
                          <td style={{ padding: '7px 10px', color: s.forecastPct > 0 ? 'var(--buy-text)' : 'var(--sell-text)', fontWeight: 600, fontFamily: "'IBM Plex Mono',monospace" }}>
                            {s.forecastPct ? `${s.forecastPct > 0 ? '+' : ''}${s.forecastPct}%` : '—'}
                          </td>
                          <td style={{ padding: '7px 10px', color: s.drawdownPct < -20 ? 'var(--sell-text)' : 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{s.drawdownPct ? `${s.drawdownPct}%` : '—'}</td>
                          <td style={{ padding: '7px 10px', color: 'var(--muted)' }}>{s.analystRating ?? '—'}</td>
                          <td style={{ padding: '7px 10px', color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace" }}>{s.weight}%</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </div>
          )}
        </div>
      )}

      </section>
      <section className={styles.section} aria-label="Portfolio summary">
        <h2 className={styles.heading}>Portfolio summary</h2>
        {rows.length === 0 && <p className={styles.empty}>Portfolio summary is available after you add or upload holdings.</p>}
      {/* ── Analysis panel ───────────────────────── */}
      {rows.length > 0 && (
        <div style={{
          marginTop: 20, display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12,
        }}>
          {/* Best performer */}
          {(() => {
            const best = [...rows].sort((a, b) => b.netChg - a.netChg)[0];
            return (
              <div style={{
                padding: '14px 16px', borderRadius: 12, background: 'color-mix(in srgb, var(--buy-text) 7%, transparent)',
                border: '1px solid color-mix(in srgb, var(--buy-text) 20%, transparent)',
              }}>
                <div style={{ fontSize: 12, color: 'var(--buy-text)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 6 }}>
                  BEST PERFORMER
                </div>
                <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--text)' }}>{best.instrument}</div>
                <div style={{ fontSize: 12, color: 'var(--buy-text)', marginTop: 2 }}>
                  +{fmt(best.netChg)}% return · P&L {cur(best.pnl)}
                </div>
              </div>
            );
          })()}

          {/* Worst performer */}
          {(() => {
            const worst = [...rows].sort((a, b) => a.netChg - b.netChg)[0];
            return (
              <div style={{
                padding: '14px 16px', borderRadius: 12, background: 'color-mix(in srgb, var(--sell-text) 7%, transparent)',
                border: '1px solid color-mix(in srgb, var(--sell-text) 20%, transparent)',
              }}>
                <div style={{ fontSize: 12, color: 'var(--sell-text)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 6 }}>
                  ⚠ BIGGEST DRAG
                </div>
                <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--text)' }}>{worst.instrument}</div>
                <div style={{ fontSize: 12, color: 'var(--sell-text)', marginTop: 2 }}>
                  {fmt(worst.netChg)}% return · P&L {cur(worst.pnl)}
                </div>
              </div>
            );
          })()}

          {/* Concentration */}
          {(() => {
            const totalCur = rows.reduce((s, r) => s + r.curVal, 0);
            const top3 = [...rows].sort((a, b) => b.curVal - a.curVal).slice(0, 3);
            const top3Pct = totalCur > 0 ? (top3.reduce((s, r) => s + r.curVal, 0) / totalCur) * 100 : 0;
            const risk = top3Pct > 60 ? 'HIGH' : top3Pct > 40 ? 'MODERATE' : 'LOW';
            const riskCol = top3Pct > 60 ? 'var(--sell-text)' : top3Pct > 40 ? 'var(--watch-text)' : 'var(--buy-text)';
            return (
              <div style={{
                padding: '14px 16px', borderRadius: 12, background: 'var(--surface)',
                border: '1px solid var(--border)',
              }}>
                <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 6 }}>
                  CONCENTRATION RISK
                </div>
                <div style={{ fontSize: 16, fontWeight: 700, color: riskCol }}>{risk}</div>
                <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2 }}>
                  Top 3 ({top3.map(r => r.instrument).join(', ')}) = {fmt(top3Pct, 1)}% of portfolio
                </div>
              </div>
            );
          })()}

          {/* Portfolio health */}
          {(() => {
            const winRate = rows.length > 0 ? (summary.winners / rows.length) * 100 : 0;
            const health = winRate >= 60 ? 'HEALTHY' : winRate >= 40 ? 'MIXED' : 'STRESSED';
            const hc = winRate >= 60 ? 'var(--buy-text)' : winRate >= 40 ? 'var(--watch-text)' : 'var(--sell-text)';
            return (
              <div style={{
                padding: '14px 16px', borderRadius: 12, background: 'var(--surface)',
                border: '1px solid var(--border)',
              }}>
                <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: "'IBM Plex Mono',monospace", marginBottom: 6 }}>
                  PORTFOLIO HEALTH
                </div>
                <div style={{ fontSize: 16, fontWeight: 700, color: hc }}>{health}</div>
                <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2 }}>
                  {summary.winners}/{rows.length} stocks in profit · {fmt(winRate, 0)}% win rate
                </div>
              </div>
            );
          })()}
        </div>
      )}

      </section>
      {analysisTarget && (
        <StockAnalysisModal
          symbol={analysisTarget.symbol}
          exchange={analysisTarget.row.exchange || ''}
          companyName={analysisTarget.row.companyName || analysisTarget.symbol}
          holdingRow={showRupees ? analysisTarget.row : null}
          onClose={() => setAnalysisTarget(null)}
          onSymbolUpdate={(correctedSymbol) => {
            // Save the corrected NSE symbol back into this row's instrument field
            const updated = rows.map(r =>
              r.id === analysisTarget.row.id ? { ...r, instrument: correctedSymbol } : r
            );
            persist(updated);
          }}
        />
      )}
    </PageFrame>
  );
}
