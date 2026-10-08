import styles from './ui.module.css';

// User 8 Oct 2026: every block a language model wrote carries ONE chip that says just "AI" with a short tooltip; computed
// values (rules, indicators, risk maths) never do, and the model name is not printed. MIA shows no AI text today (AI
// moved to AIAD, docs/AI_MIGRATION_PLAN.md); any AI text that reaches a MIA page must use this component.
export const AI_LABEL = 'AI';
export const AI_TOOLTIP = 'AI-written — please verify.';

export default function AiChip() {
  return <span className={styles.aiChip} data-ai-chip="" title={AI_TOOLTIP} aria-label={`AI: ${AI_TOOLTIP}`} tabIndex={0}>{AI_LABEL}</span>;
}
