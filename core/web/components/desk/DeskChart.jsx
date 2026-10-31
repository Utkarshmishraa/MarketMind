'use client';
// T-1601 (part B): the old Desk's chart overlay (desk-v2.js openChart: the Chart button, key F, reference only, follows the
// selection, Esc closes) in the React Desk, on the app's charts (never a chart of its own):
//  - a live row with a Kite contract opens the shell's ONE Contract quick view (components/chart/ContractQuickView: the
//    paired underlying + option chart, MIA vs your levels);
//  - a row with no contract opens the page drawer with the ONE paired chart (components/chart/PairedChart, one pane)
//    fed with that row's stored candles (desk-view.js chartRequest), its entry / stop / targets as lines and the
//    timeframe buttons of the old overlay; a TEST row has no chart (T-1851: a Test-a-day run has no chart read).
// Which chart a row has, its levels, its read and its status line are desk-view.js rules shared with the old Desk.
// Read-only: nothing here places, changes or cancels an order.
import {refetchOnReturn, sessionPeriod} from '@/lib/poll-cadence';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useQuery} from '@tanstack/react-query';
import {useDrawer} from '@/components/ui/Drawer';
import {useContractQuickView} from '@/components/chart/quick-view-context';
import dynamic from 'next/dynamic';
import {getJson} from '@/lib/get-json';
import {chartColor} from '@/lib/chart-palette';
import {M, V, F, contractOf, deskApi} from './desk-core';
import {DESK_KEY} from './useDeskReads';
import styles from './DeskTools.module.css';

export const DESK_CHART_DRAWER = 'desk-chart';
// T-1405 (d): the chart library loads when a chart drawer first opens, not with the Desk; the placeholder keeps the
// pane's 300 px so nothing moves when it arrives (CLS 0).
const PairedChart = dynamic(() => import('@/components/chart/PairedChart'), {ssr: false,
  loading: () => <div data-testid="desk-chart-loading" className={styles.chartloading} role="status">Loading chart…</div>});
const PAIRED_TF = {'1m': 'minute', '5m': '5minute', '15m': '15minute', '1h': '60minute', '1D': 'day'};
// T-1637: a level line's colour is its tone's token (lib/chart-palette.js), never a colour of this file
const LINE_STYLE = {info: 2, crit: 0, dec: 2};

/** The drawer body: the row's stored candles on the one paired chart (one pane), its levels and the status line. */
export function DeskChartBody({row, test}) {
  const src = V.chartSourceOf(row);
  const [tf, setTf] = useState(() => V.chartDefaultTf(row, src));
  const req = src ? V.chartRequest(deskApi(), src, tf) : null;
  const q = useQuery({queryKey: [DESK_KEY, 'chart', req?.url], enabled: Boolean(req), queryFn: () => getJson(req.url),
    refetchInterval: () => sessionPeriod(30_000), refetchIntervalInBackground: false, refetchOnWindowFocus: refetchOnReturn, retry: false});
  const candles = useMemo(() => (Array.isArray(q.data?.candles) ? q.data.candles.filter(c => c && Number.isFinite(c.time)) : []), [q.data]);
  const levels = V.chartLevelList(row);
  const lines = useMemo(() => levels.map(l => ({id: l.key, price: l.price, title: `${l.key} ${F.price(l.price)}`, color: chartColor(l.tone), lineWidth: 2, lineStyle: LINE_STYLE[l.tone]})),
    [levels.map(l => `${l.key}@${l.price}`).join('|')]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!src) return <p className={styles.chartstatus}>No chart for this row.</p>;
  const status = q.error ? `Chart unavailable: ${q.error.message || 'unavailable'}` : V.chartStatus({...row, test: Boolean(row.test || test)}, tf, candles.at(-1)?.time, req.note);
  return (
    <div className={styles.chart} data-testid="desk-chart" data-key={row.key} data-test={row.test || test ? 'true' : undefined} data-candles={candles.length}>
      <span className={styles.seg} role="group" aria-label="Timeframe">
        {V.CHART_TFS.map(([label]) => <button key={label} type="button" aria-pressed={tf === label} onClick={() => setTf(label)}>{label}</button>)}
      </span>
      <span className={styles.chartlevels} data-testid="desk-chart-levels">{levels.map(l => <span key={l.key} className="ui-chip" data-tone={l.tone}>{`${l.key} ${F.price(l.price)}`}</span>)}</span>
      <PairedChart pair={{mode: 'single', single: {symbol: row.symbol || row.name, exchange: row.exchange || null, label: row.name, index: false}}}
        range="1D" timeframe={PAIRED_TF[tf] || '5minute'} compact paneHeight={300} testId="desk-chart-pane"
        panes={{single: {key: `desk:${row.key}:${tf}`, closed: candles, candles, lines, title: '', label: `${row.name}: ${tf} candles`,
          emptyText: q.isLoading ? 'Loading candles…' : q.error ? status : 'No candles yet.'}}} />
      <p className={styles.chartstatus} data-testid="desk-chart-status" role="status">{status}</p>
    </div>
  );
}

