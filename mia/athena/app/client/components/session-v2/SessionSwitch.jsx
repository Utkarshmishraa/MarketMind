'use client';
// T-396: mounts the current Session control (default) or Session and checks v2 (?session=v2, or the remembered choice).
// The choice is read after mount, so the server and the first browser render show only a stable placeholder and nothing
// polls until it is known. T-910: with ?pt= / ?session= the server used to render the chosen layout at ITS clock and zone
// (dates, ages, after-close wording), so the browser hydrated different text (React #418/#423/#425).
import {useEffect, useState} from 'react';
import SessionControl from '@/components/SessionControl';
import SessionV2 from './SessionV2';
import {pickSessionMode} from './switch';

export default function SessionSwitch({query, config}) {
  const [mode, setMode] = useState(null);   // T-910: decided after mount, never during the server render
  useEffect(() => { setMode(pickSessionMode(query)); }, [query]);
  if (!mode) return <div data-testid="session-placeholder" aria-busy="true" />;
  if (mode === 'v2') return <SessionV2 config={config} />;
  return (
    <>
      <p style={{margin: '6px 16px 0', fontSize: 12}}>
        <a href="?session=v2" title="Try the T-396 Session and checks layout; ?session=v1 returns here (remembered in this browser)">Try the new Session and checks layout</a>
      </p>
      <SessionControl />
    </>
  );
}
