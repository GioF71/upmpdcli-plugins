from .item import Item


class ArtistListItem:

    def __init__(self, data: dict):
        self.__item: Item = Item(data)

    def getItem(self): return self.__item

    def getId(self) -> str:
        return self.__item.getId()

    def getName(self) -> str:
        v: str | None = self.__item.getByName("name", "")
        return v if v else ""

    def getAlbumCount(self) -> int | None:
        return self.__item.getIntByName("albumCount")

    def getCoverArt(self) -> str | None:
        return self.__item.getByName("coverArt")

    def getArtistImageUrl(self) -> str | None:
        return self.__item.getByName("artistImageUrl")
