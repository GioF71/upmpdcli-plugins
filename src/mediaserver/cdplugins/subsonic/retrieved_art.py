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


from functools import singledispatch

import subsonic_util
from album_metadata import AlbumMetadata
from artist_metadata import ArtistMetadata
from subsonic_connector.album import Album
from subsonic_connector.artist import Artist
from subsonic_connector.playlist import Playlist
from subsonic_connector.song import Song


@singledispatch
def _get_cover_art(obj: object) -> str | None:
    return None


@_get_cover_art.register
def _(obj: Album) -> str | None:
    return obj.getCoverArt()


@_get_cover_art.register
def _(obj: Artist) -> str | None:
    return subsonic_util.get_artist_cover_art(artist=obj)


@_get_cover_art.register
def _(obj: AlbumMetadata) -> str | None:
    return obj.album_cover_art


@_get_cover_art.register
def _(obj: ArtistMetadata) -> str | None:
    return obj.artist_cover_art


@_get_cover_art.register
def _(obj: Song) -> str | None:
    return obj.getCoverArt()


@_get_cover_art.register
def _(obj: Playlist) -> str | None:
    return obj.getCoverArt()


class RetrievedArt:

    def __init__(
            self,
            obj: Album | Artist | Song | Playlist | AlbumMetadata | ArtistMetadata | None = None):
        self._obj: Album | Artist | Song | Playlist | AlbumMetadata | ArtistMetadata | None = obj

    @property
    def obj_cover_art(self) -> str | None:
        return _get_cover_art(self._obj)

    @property
    def art_url(self) -> str | None:
        # build_cover_art_url already returns None for an empty item_id
        return subsonic_util.build_cover_art_url(item_id=self.obj_cover_art)

    @property
    def obj(self) -> Album | Artist | Song | Playlist | AlbumMetadata | ArtistMetadata | None:
        return self._obj
