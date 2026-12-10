'use client';
import { useContext, useEffect, useState } from 'react';
import s from './MarketInsight.module.css';
import { INSIGHT_QUERIES, useInsight } from '@/hooks/useMarketInsight';
import { BtnGroup, BuildupPill, DataStateBar, Panel, PageSpotContext, pageSpotOf } from './ui';
import EmptyState from '@/components/ui/EmptyState';
import { DASH, isNum, lakhs, price, strike as fmtStrike } from './lib/format';
import { dayWords } from '@/lib/ist-format';
import { exactMoney, fixed } from '@/lib/ui-core/money.js';
import { BUILDUP_KEYS, buildupLabel, chipTone } from './lib/labels';
import Icon from '@/components/ui/Icon';
import { indexName } from '@/lib/indices';

// Original strike_lab.js (STRIKE BUILDUP LAB): pair badge with market-closed tag, Live / Historical, date picker,
// ±5 / ±7 / ±10 strikes, All / CE / PE filter, quadrant legend with counts, one OI-change % vs price-change % bubble
// chart per symbol (bubble size = volume, ATM halo, strike label), playback (play / pause, LIVE, time slider,
// scrubbed time) and the hover card (LTP, OI, OI change, volume, sentiment). Classes are the service's (with its
// materiality threshold); a contract without a class is counted as Unclassified, never re-classed here.

export function countBuildups(strikes) {
  const out = Object.fromEntries([...BUILDUP_KEYS, 'UNCLASSIFIED'].map(k => [k, 0]));
  (strikes || []).forEach(x => { out[BUILDUP_KEYS.includes(x.buildup_type) ? x.buildup_type : 'UNCLASSIFIED'] += 1; });
  return out;
}

export const filterSide = (strikes, filter) => (filter === 'ALL' ? strikes || [] : (strikes || []).filter(x => x.option_type === filter));

export function QuadrantChart({ strikes, symbol, onPick, emptyText }) {
  if (!strikes.length) return <EmptyState state="waiting" what="strike data" reason={emptyText} />;
  const W = 560, H = 400, m = { t: 30, r: 35, b: 40, l: 50 }, iw = W - m.l - m.r, ih = H - m.t - m.b;
  let mo = 15, mp = 25;
  strikes.forEach(x => { mo = Math.max(mo, Math.abs(x.oi_pchange || 0)); mp = Math.max(mp, Math.abs(x.price_pchange || 0)); });
  mo = Math.min(150, Math.ceil((mo * 1.15) / 5) * 5); mp = Math.min(200, Math.ceil((mp * 1.15) / 10) * 10);
  const fx = v => m.l + ((v + mo) / (2 * mo)) * iw, fy = v => m.t + ((mp - v) / (2 * mp)) * ih;
  const vols = strikes.map(x => (isNum(x.volume) ? x.volume : 0));
  const vmin = Math.min(...vols), vmax = Math.max(...vols, vmin + 1);
  const r = v => Math.round(9 + ((v - vmin) / (vmax - vmin)) * 15);
  const tone = t => ({ bull: 'var(--buy-text)', bear: 'var(--sell-text)', cover: 'var(--hold-text)', unwind: 'var(--watch-text)' }[t] || 'var(--muted)');
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={s.chart} role="img" aria-label={`${indexName(symbol)} strike quadrant`}>
      <text x={m.l + 10} y={m.t + 16} fontSize="12" fill="var(--hold-text)" opacity="0.6">Short covering</text>
      <text x={m.l + iw - 10} y={m.t + 16} fontSize="12" textAnchor="end" fill="var(--buy-text)" opacity="0.6">Long buildup</text>
      <text x={m.l + 10} y={m.t + ih - 10} fontSize="12" fill="var(--watch-text)" opacity="0.6">Long unwinding</text>
      <text x={m.l + iw - 10} y={m.t + ih - 10} fontSize="12" textAnchor="end" fill="var(--sell-text)" opacity="0.6">Short buildup</text>
      {[-mo / 2, 0, mo / 2].map(t => <g key={`x${t}`}><line x1={fx(t)} x2={fx(t)} y1={m.t} y2={m.t + ih} stroke="var(--border-strong)" strokeDasharray={t ? '3,3' : undefined} />
        <text x={fx(t)} y={m.t + ih + 16} fontSize="10" textAnchor="middle" fill="var(--muted)">{t > 0 ? '+' : ''}{Math.round(t)}%</text></g>)}
      {[-mp / 2, 0, mp / 2].map(t => <g key={`y${t}`}><line x1={m.l} x2={m.l + iw} y1={fy(t)} y2={fy(t)} stroke="var(--border-strong)" strokeDasharray={t ? '3,3' : undefined} />
        <text x={m.l - 6} y={fy(t) + 4} fontSize="10" textAnchor="end" fill="var(--muted)">{t > 0 ? '+' : ''}{Math.round(t)}%</text></g>)}
      <text x={m.l + iw / 2} y={H - 6} fontSize="11" textAnchor="middle" fill="var(--muted)">OI change % →</text>
      <text x={12} y={m.t + ih / 2} fontSize="11" textAnchor="middle" fill="var(--muted)" transform={`rotate(-90 12 ${m.t + ih / 2})`}>Price change % →</text>
      {strikes.map((x, i) => {
        const rad = r(isNum(x.volume) ? x.volume : 0);
        const b = buildupLabel(x.buildup_type, x.option_type);
        return (
          <g key={`${x.strike}-${x.option_type}-${i}`} transform={`translate(${fx(x.oi_pchange || 0)}, ${fy(x.price_pchange || 0)})`}
            onMouseEnter={() => onPick && onPick(x)} onClick={() => onPick && onPick(x)} style={{ cursor: 'pointer' }}>
            <title>{`${fmtStrike(x.strike)} ${x.option_type} · ${b.name} · price ${x.price_pchange}% · OI ${x.oi_pchange}%`}</title>
            {x.is_atm && <circle r={rad + 5} fill="none" stroke="var(--watch-text)" strokeDasharray="3,2" strokeWidth="2" />}
            <circle r={rad} fill={tone(b.tone)} fillOpacity="0.35" stroke={x.option_type === 'CE' ? 'var(--hold-text)' : 'var(--sell-text)'} />
            <text y={rad + 12} fontSize="9" textAnchor="middle" fill="var(--text)">{fmtStrike(x.strike)} {x.option_type}</text>
          </g>
        );
      })}
    </svg>
  );
}

