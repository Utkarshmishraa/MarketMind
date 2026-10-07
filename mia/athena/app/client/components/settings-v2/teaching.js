// T-397 teaching layer, written for THIS page (trader review must-fix 7): what each rule protects, whether a gate can be
// overridden, and what a risk change does in money. Learn mode is OFF until the user turns it on (remembered per
// browser, a convenience only). Teaching text never approves, ranks or recommends; it explains the rule on screen.

export const LEARN = {
  kite: 'One session per API key: the live machine owns it. A Kite session ends at 06:00 the next day; a session can also be ended during the day, and then quotes, fills and positions stop until you log in again.',
  rules: 'Read the chip first: "never overridable" means no reason can approve; "override with written reason" means you may approve with a logged reason; "advisory" never blocks; "not enforced" is not a protection.',
  risk: 'A change of risk percent changes 1R and the daily budget in money; lots are recalculated and the stop never moves (R-083). Nothing changes until the release window.',
  data: 'Up is not the same as fresh: a source can answer while its data is old. With one provider there is nothing to switch.',
  system: 'These rows describe the machine. The safe defaults (SHADOW, forwarding off, observe-only engine) never change from a browser or a phone.',
};

export const GLOSSARY = [
  ['ENFORCED · never overridable', 'A gate that blocks with no override.', 'fo_ban, quote_vs_levels, expiry and market_session (risk.yaml idea_gate.non_overridable_checks).', 'risk.yaml'],
  ['ENFORCED · override with written reason', 'A gate that blocks unless you write a reason.', 'The reason has a minimum length (risk.yaml idea_gate.min_override_chars) and is logged and reviewed; e.g. the chase limit or the spread.', 'risk.yaml'],
  ['Advisory', 'Shown, never blocks.', 'Personal figures and guardrails (D-006): 1R, the daily budget and the capital cap inform; they gate nothing.', 'DECISIONS.md D-006'],
  ['Not enforced', 'Shown, and not a protection.', 'No code reads it, or no blocking path does; changing it changes nothing.', 'settings_registry.yaml enforcement'],
  ['1R', 'The rupee risk of one standard trade.', 'Your risk percent of the base; the base is frozen each day at the first margins read.', 'T-400'],
  ['Base', 'What 1R is a percent of.', 'The lower of the Kite opening balance (less collateral while that relation is UNVERIFIED) and your trading capital cap; never a default figure.', 'risk_budget.yaml equity; T-400 review M8'],
  ['Daily budget', 'A number of R per day, shown for information.', 'Used = realised net loss + loss if every stop fills, from entry, charges included. An alert when used, never a block.', 'T-400 review M1'],
  ['Capital cap', 'The most premium in one trade, as a percent of the base.', 'No published standard; your preference. The worst case of a bought option (premium to zero) is shown in R beside it.', 'risk_budget.yaml'],
  ['Kite session expiry', 'The Kite access token expires at 06:00 the next day.', 'From 06:00 log in again on the live PC (step 2); log in before the pre-open so the start-of-day cash can be read.', 'kite.trade/docs/connect/v3/user/ (read 8 Oct 2026)'],
  ['Release window', 'When changes ship: 15:45-20:00 IST on trading days.', 'No change during the 08:30-15:45 freeze; the user clicks Update MarketMind on the live machine afterwards.', 'docs/PROCESS.md'],
];

export const TOUR = [
  ['Machine', 'Live machine or development PC, set by the environment, never by a browser setting.'],
  ['Kite', 'Three steps; valid until 06:00 the next day; log in before the pre-open; a session that ends mid-day says what stopped.'],
  ['Risk change', 'The effect in money before anything changes, and how a change is actually made.'],
  ['Rules', 'Each rule with whether it can be overridden and its source key; the count comes from the data.'],
];

export const LEARN_KEY = 'mia.settings.learn';
export function readLearn(storage) {
  try { return (storage ?? globalThis.localStorage)?.getItem(LEARN_KEY) === 'on'; } catch { return false; }
}
export function writeLearn(on, storage) {
  try { (storage ?? globalThis.localStorage)?.setItem(LEARN_KEY, on ? 'on' : 'off'); } catch { /* preference only */ }
}
