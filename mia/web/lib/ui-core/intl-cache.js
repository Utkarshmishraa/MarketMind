// T-1928 (live 29 Oct: Trades took 6.5-11.6 s to "finish" with every read under 0.3 s; a 50-80 ms long task after each
// 1 s live-price answer): the page built about 1,000 Intl formatters a second. `Number#toLocaleString(locale, options)`,
// `Date#toLocale*String(locale, options)` and `new Intl.*Format(...)` each build a new ICU formatter (about 30-100 us in
// Chrome, measured live) while a kept formatter formats in about 2 us. The ONE kept-formatter cache of the client (web
// and Desk; pure ES module, no imports): one formatter per locale + options, built on first use. ECMA-402 defines
// toLocaleString as Intl.NumberFormat / Intl.DateTimeFormat(locale, options).format, so the output is identical.
// Dates: Date#toLocaleTimeString / toLocaleDateString add default fields when the options name none; callers pass the
// fields they show, so the formatter here never needs those defaults.
const NUMBER = new Map();
const DATE = new Map();
const keyOf = (locale, options) => `${locale}|${options ? JSON.stringify(options) : ''}`;

/** The kept Intl.NumberFormat for this locale and options. */
export function numberFormat(locale, options) {
  const key = keyOf(locale, options);
  let f = NUMBER.get(key);
  if (!f) { f = new Intl.NumberFormat(locale, options); NUMBER.set(key, f); }
  return f;
}

/** The kept Intl.DateTimeFormat for this locale and options (name the fields to show). */
export function dateFormat(locale, options) {
  const key = keyOf(locale, options);
  let f = DATE.get(key);
  if (!f) { f = new Intl.DateTimeFormat(locale, options); DATE.set(key, f); }
  return f;
}

/** Same text as Number(value).toLocaleString(locale, options). */
export const formatNumber = (value, locale, options) => numberFormat(locale, options).format(Number(value));
/** Same text as date.toLocaleString(locale, options) when `options` names the fields to show. */
export const formatDate = (date, locale, options) => dateFormat(locale, options).format(date);
