from typing import Literal

from pydantic import BaseModel


class BrokerAccountDTO(BaseModel):
    id: str
    nickname: str
    broker: Literal["zerodha", "groww"]
    mcpServer: str
    active: bool
    addedAt: str


class BrokerAccountCreateDTO(BaseModel):
    nickname: str
    broker: Literal["zerodha", "groww"]
    mcpServer: str
