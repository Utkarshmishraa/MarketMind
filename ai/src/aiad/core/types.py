"""Shared enums. Failure types are kept distinct so infrastructure problems never
pollute model-capability statistics (spec section 26)."""
from __future__ import annotations

from enum import StrEnum


class FailureType(StrEnum):
    MODEL_FAILURE = "MODEL_FAILURE"
    CONTEXT_FAILURE = "CONTEXT_FAILURE"
    RESOURCE_FAILURE = "RESOURCE_FAILURE"
    TOOL_FAILURE = "TOOL_FAILURE"
    ENVIRONMENT_FAILURE = "ENVIRONMENT_FAILURE"
    VALIDATION_FAILURE = "VALIDATION_FAILURE"
