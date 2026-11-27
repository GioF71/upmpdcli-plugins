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

from metadata import Metadata
from metadata_model import SongMetadataModel


class SongMetadata(Metadata):

    def get_value(self, song_metadata_model: SongMetadataModel) -> Any | None:
        return self._get(song_metadata_model.column_name.value)

    def set_value(self, song_metadata_model: SongMetadataModel, value: Any):
        return self._set(song_metadata_model.column_name.value, value)

    @property
    def song_id(self) -> str:
        return self._get_mandatory_value(SongMetadataModel.SONG_ID.column_name.value)

    @property
    def album_id(self) -> str:
        return self._get_mandatory_value(SongMetadataModel.SONG_ALBUM_ID.column_name.value)

    @property
    def song_bit_depth(self) -> int | None:
        return self.get_value(SongMetadataModel.SONG_BITDEPTH)

    @property
    def song_sampling_rate(self) -> int | None:
        return self.get_value(SongMetadataModel.SONG_SAMPLING_RATE)

    @property
    def song_duration(self) -> int | None:
        return self.get_value(SongMetadataModel.SONG_DURATION)

    @property
    def song_suffix(self) -> str:
        return self._get_mandatory_value(SongMetadataModel.SONG_SUFFIX.column_name.value)

    @property
    def song_path(self) -> str:
        return self._get_mandatory_value(SongMetadataModel.SONG_PATH.column_name.value)

    @property
    def song_bitrate(self) -> int | None:
        return self.get_value(SongMetadataModel.SONG_BITRATE)

    @property
    def created_timestamp(self) -> datetime.datetime | None:
        return self.get_value(SongMetadataModel.CREATED_TIMESTAMP)

    @property
    def updated_timestamp(self) -> datetime.datetime | None:
        return self.get_value(SongMetadataModel.UPDATED_TIMESTAMP)
