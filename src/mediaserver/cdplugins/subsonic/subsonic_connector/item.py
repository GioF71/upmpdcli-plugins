from typing import Any


class ItemException(Exception):
    pass


class Item:

    def __init__(self, data: dict[str, Any] | None):
        self._data: dict[str, Any] = data if data is not None else {}

    def getData(self) -> dict[str, Any]:
        return self._data

    def isResponse(self) -> bool:
        return (
            "status" in self.getData() and
            "version" in self.getData())

    def hasName(self, name: str) -> bool:
        return name in self.getData()

    def getByName(self, name: str, defaultValue: Any = None) -> Any | None:
        return (self.getData().get(name, defaultValue))

    def getIntByName(self, name: str, defaultValue: int | None = None) -> int | None:
        value: Any | None = self.getByName(name, defaultValue)
        if value is None:
            return None
        try:
            # force conversion to int
            return int(value)
        except (TypeError, ValueError):
            return defaultValue

    def getMandatoryByName(self, name: str, defaultValue: Any = None) -> Any:
        v: Any | None = self.getByName(name, defaultValue)
        if (v is None) or (isinstance(v, str) and len(v) == 0):
            raise ItemException(f"Key [{name}] cannot be empty (getMandatoryByName)")
        return v

    def getMandatoryIntByName(self, name: str, defaultValue: int) -> int:
        v: int | None = self.getIntByName(name, defaultValue)
        if (v is None):
            raise ItemException(f"Key [{name}] cannot be empty (getMandatoryIntByName)")
        return v

    def getListByName(self, name: str, defaultValue: list[Any] | None = None) -> list[Any]:
        return (self.getData().get(name, defaultValue if defaultValue else []))

    def getId(self) -> str:
        return self.getMandatoryByName("id")

    def getList(self, path: list[str], allowEmpty=True) -> list[Any]:
        result: Any | None = self.getData()
        intermediate: str = ""
        for current_path in path:
            if result is None or not isinstance(result, dict):
                raise ItemException(
                    f"Intermediate path [{intermediate}] does not match a dictionary")
            result = result.get(current_path, None)
            if not result and not allowEmpty:
                raise ItemException(f"Null item found for [{current_path}] in [{type(self).__name__}]")
            if not result:
                return []
            intermediate = current_path
        if not isinstance(result, list):
            raise ItemException("No list found at the specified path")
        return list(result)
