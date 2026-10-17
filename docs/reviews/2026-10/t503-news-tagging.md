# Market-news ticker tagging audit (T-503)

## What assigns ticker tags

The ingestion path is `src.services.market_feed._run_refresh_cycle()` → `_fetch_source()` → `_infer_tickers()`. `_fetch_source()` reads each RSS/Atom headline and summary, combines them, and sends that text to `_infer_tickers()`. The result is attached to the news item and later stored in `ticker_tags` by the feed persistence path. The map comes from `src.services.market_config.get_keyword_ticker_map()`: an NSE-derived company-name map when its local cache is available, with a checked-in fallback list when it is not.

The old detector used `needle in normalized_text`. That treated a short alias as a substring of an unrelated word. In the fixed fixture, `LT` appeared inside “multi-year”, “HCLTech”, “results”, “halt”, “fault”, “built”, “adult”, “consultants” and “consultation”. The same rule tagged `gold` inside “golden” and `fed` inside “federal”.

## Fixture and measurement

`mia/athena/app/ai/tests/test_t503_news_ticker_tags.py` contains 50 original, synthetic, real-style headlines with expected tags. The audit uses the checked-in fallback map so it is repeatable and offline. Expected tags include the explicit company, index or commodity names in a headline; unrelated financial headlines expect no tag.

| Detector | Correct tags | False tags | Missed expected tags | Fixture precision | Fixture recall |
|---|---:|---:|---:|---:|---:|
| Previous substring match | 26 | 11 | 0 | 70.3% | 100% |
| Whole-word / whole-phrase match | 26 | 0 | 0 | 100% | 100% |

Precision is measured per predicted ticker tag, not per headline. These are synthetic fixture results, not an estimate of precision on live publisher feeds. The fixture does not assess completeness of the dynamic NSE-derived alias map.

## Change and verification

Ticker aliases now match only when the complete keyword is bounded by non-alphanumeric characters. This preserves phrases and punctuated aliases such as `L&T` and `M&M`, while preventing short aliases and commodity names from matching inside unrelated words. The 50-headline test pins the expected tag set for every item.

Validation: `PYTHONPATH=<repo>/mia python -m pytest mia/athena/app/ai/tests/test_t503_news_ticker_tags.py -q` passes. The same suite failed on the previous detector with 26 true tags, 11 false tags and no missed expected tags.
