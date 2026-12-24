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


import datetime
from typing import Any

import datetime_util

from metadata import Metadata
from metadata_model import ArtistMetadataModel


class ArtistMetadata(Metadata):

    def get_value(self, artist_metadata_model: ArtistMetadataModel) -> Any | None:
        return self._get(artist_metadata_model.column_name.value)

    def set_value(self, artist_metadata_model: ArtistMetadataModel, value: Any):
        return self._set(artist_metadata_model.column_name.value, value)

    @property
    def artist_id(self) -> str:
        return self._get_mandatory_value(ArtistMetadataModel.ARTIST_ID.column_name.value)

    @property
    def artist_name(self) -> str | None:
        return self.get_value(ArtistMetadataModel.ARTIST_NAME)

    @property
    def artist_musicbrainz_id(self) -> str | None:
        return self.get_value(ArtistMetadataModel.ARTIST_MB_ID)

    @property
    def artist_album_count(self) -> int | None:
        return self.get_value(ArtistMetadataModel.ARTIST_ALBUM_COUNT)

    @property
    def artist_cover_art(self) -> str | None:
        return self.get_value(ArtistMetadataModel.ARTIST_COVER_ART)

    @property
    def artist_media_type(self) -> str | None:
        return self.get_value(ArtistMetadataModel.ARTIST_MEDIA_TYPE)

    @property
    def artist_sort_name(self) -> str | None:
        return self.get_value(ArtistMetadataModel.ARTIST_SORT_NAME)

    @property
    def created_timestamp(self) -> datetime.datetime | None:
        return self.get_value(ArtistMetadataModel.CREATED_TIMESTAMP)

    @property
    def updated_timestamp(self) -> datetime.datetime | None:
        return self.get_value(ArtistMetadataModel.UPDATED_TIMESTAMP)

    def update(
            self,
            artist_name: str,
            artist_musicbrainz_id: str,
            artist_album_count: int | None = None,
            artist_cover_art: str | None = None,
            artist_media_type: str | None = None,
            artist_sort_name: str | None = None):
        any_update: bool = False
        if artist_name and len(artist_name) > 0:
            self.set_value(ArtistMetadataModel.ARTIST_NAME, artist_name)
            any_update = True
        if artist_musicbrainz_id and len(artist_musicbrainz_id) > 0:
            self.set_value(ArtistMetadataModel.ARTIST_MB_ID, artist_musicbrainz_id)
            any_update = True
        if artist_album_count:
            self.set_value(ArtistMetadataModel.ARTIST_ALBUM_COUNT, artist_album_count)
            any_update = True
        if artist_cover_art:
            self.set_value(ArtistMetadataModel.ARTIST_COVER_ART, artist_cover_art)
            any_update = True
        if artist_media_type:
            self.set_value(ArtistMetadataModel.ARTIST_MEDIA_TYPE, artist_media_type)
            any_update = True
        if artist_sort_name:
            self.set_value(ArtistMetadataModel.ARTIST_SORT_NAME, artist_sort_name)
            any_update = True
        if any_update:
            self.set_value(ArtistMetadataModel.UPDATED_TIMESTAMP, datetime_util.now())

    def artist_metadata_equals(self, other: "ArtistMetadata | None") -> bool:
        return artist_metadata_equals(first=self, second=other)


def artist_metadata_equals(
        first: ArtistMetadata | None,
        second: ArtistMetadata | None) -> bool:
    if first is second:
        return True
    if first is None or second is None:
        return False
    model: ArtistMetadataModel
    for model in ArtistMetadataModel:
        if model.is_created_timestamp or model.is_updated_timestamp:
            continue
        if first.get_value(model) != second.get_value(model):
            return False
    return True
