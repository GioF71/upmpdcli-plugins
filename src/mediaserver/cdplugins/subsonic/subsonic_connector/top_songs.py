from .item import Item
from .song import Song


class TopSongs:

    def __init__(self, data: dict):
        self.__item: Item = Item(data)

    def getItem(self): return self.__item

    def getSongs(self) -> list[Song]:
        return [Song(x) for x in self.__item.getList(["topSongs", "song"])]
