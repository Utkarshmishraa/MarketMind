"use strict";
// T-2288 / T-3266: the two formatters the Backtest review and Trades' day card still read (words, todayIst; through
// lib/desk-shared.ts and desk-review.js). The rest went with the old Desk. Pure: no DOM, fetch or storage.
(function () {
  const {num} = require('./fmt-core.js');   // T-1724
  const DT_DAY = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit'});
  const words = s => String(s || '').replaceAll('_', ' ');
  // T-1607 (gate: Desk render median over its 4 ms budget): the same instant always has the same IST day, so the
  // answers are kept (bounded).
  const DAY_MEMO = new Map();
  const dayOfMs = ms => {
    let v = DAY_MEMO.get(ms);
    if (v === undefined) { if (DAY_MEMO.size > 4000) DAY_MEMO.clear(); v = DT_DAY.format(new Date(ms)); DAY_MEMO.set(ms, v); }
    return v;
  };
  const todayIst = nowMs => dayOfMs(num(nowMs) ? nowMs : Date.now());
  module.exports = Object.freeze({words, todayIst});
})();
