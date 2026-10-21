"""Source-specific adapters that normalize observations into canonical models."""

from .insight import InsightAdapter
from .zerodha import ZerodhaAdapter

__all__ = ["InsightAdapter", "ZerodhaAdapter"]
