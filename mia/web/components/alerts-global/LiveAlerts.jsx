'use client';
// T-394.3 / T-1399: the live half of the shell's alerts (a safety feature), loaded by ./GlobalAlerts.jsx right after the
// first paint: the shell hook (polls, sounds, Seen) with the Desk's own alert rules (alerts-fx.js) feeds the ONE Alert box.
// The CRITICAL banner is retired: the box is the one alert place (T-1361 R1).
// `startedAt`: performance.now() when the shell mounted the rail, so the first read keeps its time (T-1655).
import AlertBox from './AlertBox';
import {useGlobalAlerts} from './useGlobalAlerts';

export default function LiveAlerts({pathname, readOnly, help = null, startedAt = null, onSummary = null}) {
  const {readOnly: sessionReadOnly, soundBlocked, announce, ack, snooze = null, dismiss = null, sounds = []} = useGlobalAlerts(pathname, readOnly, startedAt);
  return <AlertBox readOnly={sessionReadOnly} onAck={ack} onSnooze={snooze} onDismiss={dismiss} soundBlocked={soundBlocked}
    announce={announce} sounds={sounds} help={help} onSummary={onSummary} />;
}
