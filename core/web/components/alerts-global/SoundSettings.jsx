'use client';
// T-3832 (owner 17 Nov 2026): the alert sound rows of System > Chrome notifications, as glance rows: whether the browser
// blocks sound and voice (and the one click that allows them), each family's tone and voice on or off with "Play a
// sample", then voice and tones on or off, volume and the voice. Remembered in this browser (alert-voice
// VOICE_PREFS_KEY); the one sound on / off stays the header button. A phone plays no alert sound (T-2163). Places no
// order and changes no alert.
import {useEffect, useState} from 'react';
import GlanceRows from '@/components/ui/GlanceRows';
import {FAMILY_NAMES, FAMILY_ORDER, familySounds, loadVoicePrefs, readVoicePrefs, sampleLine, saveVoicePrefs} from './alert-voice';
import {soundToggle, useSoundToggle} from './sound-toggle';
import styles from '../system/SystemScreens.module.css';

const storage = () => { try { return window.localStorage; } catch { return null; } };
export const SILENT_TODAY = 'Silent today: only alerts that need you now make a sound.';
export const DESKTOP_ONLY = 'Alert sound is for the desktop browser; a phone stays silent.';
// owner 19 Nov 2026 ("plan exit alert is ringing even now", market closed): a trade alert is never said again outside the session
export const REPEAT_NOTE = 'Plan-exit and stop alerts repeat only while the market is open.';
// owner's decision 19 Nov 2026: when the market state cannot be read, money protection fails open (a silent stop is worse than one needless sound)
export const UNKNOWN_NOTE = 'If the market state cannot be read, a stop or exit alert sounds once.';
const STATE = {
  on: {value: 'On', level: 'info', sentence: 'Alert sound is on: a tone first, then a few words.'},
  off: {value: 'Off', level: 'watch', sentence: 'Alert sound is off: the sound button in the header turns it on.'},
  blocked: {value: 'Blocked', level: 'watch', sentence: 'The browser blocks alert sound and voice until one click on the page.'},
};
const outputWords = (tone, voice) => (tone && voice ? 'Tone and voice' : tone ? 'Tone only' : voice ? 'Voice only' : 'Off');

/** One row per family: its name, tone and voice on / off, whether it sounds today, its words. Pure. */
export function familyRows(prefs) {
  const p = readVoicePrefs(prefs);
  return FAMILY_ORDER.map((family) => {
    const sounds = familySounds(family), tone = sounds && p.families[family].tone, voice = sounds && p.families[family].voice;
    return {family, name: FAMILY_NAMES[family], sounds, tone, voice, value: sounds ? outputWords(tone, voice) : 'Silent today',
      sentence: sounds ? sampleLine(family) : SILENT_TODAY, sample: sampleLine(family)};
  });
}

function useVoices() {
  const [voices, setVoices] = useState([]);
  useEffect(() => {
    const sp = typeof window !== 'undefined' ? window.speechSynthesis : null;
    if (!sp) return undefined;
    const read = () => setVoices((sp.getVoices() || []).map((v) => ({name: v.name, lang: v.lang}))
      .sort((a, b) => Number(!/^en/i.test(a.lang)) - Number(!/^en/i.test(b.lang)) || a.name.localeCompare(b.name)));
    read();
    sp.addEventListener?.('voiceschanged', read);
    return () => sp.removeEventListener?.('voiceschanged', read);
  }, []);
  return voices;
}

export function SoundSettings() {
  const b = useSoundToggle();
  const [prefs, setPrefs] = useState(() => readVoicePrefs(null));
  const [note, setNote] = useState('');
  const voices = useVoices();
  useEffect(() => { setPrefs(loadVoicePrefs(storage())); }, []);
  const change = (next) => { const p = readVoicePrefs(next); setPrefs(p); saveVoicePrefs(storage(), p); };
  const setFamily = (family, key, on) => change({...prefs, families: {...prefs.families, [family]: {...prefs.families[family], [key]: on}}});
  const sample = async (family) => setNote(await soundToggle.sample(family) ? `Played: ${sampleLine(family)}` : 'Not played: click the page once, then try again.');
  const state = STATE[b.state] || STATE.blocked;
  const rows = [
    {key: 'sound', label: 'Alert sound', value: state.value, level: state.level, sentence: state.sentence, testId: 'alert-sound-state',
      action: b.state !== 'on' ? <button type="button" className="ui-btn" data-action="sound-allow" data-sound-toggle="" onClick={b.onClick}>
        {b.state === 'blocked' ? 'Allow sound' : 'Turn sound on'}</button> : null},
    {key: 'phone', label: 'Phone', value: 'Silent', sentence: DESKTOP_ONLY},
    {key: 'repeat', label: 'Repeats', value: 'Market open only', sentence: `${REPEAT_NOTE} ${UNKNOWN_NOTE}`},
    ...familyRows(prefs).map((r) => ({key: r.family, label: r.name, value: r.value, sentence: r.sentence,
      action: <span className={styles.todo} data-family={r.family} data-sounds={r.sounds ? 'true' : 'false'}>
        {r.sounds ? <>
          <label><input type="checkbox" checked={r.tone} onChange={(ev) => setFamily(r.family, 'tone', ev.target.checked)} /> Tone</label>
          <label><input type="checkbox" checked={r.voice} onChange={(ev) => setFamily(r.family, 'voice', ev.target.checked)} /> Voice</label>
        </> : null}
        <button type="button" className="ui-btn" data-action="sound-sample" data-sound-toggle="" title={r.sample} onClick={() => sample(r.family)}>Play a sample</button>
      </span>})),
  ];
  return (
    <div data-testid="alert-sound-settings" data-state={b.state}>
      <GlanceRows scope="alert-sound" label="Alert sound" rows={rows} />
      <p className={styles.todo}>
        <label><input type="checkbox" checked={prefs.voice} onChange={(ev) => change({...prefs, voice: ev.target.checked})} data-control="voice" /> Voice</label>
        <label><input type="checkbox" checked={prefs.tones} onChange={(ev) => change({...prefs, tones: ev.target.checked})} data-control="tones" /> Tones</label>
        <label>Volume <input type="range" min="0" max="1" step="0.1" value={prefs.volume} data-control="volume"
          onChange={(ev) => change({...prefs, volume: Number(ev.target.value)})} /></label>
        <label>Speaker <select value={prefs.voiceName} data-control="voice-name" onChange={(ev) => change({...prefs, voiceName: ev.target.value})}>
          <option value="">Indian English if offered</option>
          {voices.map((v) => <option key={`${v.name}|${v.lang}`} value={v.name}>{`${v.name} (${v.lang})`}</option>)}
        </select></label>
      </p>
      {note ? <p role="status" className="ui-state">{note}</p> : null}
    </div>
  );
}
