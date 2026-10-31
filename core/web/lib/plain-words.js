// T-1473: the web's door to the ONE plain-words map (lib/ui-core/plain-words.js, shared with the Desk as
// /ui-core/plain-words.js). plainText(s) for a sentence, plainCode(c) for one code, plain(s) -> {text, title} where title
// keeps the raw code for the tooltip. Display only: no status value, trading value or rule changes here.
export {CODES, internalTokens, plain, plainCode, plainLabel, plainText, statusWord} from './ui-core/plain-words.js';
