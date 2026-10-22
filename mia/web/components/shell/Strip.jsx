'use client';
// T-394.2 status strip (shell): the page name once, the phase with its next boundary, Kite + quote
// age, the data source when it is not Kite, the mode (settings overview on System/Settings, else the readiness read), and
// server's flag, and Learn / Tour / Refresh / density as visibly button-styled controls. Pure props, so it is tested
// with fixed inputs. Read-only: nothing here changes a mode, an approval, a setting or an order.
// T-983: status and controls live in the shell footer; the top bar contains page tabs and the live clock.
import {useState} from 'react';
import Link from 'next/link';
import {readinessLine} from '@/components/dashboard/model';
import {ALERT_FOCUS_EVENT, alertsHref, useAlertCount, useAlertFocusId} from '../alerts-global/alert-count';
import {istClock, istDateWeekday, refreshedAgo, timestampAge} from '@/lib/ist-format';
import Icon from '../ui/Icon';
import fx from '../alerts-global/fx';
import {useSoundToggle} from '../alerts-global/sound-toggle';
import styles from './Shell.module.css';
import {countdown, dataSourcePill, kiteView, modeView, phaseShort, readinessModeView, shellPhase} from './model';
import {auctionWhy, phaseWhy, quoteWhy, TOUR, WHY} from './teaching';

/** "11:42:07" and "Wed 7 Oct" in IST. */
export function istStripClock(now) {
  if (!Number.isFinite(now)) return {time: '', day: ''};
  return {time: istClock(now, true), day: istDateWeekday(now) || ''};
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
    // T-1291: pages without the settings overview (T-1266) take the mode from the readiness read every page has.
    mode: status?.overviewNotRequested ? readinessModeView(status?.today)
      : status?.overview === undefined ? {text: 'mode …', tone: 'info'} : modeView(status.overview),
  };
}

function Why({id, open, onToggle, label}) {
  return (
    <button type="button" className={styles.why} aria-expanded={open === id} aria-controls="shell-why"
      onClick={() => onToggle(open === id ? null : id)} aria-label={`Why: ${label}`}><span className={styles.whyWord}>why</span>?</button>
  );
}

/**
 * T-607: a status pill. From 1280 px (the one-row header) it shows an icon and the short form; the full text stays in the
 * DOM for screen readers, in the tooltip and in "why?". Tablets show the full text; phones use a compact form that retains forwarding state. A warning keeps its
 * tone and its word (EXPIRED, STALE, UNVERIFIED, REMOTE) in the short form, so nothing is dropped.
 */
function Pill({chip, tone, icon, short, phone, full, children, ...rest}) {
  // a phone (compact) text of its own also needs the short / phone spans, even when the short form equals the full text
  const shortened = (Boolean(short) && short !== full) || (Boolean(phone) && phone !== full);
  return (
    <span className={styles.pill} data-tone={tone} data-chip={chip} title={full} aria-label={full} {...rest}>
      <Icon name={icon} size={13} className={styles.pillIcon} />
      {shortened ? <span className={styles.pillShort} aria-hidden="true">{short || full}</span> : null}
      {shortened ? <span className={styles.pillPhone} aria-hidden="true">{phone || short}</span> : null}
      <span className={shortened ? styles.pillFull : undefined}>{children || full}</span>
    </span>
  );
}

// T-909 (owner 17 Oct): the app's ONE sound control, on every page: on / off only (the system volume decides loudness).
// "Enable sound" when the browser still blocks audio after a reload: that click is the browser's audio gesture. The three
// labels share one grid cell, so the button keeps one width in every state (no layout shift). In the one-row header
// (>= 1280 px) it shows the short words next to the speaker icon, so it does not push pages into More; the full words
// stay its accessible name and tooltip. Hidden on the phone with the other controls (the phone never sounds, T-394
// section 7). CRITICAL banners and flashes never depend on it.
const SHORT = {on: 'On', off: 'Off', blocked: 'Enable'};
const SOUND_STATES = [['on', {muted: false, ready: true}], ['off', {muted: true, ready: true}], ['blocked', {muted: false, ready: false}]]
  .map(([k, st]) => [k, fx.soundButton(st).text, SHORT[k]]);
export function SoundButton() {
  const b = useSoundToggle();
  return (
    <button type="button" className={`${styles.btn} ${styles.sound}`} data-control="sound" data-sound={b.state} data-sound-toggle=""
      data-live={b.attached ? 'true' : 'false'} aria-pressed={b.pressed} aria-label={b.text} title={b.title} onClick={b.onClick}>
      <Icon name="sound" size={14} className={styles.soundIcon} />
      <span className={styles.soundText} aria-hidden="true">
        {SOUND_STATES.map(([k, text]) => <span key={k} data-now={k === b.state ? '' : undefined}>{text}</span>)}
      </span>
      <span className={`${styles.soundText} ${styles.soundShort}`} aria-hidden="true">
        {SOUND_STATES.map(([k, , short]) => <span key={k} data-now={k === b.state ? '' : undefined}>{short}</span>)}
      </span>
    </button>
  );
}


