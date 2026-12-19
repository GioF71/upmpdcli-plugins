from .item import Item


class Genre:

    def __init__(self, data: dict):
        self.__item: Item = Item(data)

    def getItem(self):
        return self.__item

    def getName(self) -> str:
        return self.__item.getMandatoryByName("value")

    def getAlbumCount(self) -> int | None:
        return self.__item.getIntByName("albumCount")

    def getSongCount(self) -> int | None:
        return self.__item.getIntByName("songCount")
