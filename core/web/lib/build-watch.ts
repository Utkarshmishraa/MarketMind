// T-3111 (delivery review, loss 13): a tab left open across a release keeps the alert rules it loaded with, and nothing said
// so. The first build this tab reads is the one it loaded with (the server's MARKETMIND_BUILD_SHA, /api/shell/machine);
// a later read that differs means the page is old. Pure (unit-tested in tests/t3111-delivery.test.js).

/** How often the tab asks which build the server runs, also while hidden: a stale hidden tab is the one nobody looks at. */
export const BUILD_WATCH_MS = 60000;

const known = (build: unknown): string => {
  const text = String(build ?? '').trim();
  return text && !/^(unknown|not read yet)$/i.test(text) ? text : '';
};

/** The build this tab loaded with: kept once read; an unreadable answer never sets it. */
export const loadedBuild = (kept: string | null | undefined, read: unknown): string => kept || known(read);

/** The server runs another build than this tab loaded with. An unreadable read says nothing. */
export const buildChanged = (loaded: string | null | undefined, read: unknown): boolean =>
  Boolean(loaded && known(read) && known(read) !== loaded);

export type BuildPlan = 'none' | 'reload' | 'notice';

/** What to do about it. 'reload': a hidden tab with no audio running loses nothing. 'notice': the person decides when: the tab
 *  may be mid-typing, and a reload would lock the audio of a tab that can sound now (a browser unlocks audio only on a
 *  click in that page), which would silence the next stop for the sake of newer rules. 'none': this tab is current. */
export function buildPlan({changed, hidden, audioRunning}: {changed: boolean; hidden: boolean; audioRunning: boolean}): BuildPlan {
  if (!changed) return 'none';
  return hidden && !audioRunning ? 'reload' : 'notice';
}

export const BUILD_NOTICE = Object.freeze({text: 'New version is live',
  line: 'This tab still runs the old alert rules. Reload it to get the new ones (sound needs one click after a reload).',
  action: 'Reload'});
