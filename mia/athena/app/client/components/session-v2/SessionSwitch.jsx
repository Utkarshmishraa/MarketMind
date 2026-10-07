'use client';
// T-396: mounts the current Session control (default) or Session and checks v2 (?session=v2, or the remembered choice).
// With no query the remembered choice is read after mount, so nothing renders (and nothing polls) until it is known.
import {useEffect, useState} from 'react';
import SessionControl from '@/components/SessionControl';
import SessionV2 from './SessionV2';
import {pickSessionMode, queryChoice} from './switch';

export default function SessionSwitch({query, config}) {
  const [mode, setMode] = useState(queryChoice(query));
  useEffect(() => { setMode(pickSessionMode(query)); }, [query]);
  if (!mode) return null;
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
