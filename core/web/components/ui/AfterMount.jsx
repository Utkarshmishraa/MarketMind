'use client';
// One mount gate for pages whose first render depends on the browser's clock and zone (T-910: a server render at ITS clock
// hydrated different text, React #418/#423/#425). The server and the first browser render show only `placeholder`
// (default: nothing); the children render after mount. `initialMounted` is for tests only. T-1198: replaces the three
// layout switches (Trades, Session, Settings) now that each page has one layout.
import {useEffect, useState} from 'react';

export default function AfterMount({children, placeholder = null, initialMounted = false}) {
  const [mounted, setMounted] = useState(initialMounted);
  useEffect(() => { setMounted(true); }, []);
  return mounted ? children : placeholder;
}
