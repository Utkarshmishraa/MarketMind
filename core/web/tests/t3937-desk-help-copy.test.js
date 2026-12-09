// T-3937: the Ideas help sheet said '1 bring the The option trade card into view' (a doubled article), listed keys for
// only 9 of the detail's 14 cards with nothing about the rest, used the jargon 'into the case file', and said sound is
// 'one on / off button ... (loudness = your system volume)' though each alert type's tone, volume and voice are settings
// now. Behaviour only.
import {describe, expect, it} from 'vitest';
import {keyHelpLines} from '../components/desk/case/case-model';
import {SOUND_HELP} from '../components/desk/case/DeskKeys';

const TITLES = ['Decision', 'Money needed per lot', 'The option trade', 'Trade levels', 'Against the plan', 'Past results',
  'Option strike', 'Alerts', 'AI note', 'Your process note', 'Chart', 'News', 'History', 'Checks'];

describe('the Ideas help sheet copy', () => {
  const lines = keyHelpLines(TITLES);
  const words = lines.map(([k, v]) => `${k} ${v}`).join(' | ');
  it('no doubled article and no case-file jargon', () => {
    expect(words).not.toMatch(/\bthe the\b/i);
    expect(words).not.toMatch(/case file/i);
    expect(lines.find(([k]) => k === '3')[1]).toContain('“The option trade”');
  });
  it('every card is accounted for: keys 1 to 9, the rest named as having no key', () => {
    for (const t of TITLES) expect(words).toContain(`“${t}”`);
    expect(lines.filter(([k]) => /^[1-9]$/.test(k))).toHaveLength(9);
  });
  it('the sound line points at the per-alert-type tone, volume and voice settings', () => {
    expect(SOUND_HELP).toMatch(/tone/);
    expect(SOUND_HELP).toMatch(/volume/);
    expect(SOUND_HELP).toMatch(/voice/);
    expect(SOUND_HELP).not.toMatch(/the volume and the voice/);
    expect(SOUND_HELP).not.toMatch(/loudness = your system volume/);
  });
});
