"""Market Minds intraday signal engine (R-084, T-240..T-247).

Decision support only: nothing here places, modifies or cancels orders, sends notifications or
uses a GPU. Importing the package must stay cheap and side-effect free (no numba/polars/pyarrow
import), because the CPU guard runs before any numeric library is loaded.
"""
ENGINE_VERSION = "T-240.1"
