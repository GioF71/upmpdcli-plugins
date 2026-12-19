from .album import Album
from .item import Item


class Artist:

    __dict_name: str = "artist"

    def __init__(self, data: dict):
        self.__item: Item = Item(data)
        select_item: Item
        if self.__item.isResponse() and Artist.__dict_name in data:
            self.__is_response = True
            self.__response = self.__item
            select_item = Item(data[Artist.__dict_name])
        else:
            self.__is_response = False
            self.__response = None
            select_item = self.__item
        self.__select_item: Item = select_item

    def getItem(self):
        return self.__select_item

    def getId(self) -> str:
        return self.__select_item.getId()

    def getName(self) -> str:
        return self.__select_item.getMandatoryByName("name")

    def getAlbumCount(self) -> int | None:
        return self.__select_item.getIntByName("albumCount")

    def getArtistImageUrl(self) -> str | None:
        return self.__select_item.getByName("artistImageUrl")

    def getAlbumList(self) -> list:
        albumList: list = self.__select_item.getList(["album"])
        return [Album(x) for x in albumList]

    def getStarred(self) -> str | None:
        return self.__select_item.getByName("starred")
