// F6-08: card tooltips are specific or absent; never a generic page sentence and never an internal file name.
export const TERMS=[
  [/vwap/i,'The average traded price weighted by volume. Price above or below it is context, not an entry instruction.'],
  [/\bema\b/i,'A moving average that gives recent prices more weight. Its period is the number of candles, so the timeframe matters.'],
  [/\brsi\b/i,'A 0–100 momentum measure. High or low values do not guarantee a reversal.'],
  [/supertrend/i,'A volatility-based trend line. It can reverse repeatedly in sideways markets and needs other evidence.'],
  [/atr|volatility/i,'How widely prices have been moving. Larger ranges can increase both opportunity and risk; this is not direction.'],
  [/unreal|current.*p&l/i,'Estimated gain or loss on an open holding using the latest available price. It is not money realised by closing the position.'],
  [/realised|realized/i,'Gain or loss attributed to closed exposure. Check whether fees and the full purchase cost are included.'],
  [/drawdown/i,'The decline from a previous peak in the measured result. Check the test period and whether costs were included.'],
  [/win rate|hit rate/i,'The proportion of evaluated outcomes counted as wins. Small samples, fees and the definition of a win can change its usefulness.'],
  [/gpu|vram/i,'Graphics processor usage or memory helps explain model capacity and speed. It does not measure trading skill.'],
  [/token|context/i,'Tokens are pieces of text processed by the model. Context capacity limits how much evidence it can examine at once.'],
  [/latency|inference/i,'Time taken to process a request. A fast response can still be based on missing or outdated evidence.'],
  [/volume|turnover/i,'Trading activity in shares or money. It describes participation and liquidity, not a guaranteed price move.'],
  [/history|daily record/i,'Saved opening, highest, lowest and closing prices for a time interval. Daily records summarise a full session rather than live intraday movement.'],
  [/stop|invalidation/i,'The planned boundary where a trade or its reasoning should be reviewed or ended. A planned stop does not guarantee a fill at that price.'],
];

export function cardTooltip(label, original=''){
  const specific=TERMS.find(([pattern])=>pattern.test(label||''))?.[1];
  if(!specific)return original||'';
  return [original,`What it means for you: ${specific}`].filter(Boolean).join('\n\n');
}
