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
// Owner 16 Nov 2026 (one job per surface, ./surfaces.js): the LIVE working list (compact rows with the one number that
// changed; no history, no sentence already on the card) and today's history by time, with the one `ack`. Owner 17 Nov
// 2026: no banner over the page or the Market strip any more; a new alert that needs you is reported up as `pulse` and
// lights the header's alert control (Strip.jsx); sounds and the voice are the shell hook's (useGlobalAlerts), unchanged.
import Link from 'next/link';
import {istClock as hm, timestampAge} from '@/lib/ist-format';   // R11-26: the one IST clock (24-hour HH:MM)
import {Fragment, lazy, memo, Suspense, useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {sameData} from '@/lib/ui-core/same-data';
import {alertBox, checkedView, inSegment, membersOf, SEGMENTS, segmentCounts, visibleRows} from './alert-box';
import {bellView, displayContract, newActNow, railRows} from './surfaces';
import AlertHistory from './AlertHistory';
import {actNowWords} from '@/lib/alert-view.js';
import {LAYOUT} from '@/lib/ui-layout.js';
import {ACKED_KEY, activeSnoozes, alertsPollMs, canAcknowledge, canDismiss, canSnooze, clearAllPlan, readDaySet,
  readReceipts, snoozeChoices} from './model';
import {useShellSession} from '@/lib/shell-session';
import {useServedSchedule} from '@/hooks/query-core';
import {marketState} from './alert-session';
import {useMonitorFeed} from './monitor-feed';
import {restartOffer} from './service-alerts';
import {alertsHref, ALERT_FOCUS_EVENT, deskFocusOf, NO_ACTIVE_ALERTS} from './alert-count';
import {useSoundToggle} from './sound-toggle';
import fx from './fx';
import Icon from '../ui/Icon';
import {Chip} from '../ui/StateLine';
import {useNow} from '../ui/use-now';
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
// T-4237: an idea alert's signal (rule, signal candle, lag, move since, a small chart), read and drawn only once its details are opened (RailSignal)
const RailSignal = lazy(() => import('./RailSignal'));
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

/** T-3907 follow-up (live 17 Nov 12:38: each row carried six buttons): where a row opens (your trade on Trades, any
 *  other alert on its Ideas card; null = nothing to open) and its one line's words. */
export function rowView(item, now) {
  const name = displayContract(item.contract);
  const time = item.at ? hm(item.at) : '';
  const href = item.trade || (item.desk ? alertsHref(item.focus || item.id) : null);
  const where = item.trade ? 'Trades' : href ? 'Ideas' : '';
  const said = [name, item.word, time].filter(Boolean).join(' · ');
  return {name, time, ago: item.at ? ago(item.at, now) : '', href, where,
    title: [where ? `Open in ${where}: ${said}` : said, item.number].filter(Boolean).join('. ')};
}

function ItemView({item, now, readOnly, onSeen, onSnooze, onDismiss, onOpen = null, choices = []}) {
  const view = rowView(item, now);
  const go = () => {
    if (!item.trade) { try { window.dispatchEvent(new CustomEvent(ALERT_FOCUS_EVENT, {detail: {id: item.focus || item.id}})); } catch { /* the link still opens Ideas */ } }
    onOpen?.();
  };
  // T-2037: Snooze (never on a CRITICAL alert) and Dismiss (never on a CRITICAL alert of a position: Seen only)
  const snoozable = onSnooze && !item.snoozedUntil && canSnooze(item, readOnly) ? choices : [];
  const dismissable = onDismiss && canDismiss(item, readOnly);
  const seeable = onSeen && canAcknowledge(readOnly) && item.source !== 'data';
  const line = <>
    <span className={styles.contract}>{view.name}</span>
    <b>{item.word}{item.count > 1 ? <small data-testid="alert-repeat-count">{` ×${item.count}`}</small> : null}</b>
    <span className={styles.when} title={item.at ? timestampAge(item.at, now).title || undefined : undefined}>{view.time}</span>
  </>;
  const record = Array.isArray(item.record) ? item.record : [];
  const signal = Boolean(item.desk && !item.trade && item.kind === 'idea' && item.focus && item.event !== 'IDEA_GROUP' && item.event !== 'IDEA_TAKEN');
  const extra = item.number || item.service || item.snoozedUntil || record.length || signal;
  return (
    <li className={styles.item} data-tier={item.tier} data-alert={item.id} data-event={item.event}>
      {/* owner 17 Nov 2026: one line per alert: the contract's name, its state word and the time; the line itself opens
          the alert (Ideas or Trades); Seen, Snooze and Dismiss wait behind the one "more" control */}
      <div className={styles.itemHead}>
        {view.href ? <Link href={view.href} prefetch={false} onClick={go} className={styles.open} data-testid={item.trade ? 'alert-open-trade' : 'alert-open-idea'}
          title={view.title} aria-label={view.title}>{line}</Link>
          : <span className={styles.open} title={view.title}>{line}</span>}
        {seeable || snoozable.length || dismissable || extra ? (
          <details className={styles.more} data-testid="alert-more">
            <summary className={`${styles.moreBtn} ui-plain`} aria-label={`More for ${view.name || item.word}: Seen, Snooze, Dismiss`} title="Seen, Snooze, Dismiss">⋯</summary>
            <div className={styles.moreBody} data-testid="alert-more-actions">
              {/* owner 16 Nov 2026: the one number that changed; the sentence, levels and news stay on the idea's card */}
              {item.number ? <div className={styles.line} data-testid="alert-number">{item.number}</div> : null}
              {/* how past alerts of this kind did after the fact: a label, never the alert's word, tier or sound */}
              {record.length ? <div className={styles.line} data-testid="alert-record">{record.map((c) =>
                <Chip key={c.text} tone={c.tone}>{c.text}</Chip>)}</div> : null}
              {signal ? <Suspense fallback={null}><RailSignal eventId={item.focus} /></Suspense> : null}
              {item.service ? <ServiceRestartControl service={item.service} readOnly={readOnly} /> : null}
              {item.snoozedUntil ? <div className={styles.line} data-testid="alert-snoozed-until">Snoozed until {hm(item.snoozedUntil)} IST</div> : null}
              {seeable || snoozable.length || dismissable ? <div className={styles.actions}>
                {seeable ? <button type="button" className={`${styles.btn} ui-plain`} data-control="seen" onClick={() => onSeen(item)}
                  title="Seen: stops this alert's flash and sound (it stays in Seen today)">Seen</button> : null}
                {snoozable.map((c) => (
                  <button key={String(c.minutes)} type="button" className={`${styles.btn} ui-plain`} data-control="snooze" data-minutes={String(c.minutes)}
                    onClick={() => onSnooze(item, c.minutes)} title={`Snooze: hide this alert for ${c.label === 'Until close' ? 'the rest of the session' : c.label}`}>
                    {c.label === 'Until close' ? 'Snooze to close' : `Snooze ${c.label}`}</button>
                ))}
                {dismissable ? (
                  <button type="button" className={`${styles.btn} ui-plain`} data-control="dismiss" onClick={() => onDismiss([item])}
                    title="Dismiss: clears this alert (kept in the alert history); it does not come back unless something new happens">Dismiss</button>
                ) : null}
              </div> : null}
            </div>
          </details>
        ) : null}
      </div>
      {/* owner 19 Nov 2026: a trade alert still open after the close says so calmly: no flash, no sound, no running age */}
      {item.afterClose ? <div className={styles.line} data-testid="alert-after-close">{item.line}</div> : null}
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

// T-1405 c: one alert row; a poll that rebuilds the list re-renders only rows whose data or shown age changed (the
// clock ticks every second, the row's age text far less often)
const ageText = (item, now) => (item.at ? `${ago(item.at, now)} ${timestampAge(item.at, now).title || ''}` : '');
const choiceText = (c) => (c || []).map((x) => x.label).join('|');
export const AlertRow = memo(ItemView, (a, b) => a.readOnly === b.readOnly && a.onSeen === b.onSeen && a.onSnooze === b.onSnooze
  && a.onDismiss === b.onDismiss && a.onOpen === b.onOpen && choiceText(a.choices) === choiceText(b.choices) && sameData(a.item, b.item)
  && (a.now === b.now || ageText(a.item, a.now) === ageText(b.item, b.now)));

/** T-3825 part 5 (owner 17 Nov 2026: "there are two button in header for alerts both display 10"): the one alert panel
 *  has two views, each count labelled: what needs you now (the act-now list first, then what else is open) and today's
 *  alerts by time (the bell's history, retired as a second header button). */
export const PANEL_VIEWS = Object.freeze([['now', 'Need you now'], ['today', 'Today, by time']]);

/** The live list in the order the panel draws it: the act-now rows first, then the other open rows. */
export const nowFirst = (rows) => [...(rows || []).filter((i) => i.actNow === true), ...(rows || []).filter((i) => i.actNow !== true)];

export default function AlertBox({readOnly, onAck, onSnooze = null, onDismiss = null, soundBlocked = false, announce = '', onSummary = null,
  onOpenAlert = null, onClose = null}) {
  const [view, setView] = useState('now');
  const feed = useMonitorFeed();
  const now = useNow();
  const [version, setVersion] = useState(0);
  const [fold, setFold] = useState({snoozed: false});
  const firstSeen = useRef(new Map());
  const schedule = useServedSchedule();   // the served session schedule (shell's one config read): after the close a trade alert is a calm row
  const knownActNow = useRef(null);   // the act-now ids this tab has already counted (null until the first answer)
  const [pulse, setPulse] = useState(null);   // the newest act-now alert that arrived while this tab was open
  const box = useMemo(() => {
    if (now === null) return null;
    const local = readDaySet(storage(), ACKED_KEY, fx.istDayOf(now));
    const server = new Set((feed.acks?.acks || []).filter((a) => a && a.acked).map((a) => String(a.key)));
    const snoozes = activeSnoozes(feed.acks, now);
    const dismissed = new Set((feed.acks?.dismissed || []).map(String));
    return alertBox({monitor: feed.data, error: feed.error, feedAt: feed.at, now, firstSeen: firstSeen.current,
      received: readReceipts(storage(), fx.istDayOf(now)),
      isAcked: (id) => local.has(id) || server.has(id), snoozedUntil: (id) => snoozes.get(id) ?? null,
      isDismissed: (id) => dismissed.has(id), market: marketState(schedule, now)});
    // version: re-read the local acknowledgements after a Seen click
  }, [feed, now, version, schedule]);
  // owner 10 Nov 2026: a folded row stands for all its repeats; Seen, Snooze and Dismiss act on every one of them
  const seen = useCallback((item) => { membersOf([item]).forEach((m) => onAck?.(m)); setVersion((v) => v + 1); }, [onAck]);
  const snoozeAll = useMemo(() => (onSnooze ? (item, minutes) => Promise.all(membersOf([item]).map((m) => onSnooze(m, minutes))) : null), [onSnooze]);
  const dismissAll = useMemo(() => (onDismiss ? (items) => onDismiss(membersOf(items)) : null), [onDismiss]);
  const [more, setMore] = useState(false);
  const [segment, setSegment] = useState('all');
  useEffect(() => { setSegment(readSegment()); }, []);
  const pick = (k) => { setSegment(k); try { storage()?.setItem(SEGMENT_KEY, k); } catch { /* the choice lasts this visit */ } };
  const rail = nowFirst(railRows(box?.items));
  const counts = segmentCounts(rail);
  const live = visibleRows(inSegment(rail, segment), LAYOUT.alerts.boxVisible, more);
  const choices = now === null ? [] : snoozeChoices(feed.acks, now);
  const session = useShellSession();
  const checked = checkedView(feed.at, now, alertsPollMs(false, session));   // off-market polls are minutes apart: no false amber
  const n = box?.needYou ?? 0;
  const crit = box?.critical ?? 0, state = box?.state || 'loading';
  // owner 17 Nov 2026: a new act-now alert pulses the header's alert control (the banner over the strip is retired)
  const actIdsKey = (box?.items || []).filter((i) => i.actNow === true).map((i) => i.id).join(',');
  useEffect(() => {
    if (!box || box.state === 'loading') return;
    const step = newActNow(box.items, knownActNow.current);
    knownActNow.current = step.known;
    if (step.pulse) setPulse(step.pulse);
  }, [actIdsKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  const history = box ? bellView(box).rows : [];
  const historyKey = history.map((r) => `${r.id}:${r.state}:${r.unread ? 1 : 0}`).join(',');
  // one acknowledgement for both views: Seen here or an opened entry of today's history
  const boxRef = useRef(box);
  boxRef.current = box;
  const ackIds = useCallback((ids) => {
    const b = boxRef.current, want = new Set(ids || []);
    const rows = b ? [...b.items, ...b.seen, ...b.info, ...b.snoozed].filter((i) => want.has(i.id) && i.source !== 'data') : [];
    if (!rows.length || !canAcknowledge(readOnly)) return;
    membersOf(rows).forEach((m) => onAck?.(m));
    setVersion((v) => v + 1);
  }, [onAck, readOnly]);
  const top = box?.items.find((item) => item.tier === 'crit') || null;
  const topKey = top ? `${top.id}|${top.word}|${top.contract || ''}|${top.line || ''}` : '';
  const focus = deskFocusOf(box?.items);   // T-1261: the card the header's alert icon takes the Desk to
  // T-2507 (design 8.4.6): the arrival times of the open alerts, for the header's "new since HH:MM"
  const times = (box?.items || []).map((item) => item.at).filter(Number.isFinite);
  const timesKey = times.join(',');
  // T-3825: the bell's number is the act-now list (Ideas › Act now plus your trades, each once), said in words
  const act = box?.actNow || {count: 0, ideas: 0, trades: 0, critical: 0};
  const actKey = `${act.count}/${act.ideas}/${act.trades}`;
  useEffect(() => {
    onSummary?.({open: n, critical: crit, state, announce, focus, times, top: top ? {id: top.id, word: top.word, contract: top.contract || ''} : null,
      pulse, history, ack: ackIds, actNow: act, key: [n, crit, state, announce, topKey, focus, timesKey, pulse, historyKey, actKey].join('~')});
  }, [n, crit, state, announce, topKey, focus, timesKey, pulse, historyKey, ackIds, actKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <aside id="shell-alerts" tabIndex={-1} className={styles.box} aria-label="Alerts" data-testid="alert-box" data-state={state}>
      <div className={styles.head}>
        <strong>ALERTS</strong>
        {/* the count keeps its place when it is 0 (hidden), so the line never shifts when an alert arrives */}
        <span className={styles.count} data-testid="alert-count" data-zero={act.count ? undefined : 'true'} aria-hidden={act.count ? undefined : true}
          title={act.count ? actNowWords(act) : undefined} aria-label={act.count ? `${act.count} need you now` : undefined}>{act.count}</span>
        <span className={styles.need}>{act.count ? '' : box?.state === 'loading' ? 'checking' : 'none'}</span>
        <SoundButton />
        {onClose ? <button type="button" className={`${styles.btn} ui-plain`} data-control="close-alerts" data-testid="alert-panel-close"
          aria-label="Close the alert panel" title="Close (Esc)" onClick={onClose}>Close</button> : null}
      </div>
      <div className={styles.segments} role="tablist" aria-label="Alert views" data-testid="alert-views">
        {PANEL_VIEWS.map(([k, label]) => <button key={k} type="button" role="tab" className={`${styles.btn} ui-plain`} data-view={k}
          aria-selected={view === k} onClick={() => setView(k)}>{`${label} (${k === 'now' ? act.count : history.length})`}</button>)}
      </div>
      {view === 'today' ? <AlertHistory rows={history} state={state} onOpen={(row) => (onOpenAlert ? onOpenAlert(row) : ackIds([row.id]))} /> : <>
      <div className={styles.segments} role="group" aria-label="Show alerts for" data-testid="alert-segments">
        {SEGMENTS.map(([k, label]) => <button key={k} type="button" className={`${styles.btn} ui-plain`} data-segment={k}
          aria-pressed={segment === k} onClick={() => pick(k)}>{label} {counts[k]}</button>)}
      </div>
      {/* a blocked sound is shown by the sound button itself ("Allow sound", amber): no extra line that would move the list */}
      <ol className={styles.list} data-testid="alert-list">
        {live.shown.map((item, i) => <Fragment key={item.id}>
          {item.actNow !== true && (i === 0 || live.shown[i - 1].actNow === true)
            ? <li className={styles.empty} data-testid="alert-also-open">Also open, not needing you now</li> : null}
          <AlertRow item={item} now={now} readOnly={readOnly} onSeen={seen} onSnooze={snoozeAll} onDismiss={dismissAll} onOpen={onClose} choices={choices} />
        </Fragment>)}
        {box && !rail.length ? <li className={styles.empty}>{box.state === 'unreadable' ? 'Alerts not readable yet.' : `${NO_ACTIVE_ALERTS}.`}</li> : null}
      </ol>
      {rail.length ? <div className={styles.actions} data-testid="alert-list-actions">
        {live.hidden || more ? <button type="button" className={`${styles.btn} ui-plain`} aria-expanded={more} data-testid="alert-show-more"
          onClick={() => setMore((m) => !m)}>{more ? 'Show fewer' : `Show ${live.hidden} more`}</button> : <span />}
        <ClearAll items={rail} readOnly={readOnly} onDismiss={dismissAll} section="live" /></div> : null}
      <div className={styles.folds}>
        {/* T-2037: snoozed alerts wait here and come back to the list when the snooze ends */}
        {box?.snoozed.length ? <button type="button" className="ui-plain" aria-expanded={fold.snoozed} onClick={() => setFold((f) => ({...f, snoozed: !f.snoozed}))} data-fold="snoozed">
          {fold.snoozed ? '▾' : '▸'} Snoozed ({box.snoozed.length})</button> : null}
        {fold.snoozed && box?.snoozed.length ? <><ol className={styles.list}>{box.snoozed.map((item) => <AlertRow key={item.id} item={item} now={now} readOnly={readOnly} onDismiss={dismissAll} />)}</ol>
          <ClearAll items={box.snoozed} readOnly={readOnly} onDismiss={dismissAll} section="snoozed" /></> : null}
      </div>
      </>}
      {/* the panel's foot: the poll time */}
      <div className={styles.foot}>
        <p className={styles.checked} data-stale={checked.stale ? 'true' : undefined} data-testid="alert-checked">{checked.text}</p>
      </div>
    </aside>
  );
}
