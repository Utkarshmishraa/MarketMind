'use client';
// Every setting (the registry with its enforcement chips) and the owner's controls (the alerts-per-day cap, the
// daily-loss limit, the live switches), from one prepared read (GET /api/ideas/view/system/settings). T-3409: one card,
// on System › Settings (every setting but the AI's) and on the AI page (the AI's: components/ai/ai-settings.js). After the
// owner saves a control, that part is read again at once. The live switches stay owner-only: the ideas service refuses
// a write without the owner's service token. Places, modifies or cancels no order.
import {useQueryClient} from '@tanstack/react-query';
import {useSystemView} from '@/hooks/useSystemView';
import {AI_SWITCH_KEY} from '@/lib/ai-visibility';
import {buildControls} from '@/lib/session-controls';
import {splitAiSettings} from '@/components/ai/ai-settings';
import {SettingsList, SettingsWords} from './EverySetting';
import {calibrationView} from './calibration-due';
import {SETTINGS_CARD_COLS} from './storage-model';

/** The controls from the view's parts (a part that could not be read is null: its row says "not reported"). */
export function controlsOf(part) {
  const body = name => part(name).body ?? null;
  const lost = name => part(name).failed && !part(name).body;
  return buildControls({overview: body('settings'), today: body('session_today'), testMode: body('test_mode'), engine: body('engine'),
    batch: body('jobs'), alertCap: lost('alert_cap') ? null : body('alert_cap') ?? undefined,
    dayLoss: lost('day_loss') ? null : body('day_loss') ?? undefined, switches: lost('switches') ? null : body('switches')?.switches});
}

/** After the owner saved a control: that part is read back at once; a saved switch also refreshes the header's AI
 *  switch read (every page hides or shows AI from it). */
export async function afterSave(view, client, parts) {
  await view.rebuild(parts).catch(() => view.refetch());
  if (parts.includes('switches')) await client.invalidateQueries({queryKey: AI_SWITCH_KEY});
}

const CARDS = {
  rest: {id: 'settings', title: 'Every setting', help: 'Every setting and the owner’s live switches; the AI’s are on the AI page.'},
  ai: {id: 'ai-settings', title: 'AI settings', help: 'The AI demo switch, the local AI check and the AI’s limits.'},
};

/** T-3751 (1): the calibration-due card on System › Settings, from the same overview read as Every setting. */
export function useCalibrationCard() {
  const view = useSystemView('settings');
  const settings = view.part('settings');
  const model = calibrationView(settings.body);
  const lost = settings.failed && !settings.body;
  return {id: 'calibration-due', title: 'Calibration due', urgency: 'info', w: SETTINGS_CARD_COLS, count: model ? model.count : undefined,
    help: 'Settings no recorded study, citation or documented effect has closed yet, by class, with the reason and the next step. A report only.',
    ...(lost ? {reason: `The calibration report could not be read: ${settings.reason}`} : model ? {} : {state: 'loading'}),
    body: model ? <div data-testid="calibration-due">
      <p>{model.headline}</p>
      <ul>{model.classes.map(c => <li key={c.cls} data-testid="calibration-rule"><b>{c.title}</b>: {c.line}</li>)}</ul>
      {model.closedLine ? <p>{model.closedLine}</p> : null}
      {model.verdictLine ? <p>{model.verdictLine}</p> : null}
    </div> : null,
    detail: model ? <dl data-testid="calibration-values">{model.classes.flatMap(c => c.values.map(v =>
      <div key={v.id}><dt>{v.label}{v.decides ? ' (decides)' : ''}</dt>
        <dd>{c.title}: {v.state}.{v.why ? ` ${v.why}` : ''}{v.next ? ` Next: ${v.next}` : ''}{v.earliest ? ` Study can run from: ${v.earliest}.` : ''}</dd></div>))}</dl> : null};
}

/** The one settings card: `only` = 'rest' (System › Settings) or 'ai' (the AI page). */
export function useSettingsCard(only = 'rest') {
  const view = useSystemView('settings');
  const client = useQueryClient();
  const settings = view.part('settings');
  const all = Array.isArray(settings.body?.settings) ? settings.body.settings : [];
  const mine = splitAiSettings(all, view.isPending ? [] : controlsOf(view.part))[only];
  const overview = {data: settings.body ? {...settings.body, settings: mine.rows} : settings.body,
    isError: settings.failed && !settings.body, isPending: settings.loading};
  const saved = parts => () => afterSave(view, client, parts);
  const spec = CARDS[only];
  return {id: spec.id, title: spec.title, help: spec.help, urgency: 'info', w: SETTINGS_CARD_COLS, count: mine.rows.length + mine.controls.length,
    ...(overview.isError ? {reason: `The settings list could not be read: ${settings.reason}`} : {}),
    body: <SettingsList overview={overview} controls={mine.controls} onCapSaved={saved(['alert_cap'])}
      onDayLossSaved={saved(['day_loss'])} onSwitchSaved={saved(['switches'])} open={only === 'ai'} />,
    detail: <SettingsWords rows={mine.rows} />};
}
