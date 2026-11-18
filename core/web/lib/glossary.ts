// T-2551 (owner 31 Oct): THE glossary of the trader's pages (Dashboard, Options): one entry per term, each
// in one or two plain sentences, tagged with the pages that show it. It replaces the copies that lived in
// components/dashboard/teaching.js, components/personal/teaching.js, components/market-insight/teach.js and (T-2551
// follow-up) the old Desk model's GLOSSARY / LOCAL_GLOSSARY (deleted with it, T-3266) and the ideas service's served term list
// (ideas/ideas/plain_glossary.py; it now serves only the four card questions). An entry stays only while its term is on
// a card or drawer: `seen` names the words a page draws, and tests/t2551-glossary.test.js fails when none of them is
// found outside this file. System's chip words (components/settings/teaching.js) name the settings registry's
// enforcement chips, which no page here shows. Facts and definitions only: nothing here advises, ranks or sizes.

export type GlossaryEntry = {id: string; term: string; text: string; pages: string[]; seen: string[]; short?: string};

export const GLOSSARY: ReadonlyArray<GlossaryEntry> = Object.freeze<GlossaryEntry[]>([
  // Dashboard
  {id: 'stocks-up-down', term: 'Stocks up / down', pages: ['dashboard'], seen: ['Stocks up / down'],
    text: 'How many NIFTY 50 companies are up and how many are down, out of those with a price. A count from 20 prices says less than one from 50.'},
  {id: 'previous-close', term: 'Previous close', pages: ['dashboard'], seen: ['previous close'],
    text: 'The official closing price of the last session. Every change on this page is measured from it unless it says from the open.'},
  {id: 'opening-gap', term: 'Opening gap', pages: ['dashboard'], seen: ['Opening gap'],
    text: 'Today’s open against the previous close, in points. Before the pre-open prices arrive it is not known, never guessed.'},
  {id: 'from-open', term: 'From the open', pages: ['dashboard'], seen: ['from the open'],
    text: 'The price now against today’s open. On a gap day it shows where the market went after the open.'},
  {id: 'day-range', term: 'Day range', pages: ['dashboard'], seen: ['Day range'],
    text: 'The bar spans today’s and yesterday’s range, with yesterday’s high and low, today’s open and the price now marked.'},
  {id: 'colours', term: 'Blue and orange', pages: ['dashboard'], seen: ['rising blue'],
    text: 'Blue is up and orange is down, and the sign is always printed. A colour says how far a price moved, never whether to buy or sell.'},
  {id: 'frozen', term: 'Frozen (closing auction)', pages: ['dashboard', 'options'], seen: ['frozen'],
    text: 'In the closing auction the stocks’ continuous prices stop, so the index stops with them and the official close comes after. Options keep trading, so values built on the index price read not available then.'},
  {id: 'capture-loss', term: 'Live data lost', pages: ['dashboard'], seen: ['Live data lost'],
    text: 'Minutes of live prices the app did not store although Kite has them, with the symbols, the minutes and whether tonight’s archive read can fill them. It is an alert to look at, never a restart.'},
  // Options
  {id: 'kite', term: 'Kite-derived', pages: ['options'], seen: ['Kite-derived'],
    text: 'Every number on this page comes from Kite data, reshaped by the market data service. It is never counted as a second, independent source.'},
  {id: 'oi', term: 'Open positions (open interest)', pages: ['options'], seen: ['open positions', 'Most put positions at'],
    short: 'Open positions: contracts still open at a strike; where bets sit, not who holds them.',
    text: 'Option contracts still open at a strike, shown in lakh units and in lots. It shows where contracts are open, not who holds them.'},
  {id: 'pcr', term: 'Puts vs calls', pages: ['options'], seen: ['Puts vs calls'],
    short: 'Puts vs calls: open puts ÷ open calls; above 1 = more puts open. No level is a signal.',
    text: 'Open put positions divided by open call positions over the strikes it names. A high number can mean put selling or put buying for protection, so no level is a signal.'},
  {id: 'buildup', term: 'Position build-up', pages: ['options'], seen: ['build-up'],
    text: 'The price change paired with the change in open positions at a strike since the day’s first snapshot: long build-up, short build-up, short covering or long unwinding. It fits a reading, never proves who traded.'},
  {id: 'wall', term: 'Most positions at a strike', pages: ['options'], seen: ['Most call positions at'],
    short: 'Most calls or puts at: the strike with the most open contracts; not a proven floor or ceiling.',
    text: 'The strike with the most open puts or calls near the price, shown with the runner-up. There is no evidence it acts as a floor or a ceiling.'},
  {id: 'maxpain', term: 'Max pain', pages: ['options'], seen: ['Max pain'],
    short: 'Max pain: where option holders would collect least at expiry; no evidence it pulls the index.',
    text: 'The strike at which the summed intrinsic value of all open options at expiry is smallest. Descriptive only: no evidence it pulls the index.'},
  {id: 'flow', term: 'Flow agreement index', pages: ['options'], seen: ['Flow agreement index'],
    text: 'How one-sided the money going into new positions is, from 0 to 100. Not calibrated and not a probability.'},
  {id: 'rule', term: 'Rule agreement index', pages: ['options'], seen: ['Rule agreement index'],
    text: 'How one-sided the rule readings are, from 0 to 100. Not calibrated and not a probability; a different number from the flow agreement index.'},
  {id: 'atm', term: 'Strikes near the price', pages: ['options'], seen: ['Nearest strike'],
    short: 'Nearest strike: the strike closest to the index price.',
    text: 'The strike nearest the index price and the two strikes on each side, five in all. Most panels on this page read these.'},
  {id: 'iv', term: 'Volatility, delta, theta', pages: ['options'], seen: ['volatility'],
    short: 'Volatility: the move size an option price assumes (model value); higher means dearer.',
    text: 'Model volatility makes the option formula match the price; delta is the price change per index point and theta the price lost per day. All are model values and unstable on expiry day.'},
  {id: 'spread', term: 'Bid-ask spread', pages: ['options'], seen: ['Spread', 'spread'],
    text: 'The ask minus the bid: what a round trip costs before any move. Shown in rupees, per lot and as a percent, against the option quality limit.'},
  // T-3403 (owner 12 Nov: the Options page was not understood): the words of its "What to check now" card. `short` (here
  // and above) is the one plain line the page prints the first time a term is on a card face (market-insight/page-words.js).
  {id: 'straddle', term: 'Straddle premium', pages: ['options'], seen: ['Straddle premium', 'Expected move'],
    short: 'Expected move: call + put price at the strike closest to the index, the move priced in by expiry.',
    text: 'The nearest strike’s call price plus its put price: the move in points that option prices assume by expiry. A buyer of both gains at expiry only if the index ends further than that from the strike.'},
  {id: 'written', term: 'Written (option writers)', pages: ['options'], seen: ['being written'],
    short: 'Written: sold to open; the writer keeps the price unless the index moves past the strike.',
    text: 'An option written is sold to open: the writer collects its price and loses when the index moves past the strike. Positions do not show who wrote them.'},
  {id: 'direction', term: 'Direction score', pages: ['options'], seen: ['direction score'],
    short: 'Direction score: the service’s 0-100 vote of its inputs, 50 = neutral; untested on past data.',
    text: 'The market data service’s 0 to 100 vote of its inputs (puts vs calls, option writers, the index trend), where 50 is neutral. It is not yet tested on past data, so a strong score is not shown to predict the next move.'},
  {id: 'lot', term: 'Lot', pages: ['options'], seen: ['one lot'],
    short: 'Lot: the fixed number of units one contract trades in.',
    text: 'The fixed number of units one option contract trades in. The price of one lot is the unit price times the lot size.'},
]);

const BY_ID = new Map(GLOSSARY.map(g => [g.id, g]));

/** The entries a page shows, in the glossary's order. */
export function glossaryFor(page: string): GlossaryEntry[] {
  return GLOSSARY.filter(g => g.pages.includes(page));
}

/** One entry by id, or null. */
export function glossaryEntry(id: string): GlossaryEntry | null {
  return BY_ID.get(id) || null;
}
