// T-2474 / T-3409: "can the local AI answer questions now", the AI page's Local model card (it was System › Health's AI
// item; owner 12 Nov 2026 21:05: "AI should be a separate page not inside system"). Ready only when the AI service
// answers AND its model runtime is reachable AND a text model would run; the night rest (the board's header.night_rest,
// timed by the server through market_schedule) is information, any other not-ready is watch; AI is never act now (it is
// never a trading gate). Input: the operations board (its `ai` section and header). Pure.
import {aiStatus} from './model';
import {plainText} from '@/lib/plain-words';

const rec = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : {});
const list = v => (Array.isArray(v) ? v : []);
const said = (urgency, state, text, todo = null) => ({urgency, state, text, todo: urgency === 'info' ? null : todo});
const START = 'Press Start AI on this card if you want AI answers today.';

/** -> {urgency: 'watch'|'info', state, text, todo}; `boardFailed` = the operations board did not answer. */
export function aiReadiness({board, boardFailed = false}) {
  if (!board) return boardFailed ? said('watch', 'Could not check', 'Could not check: the operations board did not answer.', 'Reload the page in a minute.')
    : said('info', 'Checking…', 'Reading the AI status…');
  const ai = board.ai || null;
  if (!ai) return said('watch', 'Could not check', 'Could not check: the board has no AI section.', 'Reload the page in a minute.');
  const view = aiStatus(ai, ai.fetched_at || null);
  const runtime = rec(ai.runtime);
  const overnight = rec(rec(board.header).night_rest).stack === true;
  const offOvernight = () => said('info', 'Off overnight', 'AI model off overnight; it starts with the morning start.');
  if (view.kind === 'on') {
    const ready = String(runtime.state || '').toUpperCase() === 'READY' && runtime.runtime_reachable === true && runtime.text_ready !== false;
    if (ready) {
      return said('info', 'Ready', list(runtime.loaded).length ? 'Ready: the local model is loaded.'
        : 'Ready: the AI service answers; the model loads on the first question (or in the morning warm-up).');
    }
    if (runtime.runtime_reachable !== true) {
      if (overnight) return offOvernight();
      return said('watch', 'Model not running', 'The AI service answers but its local model runtime (Ollama) is not running, so questions get no answer. Trading never waits on it.',
        'Start Ollama on this PC (the morning start does it on a trading day), then press Start AI on this card.');
    }
    return said('watch', 'No model can run', 'No local model can answer questions now (none installed that handles text, or not enough free memory). Trading never waits on it.',
      'The Model and GPU card says which model is installed and why it cannot run.');
  }
  if (view.kind === 'busy') return said('info', 'Busy', `${view.text}. It answers slowly while it works.`);
  if (overnight) return offOvernight();
  const words = plainText(view.text).replace(/\.$/, '');
  return said('watch', 'Off', `${words}.${/never waits/i.test(words) ? '' : ' Trading never waits on it.'}`, START);
}
