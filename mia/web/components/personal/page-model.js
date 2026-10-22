// T-1227: the Personal trades page's mapper. The container (PersonalTrades) reads the hooks (hooks/usePersonalTrades.ts)
// and hands their answers here; this turns them into exactly what the view shows (strip, lanes, reconcile, notices,
// errors). Pure: no fetch, no React, no maths of its own (the Tracker computes every figure; model.js only formats).
import {demoPolicy} from '@/lib/test-mode';
import {buildLanes, kiteBreakdown, kiteReconcile, marketSession, positionSyncNotice, stripFigures} from './model';
import {livePriceLine, mergeLivePrices} from './live-prices';
import {executionPattern} from './execution';

/** The positions body the page may show: live prices merged in, and a DEMO-flagged body withheld (8 Oct live-demo rule). */
export function personalPositions({positions, live, testStatus}) {
  const body = positions?.data || null;
  const demoView = demoPolicy(body?.demo === true || String(body?.mode || '').toUpperCase() === 'DEMO', testStatus);
  const posData = demoView.show ? mergeLivePrices(body, live?.data || null) : null;
  return {demoView, posData, positionsNotice: positionSyncNotice(posData?.sync)};
}

/** Open now / carried / Closed today / Earlier from the positions and the closed-trades range. */
export function personalLanes({posData, trades, now}) {
  return buildLanes({positions: posData, trades: trades || null, now});
}

/** Everything else the view reads, for this second (`now` counts the ages up between reads). */
export function personalScreen({base, positions, live, riskDay, kitePositions, trades, config, now}) {
  const {demoView, posData, positionsNotice} = base;
  const strip = stripFigures({day: posData?.day, positions: posData?.items, riskDay: riskDay?.data, riskDayError: riskDay?.error, sync: posData?.sync,
    asOf: posData?.as_of, now, staleSeconds: config?.staleSeconds, market: marketSession(config, now)});
  strip.livePrices = demoView.show ? livePriceLine(live?.data || null, now) : null;   // 8 Oct: live vs delayed, age counting up
  const kite = demoView.show && kitePositions?.data
    ? kiteReconcile(kitePositions.data, posData, {at: kitePositions.at, error: kitePositions.error, now}) : null;
  return {
    strip, kite, kiteBreakdown: kiteBreakdown(kite, posData), positionsNotice,
    execPattern: executionPattern(trades?.data?.executionSummary),
    errors: {positions: demoView.empty || positions?.error || '', trades: trades?.error || ''},
    demo: Boolean(demoView.label),
  };
}
