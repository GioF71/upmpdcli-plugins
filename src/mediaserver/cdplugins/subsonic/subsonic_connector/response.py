from typing import Any, Generic, TypeVar

from .item import Item


class ResponseException(Exception):
    pass

T = TypeVar("T")

class Response(Generic[T]):

    def __init__(self, data: dict[str, Any] | None = None, t: T | None = None):
        self._item: Item = Item(data)
        self._t: T | None = t

    def getObj(self) -> T:
        if self._t is None:
            raise ResponseException("Underlying object is None")
        return self._t

    def getStatus(self) -> str:
        return self._item.getMandatoryByName("status")

    def _rawGetStatus(self) -> str | None:
        return self._item.getByName("status")

    def getVersion(self) -> str:
        return self._item.getMandatoryByName("version")

    def isOk(self) -> bool:
        return "ok" == self._rawGetStatus() and self._t is not None
