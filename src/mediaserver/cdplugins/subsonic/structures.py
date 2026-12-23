# Copyright (C) 2026 Giovanni Fulco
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

from enum import Enum
from typing import Any, NamedTuple


class SongArtistType(Enum):
    SONG_ALBUM_ARTIST = 1
    SONG_ARTIST = 2


class SongArtist(NamedTuple):
    song_id: str
    artist_id: str
    artist_name: str


class SongContributor(NamedTuple):
    song_id: str
    role: str
    sub_role: str | None
    artist_id: str
    artist_name: str


class RandomObjectForCoverArt(NamedTuple):
    object_id: str
    object_name: str
    obj: Any
    cover_art: str | None
