// T-803 RECURRING: the app meets Chrome's install criteria (web.dev/articles/install-criteria, updated 2024-09-19), so it
// can be installed as a desktop app, where Chrome lets it play alert sounds without a click per page load.
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import manifest from '../app/manifest.js';

describe('T-803 installable web app', () => {
  const m = manifest();
  it('has a name, a start URL, a standalone display and is not deferring to a store app', () => {
    expect(m.name || m.short_name).toBeTruthy();
    expect(m.start_url).toBe('/');
    expect(['fullscreen', 'standalone', 'minimal-ui', 'window-controls-overlay']).toContain(m.display);
    expect(m.prefer_related_applications ?? false).toBe(false);
  });
  it('has 192px and 512px PNG icons that exist and are real PNG files', () => {
    for (const size of [192, 512]) {
      const icon = m.icons.find(i => i.sizes === `${size}x${size}`);
      expect(icon?.type).toBe('image/png');
      const file = join(process.cwd(), 'public', icon.src);
      expect(existsSync(file)).toBe(true);
      expect(readFileSync(file).subarray(1, 4).toString()).toBe('PNG');
    }
  });
});
