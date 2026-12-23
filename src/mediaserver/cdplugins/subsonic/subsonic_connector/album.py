from typing import Any

from .item import Item
from .multi_value import get_multi
from .song import Song


class AlbumException(Exception):
    pass

class Album:

    __dict_name: str = "album"

    def __init__(self, data: dict):
        self.__item: Item = Item(data)
        select_item = self.__item
        if self.__item.isResponse() and Album.__dict_name in data:
            self.__is_response = True
            self.__response = self.__item
            select_item = Item(data[Album.__dict_name])
        else:
            self.__is_response = False
            self.__response = None
            select_item = self.__item
        self.__select_item: Item = select_item

    def getItem(self): return self.__select_item

    def getId(self) -> str:
        return self.__select_item.getMandatoryByName("id")

    def getArtist(self) -> str | None:
        return self.__select_item.getByName("artist")

    def getArtistId(self) -> str | None:
        return self.__select_item.getByName("artistId")

    def getCoverArt(self) -> str | None:
        return self.__select_item.getByName("coverArt")

    def getName(self) -> str:
        name: str | None = self.__select_item.getByName("name")
        return name if name else ""

    def getVersion(self) -> str | None:
        return self.__select_item.getByName("version")

    def getGenre(self) -> str | None:
        genre_list: list[str] = self.__get_genres()
        return genre_list[0] if genre_list and len(genre_list) > 0 else None

    def getGenres(self) -> list[str]:
        return self.__get_genres()

    def __get_genres(self) -> list[str]:
        return get_multi(self.__select_item, "genre", "genres", "name")

    def getYear(self) -> int | None:
        y: str | None = self.__select_item.getByName("year")
        if y is not None:
            return int(y)
        return None

    def getOriginalReleaseDate(self) -> str | None:
        ord_dict: dict[str, Any] | None = self.__select_item.getByName("originalReleaseDate")
        if ord_dict is None:
            return None
        # split and return
        y: int | None = ord_dict.get("year", None)
        # year is mandatory in order to have a result
        if y is None:
            return None
        m: int | None = ord_dict.get("month", None)
        d: int | None = ord_dict.get("day", None)
        if m is None or d is None:
            return str(y)
        # combine
        return f"{y:04}-{m:02}-{d:02}"

    def getOriginalReleaseYear(self) -> str | None:
        ord_v: str | None = self.getOriginalReleaseDate()
        if not ord_v or len(ord_v) < 4:
            return None
        return ord_v[0:4]

    def getOriginalYearWithYear(self) -> str | None:
        year: int | None = self.getYear()
        if not year:
            return None
        original_year: str | None = self.getOriginalReleaseYear()
        if not original_year or int(original_year) == year:
            return str(year)
        return f"{original_year} [{year}]"

    def getDuration(self) -> int | None:
        return self.__select_item.getByName("duration")

    def getSongCount(self) -> int:
        sc: Any = self.__select_item.getByName("songCount")
        if sc is None:
            raise AlbumException("Key songCount not available")
        if isinstance(sc, int) or (isinstance(sc, str) and len(sc) > 0):
            return int(sc)
        # fallback to no tracks (weird)
        return 0

    def getStarred(self) -> str | None:
        return self.__select_item.getByName("starred")

    def getUserRating(self) -> int | None:
        return self.__select_item.getIntByName("userRating")

    def getPlayed(self) -> str | None:
        return self.__select_item.getByName("played")

    def getSongs(self) -> list[Song]:
        return [Song(x) for x in self.__select_item.getList(["song"])]
