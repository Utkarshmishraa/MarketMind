// T-2551 (owner 31 Oct): THE glossary of the trader's pages (Dashboard, Desk, Trades, Options): one entry per term, each
// in one or two plain sentences, tagged with the pages that show it. It replaces the copies that lived in
// components/dashboard/teaching.js, components/personal/teaching.js, components/market-insight/teach.js and (T-2551
// follow-up) lib/desk-logic/desk-model.js GLOSSARY / LOCAL_GLOSSARY and the ideas service's served term list
// (ideas/ideas/plain_glossary.py; it now serves only the four card questions). An entry stays only while its term is on
// a card or drawer: `seen` names the words a page draws, and tests/t2551-glossary.test.js fails when none of them is
// found outside this file. System's chip words (components/settings/teaching.js) name the settings registry's
// enforcement chips, which no page here shows. Facts and definitions only: nothing here advises, ranks or sizes.

/** @typedef {{id: string, term: string, text: string, pages: string[], seen: string[]}} GlossaryEntry */

/** @type {ReadonlyArray<GlossaryEntry>} */
export const GLOSSARY = Object.freeze([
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
  // Trades
  {id: 'trade-r', term: 'trade R', pages: ['trades', 'desk'], seen: ['trade R', 'Trade R'],
    text: 'A trade’s result divided by its own planned risk: the gap from entry to the stop recorded at entry, times the quantity. A later stop move never changes it.'},
  {id: 'fills', term: 'Fills', pages: ['trades'], seen: ['Fills synced'],
    text: 'Entry, exit and profit come from your executed fills, oldest lots sold first. Kite’s day-average price is never used.'},
  {id: 'charges', term: 'Charges', pages: ['trades'], seen: ['Charges'],
    text: 'Brokerage, taxes and exchange fees on each executed order. A partial exit is a new order, so it pays brokerage again.'},
  {id: 'stop-trail', term: 'Stop and trail', pages: ['trades', 'desk'], seen: ['trail'],
    text: 'The rule stop moves towards profit after a target (the trail); your own stop is the one you set. Trade R always uses the stop recorded at entry.'},
  {id: 'partial-exit', term: 'Partial exit', pages: ['trades'], seen: ['partial'],
    text: 'Part of a position sold while the rest stays open. Its profit counts in today’s net at once.'},
  {id: 'square-off', term: 'Square-off and plan exit', pages: ['trades'], seen: ['square-off'],
    text: 'The plan exit is the time your intraday plan says to be out; the broker closes intraday (MIS) positions itself at its own square-off time. A carried (NRML) position is not squared off.'},
  {id: 'exit-slip', term: 'Exit slip', pages: ['trades'], seen: ['slip'],
    text: 'How far past the stop the exit filled, in points, rupees and trade R.'},
  {id: 'sample', term: 'n and 95% range', pages: ['trades'], seen: ['95%'],
    text: 'How many trades a figure rests on (n), and the range it would likely fall in with more trades. A rate needs at least 20 trades before it means much.'},
  {id: 'what-to-fix', term: 'What to fix', pages: ['trades'], seen: ['What to fix'],
    text: 'Checks of your own habits (adding to a loser, late-day trades and the like), each with how often it happened and what it cost. A check without enough trades says not enough data.'},
  {id: 'at-stops', term: 'Money at the stops', pages: ['trades'], seen: ['at stops'],
    text: 'What your open trades lose if every stop fills, charges included. A fact; nothing is blocked.'},
  // Desk (was lib/desk-logic/desk-model.js GLOSSARY and the served term list)
  {id: 'premium', term: 'Premium', pages: ['desk'], seen: ['premium'],
    text: 'The price of one option unit. One lot costs the premium times the lot size.'},
  {id: 'lot', term: 'Lot', pages: ['desk'], seen: ['per lot'],
    text: 'The fixed number of units the exchange lets you trade in one go for this contract.'},
  {id: 'reward-risk', term: 'Reward to risk', pages: ['desk'], seen: ['R:R'],
    text: 'The possible gain at a target divided by the possible loss at the stop. 2 means the gain is twice the loss.'},
  {id: 'expiry', term: 'Expiry', pages: ['desk'], seen: ['Expires'],
    text: 'The last day the option exists. After it the option is settled and stops trading.'},
  {id: 'stop-limit', term: 'Stop-limit entry', pages: ['desk'], seen: ['stop-limit'],
    text: 'Buy only if the price trades up to a trigger; the limit caps the price paid. "Above 96.00" means a trigger at 96.00, never a plain limit that fills at once below it.'},
  {id: 'price-ran', term: 'Price ran past entry', pages: ['desk'], seen: ['Price ran past entry'],
    text: 'The live price is further above the entry than the chase limit allows. The limit is the risk check’s own setting; the Desk never uses a number of its own.'},
  {id: 'lots-cash', term: 'Lots the cash covers', pages: ['desk'], seen: ['covers'],
    text: 'How many lots your Kite cash covers at one lot’s cost (price plus buy charges). A fact, never a size the app suggests.'},
  {id: 'verified-paper', term: 'Ready - verified and Being tested on paper', pages: ['desk'], seen: ['Being tested on paper'],
    text: 'Ready - verified means the idea type is proven (30+ paper ideas with positive rupee and R averages after costs, and a backtest that supports it) and every live check passes. Every other idea is tracked on paper automatically with its one reason, and nothing is ordered.'},
  {id: 'ack', term: 'Acknowledge', pages: ['desk'], seen: ['Acknowledge'],
    text: 'Acknowledge means you have seen an alert. It places no order.'},
  {id: 'check-not-run', term: 'A check that did not run', pages: ['desk'], seen: ['Not available'],
    text: 'A check that could not run counts as not passed, so the idea is not takeable until every check runs.'},
  {id: 'unproven', term: 'Rule match (unproven)', pages: ['desk'], seen: ['unproven'],
    text: 'A rule found the setup; that does not mean it makes money. The past results beside it say how such setups did after costs.'},
  {id: 'early-exit', term: 'Early-exit warning', pages: ['desk'], seen: ['Early-exit warning'],
    text: 'A prompt that something moved against an open trade before its stop. It only warns and never moves the stop.'},
  {id: 'alert-levels', term: 'Alert levels', pages: ['desk'], seen: ['Acknowledge'],
    text: 'Only alerts about trades you hold can interrupt you; alerts about ideas never do. The mark’s shape shows the level as well as its colour.'},
  {id: 'decision-support', term: 'Decision support only', pages: ['desk'], seen: ['Decision support only'],
    text: 'The app never places, changes or cancels an order. Kite is read through a read-only list of calls.'},
  // Options
  {id: 'kite', term: 'Kite-derived', pages: ['options'], seen: ['Kite-derived'],
    text: 'Every number on this page comes from Kite data, reshaped by the market data service. It is never counted as a second, independent source.'},
  {id: 'oi', term: 'Open positions (open interest)', pages: ['options', 'desk'], seen: ['open positions', 'Most put positions at'],
    text: 'Option contracts still open at a strike, shown in lakh units and in lots. It shows where contracts are open, not who holds them.'},
  {id: 'pcr', term: 'Puts vs calls', pages: ['options'], seen: ['Puts vs calls'],
    text: 'Open put positions divided by open call positions over the strikes it names. A high number can mean put selling or put buying for protection, so no level is a signal.'},
  {id: 'buildup', term: 'Position build-up', pages: ['options'], seen: ['build-up'],
    text: 'The price change paired with the change in open positions at a strike since the day’s first snapshot: long build-up, short build-up, short covering or long unwinding. It fits a reading, never proves who traded.'},
  {id: 'wall', term: 'Most positions at a strike', pages: ['options'], seen: ['Most call positions at'],
    text: 'The strike with the most open puts or calls near the price, shown with the runner-up. There is no evidence it acts as a floor or a ceiling.'},
  {id: 'maxpain', term: 'Max pain', pages: ['options'], seen: ['Max pain'],
    text: 'The strike at which the summed intrinsic value of all open options at expiry is smallest. Descriptive only: no evidence it pulls the index.'},
  {id: 'flow', term: 'Flow agreement index', pages: ['options'], seen: ['Flow agreement index'],
    text: 'How one-sided the money going into new positions is, from 0 to 100. Not calibrated and not a probability.'},
  {id: 'rule', term: 'Rule agreement index', pages: ['options'], seen: ['Rule agreement index'],
    text: 'How one-sided the rule readings are, from 0 to 100. Not calibrated and not a probability; a different number from the flow agreement index.'},
  {id: 'atm', term: 'Strikes near the price', pages: ['options'], seen: ['Nearest strike'],
    text: 'The strike nearest the index price and the two strikes on each side, five in all. Most panels on this page read these.'},
  {id: 'iv', term: 'Volatility, delta, theta', pages: ['options'], seen: ['volatility'],
    text: 'Model volatility makes the option formula match the price; delta is the price change per index point and theta the price lost per day. All are model values and unstable on expiry day.'},
  {id: 'spread', term: 'Bid-ask spread', pages: ['options', 'desk'], seen: ['Spread', 'spread'],
    text: 'The ask minus the bid: what a round trip costs before any move. Shown in rupees, per lot and as a percent, against the option quality limit.'},
]);

const BY_ID = new Map(GLOSSARY.map(g => [g.id, g]));

/** The entries a page shows, in the glossary's order. */
export function glossaryFor(page) {
  return GLOSSARY.filter(g => g.pages.includes(page));
}

/** One entry by id, or null. */
export function glossaryEntry(id) {
  return BY_ID.get(id) || null;
}
