from .item import Item


class PlaylistEntry:

    def __init__(self, data: dict):
        self.__item: Item = Item(data)

    def getItem(self): return self.__item

    def getId(self) -> str:
        return self.__item.getMandatoryByName("id")

    def getParent(self) -> str | None:
        return self.__item.getByName("parent")

    def getTitle(self) -> str | None:
        return self.__item.getByName("title")

    def getAlbum(self) -> str | None:
        return self.__item.getByName("album")

    def getArtist(self) -> str | None:
        return self.__item.getByName("artist")

    def getIsDir(self) -> bool:
        return self.__item.getMandatoryByName("isDir", False)

    def getCoverArt(self) -> str | None:
        return self.__item.getByName("coverArt")

    def getCreated(self) -> str | None:
        return self.__item.getByName("created")

    def getDuration(self) -> int | None:
        return self.__item.getByName("duration")

    def getBitRate(self) -> int | None:
        return self.__item.getByName("bitRate")

    def getTrack(self) -> int | None:
        return self.__item.getIntByName("track")

    def getYear(self) -> int | None:
        return self.__item.getByName("year")

    def getSize(self) -> int | None:
        return self.__item.getByName("size")

    def getSuffix(self) -> str:
        return self.__item.getMandatoryByName("suffix")

    def getContentType(self) -> str:
        return self.__item.getMandatoryByName("contentType")

    def getIsVideo(self) -> bool:
        return self.__item.getMandatoryByName("isVideo", False)

    def getPath(self) -> str:
        return self.__item.getMandatoryByName("path")

    def getAlbumId(self) -> str | None:
        return self.__item.getByName("albumId")

    def getArtistId(self) -> str | None:
        return self.__item.getByName("artistId")

    def getType(self) -> str | None:
        return self.__item.getByName("type")
