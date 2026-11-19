"""Channel watch (T-4238, owner 19 Nov 2026): a read-only watcher of ONE studied Telegram option-alert channel.

Each new idea the channel posts is parsed, mapped to its contract, checked against what this system sees (is the entry
still takeable at the latest quote, which of our rule families fired on the same underlying, what our own recorded bars
say happened afterwards) and shown to the owner with the channel's MEASURED win rate for the same setup bucket (from the
R-117 audit store, Wilson 95 % interval, sample size) beside our own family's measured rate. Every number is labelled
UNCALIBRATED / measured on N; the read is an AI-labelled read of numbers, never a promise and never a trade.

The source is the owner's own Chrome: an extension (tools/channel-extension) reads the one channel's page in the owner's
logged-in web.telegram.org and POSTs each new message to the app (no bot, no Telegram login or key of ours anywhere).

Hard limits, tested in ai/tests/test_channel_watch_safety.py:
- Decision support only. There is no order code in this package and nothing here can talk to Telegram: posts only arrive.
- Off by default (AIAD_CHANNEL_WATCH). The watch window is the session owner's (shared.session), never a clock rule here;
  a post received outside it is kept as a flagged late read and never processed.
- Real posts are never copied into the repository, its tests or a report: fixtures are synthetic.
"""
LABEL = "AI"
