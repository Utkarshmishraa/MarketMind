// Owner 17 Nov 2026, in session: "remove banner of alerts its also blocking the index banner" and "better design for side
// menu of alerts its blocking entire view when opened". The alert banner over the Market strip is retired (a new act-now
// alert lights the header's one alert control instead; its sound is the shell hook's, unchanged), and the alert panel is
// a non-modal panel under the header and the strip: its size from layout.json alertsPanel, no backdrop, the page behind
// usable, a bottom sheet on a phone. Fails on the old code: the shell drew `alert-banner` over the strip, the rail ran
// from under the header to the window's bottom over the page, and nothing lit the alert control.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {AlertsButton} from '../components/shell/Strip.jsx';
import {PANEL_VARS} from '../components/shell/Shell.jsx';
import {LAYOUT} from '../lib/ui-layout.js';
import {shellSounds} from '../components/alerts-global/model.js';

const ROOT = path.resolve(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(ROOT, f), 'utf8');
const code = (src) => src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|\s)\/\/.*$/gm, '$1');   // comments out
const rule = (css, sel) => {
  const at = css.indexOf(`${sel} {`);
  return at < 0 ? '' : css.slice(at, css.indexOf('}', at) + 1);
};

describe('no alert banner over the strip; the header control lights up and the sound still plays', () => {
  it('the shell draws no alert banner and nothing of the alerts lies over the Market strip', () => {
    const shell = read('components/shell/Shell.jsx');
    expect(shell).not.toContain('alert-banner');   // old code: the banner bar over the index strip
    const css = read('components/shell/Shell.module.css');
    expect(rule(css, '.critNotice')).not.toMatch(/position:\s*absolute/);   // the shell's own notices sit under it now
  });
  it('a new act-now alert lights the one alert control (keyed, so each new alert replays it once)', () => {
    const lit = renderToStaticMarkup(<AlertsButton alerts={{open: 2, critical: 0, state: 'ok', actNow: {count: 2, ideas: 2, trades: 0, critical: 0}, pulse: 'E-9'}} />);
    expect(lit).toMatch(/data-testid="alerts-pulse"[^>]*data-pulse="E-9"/);
    expect(lit).toMatch(/data-testid="alerts-button-count"[^>]*>2</);
    const calm = renderToStaticMarkup(<AlertsButton alerts={{open: 2, critical: 0, state: 'ok', actNow: {count: 2, ideas: 2, trades: 0, critical: 0}}} />);
    expect(calm).not.toContain('alerts-pulse');
  });
  it('the sound of an act-now alert still plays (the banner never decided it)', () => {
    const effects = [{id: 'v', isNew: true, visual: 'flash', sound: 'double', event: 'READY_VERIFIED', everyEvent: true, verified: true},
      {id: 's', isNew: true, visual: 'flash', sound: 'siren', event: 'STOP_HIT', severity: 'critical'}];
    expect(shellSounds(effects).map((e) => e.id)).toEqual(['v', 's']);
  });
});

describe('the alert panel does not block the page', () => {
  const css = read('components/shell/Shell.module.css');
  const rail = rule(css, '.rail');
  it('its size is the one layout config: about 360 px wide, up to 70 % of the window, half on a phone', () => {
    expect(LAYOUT.alertsPanel).toMatchObject({width: 360, maxHeightPct: 70, phoneMaxHeightPct: 50});
    expect(PANEL_VARS).toEqual({'--alerts-panel-w': '360px', '--alerts-panel-max-h': '70vh', '--alerts-sheet-max-h': '50vh'});
  });
  it('anchored under the header and the strip, as tall as its content, its own scroll; never the whole height', () => {
    expect(rail).toMatch(/top:\s*calc\(var\(--shell-chrome-h/);   // under the measured header + Market strip
    expect(rail).toMatch(/bottom:\s*auto/);   // old code: bottom: 0 (the whole window under the header)
    expect(rail).toMatch(/max-height:\s*var\(--alerts-panel-max-h\)/);
    expect(rail).toMatch(/overflow:\s*auto/);
    expect(rail).toMatch(/width:\s*min\(var\(--alerts-panel-w\)/);
  });
  it('no backdrop and not modal: the page behind stays visible, scrollable and clickable', () => {
    const shell = read('components/shell/Shell.jsx');
    expect(code(shell)).not.toMatch(/backdrop|aria-modal/i);
    expect(code(css)).not.toMatch(/backdrop/i);
    expect(shell).toMatch(/data-testid="shell-rail"[^>]*\n?[^>]*role="region"/);
    expect(shell).toContain("railDo('close');   // owner 17 Nov 2026: opening an alert from the panel goes there and closes the panel");
  });
});
