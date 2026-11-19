'use client';
// T-4237: the alert row's signal slot. It is tiny and sits inside the row's closed details; it waits until the owner opens
// them (the details element's own toggle) and only then downloads and mounts the body that reads the idea's case and draws
// the chart (./RailSignalBody), so a list of alerts costs no chart read and no chart code until one is opened.
import {lazy, Suspense, useEffect, useRef, useState} from 'react';
import styles from './AlertBox.module.css';

const Body = lazy(() => import('./RailSignalBody'));

export default function RailSignal({eventId}) {
  const ref = useRef(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const details = ref.current?.closest('details');
    if (!details) { setOpen(true); return undefined; }
    const sync = () => setOpen(details.open);
    sync();
    details.addEventListener('toggle', sync);
    return () => details.removeEventListener('toggle', sync);
  }, []);
  return <div ref={ref}>{open ? <Suspense fallback={<div className={styles.line}>Loading the signal…</div>}><Body eventId={eventId} /></Suspense> : null}</div>;
}
