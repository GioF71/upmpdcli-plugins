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

from typing import NamedTuple


class ArtistFromAlbum(NamedTuple):
    album_id: str
    artist_id: str
    artist_name: str


def album_artists_equals(
        first: list[ArtistFromAlbum] | None,
        second: list[ArtistFromAlbum] | None) -> bool:
    if first is second:
        return True
    if first is None or second is None:
        return False
    first_set: set[tuple[str, str, str]] = {
        (x.album_id, x.artist_id, x.artist_name) for x in first
    }
    second_set: set[tuple[str, str, str]] = {
        (x.album_id, x.artist_id, x.artist_name) for x in second
    }
    return first_set == second_set
