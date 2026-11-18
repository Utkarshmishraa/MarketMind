// F6-08: card tooltips are specific or absent; never a generic page sentence and never an internal file name.
export const TERMS: ReadonlyArray<readonly [RegExp, string]> = [
  [/vwap/i,'Volume-weighted average price · above or below it is context, not an entry'],
  [/\bema\b/i,'Moving average weighted to recent prices · period in candles, so the timeframe matters'],
  [/\brsi\b/i,'A 0–100 momentum measure. High or low values do not guarantee a reversal.'],
  [/supertrend/i,'Volatility trend line · flips often in sideways markets; confirm with other evidence'],
  [/atr|volatility/i,'How widely prices move · bigger range: more opportunity and risk · not direction'],
  [/unreal|current.*p&l/i,'Gain or loss on an open holding at the latest price · not realised money'],
  [/realised|realized/i,'Gain or loss on closed positions · check fees and full cost are included'],
  [/drawdown/i,'Fall from the previous peak · check the period and costs'],
  [/win rate|hit rate/i,'Share of outcomes counted as wins · sample size, fees and the win rule matter'],
  [/gpu|vram/i,'Graphics processor use or memory · model capacity and speed, not trading skill'],
  [/token|context/i,'Pieces of text the model reads · context size limits evidence read at once'],
  [/latency|inference/i,'Time to answer a request · fast does not mean the evidence is complete'],
  [/volume|turnover/i,'Shares or money traded · participation and liquidity, not a price move'],
  [/history|daily record/i,'Saved open, high, low, close per interval · a daily record sums up a whole session'],
  [/stop|invalidation/i,'Where a trade is reviewed or ended · a stop does not guarantee a fill at that price'],
];

export function cardTooltip(label: string | null | undefined, original = ''): string {
  const specific=TERMS.find(([pattern])=>pattern.test(label||''))?.[1];
  if(!specific)return original||'';
  return [original,`What it means for you: ${specific}`].filter(Boolean).join('\n\n');
}
