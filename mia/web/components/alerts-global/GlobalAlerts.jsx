'use client';
// T-394.3: mounted once by the app shell (components/shell/Shell.jsx) on every page (a safety feature). On the desk page the desk frame shows
// its own banner, so this one stays empty there while the frame is connected.
import CriticalBanner from './CriticalBanner';
import {useGlobalAlerts} from './useGlobalAlerts';

export default function GlobalAlerts({pathname, readOnly}) {
  const {items, readOnly: sessionReadOnly, soundBlocked, announce, ack} = useGlobalAlerts(pathname, readOnly);
  return (
    <CriticalBanner items={items} readOnly={sessionReadOnly} onAck={ack} soundBlocked={soundBlocked}
      announce={announce} showDeskLink={pathname !== '/orchestrator'} />
  );
}
