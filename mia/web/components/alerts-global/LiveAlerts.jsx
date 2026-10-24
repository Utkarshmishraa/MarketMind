'use client';
// T-394.3 / T-1399: the live half of the shell's alerts (a safety feature), loaded by ./GlobalAlerts.jsx right after the
// first paint: the shell hook (polls, sounds, Seen) with the Desk's own alert rules (alerts-fx.js) feeds the ONE Alert box.
// The CRITICAL banner is retired: the box is the one alert place (T-1361 R1).
// `startedAt`: performance.now() when the shell mounted the rail, so the first read keeps its time (T-1655);
// `earlyMessages`: the window messages that arrived before this code (./early-messages.js), replayed by the hook.
import AlertBox from './AlertBox';
import {useGlobalAlerts} from './useGlobalAlerts';

export default function LiveAlerts({pathname, readOnly, risk = null, help = null, startedAt = null, earlyMessages = null}) {
  const {readOnly: sessionReadOnly, soundBlocked, announce, ack} = useGlobalAlerts(pathname, readOnly, startedAt, earlyMessages);
  return <AlertBox readOnly={sessionReadOnly} onAck={ack} soundBlocked={soundBlocked} announce={announce} risk={risk} help={help} />;
}
