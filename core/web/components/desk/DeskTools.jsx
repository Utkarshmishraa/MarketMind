'use client';
// T-1601 (part B): the React Desk's tools and state lines, as the old Desk draws them (desk-v2.js renderTools, banners,
// renderAlertLine, the R-101 cap line, reportDisplay). Every word comes from desk-view.js (testBanner, capLineOf,
// alertLineOf, looseTagOf, displayMarks) and desk-format.js (testGate, TEST_TITLE), shared with the old Desk:
//  - Live | TEST data: TEST shows a recorded session (SIMULATED replay), offered only when the server allows it;
//  - the TEST DATA line while TEST is on (never forwarded, never approvable);
//  - flood mode / alerts on no row: one state line over the case, its list in the drawer (a group selects its first row;
//    the ACTION alerts on no row can be acknowledged there; CRITICAL stays on its own row, nothing is dropped);
//  - the daily cap line under To decide ("+N more today (cap reached)"; a click shows the capped ideas);
//  - the alert history's display marks (shown / collapsed / capped, once per alert and state; never in TEST, never on a
//    read-only screen).
// Decision support only: nothing here places, changes or cancels an order.
import {useEffect, useRef, useSyncExternalStore} from 'react';
import {useDrawer} from '@/components/ui/Drawer';
import {M, V, F, REVIEW, deskApi} from './desk-core';
import styles from './DeskTools.module.css';

/** Live | TEST data. Hidden when the server has no TEST mode; disabled (reason as its title) when it is not allowed now. */
export function TestSwitch({test, onChange}) {
  if (!test.mode?.enabled) return null;
  const pick = on => { test.set(on); onChange?.(on); };
  return (
    <span className={styles.seg} role="group" aria-label="Live or TEST data" data-testid="desk-test-switch">
      <button type="button" aria-pressed={!test.on} onClick={() => pick(false)}>Live</button>
      <button type="button" aria-pressed={test.on} disabled={!test.gate.available} title={test.gate.available ? F.TEST_TITLE : test.gate.reason}
        onClick={() => pick(true)}>TEST data</button>
    </span>
  );
}

/** The one TEST DATA line while the Desk shows replayed rows; with a Test-a-day run, its TEST time slider (T-1392). */
export function TestBanner({test}) {
  if (!test.on) return null;
  // T-1946: with no finished Test-a-day run the banner says why and how to start one (useDeskTest noRun), not only the label
  if (!test.run) return <div className={styles.test} data-testid="desk-test-banner"><p role="status">{V.testBanner(test.mode)}</p>
    {test.noRun ? <p data-testid="desk-test-norun">{test.noRun}</p> : null}</div>;
  const i = Math.max(0, test.steps.indexOf(test.at));
  return <div className={styles.test} data-testid="desk-test-banner">
    <p role="status">{REVIEW.testDayBanner(test.run, test.at)}</p>
    <input type="range" aria-label="TEST time" data-testid="desk-test-time" min={0} max={Math.max(0, test.steps.length - 1)} step={1} value={i}
      onChange={e => test.setAt(test.steps[Number(e.target.value)])} />
  </div>;
}

function AlertList({view, desk, onSelect, onAck, readOnly}) {
  const drawer = useDrawer();
  return (
    <div className={styles.alertlist} data-testid="desk-alert-line">
      {view.flood ? <p><strong>{view.flood.head}</strong>{view.flood.text}</p> : null}
      {view.flood ? <ul className={styles.groups}>{view.flood.groups.map(g => <li key={g.type}>
        <button type="button" className="ui-btn" data-type={g.type} disabled={!g.firstKey} title={g.title}
          onClick={() => { if (!g.firstKey) return; drawer.close(); onSelect(g.firstKey); }}>{g.text}</button></li>)}</ul> : null}
      {view.loose ? <>
        <p><strong>{view.loose.head}</strong></p>
        <ul className={styles.groups}>{view.loose.tags.map((t, i) => <li key={i}><span className={`ui-chip ${styles.kindtag}`} data-tone={t.tone} data-kind={t.kind || undefined}
          data-testid="loose-tag">{t.label ? <b className={styles.kindlabel} data-field="kind-label">{t.label}</b> : null}{t.text}</span></li>)}</ul>
        {view.loose.more ? <p className={styles.muted}>{view.loose.more}</p> : null}
        {view.loose.canAck && !readOnly ? <button type="button" className="ui-btn" title={view.loose.ackTitle}
          onClick={() => onAck((desk.looseOpen || []).filter(g => g.tier === 'action'))}>Acknowledge</button> : null}
      </> : null}
    </div>
  );
}

