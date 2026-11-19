// T-3907 follow-up (live check 17 Nov 2026 12:38, 1024 x 768, read-only): the alert panel under the header. Faults
// seen: Esc left it open; every row carried six buttons (Open in Ideas / Seen / Snooze 5 / Snooze 15 / Snooze to close /
// Dismiss), so rows were tall. Fails on the old code: no panelEscape / useNonModalPanel and the shell's Esc gave up on a
// key a page had marked handled; the row's buttons sat in the row. SIMULATED alerts, fixed clock, no browser.
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {act} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {installMiniDom} from './support/mini-dom.js';
import {panelEscape, useNonModalPanel} from '../components/ui/Popover.jsx';
import {AlertRow, rowView} from '../components/alerts-global/AlertBox.jsx';

const ROOT = path.resolve(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
const NOW = Date.parse('2026-11-17T05:47:00Z');   // Tue 17 Nov 2026, 11:17 IST
const RAW = 'PERSISTENT26NOV6100CE', NAME = 'PERSISTENT Nov 6100 Call';   // T-4226: the one contract wording

describe('Esc closes the alert panel wherever the focus is', () => {
  const panel = {contains: (n) => n?.inPanel === true};
  const el = (over = {}) => ({closest: () => null, ...over});
  const esc = (target, prevented = false) => ({key: 'Escape', target, defaultPrevented: prevented});
  it('the page (also when a page key handler marked it handled), the panel and the header all close it', () => {
    expect(panelEscape(esc(el()), panel)).toBe(true);
    expect(panelEscape(esc(el(), true), panel)).toBe(true);   // old code: the shell ignored an Esc a page had marked handled
    expect(panelEscape(esc(el({inPanel: true})), panel)).toBe(true);
    expect(panelEscape(esc(null), panel)).toBe(true);
    expect(panelEscape({key: 'Enter', target: el()}, panel)).toBe(false);
  });
  it('a drawer, dialog or popover that holds the focus keeps its own Esc', () => {
    const inDrawer = el({closest: (sel) => (sel.includes('.ui-drawer') ? {} : null)});
    expect(panelEscape(esc(inDrawer), panel)).toBe(false);
  });

  describe('the hook, on the window before any page key', () => {
    let createRoot, bus;
    beforeAll(async () => {
      installMiniDom();
      bus = new EventTarget();
      Object.assign(globalThis, {addEventListener: bus.addEventListener.bind(bus), removeEventListener: bus.removeEventListener.bind(bus),
        dispatchEvent: bus.dispatchEvent.bind(bus)});
      globalThis.IS_REACT_ACT_ENVIRONMENT = true;
      ({createRoot} = await import('react-dom/client'));
    });
    afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });
    it('an Esc a page already marked handled still closes it, and goes no further', async () => {
      const onClose = vi.fn();
      function Panel({open}) { useNonModalPanel(open, {panel: {current: null}, control: '[data-testid="alerts-button"]', onClose}); return null; }
      const root = createRoot(document.createElement('div'));
      await act(async () => { root.render(<Panel open />); });
      const ev = new Event('keydown', {cancelable: true});
      Object.defineProperty(ev, 'key', {value: 'Escape'});
      const stop = vi.spyOn(ev, 'stopImmediatePropagation');
      ev.preventDefault();   // the Ideas keys mark an Esc handled when they clear a flash
      bus.dispatchEvent(ev);
      expect(onClose).toHaveBeenCalledWith('escape');
      expect(stop).toHaveBeenCalled();   // one Esc closes one layer: no page key acts on it after the panel
      await act(async () => { root.render(<Panel open={false} />); });
      onClose.mockClear();
      const again = new Event('keydown');
      Object.defineProperty(again, 'key', {value: 'Escape'});
      bus.dispatchEvent(again);
      expect(onClose).not.toHaveBeenCalled();   // closed: nothing listens
      await act(async () => { root.unmount(); });
    });
  });

  it('the shell uses it (the old bubble-phase listener that gave up on a handled Esc is gone); Close puts the focus back', () => {
    const shell = read('components/shell/Shell.jsx');
    expect(shell).toMatch(/useNonModalPanel\(rail\.open, \{panel: railBox, control: ALERTS_CONTROL, focusTarget: '#shell-alerts'/);
    expect(shell).not.toMatch(/event\.key !== 'Escape' \|\| event\.defaultPrevented/);
    expect(shell).toMatch(/onClose=\{closePanel\}/);
    expect(shell).toMatch(/const closePanel = useCallback\(\(\) => \{ railDo\('close'\); document\.querySelector\(ALERTS_CONTROL\)\?\.focus/);
  });
});

describe('a panel row is one line; its actions wait behind one control', () => {
  const choices = [{minutes: 5, label: '5 min'}, {minutes: 15, label: '15 min'}];
  const idea = {id: 'a1', tier: 'dec', word: 'READY, VERIFIED', event: 'READY_VERIFIED', source: 'alert', kind: 'idea', actNow: true,
    contract: RAW, at: NOW - 60_000, desk: true, focus: 'E-1', number: 'Now 22.10 vs entry 21.40 (+3.3%)'};
  const trade = {id: 't1', tier: 'crit', word: 'YOUR STOP', event: 'STOP_HIT', source: 'alert', kind: 'trade', actNow: true,
    contract: 'NIFTY26NOV25000PE', at: NOW - 30_000, trade: '/trades?trade=P1', severity: 'critical'};
  const html = (item) => renderToStaticMarkup(<AlertRow item={item} now={NOW} readOnly={false} onSeen={() => {}} onSnooze={() => {}}
    onDismiss={() => {}} choices={choices} />);
  it('the line is the name, the state word and the time, and it opens the alert (Ideas or Trades)', () => {
    const a = html(idea);
    expect(a).toMatch(/<a [^>]*data-testid="alert-open-idea"[^>]*href="\/ideas\?focus=E-1"/);
    expect(a).toContain(`>${NAME}</span><b>READY, VERIFIED</b>`);
    expect(a).toContain('>11:16</span></a>');
    expect(a).not.toContain(RAW);
    expect(html(trade)).toMatch(/<a [^>]*data-testid="alert-open-trade"[^>]*href="\/trades\?trade=P1"/);
    expect(rowView(idea, NOW)).toMatchObject({name: NAME, time: '11:16', where: 'Ideas'});
  });
  it('Seen, Snooze and Dismiss sit behind the one "more" control, never on the line', () => {
    const a = html(idea);
    expect(a.match(/<details/g)).toHaveLength(1);
    const line = a.slice(0, a.indexOf('<details'));
    expect(line).not.toMatch(/data-control=|<button/);   // old code: six buttons in the row
    const more = a.slice(a.indexOf('<details'));
    for (const c of ['seen', 'snooze', 'dismiss']) expect(more).toContain(`data-control="${c}"`);
    expect(more).toContain('data-testid="alert-number"');
    expect(a).not.toContain('Open in Ideas</a>');
  });
  it('a read-only viewer gets the line and the number only', () => {
    const ro = renderToStaticMarkup(<AlertRow item={idea} now={NOW} readOnly />);
    expect(ro).not.toContain('data-control=');
  });
});
