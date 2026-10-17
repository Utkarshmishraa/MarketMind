'use client';
// T-391: mounts the current Personal trades page (default) or Personal trades v2 (?pt=v2, or the remembered choice).
// The choice is read after mount, so the server and the first browser render show only a stable placeholder and nothing
// polls until it is known. T-910: with ?pt= / ?session= the server used to render the chosen layout at ITS clock and zone
// (dates, ages, after-close wording), so the browser hydrated different text (React #418/#423/#425).
import {useEffect, useState} from 'react';
import PersonalTrades from '@/components/personal/PersonalTrades';
import PersonalTradesV2 from './PersonalTradesV2';
import {pickPtMode} from './switch';

export default function PersonalTradesSwitch({query, config}) {
  const [mode, setMode] = useState(null);   // T-910: decided after mount, never during the server render
  useEffect(() => { setMode(pickPtMode(query)); }, [query]);
  if (!mode) return <div data-testid="pt-placeholder" aria-busy="true" />;
  if (mode === 'v2') return <PersonalTradesV2 config={config} />;
  return (
    <>
      <p style={{margin: '6px 16px 0', fontSize: 12}}>
        <a href="?pt=v2" title="Try the T-391 Personal trades layout; ?pt=v1 returns here (remembered in this browser)">Try the new Personal trades layout</a>
      </p>
      <PersonalTrades schedule={config?.schedule ?? null} />
    </>
  );
}
