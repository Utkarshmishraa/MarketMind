'use client';
// T-394.3 / T-1399: the live half of the shell's alerts (a safety feature), loaded by ./GlobalAlerts.jsx when the rail
// mounts: the shell hook (polls, sounds, Seen) with the Desk's own alert rules (alerts-fx.js) feeds the ONE Alert box.
// The CRITICAL banner is retired: the box is the one alert place (T-1361 R1); owner 17 Nov 2026: so is the act-now banner.
import AlertBox from './AlertBox';
import {useGlobalAlerts} from './useGlobalAlerts';

export default function LiveAlerts({pathname, readOnly, onSummary = null, onOpenAlert = null, onClose = null}) {
  const {readOnly: sessionReadOnly, soundBlocked, announce, ack, snooze = null, dismiss = null} = useGlobalAlerts(pathname, readOnly);
  return <AlertBox readOnly={sessionReadOnly} onAck={ack} onSnooze={snooze} onDismiss={dismiss} soundBlocked={soundBlocked}
    announce={announce} onSummary={onSummary} onOpenAlert={onOpenAlert} onClose={onClose} />;
}
