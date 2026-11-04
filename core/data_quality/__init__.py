"""Market-data quality states (Data Foundation v1, master prompt 4.4; DF-2).

Every observation gets one state: VALID, DELAYED, INCOMPLETE, SUSPECT or UNAVAILABLE, with the reasons. Pure
functions, no I/O: callers decide what to store; nothing invalid is dropped silently (the counts and reasons are
returned so the caller records them). Index candles carry no traded volume, so zero volume on an index is VALID.
"""
from data_quality.validate import (QUALITY_STATES, BarQuality, candle_quality, keep_index_tail, quote_quality,
                                   series_report, split_valid)

__all__ = ["QUALITY_STATES", "BarQuality", "candle_quality", "keep_index_tail", "quote_quality", "series_report",
           "split_valid"]
