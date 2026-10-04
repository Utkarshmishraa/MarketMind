"""Source-specific adapters that normalize observations into canonical models."""

from .athena import AthenaAdapter
from .fyers import FyersAdapter
from .insight import InsightAdapter
from .zerodha import ZerodhaAdapter

__all__ = ["AthenaAdapter", "FyersAdapter", "InsightAdapter", "ZerodhaAdapter"]
