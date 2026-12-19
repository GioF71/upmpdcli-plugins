import os
import urllib
import urllib.parse
from enum import Enum
from hashlib import md5
from typing import Any

import libsonic

from .album import Album
from .album_list import AlbumList
from .artist import Artist
from .artist_cover import ArtistCover
from .artist_info import ArtistInfo
from .artists import Artists
from .configuration import Configuration
from .genres import Genres
from .internet_radio_stations import InternetRadioStations
from .item import Item
from .list_type import ListType
from .music_folders import MusicFolders
from .playlist import Playlist
from .playlists import Playlists
from .random_songs import RandomSongs
from .response import Response
from .search_result import SearchResult
from .similar_songs import SimilarSongs
from .song import Song
from .starred import Starred
from .top_songs import TopSongs


class Constants(Enum):
    API_VERSION = libsonic.API_VERSION


class ConnectorException(Exception):
    pass

class Connector:

    def __init__(self, configuration: Configuration):
        self._configuration: Configuration = configuration

    def ping(self) -> bool:
        return self._connect().ping()

    def getMusicFolders(self) -> Response[MusicFolders]:
        data: dict[str, Any] = self._connect().getMusicFolders()
        return Response(data, MusicFolders(data) if data else None)

    def getIndexes(
            self,
            musicFolderId=None,
            ifModifiedSince=0):
        return self._connect().getIndexes(
            musicFolderId=musicFolderId,
            ifModifiedSince=ifModifiedSince)

    def getArtists(self, musicFolderId=None) -> Response[Artists]:
        data: dict[str, Any] = self._connect().getArtists(musicFolderId=musicFolderId)
        return Response(data, Artists(data) if data else None)

    def getGenres(self) -> Response[Genres]:
        data: dict = self._connect().getGenres()
        return Response(data, Genres(data) if data else None)

    def getCoverArtForGenre(
            self,
            genre: str,
            maxSongs: int = 20) -> str | None:
        songs: dict = self._connect().getSongsByGenre(
            genre,
            maxSongs)
        if not songs:
            raise ConnectorException(f"No songs for genre [{genre}]")
        songList = Item(songs).getList(["songsByGenre", "song"])
        if not songList:
            return None
        current_art: str = ""
        for current in songList:
            current_art = current.get("coverArt", None)
            if current_art:
                return current_art

    def getTopSongs(
            self,
            artist: str,
            count: int = 50) -> Response[TopSongs]:
        data: dict = self._connect().getTopSongs(
            artist=artist,
            count=count)
        return Response(data, TopSongs(data) if data else None)

    def getArtistInfo(
            self,
            aid,
            count=20,
            includeNotPresent=False) -> Response[ArtistInfo]:
        data: dict = self._connect().getArtistInfo2(
            aid=aid,
            count=count,
            includeNotPresent=includeNotPresent)
        return Response(data, ArtistInfo(data) if data else None)

    def getRandomSongs(
            self,
            size: int = 10,
            genre: Any = None,
            fromYear=None,
            toYear=None,
            musicFolderId=None) -> Response[RandomSongs]:
        data: dict = self._connect().getRandomSongs(
            size=size,
            genre=genre,
            fromYear=fromYear,
            toYear=toYear,
            musicFolderId=musicFolderId)
        return Response(data, RandomSongs(data) if data else None)

    def getAlbumList(
            self,
            ltype: ListType | None = None,
            size=10,
            offset=0,
            fromYear=None,
            toYear=None,
            genre=None,
            musicFolderId=None) -> Response[AlbumList]:
        data: dict = self._connect().getAlbumList2(
            ltype=ltype.getArgValue() if ltype else None,
            size=size,
            offset=offset,
            fromYear=fromYear,
            toYear=toYear,
            genre=genre,
            musicFolderId=musicFolderId)
        return Response(data, AlbumList(data) if data else None)

    def getAlbum(
            self,
            albumId: str) -> Response[Album]:
        data: dict = self._connect().getAlbum(albumId)
        return Response(data, Album(data) if data else None)

    def getSong(
            self,
            song_id: str) -> Response[Song]:
        data: dict = self._connect().getSong(song_id)
        return Response(data, Song(data) if data else None)

    def getNewestAlbumList(
            self,
            size=10,
            offset=0,
            fromYear=None,
            toYear=None,
            genre=None,
            musicFolderId=None) -> Response[AlbumList]:
        return self.getAlbumList(
            ltype=ListType.NEWEST,
            size=size,
            offset=offset,
            fromYear=fromYear,
            toYear=toYear,
            genre=genre,
            musicFolderId=musicFolderId)

    def getRandomAlbumList(
            self,
            size=10,
            offset=0,
            fromYear=None,
            toYear=None,
            genre=None,
            musicFolderId=None) -> Response[AlbumList]:
        return self.getAlbumList(
            ltype=ListType.RANDOM,
            size=size,
            offset=offset,
            fromYear=fromYear,
            toYear=toYear,
            genre=genre,
            musicFolderId=musicFolderId)

    def getArtist(
            self,
            artist_id: str) -> Response[Artist]:
        data: dict = self._connect().getArtist(artist_id)
        return Response(data, Artist(data) if data else None)

    def getPlaylists(self) -> Response[Playlists]:
        data: dict = self._connect().getPlaylists()
        return Response(data, Playlists(data) if data else None)

    def getPlaylist(self, playlist_id: str) -> Response[Playlist]:
        data: dict = self._connect().getPlaylist(playlist_id)
        return Response(data, Playlist(data) if data else None)

    def getCoverByArtistId(self, artist_id: str) -> ArtistCover:
        artist_response: Response[Artist] = self.getArtist(artist_id)
        if not artist_response and not artist_response.getObj():
            return None
        return self.getCoverByArtist(artist_response.getObj())

    def getCoverByArtist(self, artist: Artist) -> ArtistCover:
        artist_image_url: str | None = artist.getArtistImageUrl()
        album_list: list[Album] = artist.getAlbumList()
        selected_album: Album
        for selected_album in album_list:
            select_album_id = selected_album.getId()
            select_album_cover_art = selected_album.getCoverArt()
            if select_album_id and select_album_cover_art:
                return ArtistCover(
                    artist_id=artist.getId(),
                    album_id=select_album_id,
                    artist_art_url=artist_image_url)
        # no albums maybe?
        return ArtistCover(
            artist_id=artist.getId(),
            artist_art_url=artist_image_url)

    def search(
            self,
            query: str,
            artistCount: int = 20,
            artistOffset: int = 0,
            albumCount: int = 20,
            albumOffset: int = 0,
            songCount: int = 20,
            songOffset: int = 0,
            musicFolderId=None) -> SearchResult:
        return SearchResult(self._connect().search3(
            query=query,
            artistCount=artistCount,
            artistOffset=artistOffset,
            albumCount=albumCount,
            albumOffset=albumOffset,
            songCount=songCount,
            songOffset=songOffset,
            musicFolderId=musicFolderId))

    def getStarred(self) -> Response[Starred]:
        data: dict = self._connect().getStarred2()
        return Response(data, Starred(data) if data else None)

    def getInternetRadioStations(self) -> Response[InternetRadioStations]:
        data: dict = self._connect().getInternetRadioStations()
        return Response(data, InternetRadioStations(data) if data else None)

    def getSimilarSongs(self, iid, count: int = 50) -> Response[SimilarSongs]:
        data: dict = self._connect().getSimilarSongs2(iid=iid, count=count)
        return Response(data, SimilarSongs(data) if data else None)

    def buildSongUrlBySong(
            self,
            song: Song,
            format: str | None = None,
            max_bitrate: int | None = None) -> str:
        url_dict: dict[str, str] = {}
        url_dict["id"] = song.getId()
        if format:
            url_dict["format"] = format
        if max_bitrate:
            url_dict["maxBitRate"] = str(max_bitrate)
        return self.__buildUrl(
            verb="stream",
            url_dict=url_dict)

    def buildSongUrl(
            self,
            song_id: str,
            format: str | None = None,
            max_bitrate: int | None = None) -> str:
        song_res: Response[Song] = self.getSong(song_id)
        if song_res:
            return self.buildSongUrlBySong(
                song=song_res.getObj(),
                format=format,
                max_bitrate=max_bitrate)

    def scrobble(
            self,
            song_id: str,
            submission: bool = True,
            listenTime: int | None = None) -> dict:
        return self._connect().scrobble(
            sid=song_id,
            submission=submission,
            listenTime=listenTime)

    def buildCoverArtUrl(self, item_id: str) -> str:
        return self.__buildUrl(
            verb="getCoverArt",
            url_dict={"id": item_id})

    def _hexEnc(self, raw) -> str:
        """
        Returns a "hex encoded" string per the Subsonic api docs

        raw:str     The string to hex encode
        """
        ret: str = ""
        for c in raw:
            ret += f"{ord(c):02X}"
        return ret

    def _getSalt(self, length=12) -> str:
        salt: str = md5(os.urandom(100)).hexdigest()
        return salt[:length]

    def _get_base_qdict(self) -> dict[str, str]:
        qdict: dict[str, str] = {
            'f': 'json',
            'v': self._configuration.getApiVersion(),
            'c': self._configuration.getAppName(),
            'u': self._configuration.getUserName(),
        }
        if self._configuration.getLegacyAuth():
            qdict['p'] = f'enc:{self._hexEnc(self._configuration.getPassword())}'
        else:
            salt: str | None = None
            token: str | None = None
            if self._configuration.getPassword():
                salt = self._getSalt()
                token = md5((self._configuration.getPassword() + salt).encode('utf-8')).hexdigest()
            else:
                salt = self._configuration.getSalt()
                token = self._configuration.getToken()
            upd: dict[str, str] = {}
            if salt is not None:
                upd["s"] = salt
            if token is not None:
                upd["t"] = token
            if len(upd) > 0:
                qdict.update(upd)
        return qdict

    def _addAuthParameters(
            self,
            url_dict: dict[str, str] | None = None) -> dict[str, str]:
        qdict: dict[str, str] = self._get_base_qdict()
        res: dict[str, str] = {}
        if url_dict is not None and len(url_dict) > 0:
            res.update(url_dict)
        res["u"] = self._configuration.getUserName()
        if "s" in qdict:
            res["s"] = qdict["s"]  # salt
        if "t" in qdict:
            res["t"] = qdict["t"]  # token
        if "p" in qdict:
            res["p"] = qdict["p"]  # password
        res["c"] = self._configuration.getAppName()
        res["v"] = self._configuration.getApiVersion()
        return res

    def __buildUrl(self, verb, url_dict: dict[str, str]) -> str:
        url: str = f"{self._createBaseUrlWithPort()}/{verb}"
        local_url_dict: dict[str, str] = (self._addAuthParameters(url_dict)
                                          if url_dict
                                          else {})
        local_url_dict["f"] = "json"
        params: str = urllib.parse.urlencode(local_url_dict, doseq=True)
        return f"{url}?{params}"

    def _createBaseUrlWithPort(self):
        base_url = self._configuration.getBaseUrl()
        port = self._configuration.getPort()
        url = base_url
        if ((base_url and base_url.startswith("https://") and port != 443) or
                (base_url and base_url.startswith("http://") and port != 80)):
            url = f"{base_url}:{port}"
        server_path: str | None = self._configuration.getServerPath()
        if server_path is not None and len(server_path) > 0:
            if not server_path.startswith("/"):
                server_path = f"/{server_path}"
            server_path = f"{server_path}/rest"
        else:
            server_path = "/rest"
        return f"{url}{server_path}"

    def download(self, song_id: str):
        return self._connect().download(song_id)

    def _connect(self):
        server_path: str | None = self._configuration.getServerPath()
        if server_path is not None and len(server_path) > 0:
            if not server_path.startswith("/"):
                server_path = f"/{server_path}"
            server_path = f"{server_path}/rest"
        else:
            # leave to default.
            server_path = "/rest"
        return libsonic.Connection(
            baseUrl=self._configuration.getBaseUrl(),
            username=self._configuration.getUserName(),
            password=self._configuration.getPassword(),
            port=int(str(self._configuration.getPort())),
            serverPath=server_path,
            legacyAuth=self._configuration.getLegacyAuth(),
            appName=str(self._configuration.getAppName()),
            apiVersion=str(self._configuration.getApiVersion()),
            userAgent=self._configuration.getUserAgent(),
            customHeaders=self._configuration.getCustomHeaders())
