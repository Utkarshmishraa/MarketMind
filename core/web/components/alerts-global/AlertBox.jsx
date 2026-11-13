'use client';
// T-1399 (T-1360 web half, T-1361 section 1.3, T-1394 section 2): the ONE Alert box, in the right rail under the Market &
// status panel on every page. It never hides and never floats. Header: count of what needs you + the app's one sound
// on / off button (T-909, moved here from the top bar). Then unacknowledged CRITICAL pinned on top, everything else newest
// first; Seen today and Information folded; the poll time and its age at the foot, beside the page's "About this page". "Seen" = acknowledge (POST /alerts/ack
// through the shell hook; never offered on a read-only session). Nothing here approves, orders or changes a trade.
// T-2037: a non-critical alert can be snoozed (5 / 15 min, or to the session close) and dismissed (kept in history; it
// stays quiet until something new happens); each section has "Clear all". A critical alert on a position is Seen only.
// T-2116 (owner 29 Oct): the box lives in the shell's alerts rail, closed until the header's alert icon opens it; the box
// reports its count, critical count, newest critical and the one-shot announcement up (onSummary) so the icon, the critical
// notice and the screen-reader announcement work while the rail is closed. The phone's bottom bar and sheet are retired.
import Link from 'next/link';
import {istClock as hm, timestampAge} from '@/lib/ist-format';   // R11-26: the one IST clock (24-hour HH:MM)
import {lazy, memo, Suspense, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {sameData} from '@/lib/ui-core/same-data.js';
import {alertBox, checkedView, inSegment, membersOf, SEGMENTS, segmentCounts, visibleRows} from './alert-box';
import {LAYOUT} from '@/lib/ui-layout.js';
import {ACKED_KEY, activeSnoozes, alertsPollMs, canAcknowledge, canDismiss, canSnooze, clearAllPlan, readDaySet,
  readReceipts, snoozeChoices} from './model';
import {useShellSession} from '@/lib/shell-session';
import {useMonitorFeed} from './monitor-feed';
import {restartOffer} from './service-alerts';
import {alertsHref, ALERT_FOCUS_EVENT, ALERT_HISTORY_HREF, deskFocusOf, NO_ACTIVE_ALERTS} from './alert-count';
import {useSoundToggle} from './sound-toggle';
import fx from './fx';
import Icon from '../ui/Icon';
import {useNow} from '../ui/use-now';
import {ContractLink} from '../chart/quick-view-context';
import styles from './AlertBox.module.css';

const storage = () => { try { return window.localStorage; } catch { return null; } };
const SEGMENT_KEY = 'mm.alerts.segment';   // owner 13 Nov 2026: this browser's All / Options / Stocks choice
const readSegment = () => { try { const v = storage()?.getItem(SEGMENT_KEY); return SEGMENTS.some(([k]) => k === v) ? v : 'all'; } catch { return 'all'; } };
const ago = (ms, now) => { const s = Math.max(0, Math.round((now - ms) / 1000)); return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h`; };

// T-909: the app's ONE sound control: on / off only. The three labels share one grid cell (no width change).
const SOUND_STATES = [['on', {muted: false, ready: true}], ['off', {muted: true, ready: true}], ['blocked', {muted: false, ready: false}]]
  .map(([k, st]) => [k, fx.soundButton(st).text]);
export function SoundButton() {
  const b = useSoundToggle();
  return (
    <button type="button" className={`${styles.sound} ui-plain`} data-control="sound" data-sound={b.state} data-sound-toggle=""
      data-live={b.attached ? 'true' : 'false'} aria-pressed={b.pressed} aria-label={b.text} title={b.title} onClick={b.onClick}>
      <Icon name="sound" size={13} />
      <span className={styles.soundText} aria-hidden="true">
        {SOUND_STATES.map(([k, text]) => <span key={k} data-now={k === b.state ? '' : undefined}>{text}</span>)}
      </span>
    </button>
  );
}

// T-2126: the owner's Restart button inside a service alert: System's own restart help (T-1519: why, cost, command, a
// confirmed request the host watchdog decides), loaded only when opened. Never offered for the collector in session.
const RestartHelp = lazy(() => import('../system/ServiceRestart').then((m) => ({default: m.RestartHelp})));
export function ServiceRestartControl({service, readOnly}) {
  const session = useShellSession();
  const [open, setOpen] = useState(false);
  const name = restartOffer(service, {readOnly, session});
  if (!name) return null;
  return (
    <div data-testid="alert-service-restart">
      <button type="button" className={`${styles.btn} ui-plain`} data-control="restart" aria-expanded={open}
        onClick={() => setOpen((x) => !x)} title="Why it is down, what a restart costs, the command, and Restart">
        Restart {service.label || name}…</button>
      {open ? <Suspense fallback={<p className={styles.line}>Loading the restart help…</p>}><RestartHelp name={name} /></Suspense> : null}
    </div>
  );
}

function ItemView({item, now, readOnly, onSeen, onSnooze, onDismiss, choices = []}) {
  const focus = () => { try { window.dispatchEvent(new CustomEvent(ALERT_FOCUS_EVENT, {detail: {id: item.focus || item.id}})); } catch { /* the link still opens the Desk */ } };
  // T-2037: Snooze (never on a CRITICAL alert) and Dismiss (never on a CRITICAL alert of a position: Seen only)
  const snoozable = onSnooze && !item.snoozedUntil && canSnooze(item, readOnly) ? choices : [];
  const dismissable = onDismiss && canDismiss(item, readOnly);
  return (
    <li className={styles.item} data-tier={item.tier} data-alert={item.id} data-event={item.event}>
      <div className={styles.itemHead}><b>{item.word}{item.count > 1 ? <small data-testid="alert-repeat-count">{` ×${item.count}`}</small> : null}</b><span title={item.at ? timestampAge(item.at, now).title || undefined : undefined}>{item.at ? `${hm(item.at)} · ${ago(item.at, now)}` : ''}</span></div>
      {item.contract ? <div className={styles.contract}>{item.quick ? <ContractLink contract={item.quick} data-testid="alert-quick-view">{item.contract}</ContractLink> : item.contract}</div> : null}
      <div className={styles.line}>{item.line}</div>
      {item.levels ? <div className={styles.line} data-testid="alert-levels">{item.levels}</div> : null}
      {item.what ? <div className={styles.line} data-testid="alert-service-what">{item.what}</div> : null}
      {item.service ? <ServiceRestartControl service={item.service} readOnly={readOnly} /> : null}
      {item.snoozedUntil ? <div className={styles.line} data-testid="alert-snoozed-until">Snoozed until {hm(item.snoozedUntil)} IST</div> : null}
      <div className={styles.actions}>
        {item.trade ? <Link href={item.trade} prefetch={false} className={styles.btn} data-testid="alert-open-trade">Open in Trades</Link>
          : item.desk ? <Link href={alertsHref(item.focus || item.id)} prefetch={false} onClick={focus} className={styles.btn}>Open on Desk</Link> : <span />}
        {onSeen && canAcknowledge(readOnly) && item.source !== 'data' ? (
          <button type="button" className={`${styles.btn} ui-plain`} data-control="seen" onClick={() => onSeen(item)}
            title="Seen: stops this alert's flash and sound (it stays in Seen today)">Seen</button>
        ) : null}
      </div>
      {snoozable.length || dismissable ? (
        <div className={styles.actions} data-testid="alert-more-actions">
          {snoozable.map((c) => (
            <button key={String(c.minutes)} type="button" className={`${styles.btn} ui-plain`} data-control="snooze" data-minutes={String(c.minutes)}
              onClick={() => onSnooze(item, c.minutes)} title={`Snooze: hide this alert for ${c.label === 'Until close' ? 'the rest of the session' : c.label}`}>
              {c.label === 'Until close' ? 'Snooze to close' : `Snooze ${c.label}`}</button>
          ))}
          {dismissable ? (
            <button type="button" className={`${styles.btn} ui-plain`} data-control="dismiss" onClick={() => onDismiss([item])}
              title="Dismiss: clears this alert (kept in the alert history); it does not come back unless something new happens">Dismiss</button>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

/** T-2037: a section's "Clear all": dismisses its alerts; a CRITICAL alert on a position is acknowledged instead. */
export function ClearAll({items, readOnly, onDismiss, section}) {
  const plan = clearAllPlan(items, readOnly);
  if (!onDismiss || !(plan.dismiss.length || plan.ack.length)) return null;
  const title = plan.ack.length ? 'Clear all: dismisses these alerts; a critical alert on an open position is marked Seen instead'
    : 'Clear all: dismisses these alerts (kept in the alert history)';
  return <button type="button" className={`${styles.btn} ui-plain`} data-control="clear-all" data-section={section}
    onClick={() => onDismiss(items)} title={title}>Clear all</button>;
}

function SoundLink({sound, children}) {
  if (sound.trade) return <Link href={sound.trade} prefetch={false} className={styles.btn}>{children}</Link>;   // T-2507: your trade, on Trades
  const focus = () => { try { window.dispatchEvent(new CustomEvent(ALERT_FOCUS_EVENT, {detail: {id: sound.focus || sound.id}})); } catch { /* the link still opens the Desk */ } };
  return <Link href={alertsHref(sound.focus || sound.id)} prefetch={false} onClick={focus} className={styles.btn}>{children}</Link>;
}

const soundSeverity = severity => severity === 'critical' ? 'Urgent' : severity === 'warn' ? 'Needs a look'
  : severity === 'good' ? 'On plan' : 'Information';

// T-1405 c: one alert row; a poll that rebuilds the list re-renders only rows whose data or shown age changed (the
// clock ticks every second, the row's age text far less often)
const ageText = (item, now) => (item.at ? `${ago(item.at, now)} ${timestampAge(item.at, now).title || ''}` : '');
const choiceText = (c) => (c || []).map((x) => x.label).join('|');
export const AlertRow = memo(ItemView, (a, b) => a.readOnly === b.readOnly && a.onSeen === b.onSeen && a.onSnooze === b.onSnooze
  && a.onDismiss === b.onDismiss && choiceText(a.choices) === choiceText(b.choices) && sameData(a.item, b.item)
  && (a.now === b.now || ageText(a.item, a.now) === ageText(b.item, b.now)));

const IDEA_EVENTS = new Set(['NEW_IDEA', 'ENTRY_REACHED', 'READY_VERIFIED']);

export default function AlertBox({readOnly, onAck, onSnooze = null, onDismiss = null, soundBlocked = false, announce = '', sounds = [], onSummary = null}) {
  const feed = useMonitorFeed();
  const now = useNow();
  const [version, setVersion] = useState(0);
  const [fold, setFold] = useState({seen: false, info: false, snoozed: false});
  const firstSeen = useRef(new Map());
  const box = useMemo(() => {
    if (now === null) return null;
    const local = readDaySet(storage(), ACKED_KEY, fx.istDayOf(now));
    const server = new Set((feed.acks?.acks || []).filter((a) => a && a.acked).map((a) => String(a.key)));
    const snoozes = activeSnoozes(feed.acks, now);
    const dismissed = new Set((feed.acks?.dismissed || []).map(String));
    return alertBox({monitor: feed.data, error: feed.error, feedAt: feed.at, now, firstSeen: firstSeen.current,
      received: readReceipts(storage(), fx.istDayOf(now)),
      isAcked: (id) => local.has(id) || server.has(id), snoozedUntil: (id) => snoozes.get(id) ?? null,
      isDismissed: (id) => dismissed.has(id)});
    // version: re-read the local acknowledgements after a Seen click
  }, [feed, now, version]);
  // owner 10 Nov 2026: a folded row stands for all its repeats; Seen, Snooze and Dismiss act on every one of them
  const seen = useCallback((item) => { membersOf([item]).forEach((m) => onAck?.(m)); setVersion((v) => v + 1); }, [onAck]);
  const snoozeAll = useMemo(() => (onSnooze ? (item, minutes) => Promise.all(membersOf([item]).map((m) => onSnooze(m, minutes))) : null), [onSnooze]);
  const dismissAll = useMemo(() => (onDismiss ? (items) => onDismiss(membersOf(items)) : null), [onDismiss]);
  const [more, setMore] = useState(false);
  const [segment, setSegment] = useState('all');
  useEffect(() => { setSegment(readSegment()); }, []);
  const pick = (k) => { setSegment(k); try { storage()?.setItem(SEGMENT_KEY, k); } catch { /* the choice lasts this visit */ } };
  const counts = segmentCounts(box?.items);
  const live = visibleRows(inSegment(box?.items, segment), LAYOUT.alerts.boxVisible, more);
  const choices = now === null ? [] : snoozeChoices(feed.acks, now);
  const session = useShellSession();
  const checked = checkedView(feed.at, now, alertsPollMs(false, session));   // off-market polls are minutes apart: no false amber
  const n = box?.needYou ?? 0;
  const todaysSounds = sounds.filter(sound => fx.istDayOf(sound.at) === fx.istDayOf(now));
  const lastSound = todaysSounds[0] && now - todaysSounds[0].at < 60_000 ? todaysSounds[0] : null;
  const crit = box?.critical ?? 0, state = box?.state || 'loading';
  const top = box?.items.find((item) => item.tier === 'crit') || null;
  const topKey = top ? `${top.id}|${top.word}|${top.contract || ''}|${top.line || ''}` : '';
  // T-3092: the newest idea notification waiting (criticalNotice's line for an idea: its banner while the rail is closed)
  const newest = box?.items.find((item) => IDEA_EVENTS.has(item.event)) || null;
  const ideas = (box?.items || []).filter((item) => IDEA_EVENTS.has(item.event)).length;
  const ideaKey = newest ? `${newest.id}|${newest.line || ''}|${ideas}|${box?.items.find((item) => item.event === 'IDEA_GROUP')?.contract || ''}` : '';
  const focus = deskFocusOf(box?.items);   // T-1261: the card the header's alert icon takes the Desk to
  // T-2507 (design 8.4.6): the arrival times of the open alerts, for the header's "new since HH:MM"
  const times = (box?.items || []).map((item) => item.at).filter(Number.isFinite);
  const timesKey = times.join(',');
  useEffect(() => {
    onSummary?.({open: n, critical: crit, state, announce, focus, times, top: top ? {id: top.id, word: top.word, contract: top.contract || '', line: top.line || ''} : null,
      idea: newest ? {id: newest.id, word: newest.word, contract: newest.contract || '', line: newest.line || '', count: ideas, more: box?.items.find((item) => item.event === 'IDEA_GROUP')?.contract || ''} : null});
  }, [n, crit, state, announce, topKey, ideaKey, focus, timesKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <aside id="shell-alerts" tabIndex={-1} className={styles.box} aria-label="Alerts" data-testid="alert-box" data-state={state}>
      <div className={styles.head}>
        <strong>ALERTS</strong>
        {/* the count keeps its place when it is 0 (hidden), so the line never shifts when an alert arrives */}
        <span className={styles.count} data-testid="alert-count" data-zero={n ? undefined : 'true'} aria-hidden={n ? undefined : true}
          title={n ? `${n} need you` : undefined} aria-label={n ? `${n} need you` : undefined}>{n}</span>
        <span className={styles.need}>{n ? '' : box?.state === 'loading' ? 'checking' : 'none'}</span>
        <SoundButton />
      </div>
      <div className={styles.segments} role="group" aria-label="Show alerts for" data-testid="alert-segments">
        {SEGMENTS.map(([k, label]) => <button key={k} type="button" className={`${styles.btn} ui-plain`} data-segment={k}
          aria-pressed={segment === k} onClick={() => pick(k)}>{label} {counts[k]}</button>)}
      </div>
      {/* a blocked sound is shown by the sound button itself ("Enable sound", amber): no extra line that would move the list */}
      <ol className={styles.list} data-testid="alert-list">
        {live.shown.map((item) => <AlertRow key={item.id} item={item} now={now} readOnly={readOnly} onSeen={seen}
          onSnooze={snoozeAll} onDismiss={dismissAll} choices={choices} />)}
        {box && !box.items.length ? <li className={styles.empty}>{box.state === 'unreadable' ? 'Alerts not readable yet.' : `${NO_ACTIVE_ALERTS}.`}</li> : null}
      </ol>
      {box?.items.length ? <div className={styles.actions} data-testid="alert-list-actions">
        {live.hidden || more ? <button type="button" className={`${styles.btn} ui-plain`} aria-expanded={more} data-testid="alert-show-more"
          onClick={() => setMore((m) => !m)}>{more ? 'Show fewer' : `Show ${live.hidden} more`}</button> : <span />}
        <ClearAll items={box.items} readOnly={readOnly} onDismiss={dismissAll} section="live" /></div> : null}
      {/* T-1298 / T-1895: the last sound's line sits UNDER the list: above it, the first gesture (which unlocks audio and
          plays the waiting sound) inserted it between mousedown and mouseup, so the list moved and the Seen / contract click
          was lost */}
      {lastSound ? <div className={styles.item} data-testid="last-sound" role="status">
        <div className={styles.itemHead}><b>Last sound</b><span>{hm(lastSound.at)} IST</span></div>
        <SoundLink sound={lastSound}><Icon name="sound" size={13} /> {lastSound.label} · {lastSound.contract}</SoundLink>
      </div> : null}
      <div className={styles.folds}>
        <button type="button" className="ui-plain" aria-expanded={fold.seen} onClick={() => setFold((f) => ({...f, seen: !f.seen}))} data-fold="seen">
          {fold.seen ? '▾' : '▸'} Seen today ({box?.seen.length ?? 0})</button>
        {fold.seen ? <><ol className={styles.list}>{inSegment(box.seen, segment).map((item) => <AlertRow key={item.id} item={item} now={now} readOnly={readOnly} onDismiss={dismissAll} />)}</ol>
          <ClearAll items={box.seen} readOnly={readOnly} onDismiss={dismissAll} section="seen" /></> : null}
        <button type="button" className="ui-plain" aria-expanded={fold.info} onClick={() => setFold((f) => ({...f, info: !f.info}))} data-fold="info">
          {fold.info ? '▾' : '▸'} Information ({box?.info.length ?? 0})</button>
        {fold.info ? <><ol className={styles.list}>{inSegment(box.info, segment).map((item) => <AlertRow key={item.id} item={item} now={now} readOnly={readOnly}
          onSnooze={snoozeAll} onDismiss={dismissAll} choices={choices} />)}</ol>
          <ClearAll items={box.info} readOnly={readOnly} onDismiss={dismissAll} section="info" /></> : null}
        {/* T-2037: snoozed alerts wait here and come back to the list when the snooze ends */}
        {box?.snoozed.length ? <button type="button" className="ui-plain" aria-expanded={fold.snoozed} onClick={() => setFold((f) => ({...f, snoozed: !f.snoozed}))} data-fold="snoozed">
          {fold.snoozed ? '▾' : '▸'} Snoozed ({box.snoozed.length})</button> : null}
        {fold.snoozed && box?.snoozed.length ? <><ol className={styles.list}>{box.snoozed.map((item) => <AlertRow key={item.id} item={item} now={now} readOnly={readOnly} onDismiss={dismissAll} />)}</ol>
          <ClearAll items={box.snoozed} readOnly={readOnly} onDismiss={dismissAll} section="snoozed" /></> : null}
        <details data-testid="sound-history">
          <summary>Sounds today ({todaysSounds.length})</summary>
          {todaysSounds.length ? <ol className={styles.list}>{todaysSounds.map(sound => <li key={sound.id} className={styles.item} data-sound-entry={sound.sound}>
            <div className={styles.itemHead}><b>{soundSeverity(sound.severity)}</b><span>{hm(sound.at)} IST</span></div>
            <div className={styles.contract}>{sound.contract}</div>
            <div className={styles.line}>{sound.label}</div>
            <div className={styles.actions}><SoundLink sound={sound}>Open on Desk</SoundLink></div>
          </li>)}</ol> : <p className={styles.empty}>No sound today.</p>}
        </details>
      </div>
      {/* the rail's foot: the poll time and (T-2507) "see all": the one alert history, Desk › Review › Alert history */}
      <div className={styles.foot}>
        <p className={styles.checked} data-stale={checked.stale ? 'true' : undefined} data-testid="alert-checked">{checked.text}</p>
        <a className={styles.seeAll} href={ALERT_HISTORY_HREF} data-testid="alert-see-all">All alerts today ›</a>
      </div>
    </aside>
  );
}
