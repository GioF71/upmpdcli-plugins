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

import string
from collections.abc import Callable
from enum import Enum

import idgenerator

import config
import constants

base_chars: str = string.ascii_lowercase + string.digits
current_id: int | None = None


class TagTypeNotFoundException(Exception):
    """Raised for a tag is not found."""


class _TagTypeData:

    def __init__(
            self,
            tag_title: str,
            query_type: str | None = None,
            description_provider: Callable[[], str] | None = None):
        global current_id
        if current_id is None:
            current_id = 0
        else:
            current_id += 1
        self._tag_name: str = idgenerator.number_to_base_decoded(n=current_id, base_chars=base_chars)
        self._tag_title: str = tag_title
        self._query_type: str | None = query_type
        self._description_provider: Callable[[], str] | None = description_provider

    @property
    def tag_name(self) -> str:
        return self._tag_name

    @property
    def tag_title(self) -> str:
        return self._tag_title

    @property
    def query_type(self) -> str | None:
        return self._query_type

    @property
    def description_provider(self) -> Callable[[], str] | None:
        return self._description_provider

    @property
    def description(self) -> str | None:
        return self._description_provider() if self._description_provider else None


class TagType(Enum):
    ALBUMS = _TagTypeData(
        tag_title="Albums",
        query_type=None,
        description_provider=lambda: "Show Albums")
    RECENTLY_ADDED_ALBUMS = _TagTypeData(
        tag_title="Recently Added",
        description_provider=lambda: "Shows albums that have been recently added to the library",
        query_type="newest")
    RECENTLY_PLAYED_ALBUMS = _TagTypeData(
        tag_title="Recently Played",
        description_provider=lambda: "Shows albums that have been recently played",
        query_type="recent")
    HIGHEST_RATED_ALBUMS = _TagTypeData(
        tag_title="Highest Rated",
        description_provider=lambda: "Shows albums sorted by rating",
        query_type="highest")
    FAVORITE_ALBUMS = _TagTypeData(
        tag_title="Favorites",
        description_provider=lambda: "Favorite Albums",
        query_type="starred")
    MOST_PLAYED_ALBUMS = _TagTypeData(
        tag_title="Most Played",
        description_provider=lambda: "Shows most played albums",
        query_type="frequent")
    NEWEST_ALBUMS = _TagTypeData(
        tag_title="Newest",
        description_provider=lambda: "Shows newest albums",
        query_type="byYear")
    OLDEST_ALBUMS = _TagTypeData(
        tag_title="Oldest",
        description_provider=lambda: "Shows oldest albums",
        query_type="byYear")
    ALPHABETICAL_BY_NAME_ALBUMS = _TagTypeData(
        tag_title="By Name",
        description_provider=lambda: "Shows albums by title",
        query_type="alphabeticalByName")
    ALPHABETICAL_BY_ARTIST_ALBUMS = _TagTypeData(
        tag_title="By Artist",
        description_provider=lambda: "Shows albums by artist",
        query_type="alphabeticalByArtist")
    RANDOM = _TagTypeData(
        tag_title="Random",
        description_provider=lambda: "Shows some random albums",
        query_type="random")
    ARTIST_ROLES = _TagTypeData(
        tag_title="Artist Roles",
        description_provider=lambda: "Shows artists by their roles")
    ARTISTS = _TagTypeData(
        tag_title="Artists",
        description_provider=lambda: "Shows Artists")
    ALL_ARTISTS = _TagTypeData(
        tag_title="All Artists (Sorted) (slow!)",
        description_provider=lambda: "Shows all artists, sorted, using the subsonic api. Slow with large libraries")
    ALL_ARTISTS_INDEXED = _TagTypeData(
        tag_title="All Artists (By Initial) (slow!)",
        description_provider=lambda: "Shows all artists, sorted by initial, using the subsonic api. Slow with large libraries")
    ALL_ARTISTS_UNSORTED = _TagTypeData(
        tag_title="All Artists",
        description_provider=lambda: "Shows all artists, unsorted, using the subsonic api. Slow with large libraries")
    ALL_ALBUM_ARTISTS_UNSORTED = _TagTypeData(
        tag_title="Album Artists",
        description_provider=lambda: "Shows all album artists, unsorted, using the subsonic api. Slow with large libraries")
    ALL_COMPOSERS_UNSORTED = _TagTypeData(
        tag_title="Composers",
        description_provider=lambda: "Shows all composers, unsorted, using the subsonic api. Slow with large libraries")
    ALL_CONDUCTORS_UNSORTED = _TagTypeData(
        tag_title="Conductors",
        description_provider=lambda: "Shows all conductors, unsorted, using the subsonic api. Slow with large libraries")
    FAVORITE_ARTISTS = _TagTypeData(
        tag_title="Favorites",
        description_provider=lambda: "Favorite Artists",
        query_type="starred")
    SONGS = _TagTypeData(
        tag_title="Songs",
        description_provider=lambda: "Shows Songs")
    RANDOM_SONGS_LIST = _TagTypeData(
        tag_title="Random",
        description_provider=lambda: "Shows some random songs")
    FAVORITE_SONGS = _TagTypeData(
        tag_title="Favorites (Paginated)",
        description_provider=lambda: "Shows favorite songs (navigable)")
    FAVORITE_SONGS_LIST = _TagTypeData(
        tag_title="Favorites",
        description_provider=lambda: "Shows favorite songs")
    RECENTLY_PLAYED_SONGS = _TagTypeData(
        tag_title="Recently played",
        description_provider=lambda: "Shows recently played songs")
    GENRES = _TagTypeData(
        tag_title="Genres",
        description_provider=lambda: "Shows Genres")
    PLAYLISTS = _TagTypeData(
        tag_title="Playlists",
        description_provider=lambda: "Shows playlists")
    INTERNET_RADIOS = _TagTypeData(
        tag_title="Internet Radios",
        description_provider=lambda: "Shows Internet Radios")
    ALBUM_BROWSER = _TagTypeData(
        tag_title="Album Browser",
        description_provider=lambda: "Browse your albums by narrowing the selection with various criteria")
    DUPLICATE_ALBUMS_BY_TITLE = _TagTypeData(
        tag_title="Duplicate by Title",
        description_provider=lambda: "Find albums which the same title")
    DUPLICATE_ALBUMS_BY_TITLE_VERSION = _TagTypeData(
        tag_title="Duplicate by Title/Version",
        description_provider=lambda: "Find albums which the same title and version")

    @property
    def tag_name(self) -> str:
        # if MINIMIZE_IDENTIFIER_LENGTH is True
        # we return the name of the enum because it will be encoded anyway
        # otherwise return the short tag_name which is a
        # base encoded string of the auto() value
        if config.get_config_param_as_bool(constants.ConfigParam.MINIMIZE_IDENTIFIER_LENGTH):
            return self.name
        else:
            return self.value.tag_name

    @property
    def tag_title(self) -> str:
        return self.value.tag_title

    @property
    def query_type(self) -> str | None:
        return self.value.query_type

    @property
    def description(self) -> str | None:
        return self.value.description


def get_tag_type_by_name(tag_name: str) -> TagType:
    tag: TagType
    for tag in TagType:
        if tag_name == tag.tag_name:
            return tag
    raise TagTypeNotFoundException(f"{TagType.__name__} with {tag_name} NOT found")
