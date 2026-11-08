'use client';
// System › Settings: Every setting (the registry with its enforcement chips) and the owner's controls (the alerts-per-day
// cap, the daily-loss limit, the live switches), from one prepared read (GET /api/ideas/view/system/settings). After the
// owner saves a control, that part is read again at once. The live switches stay owner-only: the ideas service refuses a
// write without the owner's service token. Places, modifies or cancels no order.
import {useQueryClient} from '@tanstack/react-query';
import {PageLayout} from '@/components/ui';
import {useSystemView} from '@/hooks/useSystemView';
import {AI_SWITCH_KEY} from '@/lib/ai-visibility';
import {buildControls} from '@/lib/session-controls';
import {SettingsList, SettingsWords} from './EverySetting';
import {SETTINGS_CARD_COLS} from './storage-model';
import styles from './SystemScreens.module.css';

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

export default function SettingsView() {
  const view = useSystemView('settings');
  const client = useQueryClient();
  const settings = view.part('settings');
  const overview = {data: settings.body, isError: settings.failed && !settings.body, isPending: settings.loading};
  const controls = view.isPending ? [] : controlsOf(view.part);
  const saved = parts => () => afterSave(view, client, parts);
  const rows = Array.isArray(settings.body?.settings) ? settings.body.settings : [];
  const cards = [
    {id: 'settings', title: 'Every setting', urgency: 'info', w: SETTINGS_CARD_COLS, count: rows.length + controls.length,
      ...(overview.isError ? {reason: `The settings list could not be read: ${settings.reason}`} : {}),
      body: <SettingsList overview={overview} controls={controls} onCapSaved={saved(['alert_cap'])}
        onDayLossSaved={saved(['day_loss'])} onSwitchSaved={saved(['switches'])} />,
      detail: <SettingsWords rows={rows} />},
  ];
  return <main className={styles.screen} data-page="system-settings" data-system-view="settings">
    <h1 className="ui-sr">System · Settings</h1>
    <PageLayout label="System · Settings" kpis={[]} cards={cards} />
  </main>;
}
