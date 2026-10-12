import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const pageSource = readFileSync(join(__dirname, '..', 'app', 'settings', 'page.jsx'), 'utf8');

describe('Settings page composition boundary', () => {
  it('keeps route composition small and delegates the legacy view', () => {
    expect(pageSource.split(/\r?\n/).length).toBeLessThanOrEqual(12);
    expect(pageSource).toContain("from '@/components/settings-v2/SettingsSwitch'");
    expect(pageSource).toContain("from '@/components/settings/LegacySettingsPage'");
    expect(pageSource).toContain('useSettingsConfig()');
    expect(pageSource).toContain('<SettingsSwitch config={config} Legacy={LegacySettingsPage} />');
    expect(pageSource).not.toMatch(/\b(useState|useEffect|fetch)\s*\(/);
  });
});
