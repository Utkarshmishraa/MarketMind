// T-3938 (click audit, 17 Nov 2026, in session): the header's popovers (the Kite chip, Status, the alert panel, the Help
// menu, the phone Pages menu) stacked on one another, because opening one never closed another (a key press or a
// script opens without the outside press that useDismiss listens for). Now one is open at a time
// (components/ui/Popover.jsx useOneOpen, inside useDismiss and the shell's alert panel). Fails on the old code: both
// stayed open.
import {afterAll, beforeAll, describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {act, useState} from 'react';
import {installMiniDom} from './support/mini-dom.js';
import {useOneOpen} from '../components/ui/Popover.jsx';

const ROOT = path.resolve(__dirname, '..');
let createRoot;
beforeAll(async () => {
  installMiniDom();
  const bus = new EventTarget();   // the window's events (the mini DOM has none)
  Object.assign(globalThis, {addEventListener: bus.addEventListener.bind(bus), removeEventListener: bus.removeEventListener.bind(bus),
    dispatchEvent: bus.dispatchEvent.bind(bus)});
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  ({createRoot} = await import('react-dom/client'));
});
afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

describe('one header popover open at a time (T-3938)', () => {
  it('opening one closes the one that was open, whatever opened it', async () => {
    const open = {};
    const setters = {};
    function Pop({name}) {
      const [on, setOn] = useState(false);
      setters[name] = setOn;
      useOneOpen(on, () => setOn(false));
      open[name] = on;
      return null;
    }
    const host = document.createElement('div');
    const root = createRoot(host);
    await act(async () => { root.render(<><Pop name="status" /><Pop name="alerts" /><Pop name="help" /></>); });
    await act(async () => { setters.status(true); });
    expect(open).toEqual({status: true, alerts: false, help: false});
    await act(async () => { setters.alerts(true); });   // old code: Status stayed open under the alert panel
    expect(open).toEqual({status: false, alerts: true, help: false});
    await act(async () => { setters.help(true); });
    expect(open).toEqual({status: false, alerts: false, help: true});
    await act(async () => { root.unmount(); });
  });
  it('the shell\'s alert panel takes part, and every useDismiss popover does', () => {
    expect(fs.readFileSync(path.join(ROOT, 'components/shell/Shell.jsx'), 'utf8')).toMatch(/useOneOpen\(rail\.open, closeRail\)/);
    expect(fs.readFileSync(path.join(ROOT, 'components/ui/Popover.jsx'), 'utf8')).toMatch(/export function useDismiss\([^)]*\) \{\n {2}useOneOpen\(open, onClose\);/);
  });
});
