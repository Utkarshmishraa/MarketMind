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
    const component = fs.readFileSync(path.resolve(__dirname, '../components/alerts-global/AlertBox.jsx'), 'utf8');
    expect(component).toMatch(/className=\{styles\.sr\}[^>]*data-testid="global-alert-announcer"[^>]*role="alert"[^>]*aria-live="assertive"/);
  });
});
