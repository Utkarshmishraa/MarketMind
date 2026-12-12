// T-4477: a narrow System card must wrap its dialog actions, and neither stacked System page clips its content.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

describe('T-4477 System cards grow and their actions wrap', () => {
  it('wraps service-dialog buttons and keeps both stacked views content-sized', () => {
    const css = fs.readFileSync(path.join(WEB, 'components/system/SystemScreens.module.css'), 'utf8');
    const layout = fs.readFileSync(path.join(WEB, 'components/system/SystemViews.jsx'), 'utf8');
    const health = fs.readFileSync(path.join(WEB, 'components/system/HealthView.jsx'), 'utf8');
    expect(css).toMatch(/\.actions\s*\{[^}]*flex-wrap:\s*wrap/);
    expect(css).toMatch(/\.stack\s+\.screen,\s*\.stack\s+main,\s*\.stack\s*>\s*section\s*>\s*main\s*\{\s*height:\s*auto/);
    expect(css).toMatch(/\.stack\s+:global\(\.ui-page\)\s*\{[^}]*height:\s*auto;\s*overflow:\s*visible/);
    expect(layout).toContain('className={styles.stack}');
    expect(health).not.toMatch(/scroll:\s*true/);
  });
});
