'use client';
// System › Health's Chrome notifications card: on, off or blocked by Chrome for this browser, Send a test, today's
// counts and the last alert's chain. The record is owner only (the read answers 403 to anyone else). Places no order.
import {useState, useSyncExternalStore} from 'react';
import {useQuery} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {ideasBaseUrl} from '@/lib/backend-transport';
import {istClock} from '@/lib/ist-format';
import {QUERY_KEYS, POLL_DEFAULTS} from '@/hooks/query-core';
import GlanceRows from '@/components/ui/GlanceRows';
import {DELIVERY_PATH, NEEDS_TAB, chromeState, disableChrome, enableChrome, informationOn, onChromeState, sendChromeTest, setInformation} from '@/components/alerts-global/chrome-notify';
import {SoundSettings} from '@/components/alerts-global/SoundSettings';   // T-3832: the alert sound rows of this card
import styles from './SystemScreens.module.css';

export const useChromeState = () => useSyncExternalStore(onChromeState, chromeState, () => 'unsupported');

export const STATE_WORDS = {
  on: {chip: 'On', tone: 'ok', text: 'Alerts show as Chrome notifications in this browser.'},
  off: {chip: 'Off', tone: 'act', text: 'Alerts are not shown as Chrome notifications in this browser.'},
  blocked: {chip: 'Blocked by Chrome', tone: 'crit', text: 'Chrome is blocking notifications for this site. Allow them from the lock icon beside the address, then reload.'},
  unsupported: {chip: 'Not available', tone: 'info', text: 'This browser does not offer them. Use Chrome on the desktop.'},
};

/** The last alert's chain in plain words. Pure. */
export function chainWords(c) {
  if (!c) return 'No alert handled today.';
  const name = [String(c.kind || '').replace(/_/g, ' ').toLowerCase(), c.symbol].filter(Boolean).join(' ');
  const steps = [c.shown_at ? `shown ${istClock(c.shown_at)}${c.in_group ? ' in a group' : ''}` : `not shown (${c.not_shown || 'no record'})`,
    c.clicked_at ? `clicked ${istClock(c.clicked_at)}` : null, c.seen_at ? `Seen ${istClock(c.seen_at)}` : null];
  return `${name}: ${steps.filter(Boolean).join(', ')}`;
}
/** Today's counts in plain words. Pure. */
export const todayWords = (t) => (t ? `${t.alerts} alerts: ${t.shown} shown, ${t.clicked} clicked, ${t.seen} Seen, ${t.not_shown} not shown, ${t.no_record} with no tab open${t.blocked ? `, ${t.blocked} met a browser that Chrome blocks` : ''}` : '');

async function readDelivery() {
  const res = await backendFetch(`${ideasBaseUrl()}${DELIVERY_PATH}`, {cache: 'no-store', signal: new AbortController().signal});
  if (res.status === 403) return {ownerOnly: true};
  if (!res.ok) throw new Error(`the notification record answered HTTP ${res.status}`);
  return res.json();
}

/** the card's face as glance rows, a few words each; a row opens its full sentence. Pure. */
export function faceRows(state, record, failed = false) {
  const words = STATE_WORDS[state], today = record?.today, last = record?.last;
  return [
    {key: 'state', label: 'This browser', value: words.chip, level: state === 'on' ? 'info' : state === 'unsupported' ? undefined : 'watch', sentence: words.text, testId: 'chrome-state'},
    {key: 'needs', label: 'Needs', value: 'Chrome and an open tab', sentence: NEEDS_TAB, testId: 'chrome-needs-tab'},
    ...(failed ? [{key: 'record', label: 'Record', value: 'Not read', level: 'watch', sentence: 'The notification record could not be read this time.'}] : []),
    ...(today ? [{key: 'today', label: 'Today', value: `${today.shown} of ${today.alerts} shown`, sentence: todayWords(today), testId: 'chrome-today'},
      {key: 'last', label: 'Last alert', value: last ? (last.shown_at ? (last.seen_at ? 'Seen' : last.clicked_at ? 'Clicked' : 'Shown') : 'Not shown') : 'None', sentence: chainWords(last), testId: 'chrome-last'}] : []),
  ];
}

export function ChromeNotifyBody() {
  const state = useChromeState();
  const [note, setNote] = useState('');
  const [information, setInformationState] = useState(() => informationOn());
  const record = useQuery({queryKey: QUERY_KEYS.chromeDelivery, queryFn: readDelivery, staleTime: 15_000, ...POLL_DEFAULTS, retry: false, refetchInterval: 60_000});
  if (record.data?.ownerOnly) return <p className="ui-state" data-testid="chrome-owner-only">The owner’s browser only</p>;
  const test = () => setNote(sendChromeTest() ? 'Test sent. Nothing? Check Windows settings.' : '');
  return <div data-testid="chrome-notify" data-state={state}>
    <GlanceRows scope="chrome-notify" label="Chrome notifications" rows={faceRows(state, record.data, record.isError)} />
    <p className={styles.todo}>
      {state === 'on' ? <><button type="button" className="ui-btn" data-action="chrome-test" onClick={test}>Send a test</button>{' '}
        <button type="button" className="ui-btn" data-action="chrome-off" onClick={disableChrome}>Turn off</button>{' '}
        <button type="button" className="ui-btn" data-action="chrome-information" aria-pressed={information}
          title="Target hits and entries found are information: no notice unless you turn this on"
          onClick={() => { setInformation(!information); setInformationState(!information); }}>
          {information ? 'Target hits and entries: on' : 'Target hits and entries: off'}</button></>
        : state === 'off' ? <button type="button" className="ui-btn" data-action="chrome-on" onClick={() => { enableChrome(); }}>Enable Chrome notifications</button> : null}
    </p>
    {note ? <p role="status" className="ui-state">{note}</p> : null}
    <SoundSettings />
  </div>;
}

