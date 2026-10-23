// T-1227: the Market insight screen's mapper. The container (InsightScreen) reads hooks/useMarketInsight and the view
// (InsightScreenView) renders what this returns: session, config, the ATM entry, lot size, frozen-spot and expiry facts,
// the ΔOI baseline words, the OI walls, the data source and the demo rule. Pure: no fetch, no React; every figure comes
// from the Insight service or the config route (model.js only picks and words them).
import { demoPolicy } from '@/lib/test-mode';
import { atmEntry, expiryInfo, frozenInfo, isDemoSource, istDate, lotSizeOf, nextListedExpiry, previousTradingDay, shortDate, wallsSummary } from './model';
import { changeWindowText } from './lib/labels';

export function insightScreenModel({ data = {}, symbol, testStatus = null }) {
  const sess = data.session?.data || null;
  const cfg = data.config?.data || null;
  const entry = atmEntry(data.atm?.data, symbol);
  const oiData = data.oi?.data || null;
  const useLastSessionOi = Boolean(oiData?.last_session && !['OPEN', 'POST-CLOSE'].includes(sess?.session_state));
  const lotSize = lotSizeOf({ entry, chain: data.chain?.data, decision: data.decision?.data, catalogue: data.catalogue?.data, symbol });
  const frozen = frozenInfo(sess, cfg?.schedule);
  const today = sess?.current_date_ist || istDate(oiData?.timestamp) || null;
  // The Δ baseline is the session before the DATA's own date (after the close, yesterday's snapshot vs the day before).
  const prev = previousTradingDay(istDate(oiData?.timestamp) || today, cfg?.holidays);
  // T-898 (audit M18): `baselineText` is ONLY for the live chain's ΔOI (vs the previous session's close, chain.py prev OI).
  // The ATM ±2 build-up classes and their ΔOI are measured since the first snapshot of the same day: `windowText`.
  const baselineText = useLastSessionOi ? `last session · ${shortDate(oiData.last_session.date)}`
    : prev ? `vs previous session (${shortDate(prev)})` : 'vs previous session';
  const windowText = changeWindowText(entry);
  const expiryDate = oiData?.expiry || data.chain?.data?.expiry || null;
  const expiry = expiryInfo({ expiry: expiryDate, today, holidays: cfg?.holidays, holidaysYear: cfg?.holidays_year,
    nextExpiry: nextListedExpiry(expiryDate, data.chain?.data?.expiries || [], oiData?.expiries || []) });
  const walls = wallsSummary(oiData, { spot: oiData?.spot_price, nearWallPct: cfg?.near_wall_pct, frozen: frozen.frozen });
  // T-1402: this page's data is the option OI; the index feed is the shell's (Market panel), so its source is not this page's
  const source = oiData?.source || data.atm?.data?.source || null;
  const demo = [source, oiData?.source, data.atm?.data?.source].some(isDemoSource);
  // 8 Oct (live-demo rule): demo-flagged data is withheld in market hours (no status = withheld), labelled otherwise
  const demoView = demoPolicy(demo, testStatus);
  const optionDated = oiData?.timestamp && today && istDate(oiData.timestamp) !== today ? istDate(oiData.timestamp) : null;
  return { sess, cfg, entry, lotSize, frozen, today, baselineText, useLastSessionOi, windowText, expiry, walls, source, demoView, optionDated };
}
