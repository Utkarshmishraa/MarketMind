// T-1403 (T-1394 section 6.9, owner 22 Oct): the ONE label on every AI answer. It names the provider ("AI · qwen3:8b ·
// local"; Claude / Codex only on machines that opt in via AIAD_ANALYSIS_PROVIDERS, named as they are), says "not advice",
// and says plainly when the AI is off. Computed values (rules, indicators, risk maths) never carry it. Replaces AiChip:
// the owner's 22 Oct layout decision names the model, superseding the 8 Oct "AI only" chip. Presentation only.
export const NOT_ADVICE = 'not advice';
export const AI_OFF = 'AI is off (on demand)';

/** "AI · qwen3:8b · local" from what the answer or the runtime reports; never invents a provider. */
export function aiLabelText({model, provider, local} = {}) {
  const where = local === true ? 'local' : provider ? String(provider) : null;
  return ['AI', model ? String(model) : null, where].filter(Boolean).join(' · ');
}

/** @param {{model?: string | null, provider?: string | null, local?: boolean, off?: boolean, reason?: string}} props */
export default function AiLabel({model = null, provider = null, local = undefined, off = false, reason = ''} = {}) {
  if (off) {
    return <span className="ui-chip" data-tone="info" data-ai-label="off" title={reason || 'The pages work without it; start it with Start AI or mm ai on.'}>{AI_OFF}</span>;
  }
  const text = aiLabelText({model, provider, local});
  return (
    <span className="ui-chip" data-tone="info" data-ai-label="on" title={`${text}. AI-written: please verify. ${NOT_ADVICE}; AI never approves, sizes or places a trade.`}>
      {text} · {NOT_ADVICE}
    </span>
  );
}