/**
 * T-2383 (owner 30 Oct 07:08): a card's chart opens in the side drawer, never in place of the Desk's centre (the case
 * and its cards stay beside it). Where a row's chart goes: 'quick-view' (a live Kite contract: the shell's quick view,
 * itself a drawer), 'drawer' (the Desk chart drawer: stored candles, a TEST row) or null (no chart).
 */
export function deskChartPlace(row, test) {
  if (!row) return null;
  if (!row.test && !test && contractOf(row)) return 'quick-view';
  return V.chartSourceOf(row) ? 'drawer' : null;
}
/** The Desk chart drawer's content: the wide side drawer (a chart: the page still shows beside it, ui/Drawer). */
export function deskChartDrawer(row, test) {
  return {id: DESK_CHART_DRAWER, size: 'wide', title: `${row.name} · chart (reference only)`,
    state: row.test || test ? <span className="ui-chip" data-tone="test">TEST DATA</span> : null, body: <DeskChartBody key={row.key} row={row} test={test} />};
}

/** open(row): the row's chart (the shell's quick view for a live contract, else the drawer chart). false: no chart. */
export function useDeskChartOpen(test) {
  const drawer = useDrawer();
  const qv = useContractQuickView();
  return useCallback(row => {
    if (!row) return false;
    const place = deskChartPlace(row, test);
    if (place === 'quick-view' && qv.open(contractOf(row))) return 'quick-view';
    if (!V.chartSourceOf(row)) return false;
    if (drawer.openId === DESK_CHART_DRAWER) drawer.close();   // the drawer's open() toggles the same id: replace, never close
    drawer.open(deskChartDrawer(row, test));
    return 'drawer';
  }, [drawer, qv, test]);
}
/** Whether a row has a chart (the case header's Chart / Quick view button). */
export const hasChart = row => Boolean(row && (contractOf(row) || V.chartSourceOf(row)));

const typing = t => t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable);

/** Key F opens the selected row's chart; an open chart follows the selection (desk-v2.js select -> openChart). */
export function DeskChartKeys({row, test}) {
  const open = useDeskChartOpen(test);
  const drawer = useDrawer();
  const qv = useContractQuickView();
  const ref = useRef({row, open});
  ref.current = {row, open};
  useEffect(() => {
    const onKey = ev => {
      if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey || typing(ev.target)) return;
      if ((ev.key === 'f' || ev.key === 'F') && ref.current.row && ref.current.open(ref.current.row)) ev.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  const shown = useRef(null);
  const key = row?.key || null;
  useEffect(() => {
    const was = shown.current;
    shown.current = key;
    if (!was || !key || was === key) return;
    if (drawer.openId === DESK_CHART_DRAWER || qv.current) open(row);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

/** The chart from a card (the Levels card): the same opener as the case header's button and key F. */
export function CardChartButton({row, test}) {
  const open = useDeskChartOpen(test);
  if (!hasChart(row)) return null;
  return <button type="button" className="ui-btn" data-testid="card-chart" title="The chart with these levels (key F), reference only; Esc closes it"
    onClick={ev => { ev.stopPropagation(); open(row); }}>Chart</button>;
}
