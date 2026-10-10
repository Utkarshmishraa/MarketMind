from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class AthenaModule(ABC):
    name: str

    @abstractmethod
    async def initialize(self) -> None:
        raise NotImplementedError

    @abstractmethod
    async def shutdown(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def routes(self) -> list[Any]:
        raise NotImplementedError

    @abstractmethod
    def jobs(self) -> list[Any]:
        raise NotImplementedError

    @abstractmethod
    def events(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def permissions(self) -> list[str]:
        raise NotImplementedError

    @abstractmethod
    def configuration(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def healthcheck(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def dashboard(self) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def tools(self) -> list[str]:
        raise NotImplementedError
