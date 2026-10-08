'use client';
// T-394.2 status strip (shell v2): the page name once, the phase with its next boundary, the IST clock, Kite + quote
// age, the data source when it is not Kite, the mode (SHADOW · forwarding OFF · no orders), Read-only from the
// server's flag, and Learn / Tour / Refresh / density as visibly button-styled controls. Pure props, so it is tested
// with fixed inputs. Read-only: nothing here changes a mode, an approval, a setting or an order.
import {useState} from 'react';
import {refreshedAgo} from '@/lib/ist-format';
import Icon from '../ui/Icon';
import styles from './ShellV2.module.css';
import {countdown, dataSourcePill, kiteView, modeView, shellPhase} from './model';
import {auctionWhy, phaseWhy, quoteWhy, TOUR, WHY} from './teaching';

const TZ = 'Asia/Kolkata';
/** "11:42:07" and "Wed 7 Oct" in IST. */
export function istStripClock(now) {
  if (!Number.isFinite(now)) return {time: '', day: ''};
  const d = new Date(now);
  const time = d.toLocaleTimeString('en-GB', {timeZone: TZ, hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit'});
  const day = d.toLocaleDateString('en-GB', {timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short'}).replace(',', '');
  return {time, day};
}

/** Everything the strip shows, from the status hook's state and the clock. Pure. */
export function stripView(status, now) {
  const ctx = status?.context || null;
  const loading = status?.session === undefined;
  const phase = loading ? null : shellPhase({server: status.session, config: ctx, now});
  return {
    loading,
    phase,
    countdown: phase && phase.id !== 'UNVERIFIED' ? countdown(status.session, status.sessionAt, now) : null,
    kite: kiteView({kite: status?.kite, machine: ctx?.machine ?? null, phase, stamps: status?.stamps, staleSeconds: ctx?.staleSeconds ?? null, now}),
    data: dataSourcePill(status?.selection),
    mode: status?.overview === undefined ? {text: 'mode …', tone: 'info'} : modeView(status.overview),
    readOnly: ctx?.readOnly === true,
  };
}

function Why({id, open, onToggle, label}) {
  return (
    <button type="button" className={styles.why} aria-expanded={open === id} aria-controls="shell-why"
      onClick={() => onToggle(open === id ? null : id)} aria-label={`Why: ${label}`}>why?</button>
  );
}

export default function Strip({pageName, status, now, learn, onLearn, density, onDensity, onRefresh, refreshedAt}) {
  const [why, setWhy] = useState(null);
  const [tour, setTour] = useState(false);
  const v = stripView(status, now);
  const clock = istStripClock(now);
  const ctx = status?.context || null;
  const whyText = {
    phase: v.phase ? phaseWhy(v.phase, ctx) : '',
    auction: v.phase ? auctionWhy(v.phase, ctx) : '',
    kite: `${WHY.kite} ${quoteWhy(ctx?.staleSeconds ?? null)}`,
    data: v.data ? `${WHY.data} ${v.data.detail}` : '',
    mode: WHY.mode,
    readOnly: WHY.readOnly,
  };
  const frozen = v.phase && (v.phase.id === 'AUCTION');
  return (
    <div className={styles.strip} role="region" aria-label="Status" data-testid="shell-strip">
      <div className={styles.stripLine}>
        {pageName ? <span className={styles.page} data-testid="shell-page-name">{pageName}</span> : null}
        <span className={styles.pill} data-tone={v.phase?.tone || 'info'} data-chip="phase" data-phase={v.phase?.id || 'LOADING'}>
          {v.loading ? 'Session …' : v.phase.label}{v.countdown ? <span className={styles.dim}> · {v.countdown.text}</span> : null}
        </span>
        {v.phase ? <Why id="phase" open={why} onToggle={setWhy} label="session phase" /> : null}
        {frozen ? <Why id="auction" open={why} onToggle={setWhy} label="auction freeze" /> : null}
        <time className={styles.clock} data-chip="clock" dateTime={Number.isFinite(now) ? new Date(now).toISOString() : undefined}>
          {clock.time}{clock.time ? <span className={styles.dim}> IST · {clock.day}</span> : null}
        </time>
      </div>
      <div className={styles.stripLine}>
        <span className={styles.pill} data-tone={v.kite.tone} data-chip="kite">{v.kite.text}</span>
        <Why id="kite" open={why} onToggle={setWhy} label="Kite and quote age" />
        {v.data ? <><span className={styles.pill} data-tone={v.data.tone} data-chip="data">{v.data.text}</span>
          <Why id="data" open={why} onToggle={setWhy} label="data source" /></> : null}
        <span className={styles.pill} data-tone={v.mode.tone} data-chip="mode">{v.mode.text}</span>
        <Why id="mode" open={why} onToggle={setWhy} label="SHADOW mode" />
        {v.readOnly ? <><span className={styles.pill} data-tone="decide" data-chip="read-only">Read-only (LAN)</span>
          <Why id="readOnly" open={why} onToggle={setWhy} label="read-only" /></> : null}
        <span className={styles.grow} />
        <div className={styles.controls}>
          <button type="button" className={styles.btn} aria-pressed={learn} onClick={onLearn} data-control="learn">Learn {learn ? 'ON' : 'OFF'}</button>
          <button type="button" className={styles.btn} aria-expanded={tour} aria-controls="shell-tour" onClick={() => setTour((x) => !x)} data-control="tour">Tour</button>
          <button type="button" className={styles.btn} onClick={onRefresh} disabled={status?.busy} data-control="refresh"
            aria-label="Refresh this page's data (read-only)" title="Re-read the data on this page and the status above. Read-only: nothing is changed.">
            <Icon name="refresh" size={14} /> <span>{refreshedAt && Number.isFinite(now) ? refreshedAgo(refreshedAt, now) : 'Refresh'}</span>
          </button>
          <div className={styles.seg} role="group" aria-label="Display density">
            <button type="button" aria-pressed={density === 'comfort'} onClick={() => onDensity('comfort')}>Comfort</button>
            <button type="button" aria-pressed={density === 'compact'} onClick={() => onDensity('compact')}>Compact</button>
          </div>
        </div>
      </div>
      {why && whyText[why] ? <p id="shell-why" className={styles.whyText} role="note">{whyText[why]}</p> : null}
      {learn ? (
        <ul className={styles.learn} aria-label="Learn: what the strip says">
          {v.phase ? <li><b>Phase.</b> {whyText.phase}</li> : null}
          <li><b>Kite.</b> {whyText.kite}</li>
          <li><b>Mode.</b> {WHY.mode}</li>
          {v.readOnly ? <li><b>Read-only.</b> {WHY.readOnly}</li> : null}
        </ul>
      ) : null}
      {tour ? (
        <ol id="shell-tour" className={styles.tour} aria-label="Tour of the status strip">
          {TOUR.map(([h, text]) => <li key={h}><b>{h}.</b> {text}</li>)}
        </ol>
      ) : null}
    </div>
  );
}