/** Flood mode / alerts on no row: one line over the case; its click opens the list in the drawer. */
export function AlertLine({desk, isAcked, actions, readOnly, onSelect}) {
  const drawer = useDrawer();
  const view = V.alertLineOf(desk);
  const onAck = gs => gs.filter(g => !isAcked(g)).forEach(g => actions.ack(g, V.looseAckRow(g)));
  // the open list follows the model (a new group, an acknowledged alert) without reopening the drawer (open toggles)
  const store = useLatestStore({view, desk, onSelect, onAck, readOnly});
  const open = drawer.openId === 'desk-alerts';
  useEffect(() => { if (open && !view) drawer.close(); }, [open, Boolean(view)]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!view) return null;
  return <button type="button" className={styles.line} data-testid="loose-alerts" data-tone={view.tone || undefined} title={view.button} aria-expanded={open}
    onClick={() => drawer.open({id: 'desk-alerts', title: 'Alerts', body: <LiveAlertList store={store} />})}>{view.button}</button>;
}

// a tiny store: the drawer body subscribes to the newest props of the line that opened it
function useLatestStore(value) {
  const ref = useRef(null);
  if (!ref.current) {
    const subs = new Set();
    const st = {value, get: () => st.value, subscribe: fn => { subs.add(fn); return () => { subs.delete(fn); }; }, set: v => { st.value = v; subs.forEach(fn => fn()); }};
    ref.current = st;
  }
  useEffect(() => { ref.current.set(value); });
  return ref.current;
}
function LiveAlertList({store}) {
  const p = useSyncExternalStore(store.subscribe, store.get, store.get);
  return p.view ? <AlertList {...p} /> : <p className={styles.muted}>No alert waits here now.</p>;
}

/** R-101: the cap line at the bottom of To decide (DeskList's lane foot). */
export function CapLine({lane, test}) {
  const v = lane.id === 'decide' ? V.capLineOf(lane, test.cap, test.capOpen) : null;
  if (!v) return null;
  return <button type="button" className={styles.capline} data-testid="cap-line" title={v.title} aria-expanded={test.capOpen} onClick={test.toggleCap}>{v.text}</button>;
}

/** R-101: tell the alert history which alerts this Desk showed, grouped or capped (POST /alerts/history/marks). */
export function useAlertMarks(desk, {test, readOnly}) {
  const sent = useRef(new Set());
  const marks = desk ? V.displayMarks(desk) : null;
  const sig = marks ? [marks.shown.join(), marks.collapsed.join(), marks.capped.join()].join('|') : '';
  useEffect(() => {
    if (!marks || test || readOnly) return undefined;
    const items = [];
    for (const [ids, state] of [[marks.shown, 'SHOWN'], [marks.collapsed, 'COLLAPSED'], [marks.capped, 'CAPPED']]) {
      for (const id of ids) { const k = `${id}|${state}`; if (!sent.current.has(k)) { sent.current.add(k); items.push({event_id: id, state}); } }
    }
    if (!items.length) return undefined;
    let fired = false;
    const t = setTimeout(() => {
      fired = true;
      fetch(deskApi('/alerts/history/marks'), {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({items: items.slice(0, 1000), source: 'desktop'})})
        .then(r => { if (!r.ok) throw new Error(String(r.status)); })
        .catch(() => items.forEach(i => sent.current.delete(`${i.event_id}|${i.state}`)));   // sent again with the next change
    }, 1500);
    return () => { clearTimeout(t); if (!fired) items.forEach(i => sent.current.delete(`${i.event_id}|${i.state}`)); };
  }, [sig, test, readOnly]); // eslint-disable-line react-hooks/exhaustive-deps
}