/** T-1141: the Kite stream (the signal engine's one WebSocket), from /api/shell/stream. Pure. */
export function wsView(stream) {
  if (stream === undefined) return {text: 'WS …', short: 'WS …', tone: 'info', title: 'Reading the Kite stream'};
  if (!stream || stream.state === 'unreadable') return {text: 'WS ?', short: 'WS ?', tone: 'action', title: `Kite stream unreadable${stream?.reason ? `: ${stream.reason}` : ''}`};
  if (stream.connected) {
    const age = Number.isFinite(stream.lastTickAgeS) ? ` · last tick ${stream.lastTickAgeS} s ago` : '';
    return {text: 'WS', short: 'WS', tone: 'ok', title: `Kite stream connected · ${stream.subscribed ?? '?'} symbols${age}`};
  }
  return {text: 'WS down', short: 'WS down', tone: 'critical', title: `Kite stream ${stream.state || 'not connected'}`};
}

/** T-1141: incoming alerts from any page (the count the alert banner already holds). */
// T-1261: the link names the alert to focus (?focus=); a click while the Desk is already open also tells the Desk page,
// which forwards it into its frame (the page stays mounted when only the query changes).
export function AlertsButton() {
  const n = useAlertCount();
  const id = useAlertFocusId();
  const onClick = () => { try { window.dispatchEvent(new CustomEvent(ALERT_FOCUS_EVENT, {detail: {id: id || 'latest'}})); } catch { /* the link still opens the Desk */ } };
  return (
    <Link href={alertsHref(id)} prefetch={false} onClick={onClick} data-focus-id={id || 'latest'} className={`${styles.pill} ${styles.headLink}`} data-chip="alerts" data-tone={n ? 'critical' : 'info'}
      aria-label={n ? `${n} alert${n === 1 ? '' : 's'} waiting: open the Desk` : 'No alerts waiting: open the Desk'} title="Incoming alerts (Desk)">
      <Icon name="bell" size={13} className={styles.pillIcon} /><span className={styles.alertsWord}>Alerts</span>{n ? <b>{n}</b> : null}
    </Link>
  );
}

/** T-1141 (owner 20 Oct): the top bar's right side: market state, time, Kite, WS, sound and alerts, on every page. */
export function HeaderStatus({status, now}) {
  const v = stripView(status, now);
  const ws = wsView(status?.stream);
  const clock = istStripClock(now);
  const phaseFull = v.loading ? 'Session …' : `${v.phase.label}${v.countdown ? ` · ${v.countdown.text}` : ''}`;
  return (
    <div className={styles.headerStatus} data-testid="shell-header-status">
      {/* one link (one tab stop) to the System page, where each of the three is explained in full */}
      <Link href="/system" prefetch={false} className={styles.headLink} aria-label={`${phaseFull} · ${v.kite.title || v.kite.text} · ${ws.title}: open System`}>
        <Pill chip="phase" tone={v.phase?.tone || 'info'} data-phase={v.phase?.id || 'LOADING'} icon="pulse"
          short={v.loading ? phaseFull : phaseShort(v.phase)} full={phaseFull} />
        {/* compact form (below 1536 px and on phones): 'Kite' when fine, the warning's words otherwise */}
        <Pill chip="kite" tone={v.kite.tone} icon="bolt" short={v.kite.short} phone={v.kite.tone === 'ok' ? 'Kite' : /unreadable/i.test(v.kite.short || '') ? 'Kite ?' : String(v.kite.short || '').split(' (')[0]}
          full={v.kite.title || v.kite.text} />
        <Pill chip="ws" tone={ws.tone} icon="stream" short={ws.short} phone="WS" full={ws.title}>{ws.text}</Pill>
      </Link>
      <SoundButton />
      <AlertsButton />
      {/* a fixed-width placeholder until the clock starts, so the bar never shifts on load */}
      <time className={styles.headerClock} data-chip="clock" dateTime={Number.isFinite(now) ? new Date(now).toISOString() : undefined}
        title={clock.time ? `${clock.time} IST · ${clock.day}` : undefined}>
        {clock.time || '--:--:--'}<span className={styles.dim}> IST<span className={styles.clockDay}>{clock.day ? ` · ${clock.day}` : ''}</span></span>
      </time>
    </div>
  );
}