export function StrikeCard({ x }) {
  if (!x) return <p className={`${s.tiny} ${s.muted}`}>Hover or tap a bubble for its numbers.</p>;
  return (
    <div className={s.hud}>
      <span className="ui-chip">{x.option_type}</span><strong>{fmtStrike(x.strike)}</strong>{x.is_atm ? <span className="ui-chip" data-tone="act">ATM strike</span> : null}<BuildupPill value={x.buildup_type} side={x.option_type} />
      <span>LTP (price): <b>{exactMoney(x.ltp)} ({x.price_pchange >= 0 ? '+' : ''}{x.price_pchange}%)</b></span>
      <span>Open interest: <b>{lakhs(x.oi)} ({x.oi_pchange >= 0 ? '+' : ''}{x.oi_pchange}%)</b></span>
      <span>OI change: <b>{lakhs(x.oi_chg, { sign: true })}</b></span>
      <span>Traded volume: <b>{lakhs(x.volume)}</b></span>
      <span>Reading: <b>{x.sentiment_label || 'No class (zero change or below the materiality threshold)'}</b></span>
    </div>
  );
}

export function StrikeLabView(p) {
  const pageSpot = useContext(PageSpotContext);   // T-4191: the page's one spot
  const { symbols, mode, setMode, range, setRange, filter, setFilter, dates, date, setDate, cols, idx, setIdx, playing, setPlaying, isOpen, session, now } = p;
  const [picked, setPicked] = useState(null);
  const strikesOf = c => (mode === 'LIVE' ? c.live?.data?.strikes || [] : (c.timeline?.data?.timeline || [])[Math.min(idx, (c.timeline?.data?.timeline || []).length - 1)]?.strikes || []);
  const all = cols.flatMap(c => filterSide(strikesOf(c), filter));
  const counts = countBuildups(all);
  const tl = cols[0]?.timeline?.data?.timeline || [];
  const slot = tl[Math.min(idx, tl.length - 1)];
  const scrubText = mode === 'LIVE' ? (isOpen ? 'LIVE' : 'MARKET CLOSED') : slot ? `${dayWords(date) || ''} ${slot.time}` : `${dayWords(date) || ''} (no data)`;   // T-4052: a day in words, never an ISO date
  return (
    <div className={s.column}>
      <Panel title="Strike buildup lab" actions={<span className={s.headerGroup}>
        <span className="ui-chip" data-tone={chipTone(isOpen ? 'live' : 'neutral')}>{symbols.map(x => indexName(x)).join(' & ')}</span>{!isOpen && <span className="ui-chip">MARKET CLOSED</span>}</span>}>
        <div className={s.headerGroup}>
          <BtnGroup label="Lab mode" value={mode} onChange={setMode} options={[['LIVE', isOpen ? 'Live' : 'Live (closed)'], ['HISTORICAL', 'Historical']]} />
          {mode === 'HISTORICAL' && <select className={s.select} aria-label="Historical date" value={date || ''} onChange={e => setDate(e.target.value)}>
            {(dates.length ? dates : ['']).map(d => <option key={d} value={d}>{d ? dayWords(d) || d : 'No dates found'}</option>)}</select>}
          <BtnGroup label="Lab strike range" value={range} onChange={setRange} options={[[5, '±5 strikes'], [7, '±7 strikes'], [10, '±10 strikes']]} />
          <BtnGroup label="Lab contract filter" value={filter} onChange={setFilter} options={[['ALL', 'All (CE + PE)'], ['CE', 'Calls (CE)'], ['PE', 'Puts (PE)']]} />
        </div>
        <div className={s.headerGroup}>
          {BUILDUP_KEYS.map(k => <span className="ui-chip" key={k} data-tone={chipTone(buildupLabel(k).tone)}>{buildupLabel(k).name}: {counts[k]}</span>)}
          <span className="ui-chip" title="Zero change or below the materiality threshold">Unclassified: {counts.UNCLASSIFIED}</span>
        </div>
        {cols[0]?.live?.data?.buildup_materiality || cols[0]?.timeline?.data?.buildup_materiality ? (() => {
          const mt = cols[0].live?.data?.buildup_materiality || cols[0].timeline?.data?.buildup_materiality;
          // T-4310 item 4 (live 20 Nov: 'price change >= 0.00% and OI change >= 0.00%' so every strike was classed): a zero floor is said as none
          const noFloor = !(Number(mt.min_price_change_pct) > 0) && !(Number(mt.min_oi_change_pct) > 0);
          if (noFloor) return <p className={s.caveat} data-testid="lab-no-floor">No floor: any price or open-interest move, however small, is classed by its direction (<span title={mt.source || undefined}>set so in the settings</span>), so almost every strike gets a class. Change since the first snapshot of the session.</p>;
          return <p className={s.caveat}>Class threshold: price change ≥ {fixed(mt.min_price_change_pct, 2)}% and OI change ≥ {fixed(mt.min_oi_change_pct, 2)}% (<span title={mt.source || undefined}>fixed floors from the settings</span>). Change since the first snapshot of the session.</p>;
        })() : null}
      </Panel>
      <div className={s.dual}>
        {cols.map((c, i) => {
          const q = mode === 'LIVE' ? c.live : c.timeline;
          const list = filterSide(strikesOf(c), filter);
          const head = mode === 'LIVE' ? c.live?.data : (c.timeline?.data?.timeline || [])[Math.min(idx, (c.timeline?.data?.timeline || []).length - 1)];
          return (
            <Panel key={symbols[i]} title={`${indexName(symbols[i])} strike quadrant`} actions={<span className={s.small}>ATM: {fmtStrike(head?.atm_strike)} · Spot: {price(mode === 'LIVE' ? pageSpotOf(pageSpot, symbols[i], head?.spot_price) : head?.spot_price, 1)}{head?.time ? ` · ${head.time}` : ''}</span>}>
              <DataStateBar data={q?.data} error={q?.error} loading={q?.loading} session={session} now={now} />
              <QuadrantChart strikes={list} symbol={symbols[i]} onPick={setPicked}
                emptyText={mode === 'HISTORICAL' ? `No recorded strike snapshots for ${dayWords(date) || 'this date'}` : (q?.data?.reason || 'Waiting for live strike data (updates while the NSE F&O session is open)')} />
              {head?.skipped_contracts ? <p className={s.caveat}>{head.skipped_contracts} contracts left out (missing price, OI or start OI).</p> : null}
            </Panel>
          );
        })}
      </div>
      <StrikeCard x={picked} />
      <Panel title="Playback">
        <div className={s.headerGroup}>
          <button type="button" className={s.btn} disabled={!tl.length} onClick={() => { if (mode === 'LIVE') setMode('HISTORICAL'); setPlaying(!playing); }}><Icon name={playing ? 'pause' : 'play'} size={13} /> {playing ? 'Pause' : 'Play'}</button>
          <button type="button" className={s.btn} aria-pressed={mode === 'LIVE'} onClick={() => { setPlaying(false); setMode('LIVE'); }}>● LIVE</button>
          {/* T-913: the slider ends are the recorded snapshot times; with no snapshots there is no time to show */}
          <span className={s.tiny}>{tl[0]?.time || DASH}</span>
          <input type="range" className={s.slider} style={{ maxWidth: 420 }} min={0} max={Math.max(0, tl.length - 1)} value={Math.min(idx, Math.max(0, tl.length - 1))}
            aria-label="Snapshot time" onChange={e => { setPlaying(false); if (mode === 'LIVE') setMode('HISTORICAL'); setIdx(Number(e.target.value)); }} disabled={!tl.length} />
          <span className={s.tiny}>{tl[tl.length - 1]?.time || DASH}</span>
          <span className="ui-chip"><Icon name="clock" size={12} /> {scrubText}</span>
        </div>
      </Panel>
    </div>
  );
}

