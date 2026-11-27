from typing import Any

from .item import Item


def get_multi(
        data: Item,
        single_value_name: str,
        multi_value_name: str,
        dict_name: str = "name") -> list[str]:
    result: list[str] = []
    single_value: str | None = data.getByName(single_value_name)
    if single_value:
        result.append(single_value)
    multi_value: list[dict[str, Any]] = data.getListByName(multi_value_name, [])
    curr: dict[str, Any]
    for curr in multi_value:
        v: str | None = curr.get(dict_name, None)
        if v and v not in result:
            result.append(v)
    return result