export default function Strip({pageName, pageInNav = false, status, now, learn, onLearn, density, onDensity, onRefresh, refreshedAt, onHelp}) {
  const [why, setWhy] = useState(null);
  const [tour, setTour] = useState(false);
  const v = stripView(status, now);
  const ctx = status?.context || null;
  const whyText = {
    phase: v.phase ? phaseWhy(v.phase, ctx) : '',
    auction: v.phase ? auctionWhy(v.phase, ctx) : '',
    kite: `${WHY.kite} ${quoteWhy(ctx?.staleSeconds ?? null)}`,
    data: v.data ? `${WHY.data} ${v.data.detail}` : '',
    mode: WHY.mode,
  };
  const phaseFull = v.loading ? 'Session …' : `${v.phase.label}${v.countdown ? ` · ${v.countdown.text}` : ''}`;
  // T-607: "why?" opens with the pill's full text first, since the one-row header shows the short form
  const whyFull = {phase: phaseFull, auction: phaseFull, kite: v.kite.text, data: v.data?.text || '', mode: v.mode.text};
  const frozen = v.phase && (v.phase.id === 'AUCTION');
  const refreshText = refreshedAt && Number.isFinite(now) ? refreshedAgo(refreshedAt, now) : 'Refresh';
  const panel = Boolean(why && whyText[why]) || learn || tour;
  return (
    <>
      <div className={styles.strip} role="region" aria-label="Status" data-testid="shell-strip">
        <div className={styles.stripLine}>
          {pageName ? <span className={pageInNav ? `${styles.page} ${styles.pageNav}` : styles.page} data-testid="shell-page-name">{pageName}</span> : null}
          {v.data ? <><Pill chip="data" tone={v.data.tone} icon="layers" short={v.data.short} full={v.data.text} />
            <Why id="data" open={why} onToggle={setWhy} label="data source" /></>
            : <><span className={`${styles.pill} ${styles.pillReserve}`} data-chip="data" aria-hidden="true">Data source</span>
              <span className={styles.whyReserve} aria-hidden="true" /></>}
          <Pill chip="mode" tone={v.mode.tone} icon="settings" short={v.mode.short} phone={v.mode.phone} full={v.mode.text} />
          <Why id="mode" open={why} onToggle={setWhy} label="SHADOW mode" />
          {/* T-1141: readiness lives here once (the Dashboard no longer repeats it) */}
          {status?.today === undefined ? <span className={`${styles.pill} ${styles.pillReserve}`} data-chip="system" aria-hidden="true">System …</span>
            : (() => { const r = readinessLine(status.today); return <Link href="/system" prefetch={false} className={styles.headLink}><Pill chip="system" tone={r.tone === 'critical' ? 'critical' : r.tone === 'action' ? 'action' : 'ok'} icon="info" short={r.text.split(' · ')[0]} full={r.text} /></Link>; })()}
          <span className={styles.grow} />
          <div className={styles.controls}>
            {/* T-607: between 1280 and 1439 px these controls show an icon (the name stays the label and the tooltip) */}
            <button type="button" className={styles.btn} aria-pressed={learn} onClick={onLearn} data-control="learn" aria-label={`Learn ${learn ? 'ON' : 'OFF'}`}
              title={`Learn ${learn ? 'ON' : 'OFF'}: plain-words notes on what the strip says`}>
              <Icon name="info" size={14} className={styles.ctlIcon} /><span className={styles.ctlText}>Learn {learn ? 'ON' : 'OFF'}</span></button>
            <button type="button" className={styles.btn} aria-expanded={tour} aria-controls="shell-tour" onClick={() => setTour((x) => !x)} data-control="tour"
              aria-label="Tour" title="Tour of the status strip"><Icon name="play" size={14} className={styles.ctlIcon} /><span className={styles.ctlText}>Tour</span></button>
            <button type="button" className={styles.btn} onClick={onHelp} data-control="help" aria-label="Help" title="Help with page navigation">
              <Icon name="info" size={14} className={styles.ctlIcon} /><span className={styles.ctlText}>Help</span></button>
            <button type="button" className={styles.btn} onClick={onRefresh} disabled={status?.busy} data-control="refresh"
              aria-label="Refresh this page's data (read-only)" title={timestampAge(refreshedAt, now).title || `${refreshText}. Re-read the data on this page and the status above. Read-only: nothing is changed.`}>
              <Icon name="refresh" size={14} /> <span className={styles.refreshText}>{refreshText}</span>
            </button>
            <div className={styles.seg} role="group" aria-label="Display density">
              <button type="button" aria-pressed={density === 'comfort'} onClick={() => onDensity('comfort')} aria-label="Comfort" title="Comfort: larger rows">
                <Icon name="grid" size={14} className={styles.ctlIcon} /><span className={styles.ctlText}>Comfort</span></button>
              <button type="button" aria-pressed={density === 'compact'} onClick={() => onDensity('compact')} aria-label="Compact" title="Compact: denser rows">
                <Icon name="list" size={14} className={styles.ctlIcon} /><span className={styles.ctlText}>Compact</span></button>
            </div>
          </div>
        </div>
      </div>
      {panel ? (
        <div className={styles.panels}>
          {why && whyText[why] ? <p id="shell-why" className={styles.whyText} role="note"><b>{whyFull[why]}.</b> {whyText[why]}</p> : null}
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
      ) : null}
    </>
  );
}
