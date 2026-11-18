// T-2558: the words of a failed read's last good data (components/ui/ReadError.tsx shows them), one rule for every page:
// the time of the last successful answer in the shared IST format, or that there was none. Pure.
import {istDateTimeLong} from './ist-format.js';

/** `at`: ms or ISO time of the last good answer (0 / null / '' = none). */
export function lastGoodText(at: number | string | null | undefined): string {
  const stamp = at ? istDateTimeLong(at) : '';
  return stamp ? `Last good data: ${stamp} IST.` : 'No successful read yet.';
}
