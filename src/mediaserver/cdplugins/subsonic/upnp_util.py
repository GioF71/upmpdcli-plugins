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

import html
from typing import Any

import album_util
import constants
import upmpdmeta
import upmplgmodels
from subsonic_connector.album import Album


class UpnpUtilException(Exception):
    pass

def set_entry_value(key_name: str, key_value: str | int | None, target: dict[str, Any]):
    if key_name is None or len(key_name) == 0:
        raise UpnpUtilException("Key cannot be empty")
    if key_value is None or (isinstance(key_value, str) and len(key_value) == 0):
        return
    # good to go
    target[key_name] = str(key_value)


def set_class(upnp_class: str | None, target: dict[str, Any]):
    set_entry_value(key_name="upnp:class", key_value=upnp_class, target=target)


def set_class_artist(target: dict[str, Any]):
    set_class(target=target, upnp_class=upmplgmodels.Artist.upnpclass)


def set_class_music_track(target: dict[str, Any]):
    set_class(target=target, upnp_class=upmplgmodels.Track.upnpclass)


def set_class_album(target: dict[str, Any]):
    set_class(target=target, upnp_class=upmplgmodels.Album.upnpclass)


def set_class_playlist_container(target: dict[str, Any]):
    set_class(target=target, upnp_class=upmplgmodels.Playlist.upnpclass)


def set_track_number(track_number: int | None, target: dict[str, Any]):
    set_entry_value(key_name="upnp:originalTrackNumber", key_value=track_number, target=target)


def get_album_art_uri(entry: dict):
    return entry.get("upnp:albumArtURI", None)


def set_album_art_from_uri(album_art_uri: str | None, target: dict[str, Any]):
    set_entry_value(key_name="upnp:albumArtURI", key_value=album_art_uri, target=target)


def set_track_title(track_title: str | None, target: dict[str, Any]):
    set_entry_value(key_name="tt", key_value=track_title, target=target)


def set_album_id(album_id: str, target: dict[str, Any]):
    set_entry_value(key_name="album_id", key_value=album_id, target=target)


def set_artist(artist: str | None, target: dict[str, Any]):
    set_entry_value(
        key_name="upnp:" + constants.UpnpMeta.ARTIST.value,
        key_value=artist,
        target=target)


def set_date_from_album(album: Album, target: dict[str, Any]):
    date_str: str | None = album_util.get_formatted_album_original_release_date(album)
    if not date_str:
        # fallback to year
        date_str = str(album.getYear()) if album.getYear() else ""
    set_date_str(date_str=date_str, target=target)


def set_date_str(date_str: str, target: dict[str, Any]):
    target['dc:date'] = date_str


def set_bit_depth(bit_depth: int | None, target: dict[str, Any]):
    # we avoid to set bitDepth to 0
    if bit_depth is not None:
        target["res:bitsPerSample"] = str(bit_depth)


def set_channel_count(channel_count: int | None, target: dict[str, Any]):
    if channel_count is not None:
        target["res:channels"] = str(channel_count)


def set_sample_rate(sample_rate: int | None, target: dict[str, Any]):
    if sample_rate is not None:
        target["res:samplefreq"] = str(sample_rate)


def set_bit_rate(bit_rate: int | None, target: dict[str, Any]):
    if bit_rate is not None and bit_rate != 0:
        target["res:bitrate"] = str(bit_rate)


def set_size(size: int | str | None, target: dict[str, Any]):
    if size is not None:
        target["res:size"] = size


def set_mimetype(mimetype: str | None, target: dict[str, Any]):
    if mimetype:
        target["res:mime"] = mimetype


def build_didlfrag(key: str, role: str, value: str):
    return f"<{key} role=\"{role}\">{html.escape(value)}</{key}>"


def set_didlfrag(didlfrag: str, target: dict[str, Any]):
    if didlfrag:
        target["didlfrag"] = didlfrag


def set_raw_metadata(
        raw_metadata_name: str,
        metadata_value: str | int | None,
        target: dict[str, Any]):
    if metadata_value is None:
        return
    if isinstance(metadata_value, str) and len(metadata_value) > 0:
        target[raw_metadata_name] = metadata_value
    elif isinstance(metadata_value, int):
        target[raw_metadata_name] = str(metadata_value)


def set_upnp_meta(
        metadata_name: constants.UpnpMeta,
        metadata_value: str | None, target: dict[str, Any]):
    set_raw_metadata(
        raw_metadata_name=f"upnp:{metadata_name.value}",
        metadata_value=metadata_value,
        target=target)


def set_upmpd_meta(
        metadata_name: upmpdmeta.UpMpdMeta,
        metadata_value: str | int | None,
        target: dict[str, Any]):
    # don't set if a valid value is not provided
    if metadata_value is None or (isinstance(metadata_value, str) and len(metadata_value) == 0):
        return
    set_raw_metadata(
        raw_metadata_name=f"upmpd:{metadata_name.value}",
        metadata_value=metadata_value,
        target=target)
