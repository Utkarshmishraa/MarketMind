import React from 'react';
import fs from 'node:fs';
import path from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe, expect, it} from 'vitest';
import PageHeader from '../components/ui/PageHeader';
describe('T-2087 hidden accessible duplicates are distinct from visible text', () => {
  it('retains the page heading for assistive technology without creating a second visible title', () => {
    const html = renderToStaticMarkup(<PageHeader title="Desk" />);
    expect(html).toMatch(/<h1[^>]*class="[^"]*srTitle[^"]*"[^>]*>Desk<\/h1>/);
  });
  it('marks the one-shot critical announcement as a screen-reader live region', () => {
    // T-2116: the shell owns it (outside the alerts rail, so a closed rail never mutes a new critical)
    const component = fs.readFileSync(path.resolve(__dirname, '../components/shell/Shell.jsx'), 'utf8');
    expect(component).toMatch(/className=\{styles\.sr\}[^>]*data-testid="global-alert-announcer"[^>]*role="alert"[^>]*aria-live="assertive"/);
  });
});
