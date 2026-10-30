'use client';

/** The source field shared by the Desk watchlist and Backtest > Paper forms. */
export default function OutsideSourceField({className, inputClassName, value, onChange, testId}) {
  return <label className={className}>From
    <input className={inputClassName} value={value} onChange={onChange} maxLength={80}
      placeholder="Liquide (default), Telegram or any" data-testid={testId} />
  </label>;
}