export default function StrikeLabTab({ symbols, session, now }) {
  const isOpen = Boolean(session?.is_market_open);
  const [mode, setMode] = useState(isOpen ? 'LIVE' : 'HISTORICAL');
  const [range, setRange] = useState(5);
  const [filter, setFilter] = useState('ALL');
  const [date, setDate] = useState(null);
  const [idx, setIdx] = useState(Number.MAX_SAFE_INTEGER);
  const [playing, setPlaying] = useState(false);
  const datesQ = useInsight(INSIGHT_QUERIES.buildupDates(symbols[0]));
  const dates = datesQ.data?.dates || [];
  useEffect(() => { if (!date && dates.length) setDate(dates[0]); }, [dates, date]);
  // T-4191 (live 19 Nov: NIFTY FPI 150 page, a second panel "strike quadrant" drew NIFTY 50's strikes): an index in no
  // pair is read alone; the second column exists, and is read, only for a pair
  const pair = symbols.length > 1;
  const live1 = useInsight(INSIGHT_QUERIES.buildupStrikes(symbols[0], range, mode === 'LIVE'));
  const live2 = useInsight(INSIGHT_QUERIES.buildupStrikes(symbols[1], range, mode === 'LIVE' && pair));
  const tl1 = useInsight(INSIGHT_QUERIES.buildupTimeline(symbols[0], range, date, mode === 'LIVE' ? 60000 : 0));
  const tl2 = useInsight(INSIGHT_QUERIES.buildupTimeline(symbols[1], range, date, mode === 'LIVE' ? 60000 : 0, pair));
  const steps = (tl1.data?.timeline || []).length;
  useEffect(() => {
    if (!playing || !steps) return undefined;
    const id = setInterval(() => setIdx(i => (i >= steps - 1 ? 0 : i + 1)), 900);
    return () => clearInterval(id);
  }, [playing, steps]);
  return <StrikeLabView {...{ symbols, mode, setMode, range, setRange, filter, setFilter, dates, date, setDate: d => { setDate(d); setIdx(Number.MAX_SAFE_INTEGER); },
    cols: pair ? [{ live: live1, timeline: tl1 }, { live: live2, timeline: tl2 }] : [{ live: live1, timeline: tl1 }], idx, setIdx, playing, setPlaying, isOpen, session, now }} />;
}
