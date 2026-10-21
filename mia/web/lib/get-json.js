/** Fetch same-origin JSON with a bounded wait and one consistent error contract. */
export async function getJson(url, timeoutOrSignal = 8000, signalTimeoutMs = 8000) {
  const controller = new AbortController();
  const externalSignal = timeoutOrSignal && typeof timeoutOrSignal === 'object' && 'aborted' in timeoutOrSignal
    ? timeoutOrSignal : null;
  const timeoutMs = externalSignal ? signalTimeoutMs : timeoutOrSignal;   // T-840: a slower read passes its own bound
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const abort = () => controller.abort();
  if (externalSignal?.aborted) controller.abort();
  else externalSignal?.addEventListener('abort', abort, {once: true});
  try {
    const response = await fetch(url, {cache: 'no-store', signal: controller.signal});
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body?.detail ? String(body.detail) : `HTTP ${response.status}`);
    return body;
  } catch (error) {
    throw new Error(error?.name === 'AbortError' ? (externalSignal?.aborted ? 'aborted' : 'timed out') : error?.message || 'unreachable');
  } finally {
    clearTimeout(timer);
    externalSignal?.removeEventListener('abort', abort);
  }
}
