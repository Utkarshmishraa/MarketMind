// T-1227: the Market insight screen's mapper. The container (InsightScreen) reads hooks/useMarketInsight and the view
// (InsightScreenView) renders what this returns: session, config, the ATM entry, lot size, frozen-spot and expiry facts,
// the ΔOI baseline words, the OI walls, the data source and the demo rule. Pure: no fetch, no React; every figure comes
// from the Insight service or the config route (model.js only picks and words them).
import { demoPolicy } from '@/lib/test-mode';
import { atmEntry, isDemoSource, lotSizeOf, shortDate } from './model';
import { istDateKey as istDate } from '@/lib/ist-format';
import { expiryInfo, nextListedExpiry, previousSessionDay } from '@/lib/market-calendar';
import { closingAuctionNote } from '@/lib/session-phase';
import { wallsSummary } from '@/lib/option-context';
import { changeWindowText } from './lib/labels';

export function insightScreenModel({ data = {}, symbol, testStatus = null }) {
  const sess = data.session?.data || null;
  const cfg = data.config?.data || null;
  const entry = atmEntry(data.atm?.data, symbol);
  const oiData = data.oi?.data || null;
  const useLastSessionOi = Boolean(oiData?.last_session && !['OPEN', 'POST-CLOSE'].includes(sess?.session_state));
  const lotSize = lotSizeOf({ entry, chain: data.chain?.data, decision: data.decision?.data, catalogue: data.catalogue?.data, symbol });
  // T-2507 wave 1 (audit M4): the one closing-auction note; the Insight service's own session flag says the spot is frozen,
  // its served schedule gives the window and the F&O close. The expiry settlement is this page's own fact.
  const sch = cfg?.schedule || {};
  const note = closingAuctionNote({ frozen: Boolean(sess?.index_frozen), window: sch.index_frozen || null, optionsTo: sch.fo_continuous?.[1] ?? null });
  const frozen = { ...note, settles: sch.expiry_instant ? `The expiring series settles on the ${sch.expiry_instant} index close.` : '' };
  const today = sess?.current_date_ist || istDate(oiData?.timestamp) || null;
  // The Δ baseline is the session before the DATA's own date (after the close, yesterday's snapshot vs the day before).
  const prev = previousSessionDay(istDate(oiData?.timestamp) || today, cfg?.session_days);
  // T-898 (audit M18): `baselineText` is ONLY for the live chain's ΔOI (vs the previous session's close, chain.py prev OI).
  // The ATM ±2 build-up classes and their ΔOI are measured since the first snapshot of the same day: `windowText`.
  const baselineText = useLastSessionOi ? `last session · ${shortDate(oiData.last_session.date)}`
    : prev ? `vs previous session (${shortDate(prev)})` : 'vs previous session';
  const windowText = changeWindowText(entry);
  const expiryDate = oiData?.expiry || data.chain?.data?.expiry || null;
  const expiry = expiryInfo({ expiry: expiryDate, today, sessionDays: cfg?.session_days,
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
