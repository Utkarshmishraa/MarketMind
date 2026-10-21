from typing import Literal

from pydantic import BaseModel


class BrokerAccountCreateDTO(BaseModel):
    nickname: str
    broker: Literal["zerodha", "groww"]
    mcpServer: str
