# Copyright (C) 2023,2024,2025,2026 Giovanni Fulco
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.


import subsonic_util
from album_metadata import AlbumMetadata
from artist_metadata import ArtistMetadata
from subsonic_connector.album import Album
from subsonic_connector.artist import Artist
from subsonic_connector.playlist import Playlist
from subsonic_connector.song import Song


class RetrievedArt:

    def __init__(
            self,
            obj: Album | Artist | Song | Playlist | AlbumMetadata | ArtistMetadata | None = None):
        self._obj: Album | Artist | Song | Playlist | AlbumMetadata | ArtistMetadata | None = obj

    @property
    def obj_cover_art(self) -> str | None:
        if self._obj is None:
            return None
        # we go case by case (replace with a dict maybe later on for cleaner code)
        if isinstance(self._obj, Album):
            album: Album = self._obj
            return album.getCoverArt()
        elif isinstance(self._obj, Artist):
            artist: Artist = self._obj
            return subsonic_util.get_artist_cover_art(artist=artist)
        elif isinstance(self._obj, AlbumMetadata):
            album_md: AlbumMetadata = self._obj
            return album_md.album_cover_art
        elif isinstance(self._obj, ArtistMetadata):
            artist_md: ArtistMetadata = self._obj
            return artist_md.artist_cover_art
        elif isinstance(self._obj, Song):
            song: Song = self._obj
            return song.getCoverArt()
        elif isinstance(self._obj, Playlist):
            playlist: Playlist = self._obj
            return playlist.getCoverArt()

    @property
    def art_url(self) -> str | None:
        # obj cannot be None now or we just return None
        if self._obj is None:
            return None
        # we go case by case (replace with a dict maybe later on for cleaner code)
        if isinstance(self._obj, Album):
            album: Album = self._obj
            return subsonic_util.build_cover_art_url(item_id=album.getCoverArt())
        elif isinstance(self._obj, Artist):
            artist: Artist = self._obj
            return subsonic_util.build_cover_art_url(item_id=subsonic_util.get_artist_cover_art(artist=artist))
        elif isinstance(self._obj, AlbumMetadata):
            album_md: AlbumMetadata = self._obj
            return subsonic_util.build_cover_art_url(item_id=album_md.album_cover_art)
        elif isinstance(self._obj, ArtistMetadata):
            artist_md: ArtistMetadata = self._obj
            return subsonic_util.build_cover_art_url(item_id=artist_md.artist_cover_art)
        elif isinstance(self._obj, Song):
            song: Song = self._obj
            return subsonic_util.build_cover_art_url(item_id=song.getCoverArt())
        elif isinstance(self._obj, Playlist):
            playlist: Playlist = self._obj
            return subsonic_util.build_cover_art_url(item_id=playlist.getCoverArt())

    @property
    def obj(self) -> Album | Artist | Song | Playlist | AlbumMetadata | ArtistMetadata | None:
        return self._obj
