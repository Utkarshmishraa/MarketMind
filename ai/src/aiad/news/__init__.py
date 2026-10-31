"""AIAD news (T-1158 contract, T-1159 worker): AIAD is the single owner of news ingestion, dedup and the news store.

MIA's server reads it through a read adapter (`core/broker/src/services/news_reader.py`) and never waits on it.
"""
