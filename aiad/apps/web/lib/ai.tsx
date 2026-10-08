// The one "AI" chip of the AIAD web app (user, 8 Oct 2026: "tag on the UI which details are coming from the AI model";
// then "print just AI" and "no long tooltips"). It goes next to every block a language model wrote and NEVER next to
// computed values (rules, statistics, validation checks, retrieval results). Which model answered stays in the Requests
// log, not on the chip. Info tone, a visible word (not colour only) and a short focusable tooltip.

export const AI_LABEL = "AI";
export const AI_TOOLTIP = "AI-written — please verify.";

export function AiChip() {
  return (
    <span className="badge ai" data-ai-chip="" title={AI_TOOLTIP} aria-label={`AI: ${AI_TOOLTIP}`} tabIndex={0}>
      {AI_LABEL}
    </span>
  );
}
