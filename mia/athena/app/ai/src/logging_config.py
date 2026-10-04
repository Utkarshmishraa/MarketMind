"""Backward-compatible logging facade."""

from src.core.logging_config import (
    AthenaFormatter,
    AthenaJsonFormatter,
    AthenaLoggerAdapter,
    configure_logging,
    get_logger,
    install_request_logging,
    log_progress,
    timed_operation,
)

__all__ = [
    "AthenaFormatter",
    "AthenaJsonFormatter",
    "AthenaLoggerAdapter",
    "configure_logging",
    "get_logger",
    "install_request_logging",
    "log_progress",
    "timed_operation",
]
