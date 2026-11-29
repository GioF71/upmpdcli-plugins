from .artist_list_item import ArtistListItem
from .item import Item


class ArtistsInitial:

    def __init__(self, data: dict):
        self.__item: Item = Item(data)

    def getItem(self): return self.__item

    def getName(self) -> str:
        v: str | None = self.__item.getByName("name", "")
        return v if v else ""

    def getArtistListItems(self) -> list[ArtistListItem]:
        return [ArtistListItem(item) for item in self.__item.getList(["artist"])]
