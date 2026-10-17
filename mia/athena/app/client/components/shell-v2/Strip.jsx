'use client';
// T-394.2 status strip (shell v2): the page name once, the phase with its next boundary, the IST clock, Kite + quote
// age, the data source when it is not Kite, the mode (SHADOW · forwarding OFF · no orders), and
// server's flag, and Learn / Tour / Refresh / density as visibly button-styled controls. Pure props, so it is tested
// with fixed inputs. Read-only: nothing here changes a mode, an approval, a setting or an order.
// T-607 (user 9 Oct): from 1280 px the strip shares ONE row with the navigation (ShellV2.module.css): pills show an icon
// and a short form (the full text stays in the tooltip, for screen readers and in "why?"); the clock and controls sit right.
import {useState} from 'react';
import {refreshedAgo, timestampAge} from '@/lib/ist-format';
import Icon from '../ui/Icon';
import fx from '../alerts-global/fx';
import {useSoundToggle} from '../alerts-global/sound-toggle';
import styles from './ShellV2.module.css';
import {countdown, dataSourcePill, kiteView, modeView, phaseShort, shellPhase} from './model';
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
  const shortened = Boolean(short) && short !== full;
  return (
    <span className={styles.pill} data-tone={tone} data-chip={chip} title={full} aria-label={full} {...rest}>
      <Icon name={icon} size={13} className={styles.pillIcon} />
      {shortened ? <span className={styles.pillShort} aria-hidden="true">{short}</span> : null}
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

export default function Strip({pageName, pageInNav = false, status, now, learn, onLearn, density, onDensity, onRefresh, refreshedAt}) {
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
          <Pill chip="phase" tone={v.phase?.tone || 'info'} data-phase={v.phase?.id || 'LOADING'} icon="pulse"
            short={phaseFull === 'Session …' ? phaseFull : phaseShort(v.phase)} full={phaseFull}>
            {v.loading ? 'Session …' : v.phase.label}{v.countdown ? <span className={styles.dim}> · {v.countdown.text}</span> : null}
          </Pill>
          {v.phase ? <Why id="phase" open={why} onToggle={setWhy} label="session phase" /> : <span className={styles.whyReserve} data-why="phase" aria-hidden="true" />}
          {frozen ? <Why id="auction" open={why} onToggle={setWhy} label="auction freeze" /> : null}
          <time className={styles.clock} data-chip="clock" dateTime={Number.isFinite(now) ? new Date(now).toISOString() : undefined}
            title={clock.time ? `${clock.time} IST · ${clock.day}` : undefined}>
            {clock.time}{clock.time ? <span className={styles.dim}> IST<span className={styles.clockDay}> · {clock.day}</span></span> : null}
          </time>
          <span className={styles.lineBreak} aria-hidden="true" />
          <Pill chip="kite" tone={v.kite.tone} icon="bolt" short={v.kite.short} full={v.kite.title || v.kite.text} />
          <Why id="kite" open={why} onToggle={setWhy} label="Kite and quote age" />
          {v.data ? <><Pill chip="data" tone={v.data.tone} icon="layers" short={v.data.short} full={v.data.text} />
            <Why id="data" open={why} onToggle={setWhy} label="data source" /></>
            : <><span className={`${styles.pill} ${styles.pillReserve}`} data-chip="data" aria-hidden="true">Data source</span>
              <span className={styles.whyReserve} aria-hidden="true" /></>}
          <Pill chip="mode" tone={v.mode.tone} icon="settings" short={v.mode.short} phone={v.mode.phone} full={v.mode.text} />
          <Why id="mode" open={why} onToggle={setWhy} label="SHADOW mode" />
          <span className={styles.grow} />
          <div className={styles.controls}>
            <SoundButton />
            {/* T-607: between 1280 and 1439 px these controls show an icon (the name stays the label and the tooltip) */}
            <button type="button" className={styles.btn} aria-pressed={learn} onClick={onLearn} data-control="learn" aria-label={`Learn ${learn ? 'ON' : 'OFF'}`}
              title={`Learn ${learn ? 'ON' : 'OFF'}: plain-words notes on what the strip says`}>
              <Icon name="info" size={14} className={styles.ctlIcon} /><span className={styles.ctlText}>Learn {learn ? 'ON' : 'OFF'}</span></button>
            <button type="button" className={styles.btn} aria-expanded={tour} aria-controls="shell-tour" onClick={() => setTour((x) => !x)} data-control="tour"
              aria-label="Tour" title="Tour of the status strip"><Icon name="play" size={14} className={styles.ctlIcon} /><span className={styles.ctlText}>Tour</span></button>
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
