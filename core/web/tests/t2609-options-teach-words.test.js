// T-2609 (1 Nov): the Options teaching words are plain. The five-step tour said "PCR", "OI" and "twelve tabs" and pointed
// at parts of the page that no longer exist, and nothing started it any more: it is deleted (retire means delete). The
// words still drawn (each question's "why these readings?" and Learn line) pass the same plain-words guard as the KPI
// texts and the glossary (tests/support/plain-words-guard.ts). Fails on the old code: TOUR was exported with codes in
// it, and the why / Learn lines said OI, ATM ±20, UNVALIDATED and risk.yaml.
import {describe, expect, it} from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {BANNED_CASED, CAPS_CODE, CAPS_OK} from './support/plain-words-guard';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function problems(text) {
  const out = [];
  if (BANNED_CASED(text) || /\b(PCR|OI|ATM)\b/.test(text)) out.push('banned word');
  const codes = (text.match(CAPS_CODE) || []).filter(w => !CAPS_OK.has(w) || ['ATM', 'PCR'].includes(w));
  if (codes.length) out.push(`code ${codes.join(',')}`);
  if (/\b[\w-]+\.(ya?ml|json|py|jsx?|tsx?|md)\b|_|\b[DTR]-\d{3,}\b|twelve tabs/i.test(text)) out.push('file, ticket or old page');
  return out;
}

describe('T-2609 Options teaching words', () => {
  it('has no tour (nothing starts it; its targets are gone)', async () => {
    const teach = await import('../components/market-insight/teach.js');
    expect(Object.keys(teach)).toEqual(['TEACH']);
    const parts = await import('../components/market-insight/parts.jsx');
    expect(parts).not.toHaveProperty('TourBanner');
    const screen = fs.readFileSync(path.join(ROOT, 'components/market-insight/InsightScreen.jsx'), 'utf8');
    expect(screen).not.toMatch(/tour/i);
  });

  it('every why and Learn line is in plain words', async () => {
    const {TEACH} = await import('../components/market-insight/teach.js');
    const bad = {};
    for (const [id, t] of Object.entries(TEACH)) for (const k of ['why', 'learn']) {
      const p = problems(t[k]);
      if (p.length) bad[`${id}.${k}`] = p;
    }
    expect(bad).toEqual({});
    expect(problems('Put OI over the ATM ±20 window (risk.yaml, UNVALIDATED).').length).toBeGreaterThan(0);   // the checker bites
  });
});
