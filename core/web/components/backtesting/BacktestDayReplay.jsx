'use client';
// T-1281 / T-1923: Day replay's home is Backtest (owner-approved Desk Review cut, 25 Oct 2026); moved here from the Desk
// Review drawer unchanged. Read-only diagnostics: nothing here approves, sizes or places a trade.
import {useMemo, useState} from 'react';
import {useServedSchedule} from '@/hooks/query-core';
import dynamic from 'next/dynamic';
import {CHART_INDICATORS} from '@/components/chart/catalogue';
import {paneDrawing} from '@/components/chart/pane-data';
import {REVIEW, deskApi} from '@/components/desk/desk-core';
import GlanceRows from '@/components/ui/GlanceRows';
import styles from '@/components/desk/Review.module.css';

const ABOUT = 'NIFTY day replay: closed 5-minute candles against the recorded decisions. Underlying diagnostics only; option trade eligibility requires historical evidence.';

// the chart (and its styles) loads only after Load: the Backtest page carries no chart styles until then (T-1697)
const PairedChart = dynamic(() => import('@/components/chart/PairedChart'), {ssr: false, loading: () => <p role="status">Loading the chart…</p>});
// the overlays a pane draws (paneDrawing skips volume and Supertrend), with the catalogue's default on / off
const REPLAY_OVERLAYS = CHART_INDICATORS.filter(d => d.kind === 'overlay' && d.id !== 'volume' && d.id !== 'supertrend');

// T-1607: Day replay (the old Desk's replay panel): a recorded NIFTY session from Kite candles against the recorded
// decisions, on the app's one paired chart (one pane), the replay time slider and the timeframe; nothing loads by itself
export default function BacktestDayReplay() {
  const [now] = useState(() => Date.now());
  // the session before today from the shell's served exchange days (holidays, special sessions); a pick by the trader wins
  const days = useServedSchedule()?.session_days?.days || null;
  const [picked, setDay] = useState(null);
  const day = picked ?? REVIEW.replayDefaultDate(now, days);
  const [tf, setTf] = useState(5);
  const [pos, setPos] = useState(0);
  const [st, setSt] = useState({text: REVIEW.REPLAY_TEXT.start, box: '', report: null, busy: false});
  const load = async () => {
    if (!day || st.busy) return;
    setSt({text: REVIEW.REPLAY_TEXT.loading, box: '', report: null, busy: true});
    try {
      const r = await fetch(`${deskApi()}/replay/kite`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({session_date: day})});
      let d = {}; try { d = await r.json(); } catch { /* empty */ }
      if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `HTTP ${r.status}`);
      if (!Array.isArray(d.timeline)) throw new Error(REVIEW.REPLAY_TEXT.noTimeline);
      if (!d.timeline.length) { setSt({text: REVIEW.REPLAY_TEXT.empty(day), box: REVIEW.REPLAY_TEXT.emptyBox(day), report: null, busy: false}); return; }
      if (!d.session_open) { setSt({text: REVIEW.REPLAY_TEXT.noOpen(day), box: REVIEW.REPLAY_TEXT.noOpen(day), report: null, busy: false}); return; }
      setPos(d.timeline.length - 1);
      setSt({text: REVIEW.replaySummary(d, day), box: '', report: d, busy: false});
    } catch (e) { setSt({text: REVIEW.REPLAY_TEXT.fail(e.message), box: REVIEW.REPLAY_TEXT.failBox(e.message), report: null, busy: false}); }
  };
  const report = st.report;
  const bars = useMemo(() => (report ? REVIEW.replayBars(report.timeline, pos, tf, report.session_open) : []), [report, pos, tf]);
  // T-1645: the old replay chart's indicator overlays (dashboard.js MIA_OVERLAYS), from the app's one indicator catalogue
  // and pane rules (components/chart/catalogue.js, pane-data.js paneDrawing), computed on the replayed bars only
  const [indOn, setIndOn] = useState(() => Object.fromEntries(REPLAY_OVERLAYS.map(d => [d.id, d.on])));
  const overlays = useMemo(() => paneDrawing(bars, null, {indOn, index: true}).overlays, [bars, indOn]);
  const download = () => {
    if (!report) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type: 'application/json'}));
    const a = document.createElement('a'); a.href = url; a.download = `nifty-replay-${report.session_date}.json`; a.click(); URL.revokeObjectURL(url);
  };
  return <section aria-label="Day replay" data-testid="backtest-day-replay"><h2 className="ui-sr">Day replay</h2>
    <div className={styles.tools}>
      <label>Session date <input type="date" aria-label="Session date" value={day} onChange={e => setDay(e.target.value)} /></label>
      <button type="button" className="ui-btn" data-testid="replay-load" disabled={st.busy} onClick={load}>Load session from Kite</button>
      <label>Chart timeframe <select aria-label="Chart timeframe" value={tf} onChange={e => setTf(Number(e.target.value))}>
        {REVIEW.REPLAY_TFS.map(([m, label]) => <option key={m} value={m}>{label}</option>)}</select></label>
      <button type="button" className="ui-btn" disabled={!report} onClick={download}>Download report</button>
    </div>
    {/* T-2532: what it replays and where it stands as glance rows; each sentence opens in the drawer */}
    <div role="status"><GlanceRows scope="replay" label="Day replay" rows={[
      {key: 'about', label: 'Replays', value: 'NIFTY, 5-minute', sentence: ABOUT},
      {key: 'state', testId: 'replay-summary', label: 'Chart', value: st.busy ? 'Loading…' : report ? 'Loaded' : st.box ? 'No chart' : 'Not loaded', sentence: st.text},
    ]} /></div>
    {st.box ? <p className={styles.empty} data-testid="replay-empty">{st.box}</p> : null}
    {report ? <>
      <label className={styles.tools}>Replay time <input type="range" aria-label="Replay time" min={0} max={Math.max(report.timeline.length - 1, 0)} value={pos} onChange={e => setPos(Number(e.target.value))} /></label>
      <div className={styles.tools} role="group" aria-label="Chart overlays" data-testid="replay-overlays">
        {REPLAY_OVERLAYS.map(d => <label key={d.id}><input type="checkbox" checked={Boolean(indOn[d.id])} data-overlay={d.id}
          onChange={e => setIndOn(o => ({...o, [d.id]: e.target.checked}))} /> {d.label}</label>)}
      </div>
      <PairedChart pair={{mode: 'single', single: {symbol: 'NIFTY 50', exchange: 'NSE', label: 'NIFTY', index: true}}} range="1D" timeframe={tf === 5 ? '5minute' : tf === 15 ? '15minute' : '60minute'}
        compact paneHeight={300} testId="replay-chart" panes={{single: {key: `replay:${report.session_date}:${tf}`, closed: bars, candles: bars, lines: [], overlays, title: '', label: `NIFTY ${report.session_date}`, emptyText: 'No candles.'}}} />
      <p className={styles.note} style={{whiteSpace: 'pre-wrap'}} data-testid="replay-detail">{REVIEW.replayDetail(report.timeline[pos])}</p>
    </> : null}
  </section>;
}
