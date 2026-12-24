from .item import Item
from .multi_value import get_multi


class Song:

    __dict_name: str = "song"

    def __init__(self, data: dict):
        self.__item: Item = Item(data)
        select_item: Item
        if self.__item.isResponse() and Song.__dict_name in data:
            self.__is_response = True
            self.__response = self.__item
            select_item = Item(data[Song.__dict_name])
        else:
            self.__is_response = False
            self.__response = None
            select_item = self.__item
        self.__select_item: Item = select_item

    def getItem(self):
        return self.__select_item

    def getId(self) -> str:
        return self.__select_item.getId()

    def getTitle(self) -> str:
        return self.__select_item.getMandatoryByName("title", "")

    def getArtist(self) -> str | None:
        return self.__select_item.getByName("artist")

    def getArtistId(self) -> str | None:
        return self.__select_item.getByName("artistId")

    def getAlbum(self) -> str:
        return self.__select_item.getMandatoryByName("album", "")

    def getAlbumId(self) -> str:
        return self.__select_item.getMandatoryByName("albumId")

    def getYear(self) -> int | None:
        return self.__select_item.getIntByName("year")

    def getDiscNumber(self) -> int | None:
        return self.__select_item.getIntByName("discNumber", 1)

    def getTrack(self) -> int | None:
        return self.__select_item.getIntByName("track")

    def getCoverArt(self) -> str | None:
        return self.__select_item.getByName("coverArt")

    def getContentType(self) -> str | None:
        return self.__select_item.getByName("contentType")

    def getBitRate(self) -> int | None:
        return self.__select_item.getIntByName("bitRate")

    def getSuffix(self) -> str:
        return self.__select_item.getMandatoryByName("suffix")

    def getDuration(self) -> int | None:
        return self.__select_item.getIntByName("duration")

    def getParent(self) -> str | None:
        return self.__select_item.getByName("parent")

    def getGenre(self) -> str | None:
        genre_list: list[str] = self.__get_genres()
        return genre_list[0] if genre_list and len(genre_list) > 0 else None

    def getGenres(self) -> list[str]:
        return self.__get_genres()

    def __get_genres(self) -> list[str]:
        return get_multi(self.__select_item, "genre", "genres", "name")

    def getPath(self) -> str:
        return self.__select_item.getMandatoryByName("path")

    def getCreated(self) -> str | None:
        return self.__select_item.getByName("created")

    def getStarred(self) -> str | None:
        return self.__select_item.getByName("starred")

    def getPlayed(self) -> str | None:
        return self.__select_item.getByName("played")

    def getPlayCount(self) -> int | None:
        return self.__select_item.getIntByName("playCount", 0)
    
