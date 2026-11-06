'use client';
// T-3102: System › Health's Chrome notifications card: on, off or blocked by Chrome for this browser, Send a test, today's
// counts and the last alert's chain. The record is owner only (the read answers 403 to anyone else). Places no order.
import {useState, useSyncExternalStore} from 'react';
import {useQuery} from '@tanstack/react-query';
import {backendFetch} from '@/lib/api-client';
import {orchestratorBaseUrl} from '@/lib/backend-transport';
import {istClock} from '@/lib/ist-format';
import {QUERY_KEYS, POLL_DEFAULTS} from '@/hooks/query-core';
import {Chip} from '@/components/ui';
import {DELIVERY_PATH, NEEDS_TAB, chromeState, disableChrome, enableChrome, onChromeState, sendChromeTest} from '@/components/alerts-global/chrome-notify';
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
export const todayWords = (t) => (t ? `${t.alerts} alerts: ${t.shown} shown, ${t.clicked} clicked, ${t.seen} Seen, ${t.not_shown} not shown, ${t.no_record} with no tab open` : '');

async function readDelivery() {
  const res = await backendFetch(`${orchestratorBaseUrl()}${DELIVERY_PATH}`, {cache: 'no-store', signal: new AbortController().signal});
  if (res.status === 403) return {ownerOnly: true};
  if (!res.ok) throw new Error(`the notification record answered HTTP ${res.status}`);
  return res.json();
}

export function ChromeNotifyBody() {
  const state = useChromeState();
  const [note, setNote] = useState('');
  const record = useQuery({queryKey: QUERY_KEYS.chromeDelivery, queryFn: readDelivery, staleTime: 15_000, ...POLL_DEFAULTS, retry: false, refetchInterval: 60_000});
  const words = STATE_WORDS[state];
  if (record.data?.ownerOnly) return <p className={styles.line} data-testid="chrome-owner-only">Only the owner’s own browser can turn these on.</p>;
  const enable = async () => {
    const after = await enableChrome();
    setNote(after === 'on' ? '' : STATE_WORDS[after].text);
  };
  const test = () => setNote(sendChromeTest() ? 'Test sent. If nothing appeared, check Windows notification settings for Chrome and Focus assist.' : '');
  return <div data-testid="chrome-notify" data-state={state}>
    <p className={styles.line}>{words.text}</p>
    <p className={styles.line} data-testid="chrome-needs-tab">{NEEDS_TAB}</p>
    <p className={styles.todo}>
      {state === 'on' ? <><button type="button" className="ui-btn" data-action="chrome-test" onClick={test}>Send a test</button>{' '}
        <button type="button" className="ui-btn" data-action="chrome-off" onClick={disableChrome}>Turn off</button></>
        : state === 'off' ? <button type="button" className="ui-btn" data-action="chrome-on" onClick={enable}>Enable Chrome notifications</button> : null}
    </p>
    {note ? <p role="status" className={styles.line}>{note}</p> : null}
    {record.isError ? <p className={styles.line}>The notification record could not be read this time.</p> : null}
    {record.data ? <>
      <p className={styles.line} data-testid="chrome-today">Today: {todayWords(record.data.today)}</p>
      <p className={styles.line} data-testid="chrome-last">Last alert: {chainWords(record.data.last)}</p></> : null}
  </div>;
}

export const ChromeChip = () => {
  const words = STATE_WORDS[useChromeState()];
  return <Chip tone={words.tone}>{words.chip}</Chip>;
};
