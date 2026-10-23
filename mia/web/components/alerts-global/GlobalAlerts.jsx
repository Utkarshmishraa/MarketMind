'use client';
// T-394.3 / T-1399: mounted once by the app shell (components/shell/Shell.jsx) in the right rail on every page (a safety
// feature): the shell hook (polls, sounds, Seen) feeds the ONE Alert box. The CRITICAL banner is retired: the box is the
// one alert place (T-1361 R1).
import AlertBox from './AlertBox';
import {useGlobalAlerts} from './useGlobalAlerts';

export default function GlobalAlerts({pathname, readOnly, risk = null, help = null}) {
  const {readOnly: sessionReadOnly, soundBlocked, announce, ack} = useGlobalAlerts(pathname, readOnly);
  return <AlertBox readOnly={sessionReadOnly} onAck={ack} soundBlocked={soundBlocked} announce={announce} risk={risk} help={help} />;
}
