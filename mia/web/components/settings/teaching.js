import {createLearnPreference} from '../ui/learn-preference';

// T-397 teaching layer, written for THIS page (trader review must-fix 7): what each rule protects, whether a gate can be
// overridden, and the account facts (T-885: no personal sizing rule). Learn mode is OFF until the user turns it on (remembered per
// browser, a convenience only). Teaching text never approves, ranks or recommends; it explains the rule on screen.

export const LEARN = {
  kite: 'One session per API key: the live machine owns it. A Kite session ends at 06:00 the next day; a session can also be ended during the day, and then quotes, fills and positions stop until you log in again.',
  rules: 'Read the chip first: "never overridable" means no reason can approve; "override with written reason" means you may approve with a logged reason; "advisory" never blocks; "not enforced" is not a protection.',
  risk: 'The base and the Kite cash are read from Kite with their time. Cards show the lots that cash allows and the risk per lot at the stop: facts, never an instruction.',
  data: 'Up is not the same as fresh: Kite can answer while its data is old, so every price carries its age.',
  system: 'These rows describe the machine. The safe defaults (SHADOW, watch-only engine) never change from a browser or a phone.',
};

export const GLOSSARY = [
  ['ENFORCED · never overridable', 'A gate that blocks with no override.', 'fo_ban, quote_vs_levels, expiry and market_session (risk.yaml idea_gate.non_overridable_checks).', 'risk.yaml'],
  ['ENFORCED · override with written reason', 'A gate that blocks unless you write a reason.', 'The reason has a minimum length (risk.yaml idea_gate.min_override_chars) and is logged and reviewed; e.g. the chase limit or the spread.', 'risk.yaml'],
  ['Advisory', 'Shown, never blocks.', 'Information only: it gates nothing.', 'DECISIONS.md D-006'],
  ['Not enforced', 'Shown, and not a protection.', 'No code reads it, or no blocking path does; changing it changes nothing.', 'settings_registry.yaml enforcement'],
  ['Base', 'The Kite start-of-day cash.', 'The Kite opening balance at the first margins read of the day (less collateral while that relation is UNVERIFIED); never a default figure.', 'Kite margins; T-400 review M8'],
  ['Kite cash and lots', 'The Kite live cash, with its read time.', 'Lots the cash allows = Kite cash ÷ the cash one lot needs. A fact, not a size instruction.', 'Kite margins (read-only); T-882'],
  ['Kite session expiry', 'The Kite access token expires at 06:00 the next day.', 'From 06:00 log in again on the live PC (step 2); log in before the pre-open so the start-of-day cash can be read.', 'kite.trade/docs/connect/v3/user/ (read 8 Oct 2026)'],
];

/** The release freeze follows the session schedule, relative to the open and F&O close. */
export function releaseRule() {
  const freeze = 'No changes from 60 min before the open to 5 min after the F&O close on trading days';
  return {
    term: 'Release window',
    plain: `${freeze}; releases any other time, after a passed full release gate.`,
    product: 'The deploy tools refuse inside the freeze; after a release the owner clicks Update MarketMind on the live machine.',
    source: 'MIA session schedule; docs/PROCESS.md',
  };
}

/** The glossary for this page: the fixed terms plus the release rule built from the registry rows. */
export function glossaryItems() {
  const r = releaseRule();
  return [...GLOSSARY, [r.term, r.plain, r.product, r.source]];
}

export const TOUR = [
  ['Machine', 'Live machine or development PC, set by the environment, never by a browser setting.'],
  ['Kite', 'Three steps; valid until 06:00 the next day; log in before the pre-open; a session that ends mid-day says what stopped.'],
  ['Account facts', 'The Kite base and cash with their read times; sizing on cards is facts only.'],
  ['Rules', 'Each rule with whether it can be overridden and its source key; the count comes from the data.'],
];

export const LEARN_KEY = 'mia.settings.learn';
export const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY);
