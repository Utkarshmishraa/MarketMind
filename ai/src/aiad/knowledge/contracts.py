"""Service-client contracts for the knowledge API."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_type: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9_.-]+$")
    source_key: str = Field(min_length=1, max_length=300)
    title: str = Field(default="", max_length=500)
    body: str = Field(min_length=1, max_length=60000)
    symbol: str = Field(default="", max_length=40)
    source_name: str = Field(default="", max_length=200)
    published_at: str = Field(default="", max_length=40)
    url: str = Field(default="", max_length=1000)
    metadata: dict = Field(default_factory=dict)

class KnowledgeBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    documents: list[KnowledgeDocument] = Field(min_length=1, max_length=200)

class KnowledgePurge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_type: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9_.-]+$")
