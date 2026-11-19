// T-3133 (owner 6 Nov, "Application error: a client-side exception has occurred"): what a crashed page does. A chunk this
// tab cannot fetch (usually a tab open across a release: the old build's files are gone) reloads the page ONCE; any other
// crash shows the card (components/PageCrash.jsx). Either way one page_crash event says what failed, through the existing
// browser telemetry (lib/telemetry.ts, POST /api/ideas/operations/events), so a later report is not a guess.
// Read it back: GET /api/ideas/operations/events?event=page_crash. Unit tests: tests/t3133-page-crash.test.jsx.
import {flush, recordEvent} from './telemetry';

export const PAGE_CRASH_EVENT = 'page_crash';
/** The one guard: set just before the automatic reload, removed only after a healthy stretch. Set = never reload again. */
export const CHUNK_RELOAD_KEY = 'mm-chunk-reload';
/** A healthy stretch outlasts webpack's 120 s wait for a chunk, so a reload whose own chunk fails late still finds the flag. */
export const CHUNK_OK_MS = 130000;

const CHUNK_WORDS = /ChunkLoadError|Loading (CSS )?chunk \S+ failed|Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed/i;
const MESSAGE_MAX = 300;

/** A file of the page could not be fetched (webpack's chunk error, or a failed dynamic import in any browser's words). */
type CrashError = {name?: unknown; message?: unknown; digest?: unknown} | null | undefined;
export function isChunkError(error: CrashError): boolean {
  return String(error?.name || '') === 'ChunkLoadError' || CHUNK_WORDS.test(String(error?.message || ''));
}

const browserSession = () => (typeof window === 'undefined' ? null : window.sessionStorage);

/** Reloads unless this tab already did: true = reloading. Storage that cannot be read or written means no reload: only a
 *  flag that is really kept can promise there is no loop, and the card is always a safe answer. */
export function reloadOnce(storage: Pick<Storage, 'getItem' | 'setItem'> | null = browserSession(), reload: () => void = () => window.location.reload()): boolean {
  try {
    if (!storage || storage.getItem(CHUNK_RELOAD_KEY)) return false;
    storage.setItem(CHUNK_RELOAD_KEY, '1');
  } catch {
    return false;
  }
  reload();
  return true;
}

let openBoundaries = 0;
/** A boundary is showing: the page is not healthy, so the flag stays. Returns the close. */
export function boundaryOpened(): () => void {
  openBoundaries += 1;
  return () => { openBoundaries -= 1; };
}

/** Called once by the shell on load: the flag goes after CHUNK_OK_MS without a crash showing. Returns the cancel. */
export function clearChunkFlagWhenHealthy(storage: Pick<Storage, 'removeItem'> | null = browserSession(), ms: number = CHUNK_OK_MS): () => void {
  let timer: ReturnType<typeof setTimeout>;
  const check = () => {
    if (openBoundaries > 0) { timer = setTimeout(check, ms); return; }
    try { storage?.removeItem(CHUNK_RELOAD_KEY); } catch { /* blocked storage never held a flag */ }
  };
  timer = setTimeout(check, ms);
  return () => clearTimeout(timer);
}

type Builds = {build: string; serverBuild: string};
let builds: Builds = {build: '', serverBuild: ''};
/** The shell's two reads of the build: the one this tab loaded with and the one the server runs now. They differ on a stale tab. */
export function noteBuilds(build: unknown, serverBuild: unknown): void {
  builds = {build: String(build || ''), serverBuild: String(serverBuild || '')};
}

/** The error's own words without what could name a person: URL queries, e-mail addresses, long numbers and long tokens. */
export function plainMessage(error: CrashError): string {
  return String(error?.message || '')
    .replace(/\?[^\s)'"]*/g, '')
    .replace(/[^\s@'"]+@[^\s@'"]+/g, '[removed]')
    .replace(/[A-Za-z0-9_-]{32,}/g, '[removed]')
    .replace(/\d{7,}/g, '[removed]')
    .slice(0, MESSAGE_MAX);
}

/** The whole record, a fixed list of fields: the page is the path alone, and no stack, query, body or browser details. */
export function crashRecord(error: CrashError, where: string, page: unknown, known: Builds = builds) {
  return {
    kind: isChunkError(error) ? 'chunk' : 'render',
    where,
    message: plainMessage(error),
    digest: String(error?.digest || ''),
    page: String(page || '').split(/[?#]/)[0],
    build: known.build || 'unknown',
    server_build: known.serverBuild || 'unknown',
  };
}

/** Sent now, with keepalive: a chunk crash reloads straight after this call and the request has to outlive the page. */
export function reportCrash(error: CrashError, where: string): void {
  recordEvent(PAGE_CRASH_EVENT, crashRecord(error, where, typeof window === 'undefined' ? '' : window.location.pathname));
  flush({keepalive: true});
}
