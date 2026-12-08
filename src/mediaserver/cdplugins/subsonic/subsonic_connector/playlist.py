from .item import Item
from .playlist_entry import PlaylistEntry


class Playlist:

    __dict_name: str = "playlist"

    def __init__(self, data: dict):
        self.__item: Item = Item(data)
        select_item: Item
        if self.__item.isResponse() and Playlist.__dict_name in data:
            self.__is_response = True
            self.__response = self.__item
            select_item = Item(data[Playlist.__dict_name])
        else:
            self.__is_response = False
            self.__response = None
            select_item = self.__item
        self.__select_item: Item = select_item

    def getItem(self): return self.__select_item

    def getId(self) -> str:
        return self.__select_item.getMandatoryByName("id")

    def getName(self) -> str:
        return self.__select_item.getMandatoryByName("name")

    def getCreated(self) -> str:
        return self.__select_item.getMandatoryByName("created")

    def getChanged(self) -> str:
        return self.__select_item.getMandatoryByName("changed")

    def getCoverArt(self) -> str | None:
        return self.__select_item.getByName("coverArt")

    def getDuration(self) -> int:
        return self.__select_item.getMandatoryByName("duration")

    def getOwner(self) -> str | None:
        return self.__select_item.getByName("owner")

    def getPublic(self) -> bool:
        return self.__select_item.getMandatoryByName("public", False)

    def getSongCount(self) -> int:
        return self.__select_item.getMandatoryByName("songCount")

    def getEntries(self) -> list[PlaylistEntry]:
        return [PlaylistEntry(item) for item in self.__select_item.getList(["entry"])]