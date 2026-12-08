from .item import Item
from .song import Song


class SimilarSongs:

    def __init__(self, data: dict):
        self.__item: Item = Item(data)

    def getItem(self): return self.__item

    def getSongs(self) -> list[Song]:
        return [Song(song) for song in self.__item.getList(["similarSongs2", "song"])]
