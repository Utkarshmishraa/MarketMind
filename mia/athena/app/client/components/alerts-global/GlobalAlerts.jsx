'use client';
// T-394.3: mounted once by AppShell in shell v1 AND v2 (no switch: a safety feature). On the desk page the desk frame shows
// its own banner, so this one stays empty there while the frame is connected.
import CriticalBanner from './CriticalBanner';
import {useGlobalAlerts} from './useGlobalAlerts';

export default function GlobalAlerts({pathname}) {
  const {items, readOnly, soundBlocked, announce, ack, enableSound} = useGlobalAlerts(pathname);
  return (
    <CriticalBanner items={items} readOnly={readOnly} onAck={ack} soundBlocked={soundBlocked} onEnableSound={enableSound}
      announce={announce} showDeskLink={pathname !== '/orchestrator'} />
  );
}
