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

# this should contain all methods which interact directly with the subsonic server

import copy
import datetime
import glob
import hashlib
import json
import mimetypes
import os
import re
import secrets
import time
from collections import defaultdict
from collections.abc import Callable
from enum import Enum
from functools import cmp_to_key
from typing import Any, NamedTuple

import datetime_util
import musicbrainzutils
import requests
import string_util
import upmpdmeta

import album_util
import audio_codec
import cache_manager_provider
import config
import connector_provider
import constants
import mapping
import persistence
import request_cache
import upnp_util
from album_metadata import AlbumMetadata
from album_property_key import AlbumPropertyKey
from artist_from_album import ArtistFromAlbum
from artist_metadata import ArtistMetadata
from common_data_structures import ArtistIdNameCoverArt
from disc_title import DiscTitle
from element_type import ElementType
from metadata_model import AlbumMetadataModel
from msgproc_provider import msgproc
from replay_gain import ReplayGain
from retrieved_art import RetrievedArt
from song_info import SongInfo
from structures import SongArtist, SongArtistType, SongContributor
from subsonic_connector.album import Album
from subsonic_connector.album_list import AlbumList
from subsonic_connector.artist import Artist
from subsonic_connector.artist_list_item import ArtistListItem
from subsonic_connector.connector import Connector
from subsonic_connector.list_type import ListType
from subsonic_connector.playlist import Playlist
from subsonic_connector.playlist_entry import PlaylistEntry
from subsonic_connector.response import Response
from subsonic_connector.search_result import SearchResult
from subsonic_connector.similar_artist import SimilarArtist
from subsonic_connector.song import Song
from tag_type import TagType


class UtilException(Exception):
    """Raised when an Util error occurs."""


class _StreamingDictKey(Enum):
    DICT_KEY_BITDEPTH = "BIT_DEPTH"
    DICT_KEY_SAMPLERATE = "SAMPLE_RATE"
    DICT_KEY_SUFFIX = "SUFFIX"
    DICT_KEY_BITRATE = "BITRATE"


def convert_album_properties(album_properties: dict[str, list[Any]]) -> dict[AlbumMetadataModel, Any]:
    upd_dict: dict[AlbumMetadataModel, Any] = {}
    if AlbumPropertyKey.LOSSLESS_STATUS.property_key in album_properties:
        v: str = album_properties[AlbumPropertyKey.LOSSLESS_STATUS.property_key][0]
        lossless_status: audio_codec.LosslessStatus = audio_codec.get_lossless_status_by_value(v=v)
        if lossless_status:
            upd_dict[AlbumMetadataModel.ALBUM_LOSSLESS_STATUS] = lossless_status.value
    quality_badge: str | None = (album_properties[AlbumPropertyKey.QUALITY_BADGE.property_key][0]
                          if AlbumPropertyKey.QUALITY_BADGE.property_key in album_properties else None)
    if quality_badge:
        upd_dict[AlbumMetadataModel.QUALITY_BADGE] = quality_badge
    return upd_dict


class _AlbumPropertyContext:
    """Lazily computes shared album values for property builders."""

    def __init__(
            self,
            album: Album,
            album_metadata: AlbumMetadata | None,
            album_record_labels: list[str] | None,
            album_moods: list[str] | None,
            release_types: list[str] | None,
            album_groupings: list[str] | None,
            album_artists: list[ArtistFromAlbum] | None,
            album_genres: list[str] | None):
        self.album: Album = album
        self.album_metadata: AlbumMetadata | None = album_metadata
        self._album_record_labels: list[str] | None = album_record_labels
        self._album_moods: list[str] | None = album_moods
        self._release_types: list[str] | None = release_types
        self._album_groupings: list[str] | None = album_groupings
        self._album_artists: list[ArtistFromAlbum] | None = album_artists
        self._album_genres: list[str] | None = album_genres
        self._cache: dict[str, Any] = {}

    def _cached(self, key: str, factory: Callable[[], Any]) -> Any:
        if key not in self._cache:
            self._cache[key] = factory()
        return self._cache[key]

    def musicbrainz_id(self) -> str | None:
        return self._cached("mb_id", lambda: get_album_musicbrainz_id(album=self.album))

    def cover_art(self) -> str | None:
        return self._cached("cover_art", lambda: RetrievedArt(obj=self.album).obj_cover_art)

    def genres(self) -> list[str]:
        if self._album_genres is None:
            self._album_genres = get_album_genres(
                album=self.album,
                album_metadata=self.album_metadata)
        return self._album_genres

    def moods(self) -> list[str]:
        if self._album_moods is None:
            self._album_moods = get_album_moods(album=self.album)
        return self._album_moods

    def labels(self) -> list[str]:
        if self._album_record_labels is None:
            self._album_record_labels = get_album_record_label_names(album=self.album)
        return self._album_record_labels

    def release_types(self) -> list[str]:
        if self._release_types is None:
            self._release_types = get_album_release_types(
                album=self.album,
                print_function=None).types
        return self._release_types

    def groupings(self) -> list[str]:
        if "groupings" not in self._cache:
            if self.has_songs() and self.album_metadata is not None:
                self._cache["groupings"] = get_album_groupings(
                    album=self.album,
                    album_metadata=self.album_metadata)
            else:
                if self._album_groupings is None:
                    self._album_groupings = get_album_groupings(
                        album=self.album,
                        album_metadata=self.album_metadata)
                self._cache["groupings"] = list(set(self._album_groupings))
        return self._cache["groupings"]

    def year(self) -> int | None:
        return self._cached("year", lambda: self.album.getYear())

    def title(self) -> str:
        return self._cached("title", lambda: self.album.getName())

    def smart_title(self) -> str:
        return self._cached("smart_title", lambda: string_util.smart_title(self.title()))

    def song_count(self) -> int | None:
        return self._cached("song_count", lambda: self.album.getSongCount())

    def album_duration(self) -> str:
        return self._cached("album_duration", lambda: get_album_duration_display(album=self.album))

    def album_version(self) -> str | None:
        return self._cached("album_version", lambda: self.album.getVersion())

    def artist_sets(self) -> tuple[set[str], set[str]]:
        if "artist_sets" not in self._cache:
            album_artist_set: set[str] = set()
            album_artist_id_set: set[str] = set()
            album_display_artist: str | None = get_album_display_artist(album=self.album)
            if album_display_artist is not None:
                album_artist_set.add(album_display_artist)
            artist_id: str | None = self.album.getArtistId()
            if artist_id:
                album_artist_id_set.add(artist_id)
            album_album_artists: list[ArtistFromAlbum] = get_artists_from_album(
                album=self.album,
                item_key=constants.ItemKey.ALBUM_ARTISTS)
            if self._album_artists is None:
                self._album_artists = get_artists_from_album(
                    album=self.album,
                    item_key=constants.ItemKey.ARTISTS)
            album_artist_set.update([x.artist_name for x in album_album_artists])
            album_artist_id_set.update([x.artist_id for x in album_album_artists])
            album_artist_set.update([x.artist_name for x in self._album_artists])
            album_artist_id_set.update([x.artist_id for x in self._album_artists])
            self._cache["artist_sets"] = (album_artist_set, album_artist_id_set)
        return self._cache["artist_sets"]

    def songs(self) -> list[Song]:
        return self._cached("songs", lambda: self.album.getSongs() or [])

    def has_songs(self) -> bool:
        return len(self.songs()) > 0

    def suffixes(self) -> list[str]:
        def compute() -> list[str]:
            return list({
                suffix.lower()
                for x in self.songs()
                if (suffix := x.getSuffix()) is not None
            })
        return self._cached("suffixes", compute)

    def lossless_status_values(self) -> list[audio_codec.LosslessStatus]:
        return self._cached("lossless_statuses", lambda: list({
            audio_codec.get_lossless_status(x) for x in self.suffixes()}))

    def quality_badge(self) -> str | None:
        return self._cached("quality_badge", lambda: calc_song_list_quality_badge(song_list=self.songs()))

    def resolution_statuses(self) -> list[audio_codec.ResolutionStatus]:
        return self._cached("resolution_statuses", lambda: calc_song_list_resolution(song_list=self.songs()))

    def bit_depth_list(self) -> list[str]:
        return self._cached("bit_depth_list", lambda: list({str(get_song_bit_depth(x)) for x in self.songs()}))

    def sampling_rate_list(self) -> list[str]:
        return self._cached("sampling_rate_list", lambda: list({str(get_song_sampling_rate(x)) for x in self.songs()}))

    def channel_count_list(self) -> list[str]:
        return self._cached("channel_count_list", lambda: list({str(get_song_channel_count(x)) for x in self.songs()}))

    def song_artist_sets(self) -> tuple[set[str], set[str]]:
        if "song_artist_sets" not in self._cache:
            song_artist_set: set[str] = set()
            song_artist_id_set: set[str] = set()
            for song_artist_list_by_type in ([
                    get_song_artists_by_type(
                        song=s,
                        song_artist_type=SongArtistType.SONG_ALBUM_ARTIST) +
                    get_song_artists_by_type(
                        song=s,
                        song_artist_type=SongArtistType.SONG_ARTIST)
                    for s in self.songs()]):
                curr_song_artist: SongArtist
                for curr_song_artist in song_artist_list_by_type:
                    song_artist_set.add(curr_song_artist.artist_name)
                    song_artist_id_set.add(curr_song_artist.artist_id)
            self._cache["song_artist_sets"] = (song_artist_set, song_artist_id_set)
        return self._cache["song_artist_sets"]

    def contributor_sets(self) -> tuple[set[str], set[str]]:
        if "contributor_sets" not in self._cache:
            contributor_name_set: set[str] = set()
            contributor_id_set: set[str] = set()
            for song_contributor_list in ([get_song_contributors(song=s, include_song_artist=False) for s in self.songs()]):
                curr_song_contributor: SongContributor
                for curr_song_contributor in song_contributor_list:
                    contributor_name_set.add(curr_song_contributor.artist_name)
                    contributor_id_set.add(curr_song_contributor.artist_id)
            self._cache["contributor_sets"] = (contributor_name_set, contributor_id_set)
        return self._cache["contributor_sets"]

    def title_track_structure_hash(self) -> str:
        def compute() -> str:
            track_durations: list[int] = [d for x in self.songs() if (d := x.getDuration()) is not None]
            data_bytes = json.dumps(track_durations).encode("utf-8")
            structure_hash: str = hashlib.md5(data_bytes).hexdigest()
            return (f"{string_util.smart_title(self.album.getName())} "
                    f"[{self.album.getSongCount()}] [{self.quality_badge()}] [{structure_hash}]")
        return self._cached("title_track_structure_hash", compute)

    def album_directory_count(self) -> int:
        return self._cached("album_directory_count", lambda: len({
            os.path.dirname(x.getPath()) for x in self.songs() if x.getPath() is not None}))


_ALBUM_PROPERTY_BUILDERS: dict[str, Callable[[_AlbumPropertyContext], list[Any] | None]] = {
    AlbumPropertyKey.HAS_MUSICBRAINZ.property_key:
        lambda c: ["yes" if (mb := c.musicbrainz_id()) and len(mb) > 0 else "no"],
    AlbumPropertyKey.HAS_COVER_ART.property_key:
        lambda c: ["yes" if (ca := c.cover_art()) and len(ca) > 0 else "no"],
    AlbumPropertyKey.GENRE.property_key:
        lambda c: list(set(c.genres())),
    AlbumPropertyKey.MOOD.property_key:
        lambda c: list(set(c.moods())),
    AlbumPropertyKey.GROUPINGS.property_key:
        lambda c: c.groupings(),
    AlbumPropertyKey.YEAR.property_key:
        lambda c: [str(y)] if (y := c.year()) else None,
    AlbumPropertyKey.DECADE.property_key:
        lambda c: [_get_decade(y)] if (y := c.year()) else None,
    AlbumPropertyKey.LABEL.property_key:
        lambda c: c.labels(),
    AlbumPropertyKey.LABEL_INITIAL_F1.property_key:
        lambda c: [x[0:1].upper() for x in c.labels()],
    AlbumPropertyKey.LABEL_INITIAL_F2.property_key:
        lambda c: [x[0:2].upper() for x in [l for l in c.labels() if len(l) >= 2]],
    AlbumPropertyKey.LABEL_INITIAL_F3.property_key:
        lambda c: [x[0:3].upper() for x in [l for l in c.labels() if len(l) >= 3]],
    AlbumPropertyKey.ALBUM_TITLE.property_key:
        lambda c: [c.smart_title()] if c.title() else [],
    AlbumPropertyKey.ALBUM_TITLE_DURATION.property_key:
        lambda c: [f"{c.smart_title()} [{c.album_duration()}]"],
    AlbumPropertyKey.ALBUM_TITLE_TRACK_COUNT_DURATION.property_key:
        lambda c: [f"{c.smart_title()} [{c.song_count()} tracks] [{c.album_duration()}]"],
    AlbumPropertyKey.ALBUM_TITLE_TRACK_COUNT.property_key:
        lambda c: [f"{c.smart_title()} [{c.song_count()} tracks]"],
    AlbumPropertyKey.ALBUM_VERSION.property_key:
        lambda c: _split_album_version(v) if (v := c.album_version()) else None,
    AlbumPropertyKey.ALBUM_MB_ID.property_key:
        lambda c: [mb] if (mb := c.musicbrainz_id()) else [],
    AlbumPropertyKey.ALBUM_ARTIST.property_key:
        lambda c: list(c.artist_sets()[0]),
    AlbumPropertyKey.ALBUM_ARTIST_WORD_INITIAL_F1.property_key:
        lambda c: list(string_util.word_initials(c.artist_sets()[0], initial_length=1)),
    AlbumPropertyKey.ALBUM_ARTIST_ID.property_key:
        lambda c: list(c.artist_sets()[1]),
    AlbumPropertyKey.RELEASE_TYPE.property_key:
        lambda c: c.release_types(),
    AlbumPropertyKey.SUFFIX.property_key:
        lambda c: c.suffixes() if c.has_songs() else None,
    AlbumPropertyKey.LOSSLESS_STATUS.property_key:
        lambda c: (
            [values[0].value] if len(values := c.lossless_status_values()) == 1 else
            [audio_codec.LosslessStatus.MIXED.value] if len(values) == 2 else
            None) if c.has_songs() else None,
    AlbumPropertyKey.QUALITY_BADGE.property_key:
        lambda c: ([q] if (q := c.quality_badge()) else []) if c.has_songs() else None,
    AlbumPropertyKey.RESOLUTION_STATUS.property_key:
        lambda c: ([x.value for x in c.resolution_statuses()]) if c.has_songs() else None,
    AlbumPropertyKey.BIT_DEPTH.property_key:
        lambda c: (bd if (bd := c.bit_depth_list()) else None) if c.has_songs() else None,
    AlbumPropertyKey.SAMPLING_RATE.property_key:
        lambda c: (sr if (sr := c.sampling_rate_list()) else None) if c.has_songs() else None,
    AlbumPropertyKey.CHANNEL_COUNT.property_key:
        lambda c: (cc if (cc := c.channel_count_list()) else None) if c.has_songs() else None,
    AlbumPropertyKey.ARTIST.property_key:
        lambda c: list(c.song_artist_sets()[0]) if c.has_songs() else None,
    AlbumPropertyKey.ARTIST_WORD_INITIAL_F1.property_key:
        lambda c: list(string_util.word_initials(c.song_artist_sets()[0], initial_length=1)) if c.has_songs() else None,
    AlbumPropertyKey.ARTIST_ID.property_key:
        lambda c: list(c.song_artist_sets()[1]) if c.has_songs() else None,
    AlbumPropertyKey.CONTRIBUTOR.property_key:
        lambda c: list(c.contributor_sets()[0]) if c.has_songs() else None,
    AlbumPropertyKey.CONTRIBUTOR_WORD_INITIAL_F1.property_key:
        lambda c: list(string_util.word_initials(c.contributor_sets()[0], initial_length=1)) if c.has_songs() else None,
    AlbumPropertyKey.CONTRIBUTOR_ID.property_key:
        lambda c: list(c.contributor_sets()[1]) if c.has_songs() else None,
    AlbumPropertyKey.ALBUM_TITLE_TRACK_STRUCTURE_HASH.property_key:
        lambda c: [c.title_track_structure_hash()] if c.has_songs() else None,
    AlbumPropertyKey.ALBUM_DIRECTORY_COUNT.property_key:
        lambda c: [str(c.album_directory_count())] if c.has_songs() else None,
}


def build_album_properties(
        album: Album,
        album_metadata: AlbumMetadata | None = None,
        album_record_labels: list[str] | None = None,
        album_moods: list[str] | None = None,
        release_types: list[str] | None = None,
        album_groupings: list[str] | None = None,
        album_artists: list[ArtistFromAlbum] | None = None,
        album_genres: list[str] | None = None,
        enabled_album_property_keys: set[str] | None = None) -> dict[str, list[Any]]:
    if enabled_album_property_keys is None:
        enabled_album_property_keys = {x.property_key for x in config.get_enabled_album_property_key_list()}
    context: _AlbumPropertyContext = _AlbumPropertyContext(
        album=album,
        album_metadata=album_metadata,
        album_record_labels=album_record_labels,
        album_moods=album_moods,
        release_types=release_types,
        album_groupings=album_groupings,
        album_artists=album_artists,
        album_genres=album_genres)
    res: dict[str, list[Any]] = {}
    property_key: str
    builder: Callable[[_AlbumPropertyContext], list[Any] | None]
    for property_key, builder in _ALBUM_PROPERTY_BUILDERS.items():
        if property_key not in enabled_album_property_keys:
            continue
        property_value: list[Any] | None = builder(context)
        if property_value is not None:
            res[property_key] = property_value
    return res


def build_album_properties_from_songs(
        album: Album,
        song_list: list[Song],
        album_metadata: AlbumMetadata | None = None,
        enabled_album_property_keys: set[str] | None = None) -> dict[str, list[Any]]:
    res: dict[str, list[str]] = {}
    # suffixes and lossless status
    non_empty_suffix_list: list[str] = [x.getSuffix().lower() for x in list(filter(lambda x: x.getSuffix() is not None, song_list))]
    suffixes: list[str] = list(set(non_empty_suffix_list))
    res[AlbumPropertyKey.SUFFIX.property_key] = suffixes
    # we do not want repetitions in the resulting list
    lossless_statuses: list[audio_codec.LosslessStatus] = list({audio_codec.get_lossless_status(x) for x in suffixes})
    if len(lossless_statuses) == 1:
        res[AlbumPropertyKey.LOSSLESS_STATUS.property_key] = [lossless_statuses[0].value]
    elif len(lossless_statuses) == 2:
        res[AlbumPropertyKey.LOSSLESS_STATUS.property_key] = [audio_codec.LosslessStatus.MIXED.value]
    # quality badge?
    quality_badge: str | None = calc_song_list_quality_badge(song_list=song_list)
    res[AlbumPropertyKey.QUALITY_BADGE.property_key] = [quality_badge] if quality_badge else []
    # resolution
    song_resolution_list: list[audio_codec.ResolutionStatus] = calc_song_list_resolution(song_list=song_list)
    res[AlbumPropertyKey.RESOLUTION_STATUS.property_key] = [x.value for x in song_resolution_list]
    bit_depth_list: list[str] = list({str(get_song_bit_depth(x)) for x in song_list})
    if bit_depth_list:
        res[AlbumPropertyKey.BIT_DEPTH.property_key] = bit_depth_list
    sampling_rate_list: list[str] = list({str(get_song_sampling_rate(x)) for x in song_list})
    if sampling_rate_list:
        res[AlbumPropertyKey.SAMPLING_RATE.property_key] = sampling_rate_list
    channel_count_list: list[str] = list({str(get_song_channel_count(x)) for x in song_list})
    if channel_count_list:
        res[AlbumPropertyKey.CHANNEL_COUNT.property_key] = channel_count_list
    # get artists from songs (both types)
    song_artist_set: set[str] = set()
    song_artist_id_set: set[str] = set()
    song_artist_list_by_type: list[SongArtist]
    for song_artist_list_by_type in ([
            get_song_artists_by_type(
                song=s,
                song_artist_type=SongArtistType.SONG_ALBUM_ARTIST) +
            get_song_artists_by_type(
                song=s,
                song_artist_type=SongArtistType.SONG_ARTIST)
            for s in song_list]):
        curr_song_artist: SongArtist
        for curr_song_artist in song_artist_list_by_type:
            song_artist_set.add(curr_song_artist.artist_name)
            song_artist_id_set.add(curr_song_artist.artist_id)
    # set artist properties
    res[AlbumPropertyKey.ARTIST.property_key] = list(song_artist_set)
    res[AlbumPropertyKey.ARTIST_WORD_INITIAL_F1.property_key] = list(string_util.word_initials(song_artist_set, initial_length=1))
    res[AlbumPropertyKey.ARTIST_ID.property_key] = list(song_artist_id_set)
    # contributors
    contributor_name_set: set[str] = set()
    contributor_id_set: set[str] = set()
    song_contributor_list: list[SongContributor]
    for song_contributor_list in ([get_song_contributors(song=s, include_song_artist=False) for s in song_list]):
        curr_song_contributor: SongContributor
        for curr_song_contributor in song_contributor_list:
            contributor_name_set.add(curr_song_contributor.artist_name)
            contributor_id_set.add(curr_song_contributor.artist_id)
    res[AlbumPropertyKey.CONTRIBUTOR.property_key] = list(contributor_name_set)
    res[AlbumPropertyKey.CONTRIBUTOR_WORD_INITIAL_F1.property_key] = list(string_util.word_initials(contributor_name_set, initial_length=1))

    res[AlbumPropertyKey.CONTRIBUTOR_ID.property_key] = list(contributor_id_set)
    # title, track structure hash
    # This hash takes the array of track durations into account
    track_durations: list[int] = [d for x in song_list if (d := x.getDuration()) is not None]
    data_bytes = json.dumps(track_durations).encode("utf-8")
    # Generate a consistent MD5 or SHA-256 hash string
    structure_hash: str = hashlib.md5(data_bytes).hexdigest()
    title_track_structure_hash: str = (f"{string_util.smart_title(album.getName())} "
                                       f"[{album.getSongCount()}] [{quality_badge}] [{structure_hash}]")
    res[AlbumPropertyKey.ALBUM_TITLE_TRACK_STRUCTURE_HASH.property_key] = [title_track_structure_hash]
    # grouping might need to be updated now that we have song list (album_metadata can be updated!)
    if album_metadata is not None:
        grouping_list: list[str] = get_album_groupings(album=album, album_metadata=album_metadata)
        res[AlbumPropertyKey.GROUPINGS.property_key] = grouping_list
    directory_count: int = len({os.path.dirname(x.getPath()) for x in song_list if x.getPath() is not None})
    res[AlbumPropertyKey.ALBUM_DIRECTORY_COUNT.property_key] = [str(directory_count)]
    enabled_keys: set[str] = (enabled_album_property_keys if enabled_album_property_keys is not None
                              else {x.property_key for x in config.get_enabled_album_property_key_list()})
    # Filter the result to only include enabled keys
    res = {k: v for k, v in res.items() if k in enabled_keys}
    return res


def _get_decade(year: int) -> str:
    return f"{(year // 10) * 10}s"


def _is_multiple_of_2_8m(n: int) -> bool:
    # We use underscores for readability; Python treats 2_800_000 as 2800000
    target: int = 2_822_400
    # Check if the remainder is 0 and the number is not 0 (if 0 isn't desired)
    return bool(n != 0 and n % target == 0)


def _calc_song_resolution(song: Song) -> audio_codec.ResolutionStatus:
    # lossless?
    bit_depth: int | None = get_song_bit_depth(song=song)
    if bit_depth is None:
        # assume low resolution
        return audio_codec.ResolutionStatus.LOW
    lossy: bool = is_lossy(suffix=song.getSuffix(), bit_depth=bit_depth)
    if lossy or bit_depth == 0 or (bit_depth != 1 and bit_depth < 16):
        # resolution is low
        return audio_codec.ResolutionStatus.LOW
    # lossless. distinguish.
    sample_rate: int | None = get_song_sampling_rate(song=song)
    if sample_rate is None:
        # assume low resolution
        return audio_codec.ResolutionStatus.LOW
    if bit_depth == 16 and sample_rate in [44100, 48000]:
        # lower than standard res
        return audio_codec.ResolutionStatus.STD
    elif ((bit_depth == 1 and _is_multiple_of_2_8m(sample_rate)) or
            (bit_depth > 16 and sample_rate >= 44100)):
        return audio_codec.ResolutionStatus.HIRES
    # fallback to low
    msgproc.log(f"_calc_song_resolution [{song.getId()}] "
                f"lossy [{lossy}] "
                f"bit_depth [{bit_depth}] "
                f"sample_rate [{sample_rate}] "
                f"falling back to [{audio_codec.ResolutionStatus.LOW}]")
    return audio_codec.ResolutionStatus.LOW


def calc_song_list_resolution(song_list: list[Song] | None) -> list[audio_codec.ResolutionStatus]:
    if song_list is None or len(song_list) == 0:
        return []
    return list({_calc_song_resolution(x) for x in song_list})


def calc_song_list_quality_badge(
        song_list: list[Song],
        list_identifier: str | None = None) -> str | None:
    prop_dict: dict[str, list[Any]] = _get_track_list_streaming_properties(song_list=song_list)
    song_info_list: list[SongInfo] = get_song_info_list(song_list=song_list)
    if not song_info_list or len(song_info_list) == 0:
        # msgproc.log(f"calc_song_list_quality_badge for [{list_identifier}] no tracks were processed")
        return None
    if (_StreamingDictKey.DICT_KEY_BITDEPTH.value not in prop_dict or
            _StreamingDictKey.DICT_KEY_SAMPLERATE.value not in prop_dict):
        msgproc.log(f"No streaming information available in [{list_identifier}]")
        return None
    # information are available, go on ...
    # are they all lossy?
    all_lossy: bool = __all_lossy(song_info_list)
    # do they all have the same bitrate?
    unique_bitrate: int | None = _get_unique_bitrate(prop_dict)
    # do they all have the same suffix?
    unique_suffix: str | None = _get_unique_suffix(prop_dict)
    # do they all have the same sampling rate?
    unique_sampling_rate: int | None = _get_unique_sampling_rate(prop_dict)
    readable_unique_sampling_rate: str | None = _get_readable_sampling_rate(unique_sampling_rate)
    if all_lossy:
        # we always return from this branch
        if (unique_suffix is not None) and (unique_sampling_rate is not None) and (readable_unique_sampling_rate is not None):
            return f"{unique_suffix}/{readable_unique_sampling_rate}"
        else:
            if unique_suffix:
                return unique_suffix
            else:
                # fallback
                return "lossy"
    bit_depth_list: list[int] = prop_dict.get(_StreamingDictKey.DICT_KEY_BITDEPTH.value, [])
    bit_depth_list.sort(reverse=True)
    sampling_rate_list: list[int] = prop_dict.get(_StreamingDictKey.DICT_KEY_SAMPLERATE.value, [])
    sampling_rate_list.sort(reverse=True)
    if len(bit_depth_list) == 0 or len(sampling_rate_list) == 0:
        msgproc.log("Empty streaming info in [{list_identifier}]")
        return None
    best_bit_depth: int = bit_depth_list[0]
    worst_bit_depth: int = bit_depth_list[len(bit_depth_list) - 1]
    best_sampling_rate: int = sampling_rate_list[0]
    worst_sampling_rate: int = sampling_rate_list[len(sampling_rate_list) - 1]
    if len(bit_depth_list) > 1 or len(sampling_rate_list) > 1:
        if best_bit_depth >= 24 and best_sampling_rate >= 44100:
            # can we show HD instead of ~HD?
            # yes if worst bitrate and samplerate are still up to be considered HD
            if worst_bit_depth >= 24 and worst_sampling_rate >= 44100:
                # so all hires
                return "HD"
            # so almost HD
            return "~HD"
        if best_bit_depth == 16 and best_sampling_rate == 44100:
            return "~CD"
        if best_bit_depth == 16 and best_sampling_rate >= 48000:
            return f"~16/{_get_readable_sampling_rate(best_sampling_rate)}"
        if best_bit_depth == 0:
            return f"~Lossy/{_get_readable_sampling_rate(best_sampling_rate)}"
        # other cases?
        return f"~{best_bit_depth}/{_get_readable_sampling_rate(best_sampling_rate)}"
    else:
        # list sizes or bit_depth and sampling rate are 1
        sr: str | None = _get_readable_sampling_rate(best_sampling_rate)
        if best_bit_depth == 0:
            # lossy
            suffix_list: list[str] = prop_dict.get(_StreamingDictKey.DICT_KEY_SUFFIX.value, [])
            display_codec: str = (suffix_list[0]
                                  if len(suffix_list) == 1
                                  else "lossy")
            if unique_bitrate:
                display_codec = f"{display_codec}@{unique_bitrate}"
            return f"{display_codec}/{sr}"
        if unique_suffix and unique_suffix.lower() in config.get_whitelist_codecs():
            if best_bit_depth == 1:
                return f"DSD {sr}"
            else:
                return f"{best_bit_depth}/{sr}"
        elif unique_suffix:
            # mention suffix
            if best_bit_depth == 1:
                return f"{unique_suffix}@DSD/{sr}"
            else:
                return f"{unique_suffix}@{best_bit_depth}/{sr}"
        else:
            # use ~ as we don't have an unique suffix
            if best_bit_depth == 1:
                return f"~DSD {sr}"
            else:
                return f"~{best_bit_depth}/{sr}"


def get_avg_bitrate(song_info_list: list[SongInfo] | None) -> float | None:
    # prevent division by 0
    if song_info_list is None or len(song_info_list) == 0:
        return None
    sum_v: float = 0.0
    duration_sum: int = 0
    current: SongInfo
    # we expect all song to have bitrate and duration (this one must also be != 0)
    for current in song_info_list:
        # check bitrate and duration to be available
        if current.bitrate is None or (current.duration is None):
            # we just skip it
            continue
        sum_v += float(current.bitrate) * float(current.duration)
        duration_sum += current.duration
    v: float | None = sum_v / float(duration_sum) if duration_sum > 0 else None
    return v


def get_avg_bitrate_int(song_info_list: list[SongInfo] | None) -> int | None:
    br: float | None = get_avg_bitrate(song_info_list)
    return int(br) if br else None


def _song_to_song_info(song: Song) -> SongInfo:
    return SongInfo(
        song_id=song.getId(),
        bit_depth=get_song_bit_depth(song=song),
        bitrate=song.getBitRate(),
        sampling_rate=get_song_sampling_rate(song=song),
        duration=song.getDuration(),
        suffix=song.getSuffix())


def get_song_info_list(song_list: list[Song]) -> list[SongInfo]:
    return [_song_to_song_info(song=song) for song in (song_list if song_list else [])]


def _get_unique_sampling_rate(prop_dict: dict[str, list[Any]]) -> int | None:
    sampling_rate_list: list[int] = (prop_dict.get(_StreamingDictKey.DICT_KEY_SAMPLERATE.value, []))
    if len(sampling_rate_list) == 1:
        return sampling_rate_list[0]
    return None


def _get_unique_bitrate(prop_dict: dict[str, list[int]]) -> int | None:
    bitrate_list: list[int] = (prop_dict.get(_StreamingDictKey.DICT_KEY_BITRATE.value, []))
    if len(bitrate_list) == 1:
        return bitrate_list[0]
    return None


def _get_unique_suffix(prop_dict: dict[str, list[Any]]) -> str | None:
    suffix_list: list[str] = list({str(x).lower() for x in (prop_dict.get(_StreamingDictKey.DICT_KEY_SUFFIX.value, []))})
    if len(suffix_list) == 1:
        return suffix_list[0]
    return None


def _get_track_list_streaming_properties(song_list: list[Song]) -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    song: Song
    for song in song_list:
        # bit depth
        bit_depth: int | None = get_song_bit_depth(song=song)
        __maybe_append_to_dict_list(result, _StreamingDictKey.DICT_KEY_BITDEPTH.value, bit_depth)
        # sampling rate
        sampling_rate: int | None = get_song_sampling_rate(song=song)
        __maybe_append_to_dict_list(result, _StreamingDictKey.DICT_KEY_SAMPLERATE.value, sampling_rate)
        # suffix
        sfx: str | None = song.getSuffix()
        suffix: str | None = sfx.lower() if sfx else None
        __maybe_append_to_dict_list(result, _StreamingDictKey.DICT_KEY_SUFFIX.value, suffix)
        # bitrate
        bitrate: int | None = song.getBitRate()
        __maybe_append_to_dict_list(result, _StreamingDictKey.DICT_KEY_BITRATE.value, bitrate)
    return result


def calc_lossless_status(song_info_list: list[SongInfo]) -> audio_codec.LosslessStatus:
    if not song_info_list:
        raise UtilException("calc_lossless_status requires a valid list of songs")
    lossy_count: int = 0
    lossless_count: int = 0
    curr: SongInfo
    for curr in song_info_list:
        if is_lossy(suffix=curr.suffix, bit_depth=curr.bit_depth):
            lossy_count += 1
        else:
            lossless_count += 1
    if lossy_count > 0 and lossless_count > 0:
        msgproc.log(f"lossy_count [{lossy_count}] lossless_count [{lossless_count}]")
        return audio_codec.LosslessStatus.MIXED
    elif lossless_count == 0:
        return audio_codec.LosslessStatus.LOSSY
    else:
        return audio_codec.LosslessStatus.LOSSLESS


def is_lossy(suffix: str | None, bit_depth: int | None) -> bool:
    # assume lossy if we don't have a bit_depth
    # or of course if it's set to 0
    if bit_depth is None or bit_depth == 0:
        return True
    # also select suffix are lossy
    if suffix is not None:
        # return suffix in additional_lossy_prefix_set
        return audio_codec.is_lossy(suffix)
    return False


def __all_lossy(song_info_list: list[SongInfo]) -> bool:
    current: SongInfo
    for current in song_info_list if song_info_list else []:
        if not is_lossy(suffix=current.suffix, bit_depth=current.bit_depth):
            return False
    return True


def __maybe_append_to_dict_list(
        prop_dict: dict[str, list[Any]],
        dict_key: str,
        new_value: Any):
    if new_value is None:
        return
    item_list: list[Any] | None = None
    if dict_key not in prop_dict:
        item_list = []
        # list was not there, safe to add
        item_list.append(new_value)
        prop_dict[dict_key] = item_list
    else:
        item_list = prop_dict[dict_key]
        if new_value not in item_list:
            item_list.append(new_value)


__readable_sr: dict[int, str] = {
    8000: "8k",
    11025: "11k",
    12000: "12k",
    22050: "22k",
    24000: "24k",
    32000: "32k",
    44100: "44k",
    48000: "48k",
    88200: "88k",
    96000: "96k",
    176400: "176k",
    192000: "192k",
    352800: "352k",
    384000: "384k",
    705600: "705k",
    768000: "768k",
    1411200: "1411k",
    1536000: "1536k",
    2822400: "2.8M",
    5644800: "5.6M",
    11289600: "11.2M",
    22579200: "22.4M"
}


def _get_readable_sampling_rate(sampling_rate: int | None) -> str | None:
    if not sampling_rate:
        return None
    sr: str = (__readable_sr[sampling_rate]
               if sampling_rate in __readable_sr
               else str(sampling_rate))
    return sr


def get_random_art_by_genre(
        genre: str,
        max_items: int = 100) -> str | None:
    connector: Connector = connector_provider.get()
    response: Response[AlbumList] = connector.getAlbumList(
        ltype=ListType.BY_GENRE,
        genre=genre,
        size=max_items,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    if not response.isOk():
        return None
    album: Album = secrets.choice(response.getObj().getAlbums())
    if album:
        return album.getCoverArt()
    return None


def try_get_album(
        album_id: str | None,
        propagate_fail: bool = False) -> Album | None:
    if album_id is None:
        return None
    start: float = time.time()
    try:
        res: Response[Album] = connector_provider.get().getAlbum(album_id)
        if res and res.getObj() and res.isOk():
            album: Album = res.getObj()
            elapsed: float = time.time() - start
            if config.get_verbose_logging():
                msgproc.log(f"try_get_album loaded album for album_id [{album_id}] in [{elapsed:.3f}]")
            return album
    except Exception as e:
        msgproc.log(f"Cannot find Album by album_id [{album_id}] due to [{type(e)}] [{e}]")
        if propagate_fail:
            raise


def try_get_artist(artist_id: str) -> Artist | None:
    start: float = time.time()
    try:
        res: Response[Artist] = connector_provider.get().getArtist(artist_id)
        artist: Artist | None = res.getObj() if res and res.isOk() else None
        if config.get_verbose_logging():
            msgproc.log(f"try_get_artist loaded artist_id [{artist_id}] "
                        f"success [{artist is not None}] in "
                        f"[{(time.time() - start):.3f}] sec")
        return artist
    except Exception as e:  # noqa: BLE001
        msgproc.log(f"Cannot find Artist by artist_id [{artist_id}] due to [{type(e)}] [{e}]")


def get_cover_art_by_song(song: Song | None) -> str | None:
    return song.getCoverArt() if song else None


def get_cover_art_by_album(album: Album | None) -> str | None:
    return album.getCoverArt() if album else None


def get_cover_art_by_album_id(album_id: str | None) -> str | None:
    if album_id is None:
        return None
    album: Album | None = try_get_album(album_id=album_id)
    return get_cover_art_by_album(album=album)


def get_cover_art_url_by_album(album: Album) -> str | None:
    return build_cover_art_url(item_id=get_cover_art_by_album(album=album))


def get_cover_art_url_by_song(song: Song | None) -> str | None:
    return build_cover_art_url(item_id=get_cover_art_by_song(song=song))


def get_cover_art_url_by_album_id(album_id: str | None) -> str | None:
    if album_id is None:
        return None
    return build_cover_art_url(item_id=get_cover_art_by_album_id(album_id=album_id))


class GetAlbumTracksResult(NamedTuple):
    album: Album | None = None
    tracks: album_util.AlbumTracks | None = None


def get_album_tracks(album_id: str, album: Album | None = None) -> GetAlbumTracksResult:
    def msgproc_log(msg: str):
        msgproc.log(f"get_album_tracks {msg}")
    songs_available: bool = album is not None and (len(album.getSongs()) if album.getSongs() else 0) > 0
    msgproc_log(f"loading album [{album_id}] (will be reloading via api: [{not songs_available}]) ...")
    loaded_album: Album | None = album if songs_available else try_get_album(album_id=album_id)
    if not loaded_album:
        msgproc_log(f"no track infomation for album [{album_id}]!")
        return GetAlbumTracksResult(album=None, tracks=None)
    msgproc_log(f"album [{album_id}] loaded.")
    album_cover_art_url: str | None = build_cover_art_url(item_id=loaded_album.getCoverArt())
    song_list: list[Song] = loaded_album.getSongs()
    sort_song_list_result: album_util.SortSongListResult = album_util.sort_song_list(song_list)
    result: list[Song] = sort_song_list_result.getSongList()
    return GetAlbumTracksResult(
        album=loaded_album,
        tracks=album_util.AlbumTracks(
            codec_set_by_path=sort_song_list_result.getCodecSetByPath(),
            album=loaded_album,
            song_list=result,
            art_uri=album_cover_art_url,
            multi_codec_album=sort_song_list_result.getMultiCodecAlbum()))


def get_albums(
        query_type: str,
        size: int = config.get_items_per_page(),
        offset: int = 0,
        fromYear=None,
        toYear=None) -> list[Album]:
    connector: Connector = connector_provider.get()
    music_folder_id: str | None = config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID)
    albumListResponse: Response[AlbumList] | None = None
    if TagType.RECENTLY_ADDED_ALBUMS.query_type == query_type:
        albumListResponse = connector.getNewestAlbumList(
            size=size,
            offset=offset,
            musicFolderId=music_folder_id)
    elif TagType.NEWEST_ALBUMS.query_type == query_type or TagType.OLDEST_ALBUMS.query_type == query_type:
        albumListResponse = connector.getAlbumList(
            ltype=ListType.BY_YEAR,
            size=size,
            offset=offset,
            fromYear=fromYear,
            toYear=toYear,
            musicFolderId=music_folder_id)
    elif TagType.RANDOM.query_type == query_type:
        albumListResponse = request_cache.get_random_album_list(
            size=size,
            offset=offset,
            musicFolderId=music_folder_id)
    elif TagType.RECENTLY_PLAYED_ALBUMS.query_type == query_type:
        albumListResponse = connector.getAlbumList(
            ltype=ListType.RECENT,
            size=size,
            offset=offset,
            musicFolderId=music_folder_id)
    elif TagType.MOST_PLAYED_ALBUMS.query_type == query_type:
        albumListResponse = connector.getAlbumList(
            ltype=ListType.FREQUENT,
            size=size,
            offset=offset,
            musicFolderId=music_folder_id)
    elif TagType.HIGHEST_RATED_ALBUMS.query_type == query_type:
        albumListResponse = connector.getAlbumList(
            ltype=ListType.HIGHEST,
            size=size,
            offset=offset,
            musicFolderId=music_folder_id)
    elif TagType.ALPHABETICAL_BY_NAME_ALBUMS.query_type == query_type:
        albumListResponse = connector.getAlbumList(
            ltype=ListType.ALPHABETICAL_BY_NAME,
            size=size,
            offset=offset,
            musicFolderId=music_folder_id)
    elif TagType.ALPHABETICAL_BY_ARTIST_ALBUMS.query_type == query_type:
        albumListResponse = connector.getAlbumList(
            ltype=ListType.ALPHABETICAL_BY_ARTIST,
            size=size,
            offset=offset,
            musicFolderId=music_folder_id)
    elif TagType.FAVORITE_ALBUMS.query_type == query_type:
        albumListResponse = connector.getAlbumList(
            ltype=ListType.STARRED,
            size=size,
            offset=offset)
    if albumListResponse is None or not albumListResponse.isOk():
        raise UtilException(f"Cannot execute query {query_type} "
                            f"for size {size} offset {offset}")
    return albumListResponse.getObj().getAlbums()


# this can be slow with large libraries
def load_artists_by_genre(genre: str, artist_offset: int, max_artists: int) -> list[ArtistIdNameCoverArt]:
    msgproc.log(f"load_artists_by_genre genre [{genre}] artist_offset [{artist_offset}] max_artists [{max_artists}]")
    artist_list: list[ArtistIdNameCoverArt] = []
    artist_id_set: set[str] = set()
    req_offset: int = 0
    loaded_album_count: int = 0
    while (len(artist_list) < (artist_offset + max_artists)):
        # we optimistically use max_artists as album size
        msgproc.log(f"requesting albums by genre [{genre}] starting from offset [{req_offset}] ...")
        album_list_response: Response[AlbumList] = connector_provider.get().getAlbumList(
            ltype=ListType.BY_GENRE,
            genre=genre,
            offset=req_offset,
            size=100,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        if not album_list_response.isOk():
            return []
        album_list: list[Album] = album_list_response.getObj().getAlbums()
        # exit when no data
        if (not album_list) or len(album_list) == 0:
            break
        # log how many albums have been retrieved
        loaded_album_count += len(album_list)
        msgproc.log(f"load_artists_by_genre for [{genre}] from req_offset [{req_offset}] "
                    f"loaded [{loaded_album_count}] albums")
        cached: bool = False
        album: Album
        for album in album_list:
            # increment offset for next search
            req_offset += 1
            artist_id: str | None = album.getArtistId()
            if not artist_id:
                msgproc.log(f"load_artists_by_genre skipping artist [{get_album_display_artist(album=album)}] (no artist_id)")
                continue
            # avoid duplications
            if artist_id in artist_id_set:
                continue
            artist_name: str | None = get_album_display_artist(album=album)
            msgproc.log(f"load_artists_by_genre adding [{artist_id}] [{artist_name}] ...")
            artist_list.append(ArtistIdNameCoverArt(
                artist_id=artist_id,
                artist_name=artist_name,
                cover_art=album.getCoverArt()))
            artist_id_set.add(artist_id)
            if not cached:
                cache_manager_provider.get().cache_element_value(
                    ElementType.GENRE_ARTIST_LIST.name,
                    genre,
                    album.getId())
                cached = True
            if len(artist_list) >= (artist_offset + max_artists):
                msgproc.log(f"load_artists_by_genre we have collected the requested artists [{len(artist_list)}]")
                break
    # publishing how many artists in the set
    msgproc.log(f"load_artists_by_genre for [{genre}] from artist_offset [{artist_offset}] "
                f"total artists found [{len(artist_list)}], providing offsetted list ...")
    return artist_list[artist_offset:] if len(artist_list) > artist_offset else []


def get_album_list_by_artist_genre(
        artist: Artist,
        genre_name: str) -> list[Album]:
    result: list[Album] = []
    album_list: list[Album] | None = None
    offset: int = 0
    while not album_list or len(album_list) == constants.Defaults.SUBSONIC_API_MAX_RETURN_SIZE.value:
        album_list_response: Response[AlbumList] = connector_provider.get().getAlbumList(
            ltype=ListType.BY_GENRE,
            offset=offset,
            size=constants.Defaults.SUBSONIC_API_MAX_RETURN_SIZE.value,
            genre=genre_name,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        if not album_list_response.isOk():
            raise UtilException(f"Failed to load albums for "
                                f"genre {genre_name} offset {offset}")
        album_list = album_list_response.getObj().getAlbums()
        current_album: Album
        for current_album in album_list if album_list and len(album_list) > 0 else []:
            artist_name: str | None = artist.getName()
            album_display_artist: str | None = get_album_display_artist(album=current_album)
            if artist_name and album_display_artist and artist_name in album_display_artist:
                result.append(current_album)
        offset += len(album_list)
    return result


class ArtistsOccurrence(NamedTuple):
    artist_id: str
    artist_name: str


class Contributor(NamedTuple):
    role: str
    artist_reference: ArtistsOccurrence


def get_album_artists_from_album(album: Album) -> list[dict[str, str]]:
    return album.getItem().getListByName(constants.ItemKey.ARTISTS.value, [])


def get_album_artist_id_list_from_album(album: Album) -> list[str]:
    return [x[constants.DictKey.ID.value] for x in get_album_artists_from_album(album=album)]


def get_album_artist_name_list_from_album(album: Album) -> list[str]:
    return [x[constants.DictKey.NAME.value] for x in get_album_artists_from_album(album=album)]


def __get_contributors_in_song_or_album(obj: Song | Album) -> list[Contributor]:
    contributor_list: list[dict[str, Any]] = obj.getItem().getListByName(constants.ItemKey.CONTRIBUTORS.value, [])
    result: list[Contributor] = []
    #current: dict[str, Any]
    for current in contributor_list if contributor_list else []:
        # check keys for role and artist exist in current dict
        if constants.DictKey.ROLE.value in current and constants.DictKey.ARTIST.value in current:
            role: str = current[constants.DictKey.ROLE.value]
            artist_dict: dict[str, str] | None = current.get(constants.DictKey.ARTIST.value)
            if not isinstance(artist_dict, dict):
                raise UtilException(f"Item {constants.ItemKey.CONTRIBUTORS.value} does not contain the "
                                    f"{constants.DictKey.ARTIST.value} dict")
            if constants.DictKey.ID.value not in artist_dict or constants.DictKey.NAME.value not in artist_dict:
                raise UtilException(f"Item {constants.ItemKey.CONTRIBUTORS.value} does not contain the "
                                    f"{constants.DictKey.ID.value} or {constants.DictKey.NAME.value} key")
            contributor: Contributor = Contributor(
                role=role,
                artist_reference=ArtistsOccurrence(
                    artist_id=artist_dict[constants.DictKey.ID.value],
                    artist_name=artist_dict[constants.DictKey.NAME.value]))
            result.append(contributor)
        else:
            raise UtilException(f"Item {constants.ItemKey.CONTRIBUTORS.value} does not contain the expected keys")
    return result


def get_artists_in_song_or_album_by_artist_type(obj: Song | Album, item_key: constants.ItemKey) -> list[ArtistsOccurrence]:
    valid_object_types: list[type] = [Song, Album]
    if not obj or type(obj) not in valid_object_types:
        raise UtilException(f"obj must be in [{valid_object_types}]")
    valid_types: list[constants.ItemKey] = [constants.ItemKey.ARTISTS, constants.ItemKey.ALBUM_ARTISTS]
    if not item_key or item_key not in [constants.ItemKey.ARTISTS, constants.ItemKey.ALBUM_ARTISTS]:
        raise UtilException(f"item_key must be in [{valid_types}]")
    artist_list: list[dict[str, str]] = obj.getItem().getListByName(item_key.value, [])
    result: list[ArtistsOccurrence] = []
    current: dict[str, str]
    for current in artist_list if artist_list else []:
        if constants.DictKey.NAME.value in current and constants.DictKey.ID.value in current:
            occ: ArtistsOccurrence = ArtistsOccurrence(
                artist_id=current[constants.DictKey.ID.value],
                artist_name=current[constants.DictKey.NAME.value])
            result.append(occ)
        else:
            raise UtilException(f"Item {item_key.value} does not contain the expected keys")
    return result


def get_all_artists_in_album(album: Album, in_songs: bool = True) -> list[ArtistsOccurrence]:
    occ_list: list[ArtistsOccurrence] = []
    artist_id_set: set[str] = set()
    # add id,name from album itself
    artist_id: str | None = album.getArtistId()
    artist_name: str | None = get_album_display_artist(album=album)
    if artist_id and artist_name:
        occ_list.append(ArtistsOccurrence(artist_id=artist_id, artist_name=artist_name))
        artist_id_set.add(artist_id)
    lst: list[dict[str, str]] = get_album_artists_from_album(album)
    if not lst:
        lst = []
    current: dict[str, str]
    for current in lst:
        if ((constants.DictKey.NAME.value in current and constants.DictKey.ID.value in current)
                and current[constants.DictKey.ID.value] not in artist_id_set):
            occ_list.append(ArtistsOccurrence(
                artist_id=current[constants.DictKey.ID.value],
                artist_name=current[constants.DictKey.NAME.value]))
            artist_id_set.add(current[constants.DictKey.ID.value])
    song_list: list[Song] = album.getSongs() if in_songs else []
    song: Song
    for song in song_list:
        song_artist_list: list[ArtistsOccurrence] = []
        album_artist_list: list[ArtistsOccurrence] = get_artists_in_song_or_album_by_artist_type(
            obj=song,
            item_key=constants.ItemKey.ALBUM_ARTISTS)
        artist_list: list[ArtistsOccurrence] = get_artists_in_song_or_album_by_artist_type(
            obj=song,
            item_key=constants.ItemKey.ARTISTS)
        if album_artist_list:
            song_artist_list.extend(album_artist_list)
        if artist_list:
            song_artist_list.extend(artist_list)
        song_dict: ArtistsOccurrence
        for song_dict in song_artist_list:
            if song_dict.artist_id not in artist_id_set:
                occ_list.append(song_dict)
                artist_id_set.add(song_dict.artist_id)
        # contributors
        song_contributors: list[SongContributor] = get_song_contributors(song=song)
        for song_contributor in song_contributors:
            if not song_contributor.artist_id in artist_id_set:
                occ_list.append(ArtistsOccurrence(artist_id=song_contributor.artist_id, artist_name=song_contributor.artist_name))
                artist_id_set.add(song_contributor.artist_id)
    return occ_list


def is_artist_id_in_artist_occurrence_list(artist_id: str, lst: list[ArtistsOccurrence]) -> bool:
    curr: ArtistsOccurrence
    for curr in lst:
        if curr.artist_id == artist_id:
            return True
    return False


def __is_artist_id_in_contributor_list(
        artist_id: str,
        lst: list[Contributor],
        with_role: str | None = None) -> bool:
    curr: Contributor
    for curr in lst:
        if with_role and curr.role != with_role:
            # does not match role
            continue
        if curr.artist_reference.artist_id == artist_id:
            return True
    return False


def __is_authored_or_contributed_by_artist_id(
        obj: Song | Album,
        artist_id: str,
        with_role: str | None = None) -> bool:
    album_artist_list: list[ArtistsOccurrence] = get_artists_in_song_or_album_by_artist_type(obj, constants.ItemKey.ALBUM_ARTISTS)
    if is_artist_id_in_artist_occurrence_list(artist_id, album_artist_list):
        return True
    artist_list: list[ArtistsOccurrence] = get_artists_in_song_or_album_by_artist_type(obj, constants.ItemKey.ARTISTS)
    if is_artist_id_in_artist_occurrence_list(artist_id, artist_list):
        return True
    # look in contributors
    contributor_list: list[Contributor] = __get_contributors_in_song_or_album(obj)
    return __is_artist_id_in_contributor_list(artist_id, contributor_list, with_role=with_role)


def get_authored_or_contributed_songs(album: Album, artist_id: str) -> list[Song]:
    result: list[Song] = []
    song: Song
    for song in album.getSongs():
        if song.getArtistId() == artist_id or __is_authored_or_contributed_by_artist_id(song, artist_id):
            result.append(song)
    return result


def filter_out_artist_id(artist_list: list[ArtistsOccurrence], artist_id: str | None) -> list[ArtistsOccurrence]:
    result: list[ArtistsOccurrence] = []
    occ: ArtistsOccurrence
    for occ in artist_list:
        if artist_id is None or occ.artist_id != artist_id:
            result.append(occ)
    return result


def get_album_date_for_sorting(album: Album) -> str:
    result: str | None = album_util.get_formatted_album_original_release_date(album)
    if not result:
        # fallback to date.
        y: int | None = album.getYear()
        if y and isinstance(y, int):
            # assume january 1st
            result = f"{y:04}-01-01"
    return result if result else "0000-01-01"


def ensure_directory(base_dir: str, sub_dir_list: list[str]) -> str:
    verbose: bool = config.get_verbose_logging()
    curr_sub_dir: str
    curr_dir: str = base_dir
    for curr_sub_dir in sub_dir_list:
        new_dir: str = os.path.join(curr_dir, curr_sub_dir)
        if not os.path.exists(new_dir):
            if verbose:
                msgproc.log(f"creating dir [{new_dir}] ...")
            os.mkdir(new_dir)
        curr_dir = new_dir
    return curr_dir


def get_artist_albums_as_main_artist(artist_id: str, album_list: list[Album]) -> list[Album]:
    return get_artist_albums_as_appears_on(
        artist_id=artist_id,
        album_list=album_list,
        opposite=True)


def artist_id_among_main_artists(artist_id: str, album: Album) -> bool:
    if artist_id == album.getArtistId():
        return True
    artists: list[str] = [x.artist_id for x in get_artists_in_song_or_album_by_artist_type(
        obj=album,
        item_key=constants.ItemKey.ARTISTS)]
    if artist_id in artists:
        return True
    album_artists: list[str] = [x.artist_id for x in get_artists_in_song_or_album_by_artist_type(
        obj=album,
        item_key=constants.ItemKey.ALBUM_ARTISTS)]
    return artist_id in album_artists


def get_artist_albums_as_appears_on(artist_id: str, album_list: list[Album], opposite: bool = False) -> list[Album]:
    result: list[Album] = []
    current: Album
    for current in album_list if album_list else []:
        # the following also consider artists and albumartists, not only current.getArtistId()
        among_main: bool = artist_id_among_main_artists(artist_id=artist_id, album=current)
        check: bool = among_main if opposite else not among_main
        if check:
            result.append(current)
    return result


class AlbumReleaseTypes:

    def __init__(self, types: list[str]):
        self.__types: list[str] = []
        t: str
        for t in types:
            splitted: list[str] = t.split("/")
            s: str
            for s in splitted if splitted and len(splitted) > 0 else []:
                self.__types.append(s)

    @property
    def types(self) -> list[str]:
        return copy.deepcopy(self.__types)

    @property
    def num_items(self) -> int:
        return len(self.__types)

    @property
    def display_name(self) -> str:
        if (len(self.__types) == 0 or
           (len(self.__types) == 1 and len(self.__types[0]) == 0)):
            return "*EMPTY*"
        return " / ".join(musicbrainzutils.display_value(x) for x in self.__types)

    @property
    def key(self) -> str:
        return "/".join(self.__types)


def compareAlbumReleaseTypes(left: AlbumReleaseTypes, right: AlbumReleaseTypes) -> int:
    left_str: str = left.key
    right_str: str = right.key
    return 0 if left_str == right_str else 1 if left_str > right_str else -1


def get_album_list_release_types(album_list: list[Album]) -> dict[str, int]:
    result: dict[str, int] = {}
    current: Album
    for current in album_list if album_list else []:
        album_release_types: AlbumReleaseTypes = get_album_release_types(
            album=current,
            print_function=None)
        key: str = album_release_types.key.lower()
        if key not in result:
            result[key] = 1
        else:
            result[key] = result[key] + 1
    return result


def release_type_to_album_list_label(
        release_type: str,
        album_count: int | None = None) -> str:
    if album_count is not None:
        return f"Release Type: {string_util.smart_title(release_type)} [{album_count}]"
    else:
        return f"Release Type: {string_util.smart_title(release_type)}"


def get_artists_by_same_name(artist: Artist) -> list[Artist]:
    artist_list: list[Artist] = []
    search_result: SearchResult = connector_provider.get().search(
        query=artist.getName(),
        artistCount=100,
        albumCount=0,
        songCount=0,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    matching_list: list[Artist] = search_result.getArtists()
    matching: Artist
    for matching in matching_list:
        if matching.getId() == artist.getId():
            # skip same artist of course
            continue
        if matching.getName().lower() != artist.getName().lower():
            # skip artist which simply contain the artist name
            continue
        artist_list.append(matching)
    return artist_list


def album_has_release_types(album: Album) -> bool:
    return album.getItem().hasName(constants.ItemKey.RELEASE_TYPES.value)


def get_album_release_types(
        album: Album,
        print_function: Callable[[str], None] | None = None) -> AlbumReleaseTypes:
    has_release_types: bool = album_has_release_types(album)
    album_release_types: list[str] | None = (album.getItem().getByName(constants.ItemKey.RELEASE_TYPES.value, [])
                                      if has_release_types
                                      else [])
    return AlbumReleaseTypes(
        types=musicbrainzutils.sanitize_release_types(
            value_list=album_release_types,
            print_function=print_function,
            album_id=album.getId(),
            album_title=get_album_name(album),
            album_artist=album.getArtist()))


def uncategorized_releases_only(release_types: dict[str, int]) -> bool:
    rl: int = len(release_types)
    if rl > 1:
        return False
    if rl == 0:
        return True
    # rl is 1
    return "" in release_types


def get_song_size(song: Song | PlaylistEntry) -> str | None:
    return song.getItem().getByName(constants.ItemKey.ITEM_SIZE.value)


def get_album_replaygain(song_list: list[Song]) -> float | None:
    album_rg: float | None = None
    curr: Song
    for curr in song_list if song_list else []:
        curr_album_rg: ReplayGain | None = get_song_replaygain(song=curr)
        # early exit with None if rg missing
        if curr_album_rg is None or curr_album_rg.album_gain is None:
            return None
        # early exit with None if missing
        if album_rg is None:
            # set album_rg to value
            album_rg = curr_album_rg.album_gain
        else:
            # early exit if different
            if album_rg != curr_album_rg.album_gain:
                return None
    return album_rg


def get_song_replaygain(song: Song) -> ReplayGain | None:
    rg_dict: dict[str, float] | None = song.getItem().getByName(constants.ItemKey.SONG_REPLAYGAIN.value)
    if not rg_dict:
        return None
    # values
    a_g: float | None = rg_dict.get(constants.ReplayGainKey.ALBUM_GAIN.value)
    t_g: float | None = rg_dict.get(constants.ReplayGainKey.TRACK_GAIN.value)
    return ReplayGain(album_gain=a_g, track_gain=t_g)


def get_explicit_status(obj: Album | Song) -> str | None:
    return obj.getItem().getByName(constants.ItemKey.EXPLICIT_STATUS.value)


def get_explicit_status_display_value(
        explicit_status: str | None,
        display_mode: constants.ExplicitDisplayMode = constants.ExplicitDisplayMode.SHORT) -> str | None:
    if explicit_status is None:
        return None
    for v in constants.ExplicitStatus.__members__.values():
        explicit_info: constants._ExplicitStatusData = v.value
        if explicit_info.tag_value == explicit_status:
            return (explicit_info.display_value
                    if display_mode == constants.ExplicitDisplayMode.SHORT
                    else explicit_info.display_value_long)
    return None


def append_something_to_album_title(
        current_albumtitle: str,
        something: str | None,
        album_entry_type: constants.AlbumEntryType,
        is_search_result: bool,
        container_config: constants.ConfigParam,
        view_config: constants.ConfigParam,
        search_res_config: constants.ConfigParam) -> str:
    if something is None or len(something) == 0:
        return current_albumtitle
    album_title: str = current_albumtitle
    do_append: bool = False
    if constants.AlbumEntryType.ALBUM_CONTAINER == album_entry_type:
        do_append = config.get_config_param_as_bool(container_config)
    elif constants.AlbumEntryType.ALBUM_VIEW == album_entry_type:
        # do we want the badge?
        if is_search_result:
            do_append = config.get_config_param_as_bool(search_res_config)
        else:
            do_append = config.get_config_param_as_bool(view_config)
    if do_append:
        album_title = f"{album_title} [{something}]"
    return album_title


def append_album_badge_to_album_title(
        current_albumtitle: str,
        album_quality_badge: str | None,
        album_entry_type: constants.AlbumEntryType,
        is_search_result: bool) -> str:
    return append_something_to_album_title(
        current_albumtitle=current_albumtitle,
        something=album_quality_badge,
        album_entry_type=album_entry_type,
        is_search_result=is_search_result,
        container_config=constants.ConfigParam.ALLOW_QUALITY_BADGE_IN_ALBUM_CONTAINER,
        view_config=constants.ConfigParam.ALLOW_QUALITY_BADGE_IN_ALBUM_VIEW,
        search_res_config=constants.ConfigParam.ALLOW_QUALITY_BADGE_IN_ALBUM_SEARCH_RES)


def append_album_version_to_album_title(
        current_album_name: str,
        clean_album_name: str,
        album_version: str | None,
        album_entry_type: constants.AlbumEntryType,
        is_search_result: bool) -> str:
    # don't append version if clean title ends with that already
    if clean_album_name.endswith((f" ({album_version})", f" [{album_version}]")):
        # do nothing, the clean title already contains the version
       return current_album_name
    return append_something_to_album_title(
        current_albumtitle=current_album_name,
        something=album_version,
        album_entry_type=album_entry_type,
        is_search_result=is_search_result,
        container_config=constants.ConfigParam.ALLOW_ALBUM_VERSION_IN_ALBUM_CONTAINER,
        view_config=constants.ConfigParam.ALLOW_ALBUM_VERSION_IN_ALBUM_VIEW,
        search_res_config=constants.ConfigParam.ALLOW_ALBUM_VERSION_IN_ALBUM_SEARCH_RES)


def append_explicit_if_needed(current_albumtitle: str, album: Album) -> str:
    explicit_status: str | None = get_explicit_status(album)
    if (explicit_status is not None
            and len(explicit_status) > 0):
        if config.get_config_param_as_bool(constants.ConfigParam.DUMP_EXPLICIT_STATUS):
            msgproc.log(f"Explicit status is [{explicit_status}] for album [{album.getId()}] "
                        f"[{get_album_name(album)}] "
                        f"by [{get_album_display_artist(album=album)}]")
        # find match ...
        display_value: str | None = get_explicit_status_display_value(explicit_status)
        explicit_expression = display_value if display_value else explicit_status
        return f"{current_albumtitle} [{explicit_expression}]"
    return current_albumtitle


def append_number_of_tracks_to_album_title(
        current_albumtitle: str,
        album: Album,
        config_getter: Callable[[], bool]) -> str:
    result: str = current_albumtitle
    number_of_tracks: int = album.getSongCount()
    if config_getter() and number_of_tracks is not None:
        result = f"{result} [{number_of_tracks}]"
    return result


def get_disc_titles_from_album(album: Album) -> list[DiscTitle]:
    lst: list[DiscTitle] = []
    disc_title_list: list[dict[str, Any]] | None = album.getItem().getByName(constants.ItemKey.DISC_TITLES.value, [])
    for dt in disc_title_list if disc_title_list else []:
        disc_n: int = dt[constants.DictKey.DISC.value] if constants.DictKey.DISC.value in dt else len(lst) + 1
        raw_disc_title: str | None = dt.get(constants.DictKey.TITLE.value)
        disc_t: str = raw_disc_title if raw_disc_title is not None else f"Disc {disc_n}"
        has_title: bool = raw_disc_title is not None and len(raw_disc_title) > 0
        disc_title: DiscTitle = DiscTitle(disc_n, disc_t, has_title)
        lst.append(disc_title)
    return lst


def get_disc_titles_from_album_as_dict(album: Album) -> dict[int, str]:
    res: dict[int, str] = {}
    lst: list[DiscTitle] = get_disc_titles_from_album(album)
    for dt in lst:
        if dt.disc_num not in res:
            res[dt.disc_num] = dt.title
    return res


def append_cached_mb_id_to_artist_entry_name_if_allowed(entry_name: str, artist_id: str) -> str:
    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID):
        # see if we have it cached.
        artist_metadata: persistence.ArtistMetadata | None = persistence.get_artist_metadata(artist_id=artist_id)
        artist_mb_id: str | None = artist_metadata.artist_musicbrainz_id if artist_metadata else None
        if artist_mb_id:
            if config.get_config_param_as_bool(constants.ConfigParam.DUMP_ACTION_ON_MB_ALBUM_CACHE):
                msgproc.log(f"Found mbid for artist_id [{artist_id}] -> [{artist_mb_id}]")
            as_ph: bool = config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID_AS_PLACEHOLDER)
            mb_val: str = ('mb' if as_ph else artist_mb_id)
            entry_name = f"{entry_name} [{mb_val}]"
        else:
            if config.get_config_param_as_bool(constants.ConfigParam.DUMP_ACTION_ON_MB_ALBUM_CACHE):
                msgproc.log(f"Cannot find mbid for artist_id [{artist_id}]")
    return entry_name


def append_mb_id_to_artist_entry_name_if_allowed(entry_name: str, artist_mb_id: str | None) -> str:
    if artist_mb_id and config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID):
        as_ph: bool = config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID_AS_PLACEHOLDER)
        mb_val: str = ('mb' if as_ph else artist_mb_id)
        entry_name = f"{entry_name} [{mb_val}]"
    return entry_name


def append_genre_to_artist_entry_name_if_allowed(
        entry_name: str,
        album: Album,
        config_getter: Callable[[], bool],
        album_metadata: AlbumMetadata | None = None) -> str:
    result: str = entry_name
    if config_getter():
        genres: list[str] = get_album_genres(
            album=album,
            album_metadata=album_metadata)
        if genres and len(genres) > 0:
            result = f"{result} [{', '.join(genres)}]"
    return result


def __compare_album_by_date(left: Album, right: Album) -> int:
    cmp: int = 0
    left_v: str = get_album_date_for_sorting(left)
    right_v: str = get_album_date_for_sorting(right)
    cmp = -1 if left_v < right_v else 0 if left_v == right_v else 1
    return cmp


def sort_albums_by_date(album_list: list[Album]):
    reverse: bool = config.get_config_param_as_bool(constants.ConfigParam.ARTIST_ALBUM_NEWEST_FIRST)
    if album_list:
        album_list.sort(key=cmp_to_key(mycmp=__compare_album_by_date), reverse=reverse)


def get_album_song_count(album: Album) -> int | None:
    return album.getItem().getByName(constants.ItemKey.SONG_COUNT.value) if album else None


def get_album_play_count(album: Album) -> int | None:
    return album.getItem().getByName(constants.ItemKey.PLAY_COUNT.value) if album else None


def get_song_play_count(song: Song) -> int | None:
    return song.getItem().getByName(constants.ItemKey.PLAY_COUNT.value) if song else None


def get_album_is_compilation(album: Album) -> bool | None:
    return album.getItem().getByName(constants.ItemKey.IS_COMPILATION.value) if album else False


def get_song_musicbrainz_id(song: Song) -> str | None:
    return song.getItem().getByName(constants.ItemKey.MUSICBRAINZ_ID.value) if song else None


def get_album_musicbrainz_id(album: Album) -> str | None:
    return album.getItem().getByName(constants.ItemKey.MUSICBRAINZ_ID.value) if album else None


def __parse_flexible(ts_str: str) -> datetime.datetime | None:
    if not ts_str:
        return None
    # Clean up whitespace and handle bytes if necessary
    if isinstance(ts_str, bytes):
        ts_str = ts_str.decode('utf-8')
    ts_str = ts_str.strip().replace('Z', '+00:00')
    # Strategy 1: The Smart Way (Handles variable precision)
    try:
        # We replace ' ' with 'T' here because older fromisoformat
        # versions (3.7-3.10) require the 'T' separator
        return datetime.datetime.fromisoformat(ts_str.replace(' ', 'T'))
    except (ValueError, TypeError):
        pass
    # Strategy 2: Strict Microseconds (2025-09-18 20:30:14.199000+00:00)
    try:
        return datetime.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S.%f%z")
    except ValueError:
        pass
    # Strategy 3: Strict Seconds (2025-09-23 14:59:45+00:00)
    try:
        return datetime.datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S%z")
    except ValueError:
        # Final fallback: Try without the timezone if it's missing
        return datetime.datetime.strptime(ts_str.split('+')[0], "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime_util.get_default_timezone())


def get_artist_starred(artist: Artist) -> datetime.datetime | None:
    return get_item_timestamp(
        obj=artist,
        item_key=constants.ItemKey.STARRED,
        item_id_extractor=lambda x: x.getId())


def get_album_created(album: Album) -> datetime.datetime | None:
    return get_item_timestamp(
        obj=album,
        item_key=constants.ItemKey.CREATED,
        item_id_extractor=lambda x: x.getId())


def get_album_starred(album: Album) -> datetime.datetime | None:
    return get_item_timestamp(
        obj=album,
        item_key=constants.ItemKey.STARRED,
        item_id_extractor=lambda x: x.getId())


def get_song_created(song: Song) -> datetime.datetime | None:
    return get_item_timestamp(
        obj=song,
        item_key=constants.ItemKey.CREATED,
        item_id_extractor=lambda x: x.getId())


def get_song_starred(song: Song) -> datetime.datetime | None:
    return get_item_timestamp(
        obj=song,
        item_key=constants.ItemKey.STARRED,
        item_id_extractor=lambda x: x.getId())


def get_item_timestamp(
        obj: Artist | Album | Song | None,
        item_key: constants.ItemKey,
        item_id_extractor: Callable[[Any], str]) -> datetime.datetime | None:
    v: Any = obj.getItem().getByName(item_key.value) if obj else None
    try:
        as_str = v.decode('utf-8') if isinstance(v, bytes) else v
        return __parse_flexible(as_str) if as_str else None
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"get_item_timestamp for item [{item_id_extractor(obj)}] [{v}] "
                    f"could not be converted due to [{type(ex)}] [{ex}]")


def get_artist_musicbrainz_id(artist: Artist) -> str | None:
    return artist.getItem().getByName(constants.ItemKey.MUSICBRAINZ_ID.value) if artist else None


def get_artist_cover_art(artist: Artist | ArtistListItem | SimilarArtist) -> str | None:
    if artist is None or isinstance(artist, (ArtistListItem, SimilarArtist)):
        return None
    if config.get_config_param_as_bool(constants.ConfigParam.ALLOW_ARTIST_COVER_ART):
        return artist.getItem().getByName(constants.ItemKey.COVER_ART.value) if artist else None
    else:
        return None


def get_album_name(album: Album) -> str:
    strip_version: bool = config.get_config_param_as_bool(constants.ConfigParam.STRIP_VERSION_FROM_TITLE)
    if not strip_version:
        return album.getName()
    return _get_album_clean_name(album=album)


def get_album_with_version(album: Album) -> str | None:
    title: str | None = get_album_name(album)
    version: str | None = album.getVersion()
    if title and version:
        return f"{title} ({version})"
    elif title:
        return title
    return None


def _get_album_clean_name(album: Album) -> str:
    return _get_album_clean_name_raw(album_name=album.getName(), album_version=album.getVersion())


def _get_album_clean_name_raw(album_name: str, album_version: str | None) -> str:
    if not album_version:
        # just return it
        return album_name
    # album_version not empty now
    # This matches either [version] or (version) at the end of the string
    # \[|\( matches either [ or (
    # \]|\) matches either ] or )
    pattern = rf"\s*[\[\(]{re.escape(album_version)}[\]\)]$| \s*- {re.escape(album_version)}$"
    return re.sub(pattern, "", album_name).strip()


def genre_list_equals(first: list[str], second: list[str]) -> bool:
    return set(first) == set(second)


def mood_list_equals(first: list[str], second: list[str]) -> bool:
    return set(first) == set(second)


def release_type_list_equals(first: list[str], second: list[str]) -> bool:
    return set(first) == set(second)


def record_label_list_equals(first: list[str], second: list[str]) -> bool:
    return set(first) == set(second)


def get_album_genres(album: Album, album_metadata: AlbumMetadata | None = None) -> list[str]:
    def msgproc_log(msg: str):
        msgproc.log(f"get_album_genres {msg}")
    res: list[str] = album.getGenres() if album else []
    single: str | None = album.getGenre() if album else None
    if single and not single in res:
        res.append(single)
    compiled_mapping: mapping.CompiledGenresMapping = mapping.mapping_manager.compiled_genres_mapping
    # process by album artist
    album_artist: str | None = album.getArtist() if album else None
    album_mb_id: str | None = get_album_musicbrainz_id(album=album)
    artist_mb_id: str | None = album_metadata.album_artist_musicbrainz_id if album_metadata else None
    if album_artist:
        # see if we have a mapping for this artist
        artist_mapping: tuple[list[str], list[str]] | None = compiled_mapping.by_album_artist.get(album_artist)
        if artist_mapping is not None:
            set_genres: list[str]
            unset_genres: list[str]
            set_genres, unset_genres = artist_mapping
            res = _apply_set_unset_lists(
                album=album,
                curr_res=res,
                descriptive_value_type="genre",
                descriptive_id_key="artist",
                value=album_artist,
                to_set=set_genres,
                to_unset=unset_genres)
    res = _apply_mapping_by_id_in_section(
        album=album,
        curr_res=res,
        section=compiled_mapping.by_album_mb_id,
        descriptive_value_type="genre",
        id_key="musicbrainz_id",
        value=album_mb_id)
    res = _apply_mapping_by_id_in_section(
        album=album,
        curr_res=res,
        section=compiled_mapping.by_artist_mb_id,
        descriptive_value_type="genre",
        id_key="musicbrainz_id",
        value=artist_mb_id)
    return sorted(set(res))


def _apply_mapping_by_id_in_section(
        album: Album,
        curr_res: list[str],
        section: dict[str, list[tuple[list[str], list[str]]]],
        descriptive_value_type: str,
        id_key: str,
        value: str | None) -> list[str]:
    res: list[str] = list(curr_res) if curr_res else []
    if not value:
        return res
    entries: list[tuple[list[str], list[str]]] | None = section.get(value)
    if entries is None:
        return res
    to_set: list[str]
    to_unset: list[str]
    for to_set, to_unset in entries:
        res = _apply_set_unset_lists(
            album=album,
            curr_res=res,
            descriptive_value_type=descriptive_value_type,
            descriptive_id_key=id_key,
            value=value,
            to_set=to_set,
            to_unset=to_unset)
    return res


def _apply_set_unset_lists(
        album: Album,
        curr_res: list[str],
        descriptive_value_type: str,
        descriptive_id_key: str,
        value: str,
        to_set: Any,
        to_unset: Any) -> list[str]:
    def msgproc_log(msg: str):
        msgproc.log(f"_apply_set_unset_lists {msg}")
    verbose: bool = config.get_verbose_logging()
    res: list[str] = list(curr_res)
    for g in mapping._as_str_list(to_set):
        if g not in res:
            if verbose:
                msgproc_log(f"for album [{album.getId()}] [{album.getName()}] "
                            f"we add {descriptive_value_type} [{g}] by {descriptive_id_key} [{value}]")
            res.append(g)
    for g in mapping._as_str_list(to_unset):
        if g in res:
            if verbose:
                msgproc_log(f"for album [{album.getId()}] [{album.getName()}] "
                            f"we remove {descriptive_value_type} [{g}] by {descriptive_id_key} [{value}]")
            res.remove(g)
    return res


def _get_value_list(from_dict: Any, dict_key: str = "value", default_single_value: str | None = None) -> list[str]:
    entry: dict[str, Any] = mapping._as_dict(from_dict)
    if dict_key not in entry:
        if default_single_value is None or len(default_single_value) == 0:
            return []
        return [default_single_value]
    return mapping._as_str_list(entry.get(dict_key, None))


def get_album_groupings(album: Album, album_metadata: AlbumMetadata | None = None) -> list[str]:
    def msgproc_log(msg: str):
        msgproc.log(f"get_album_groupings {msg}")
    verbose: bool = config.get_verbose_logging()
    res: list[str] = album.getItem().getListByName(constants.ItemKey.GROUPINGS.value, []) if album else []
    compiled_mapping: mapping.CompiledGroupingsMapping = mapping.mapping_manager.compiled_groupings_mapping
    # by album musicbrainz id
    album_mb_id: str | None = get_album_musicbrainz_id(album=album)
    entry: mapping.CompiledGroupingEntry
    for entry in compiled_mapping.first_entries:
        key_values: list[str] = entry.key_values
        # remove unconditionally, no matter the album musicbrainz id
        if entry.remove_unconditionally:
            for key_value in key_values:
                if key_value in res:
                    if verbose:
                        msgproc_log(f"for album [{album.getId()}] [{album.getName()}] "
                                    f"we remove [{key_value}] unconditionally")
                    res.remove(key_value)
        if album_mb_id:
            # apply mapping if any is relevant
            if album_mb_id in entry.set_album_by_mbid_values:
                for key_value in key_values:
                    if not key_value in res:
                        if verbose:
                            msgproc_log(f"for album [{album.getId()}] [{album.getName()}] "
                                        f"we add [{key_value}]")
                        res.append(key_value)
            if album_mb_id in entry.unset_album_by_mbid_values:
                for key_value in key_values:
                    if key_value in res:
                        if verbose:
                            msgproc_log(f"for album [{album.getId()}] [{album.getName()}] "
                                        f"we remove [{key_value}]")
                        res.remove(key_value)
    # a new cycle by title, version ...
    match_key_values: list[str]
    match_verb: mapping.Verb
    match_obj: mapping.Match
    for match_key_values, match_verb, match_obj in compiled_mapping.match_rules:
        _apply_compiled_match(
            to_apply_list=match_key_values,
            current_values=res,
            album=album,
            mapping_verb=match_verb,
            match_obj=match_obj,
            album_metadata=album_metadata)
    return list(set(res))


def _apply_match(
        to_apply: list[str],
        current_values: list[str],
        album: Album,
        mapping_verb: mapping.Verb,
        match_dict: Any,
        album_metadata: AlbumMetadata | None = None):
    match_obj: mapping.Match | None = mapping.to_match(mapping_dict=match_dict)
    # if match_obj is None, we just skip it
    if not match_obj:
        msgproc.log(f"_apply_match cannot convert [{match_dict}]")
        # nothing to do
        return
    _apply_compiled_match(
        to_apply_list=mapping._as_str_list(to_apply),
        current_values=current_values,
        album=album,
        mapping_verb=mapping_verb,
        match_obj=match_obj,
        album_metadata=album_metadata)


def _apply_compiled_match(
        to_apply_list: list[str],
        current_values: list[str],
        album: Album,
        mapping_verb: mapping.Verb,
        match_obj: mapping.Match,
        album_metadata: AlbumMetadata | None = None):
    what_list: list[str] = match_obj.what
    what: str
    for what in what_list:
        against: list[str] = []
        if "album_name" == what:
            t: str | None = album.getName()
            if t is not None and len(t) > 0:
                against.append(t)
        elif "album_version" == what:
            v: str | None = album.getVersion()
            if v is not None and len(v) > 0:
                against.append(v)
        elif "album_label" == what:
            against.extend(get_album_record_label_names(album=album, skip_mapping=True))
        elif "album_comment" == what and album_metadata is not None:
            # get comment if available
            comment: str | None = album_metadata.album_comment
            if comment is not None and len(comment) > 0:
                against.append(comment)
        elif "album_path" == what and album_metadata is not None:
            # album_path is a list of directories, each one evaluated independently
            against.extend(mapping._as_str_list(album_metadata.album_path))
        for curr in against:
            if match_obj.evaluate(against=curr):
                # execute action according to verb
                if mapping.Verb.SET == mapping_verb:
                    for curr_k in to_apply_list:
                        if not curr_k in current_values:
                            current_values.append(curr_k)
                elif mapping.Verb.UNSET == mapping_verb:
                    for curr_k in to_apply_list:
                        if curr_k in current_values:
                            current_values.remove(curr_k)


def _split_album_version(version: str) -> list[str]:
    # Handle None, empty strings, or strings with only whitespace
    if not version or not version.strip():
        return []
    # Split, strip, and filter out any empty resulting strings
    res: list[str] = [item.strip() for item in re.split(r"[/;]", version) if item.strip()]
    # msgproc.log(f"_split_album_version [{version}] -> [{res}]")
    return res


def get_song_type(song: Song) -> str | None:
    return song.getItem().getByName(constants.ItemKey.SONG_TYPE.value) if song else None


def get_song_display_composer(song: Song) -> str | None:
    return song.getItem().getByName(constants.ItemKey.DISPLAY_COMPOSER.value) if song else None


def get_song_sort_name(song: Song) -> str | None:
    return song.getItem().getByName(constants.ItemKey.SORT_NAME.value) if song else None


def get_song_year(song: Song) -> int | None:
    return song.getItem().getByName(constants.ItemKey.SONG_YEAR.value) if song else None


def get_album_played(album: Album) -> str | None:
    return album.getPlayed() if album else None


def get_playlist_entry_display_artist(playlist_entry: PlaylistEntry) -> str | None:
    display_artist: str | None = (playlist_entry.getItem().getByName(constants.ItemKey.DISPLAY_ARTIST.value)
                           if playlist_entry
                           else None)
    if not display_artist:
        # fallback to artist
        display_artist = playlist_entry.getArtist()
    return display_artist


def get_song_display_artist(song: Song) -> str | None:
    display_artist: str | None = song.getItem().getByName(constants.ItemKey.DISPLAY_ARTIST.value) if song else None
    if not display_artist:
        # fallback to artist
        display_artist = song.getArtist()
    return display_artist


def get_song_bit_depth(song: Song | PlaylistEntry) -> int | None:
    return song.getItem().getByName(constants.ItemKey.BIT_DEPTH.value) if song else None


def get_song_sampling_rate(song: Song | PlaylistEntry) -> int | None:
    return song.getItem().getByName(constants.ItemKey.SAMPLING_RATE.value) if song else None


def get_song_channel_count(song: Song | PlaylistEntry) -> int | None:
    return song.getItem().getByName(constants.ItemKey.CHANNEL_COUNT.value) if song else None


def get_song_is_dir(song: Song, default_value: bool = False) -> bool:
    v: str | None = song.getItem().getByName(constants.ItemKey.SONG_IS_DIR.value) if song else None
    if v is None:
        return default_value
    return bool(v)


def get_song_comment(song: Song) -> str | None:
    return song.getItem().getByName(constants.ItemKey.SONG_COMMENT.value) if song else None


def get_song_display_album_artist(song: Song) -> str | None:
    return song.getItem().getByName(constants.ItemKey.DISPLAY_ALBUM_ARTIST.value) if song else None


def get_album_display_artist(album: Album) -> str | None:
    display_artist: str | None = album.getItem().getByName(constants.ItemKey.DISPLAY_ARTIST.value) if album else None
    if not display_artist:
        # fallback to artist
        display_artist = album.getArtist()
    return display_artist


def get_media_type(obj: Song | Album | Artist) -> str | None:
    return obj.getItem().getByName(constants.ItemKey.MEDIA_TYPE.value) if obj else None


def get_artist_sort_name(artist: Artist) -> str | None:
    sort_name: str | None = artist.getItem().getByName(constants.ItemKey.SORT_NAME.value) if artist else None
    if sort_name is not None and len(sort_name) > 0:
        return sort_name
    # fallback to name
    return artist.getName()


def get_album_sort_name(album: Album) -> str | None:
    sort_name: str | None = album.getItem().getByName(constants.ItemKey.SORT_NAME.value) if album else None
    if sort_name is not None and len(sort_name) > 0:
        return sort_name
    # fallback to name
    return album.getName()


def get_album_record_label_names(album: Album, skip_mapping: bool = False) -> list[str]:
    #verbose: bool = config.get_verbose_logging()
    def msgproc_log(msg: str):
        msgproc.log(f"get_album_record_label_names {msg}")
    res: list[str] = []
    rl: list[dict[str, str]] = album.getItem().getListByName(constants.ItemKey.RECORD_LABELS.value, []) if album else []
    current: dict[str, str]
    for current in rl:
        if constants.DictKey.NAME.value in current:
            res.append(current[constants.DictKey.NAME.value])
    # mapping
    if not skip_mapping and album:
        compiled_labels: list[mapping.CompiledLabelEntry] = mapping.mapping_manager.compiled_labels_mapping
        entry: mapping.CompiledLabelEntry
        for entry in compiled_labels:
            # positive matches?
            match_obj: mapping.Match
            for match_obj in entry.set_matches:
                _apply_compiled_match(
                    to_apply_list=entry.key_values,
                    current_values=res,
                    album=album,
                    mapping_verb=mapping.Verb.SET,
                    match_obj=match_obj)
            # negative matches?
            for match_obj in entry.unset_matches:
                _apply_compiled_match(
                    to_apply_list=entry.key_values,
                    current_values=res,
                    album=album,
                    mapping_verb=mapping.Verb.UNSET,
                    match_obj=match_obj)
    return sorted(set(res))


def get_artist_roles(artist: Artist | ArtistListItem) -> list[str]:
    if artist is None or isinstance(artist, ArtistListItem):
        return []
    return artist.getItem().getListByName(constants.ItemKey.ROLES.value, []) if artist else []


def get_artists_from_album(
        album: Album,
        item_key: constants.ItemKey = constants.ItemKey.ARTISTS,
        allow_duplicate_artist_id: bool = True) -> list[ArtistFromAlbum]:
    lst: list[dict[str, str]] = album.getItem().getListByName(item_key.value, []) if album else []
    # check for duplicates
    res: list[ArtistFromAlbum] = []
    d: dict[str, str]
    id_set: set[str] = set()
    for d in lst:
        artist_id: str | None = d.get(constants.DictKey.ID.value, None)
        artist_name: str | None = d.get(constants.DictKey.NAME.value, None)
        if not artist_id or not artist_name:
            raise UtilException(f"get_artists_from_album album_id [{album.getId()}] "
                                f"[{get_album_name(album)}] by [{album.getArtist()}] "
                                f"{item_key.value} keys "
                                f"[{constants.DictKey.ID.value}, {constants.DictKey.NAME.value}] must be set")
        if (artist_id in id_set) and not allow_duplicate_artist_id:
            # skip, duplicate
            msgproc.log(f"get_artists_from_album album_id [{album.getId()}] "
                        f"[{get_album_name(album)}] by [{album.getArtist()}] "
                        f"duplicate artist_id [{artist_id}] "
                        f"name from discarded entry [{artist_name}]")
            continue
        # keep track
        id_set.add(artist_id)
        # add to list
        res.append(ArtistFromAlbum(album_id=album.getId(), artist_id=artist_id, artist_name=artist_name))
    return res


def get_album_moods(album: Album) -> list[str]:
    return album.getItem().getListByName(constants.ItemKey.MOODS.value, []) if album else []


def get_song_moods(song: Song) -> list[str]:
    return song.getItem().getListByName(constants.ItemKey.MOODS.value, []) if song else []


def get_docroot_base_url() -> str | None:
    host_port: str | None = os.environ.get("UPMPD_UPNPHOSTPORT", None)
    doc_root: str | None = os.environ.get("UPMPD_UPNPDOCROOT", None)
    if not host_port or not doc_root:
        return None
    return f"http://{host_port}"


def compose_docroot_url(right: str) -> str:
    doc_root_base_url: str | None = get_docroot_base_url()
    if doc_root_base_url is None or len(doc_root_base_url) == 0:
        # too late. We expect docroot to be set if we are here
        raise config.ConfigurationException("doc_root_base_url cannot be empty")
    return f"{doc_root_base_url}/{right}"


def match_supported_image_type_by_name(file_name: str) -> constants.SupportedImageType | None:
    if not file_name:
        return None
    file_name_lower: str = file_name.lower()
    s: constants.SupportedImageType
    for s in constants.SupportedImageType:
        ext: str
        for ext in s.extension_list:
            if (file_name_lower.endswith("." + ext)):
                return s
    return None


def match_supported_image_type_by_content_type(content_type: str | None) -> constants.SupportedImageType | None:
    if not content_type:
        return None
    s: constants.SupportedImageType
    for s in constants.SupportedImageType:
        ct: str
        for ct in s.content_type_list:
            if (content_type == ct):
                return s
    return None


# item_id is used as a path component (cached cover art file name) and is
# embedded in URLs, so only allow characters which cannot escape the cache
# directory, be interpreted by glob, or alter the URL. Dashes and underscores
# are included because some Subsonic-compatible servers use prefixed ids
# (e.g. "al-123", "ar-456").
_ITEM_ID_PATTERN: re.Pattern[str] = re.compile(r"[A-Za-z0-9_-]+")


def _is_valid_item_id(item_id: str) -> bool:
    return _ITEM_ID_PATTERN.fullmatch(item_id) is not None


def build_cover_art_url(
        item_id: str | None,
        force_save: bool = False,
        force_final_url: bool = False) -> str | None:
    def msgproc_log(msg: str):
        msgproc.log(f"build_cover_art_url {msg}")
    if not item_id:
        return None
    if not _is_valid_item_id(item_id):
        msgproc_log(f"invalid item_id [{item_id!r}]")
        return None
    start: float = time.time()
    if force_final_url or not config.get_config_param_as_bool(constants.ConfigParam.ENABLE_COVER_ART_INTERMEDIATE_URL):
        cover_art_url: str | None = _build_cover_art_url(item_id=item_id, force_save=force_save)
        elapsed: float = time.time() - start
        if config.get_verbose_logging():
            msgproc_log(f"for item_id [{item_id}] total elapsed [{elapsed:.3f}]")
    else:
        # build intermediate cover art URL, this will go through trackuri to be resolved
        http_host_port = os.environ["UPMPD_HTTPHOSTPORT"]
        cover_art_url = (f"http://{http_host_port}/{constants.PluginConstant.PLUGIN_NAME.value}"
                         f"/coverart/version/1/coverartId/{item_id}")
    return cover_art_url


def __validate_image_caching_enabled() -> bool:
    return ((config.getWebServerDocumentRoot() is not None) and
            config.get_config_param_as_bool(constants.ConfigParam.ENABLE_IMAGE_CACHING))


def _build_cover_art_url(item_id: str, force_save: bool = False) -> str | None:
    def msgproc_log(msg: str):
        msgproc.log(f"_build_cover_art_url {msg}")
    if not item_id or config.get_config_param_as_bool(constants.ConfigParam.DEFEAT_COVER_ART_URL):
        return None
    # defense in depth: item_id is used as a file name / glob pattern below
    if not _is_valid_item_id(item_id):
        msgproc_log(f"invalid item_id [{item_id!r}]")
        return None
    cover_art_url: str = connector_provider.get().buildCoverArtUrl(item_id=item_id)
    if not cover_art_url:
        return None
    verbose: bool = config.get_verbose_logging()
    if (__validate_image_caching_enabled()):
        save_start: float = time.time()
        if verbose:
            msgproc_log(f"saving image for item_id [{item_id}] ...")
        images_cached_dir: str = ensure_directory(
            config.getWebServerDocumentRoot(),
            config.get_webserver_path_images_cache())
        ensure_directory_elapsed: float = time.time() - save_start
        if verbose:
            msgproc_log(f"ensured directory [{images_cached_dir}] "
                        f"exists in [{ensure_directory_elapsed:.3f}]")
        exists: bool = False
        matching_files: list[str] = []
        cached_file_name: str = item_id
        cached_file_path: str | None = os.path.join(images_cached_dir, item_id)
        item_id_ext: str = os.path.splitext(cached_file_path)[1]
        if item_id_ext:
            # cached_file_path has extension, we convert that to lower case
            item_id_ext = item_id_ext.lower()
        item_id_with_ext: str | None = cached_file_path if item_id_ext else None
        if not item_id_with_ext:
            # item_id does not have an extension
            matching_files = __match_images_only(glob.glob(f"{cached_file_path}.*"))
            if matching_files and len(matching_files) > 0:
                item_id_with_ext = os.path.basename(matching_files[0])
                # remove other matching_files files ...
                for to_remove in matching_files[1:]:
                    msgproc_log(f"removing spurious file [{to_remove}] ...")
                    os.remove(to_remove)
                exists = True
        else:
            exists = os.path.exists(cached_file_path)
            if exists:
                matching_files = [cached_file_path]
        serve_local: bool = False
        if exists and not force_save:
            # file exists or force_save not set
            serve_local = True
        else:
            # file does not exist or must be saved
            if exists and force_save:
                # remove matching_files
                for to_remove in matching_files:
                    try:
                        os.remove(to_remove)
                    except Exception as ex:  # noqa: BLE001
                        msgproc_log(f"failed to remove [{to_remove}] due to [{type(ex)}] [{ex}]")
            try:
                read_start: float = time.time()
                response = requests.get(cover_art_url, headers=config.get_custom_headers())
                content_type: str | None = response.headers.get('content-type')
                file_type: list[str] = mimetypes.guess_all_extensions(content_type) if content_type else []
                # if file_type is "application/json", we probably have a failure
                ct_match: constants.SupportedImageType | None = match_supported_image_type_by_content_type(content_type)
                valid_file_type: bool = ct_match is not None
                read_elapsed: float = time.time() - read_start
                if verbose:
                    msgproc_log(f"reading [{item_id}] "
                                f"[{cover_art_url}] -> "
                                f"content_type [{content_type}] "
                                f"file_type [{file_type}] "
                                f"valid -> [{valid_file_type}] "
                                f"in [{read_elapsed:.3f}]")
                if valid_file_type:
                    item_id_ext = os.path.splitext(cached_file_path)[1]
                    # is cached_file_path without extension?
                    if item_id_ext is None or len(item_id_ext) == 0:
                        if file_type and len(file_type) > 0:
                            cached_file_name = cached_file_name + file_type[0]
                            item_id_with_ext = cached_file_name
                            cached_file_path = os.path.join(images_cached_dir, cached_file_name)
                        else:
                            # we cannot save!
                            cached_file_path = None
                    else:
                        cached_file_path = os.path.join(images_cached_dir, cached_file_name)
                        item_id_with_ext = item_id
                    if cached_file_path:
                        img_data: bytes = response.content
                        with open(cached_file_path, 'wb') as handler:
                            handler.write(img_data)
                        serve_local = True
            except Exception as ex:  # noqa: BLE001
                msgproc_log(f"could not save file [{cached_file_path}] due to [{type(ex)}] [{ex}]")
        # can we serve the local file?
        if serve_local:
            cached_image_url: str | None = __build_image_path_as_list(item_id_with_ext=item_id_with_ext) if item_id_with_ext else None
            save_elapsed: float = time.time() - save_start
            if verbose:
                msgproc_log(f"serving cached [{cached_image_url}] "
                            f"for item_id [{item_id}] "
                            f"in [{save_elapsed:.3f}]")
            return cached_image_url
    else:
        return cover_art_url


def __build_image_path_as_list(item_id_with_ext: str) -> str:
    path: list[str] = []
    path.extend(config.get_webserver_path_images_cache())
    path.append(item_id_with_ext)
    return compose_docroot_url(os.path.join(*path))


def __match_images_only(match_list: list[str]) -> list[str]:
    verbose: bool = config.get_verbose_logging()
    result: list[str] = []
    for m in match_list if match_list else []:
        if match_supported_image_type_by_name(m):
            if verbose:
                msgproc.log(f"__match_images_only matching image success for [{m}]")
            result.append(m)
        else:
            if verbose:
                msgproc.log(f"__match_images_only matching image failed for [{m}]")
    return result


def get_album_disc_numbers(album: Album) -> list[int]:
    disc_list: list[int] = []
    song: Song
    for song in album.getSongs():
        dn: int | None = song.getDiscNumber()
        if dn and dn not in disc_list:
            disc_list.append(dn)
    return disc_list


def get_song_duration_display(song: Song) -> str:
    return upmpdmeta.get_duration_display_from_sec(duration_sec=song.getDuration())


def get_album_duration_display(album: Album) -> str:
    return upmpdmeta.get_duration_display_from_sec(duration_sec=album.getDuration())


def get_album_disc_and_track_counters(album: Album) -> str:
    disc_title_list: list[dict[str, Any]] | None = album.getItem().getByName(
        constants.ItemKey.DISC_TITLES.value,
        [])
    return get_album_disc_and_track_counters_raw(
        disc_count=len(disc_title_list) if disc_title_list else 1,
        song_count=album.getSongCount())


def get_album_disc_and_track_counters_raw(
        disc_count: int | None,
        song_count: int) -> str:
    result: str = f"{disc_count if disc_count and disc_count > 1 else 1} Disc{'s' if (disc_count and disc_count > 1) else ''}, "
    result += f"{song_count} Track{'s' if song_count > 1 else ''}"
    return result


def get_songs_by_album_disc_numbers(album: Album) -> dict[int, list[Song]]:
    res: dict[int, list[Song]] = defaultdict(list)
    song: Song
    for song in album.getSongs():
        dn: int | None = song.getDiscNumber()
        res[dn if dn else 1].append(song)
    return res


def __get_name_list(song: Song, item_key: constants.ItemKey = constants.ItemKey.ALBUM_ARTISTS) -> list[str]:
    result: list[str] = []
    rl: list[dict[str, str]] = song.getItem().getListByName(item_key.value, []) if song else []
    current: dict[str, str]
    for current in rl:
        if constants.DictKey.NAME.value in current:
            result.append(current[constants.DictKey.NAME.value])
    return result


def __get_song_album_artist_id_list(song: Song) -> list[str]:
    return __get_name_list(song=song, item_key=constants.ItemKey.ALBUM_ARTISTS)


def get_song_artists_by_type(
        song: Song,
        song_artist_type: SongArtistType,
        skip_duplicate_id: bool = True) -> list[SongArtist]:
    if song_artist_type is None or song_artist_type not in SongArtistType:
        raise UtilException("get_song_artists_by_type requires a valid song_artist_type")
    res: list[SongArtist] = []
    item_key: constants.ItemKey = (constants.ItemKey.ALBUM_ARTISTS
                                   if song_artist_type == SongArtistType.SONG_ALBUM_ARTIST
                                   else constants.ItemKey.ARTISTS)
    lst: list[dict[str, str]] = song.getItem().getListByName(item_key.value, []) if song else []
    current: dict[str, str]
    id_set: set[str] = set()
    for current in lst:
        id: str | None = current.get(constants.DictKey.ID.value, None)
        name: str | None = current.get(constants.DictKey.NAME.value, None)
        if (id is None or name is None) or ((id in id_set) and not skip_duplicate_id):
            continue
        id_set.add(id)
        res.append(SongArtist(
            song_id=song.getId(),
            artist_id=id,
            artist_name=name))
    return res


def get_song_contributors(song: Song, include_song_artist: bool = False) -> list[SongContributor]:
    res: list[SongContributor] = []
    artist_id_role_subrole_set: set[tuple[str, str, str]] = set()
    if include_song_artist:
        # add artist ifself as a contributor
        song_artist_id: str | None = song.getArtistId()
        song_artist_name: str | None = song.getArtist()
        if song_artist_id and song_artist_name:
            # add as contributor with role "artist", no sub role
            res.append(SongContributor(
                song_id=song.getId(),
                role="artist",
                sub_role=None,
                artist_id=song_artist_id,
                artist_name=song_artist_name))
    lst: list[dict[str, str]] | None = song.getItem().getListByName(constants.ItemKey.CONTRIBUTORS.value, []) if song else None
    current: dict[str, Any]
    for current in lst if lst else []:
        role: str | None = current.get(constants.DictKey.ROLE.value, None)
        sub_role: str | None = current.get(constants.DictKey.SUB_ROLE.value, None)
        artist: dict[str, str] = current.get(constants.DictKey.ARTIST.value, {})
        artist_id: str | None = artist[constants.DictKey.ID.value] if artist and constants.DictKey.ID.value in artist else None
        artist_name: str | None = artist[constants.DictKey.NAME.value] if artist and constants.DictKey.NAME.value in artist else None
        if not role or not artist_id or not artist_name:
            continue
        # avoid duplications
        if not (artist_id, role, sub_role if sub_role else "") in artist_id_role_subrole_set:
            # keep track
            artist_id_role_subrole_set.add((artist_id, role, sub_role if sub_role else ""))
            # create structure
            res.append(SongContributor(
                song_id=song.getId(),
                role=role,
                sub_role=sub_role,
                artist_id=artist_id,
                artist_name=artist_name))
    return res


class ArtistDisplayData(NamedTuple):
    artist_metadata: ArtistMetadata | None
    genre_list: list[str]


def load_artist_display_data(artist_id_list: list[str]) -> dict[str, ArtistDisplayData]:
    # dedupe while preserving order and drop empty ids
    unique_artist_id_list: list[str] = [x for x in dict.fromkeys(artist_id_list) if x]
    res: dict[str, ArtistDisplayData] = {}
    if not unique_artist_id_list:
        return res
    artist_metadata_dict: dict[str, ArtistMetadata] = persistence.get_artist_metadata_dict(
        artist_id_list=unique_artist_id_list)
    genre_list_dict: dict[str, list[str]] = persistence.get_genre_list_by_artist_id_dict(
        artist_id_list=unique_artist_id_list)
    artist_id: str
    for artist_id in unique_artist_id_list:
        res[artist_id] = ArtistDisplayData(
            artist_metadata=artist_metadata_dict.get(artist_id),
            genre_list=genre_list_dict.get(artist_id, []))
    return res


def set_artist_metadata_by_artist_id(
        artist_id: str,
        target: dict,
        artist_display_data: ArtistDisplayData | None = None):
    verbose: bool = config.get_verbose_logging()
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ARTIST_ID,
        artist_id,
        target)
    artist_metadata: persistence.ArtistMetadata | None = (
        artist_display_data.artist_metadata
        if artist_display_data is not None
        else persistence.get_artist_metadata(artist_id=artist_id))
    if artist_metadata is not None:
        # this would only replicate the artist title
        # remove the following snippet when confirmed
        #upnp_util.set_upnp_meta(
        #    constants.UpnpMeta.ARTIST,
        #    artist_metadata.artist_name,
        #    target)
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.ARTIST_MUSICBRAINZ_ID,
            artist_metadata.artist_musicbrainz_id,
            target)
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.ARTIST_ALBUM_COUNT,
            (str(artist_metadata.artist_album_count)
                if artist_metadata.artist_album_count
                else None),
            target)
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.ARTIST_MEDIA_TYPE,
            name_key_to_display(artist_metadata.artist_media_type),
            target)
    # genres?
    genre_list: list[str] = (
        artist_display_data.genre_list
        if artist_display_data is not None
        else persistence.get_genre_list_by_artist_id(artist_id=artist_id))
    if verbose:
        msgproc.log(f"set_artist_metadata_by_artist_id [{artist_id}] -> [{genre_list}]")
    genre_list.sort()
    genres_display_value: str = join_with_comma(genre_list)
    upnp_util.set_upnp_meta(
        metadata_name=constants.UpnpMeta.GENRE,
        metadata_value=genres_display_value,
        target=target)


def name_key_to_display(name_key: str | None) -> str:
    if not name_key:
        return ""
    name_translator: constants.NameTranslator
    for name_translator in constants.NameTranslator:
        if name_translator.name_key == name_key:
            return name_translator.display_name
    # no match.
    return name_key.capitalize()


def set_artist_metadata(artist: Artist | ArtistListItem, target: dict):
    if artist is None:
        return
    is_artist: bool = isinstance(artist, Artist)
    # the following causes the artist to be repeated
    #upnp_util.set_upnp_meta(
    #    constants.UpnpMeta.ARTIST,
    #    artist.getName(),
    #    target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ARTIST_ID,
        artist.getId(),
        target)
    if is_artist:
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.ARTIST_MUSICBRAINZ_ID,
            get_artist_musicbrainz_id(artist),
            target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ARTIST_ALBUM_COUNT,
        str(artist.getAlbumCount()),
        target)
    if is_artist:
        mt: str | None = get_media_type(artist)
        if mt:
            upnp_util.set_upmpd_meta(
                upmpdmeta.UpMpdMeta.ARTIST_MEDIA_TYPE,
                name_key_to_display(mt),
                target)
    artist_roles: list[str] = get_artist_roles(artist=artist)
    artist_roles = list(map(name_key_to_display, artist_roles))
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ARTIST_ROLE,
        join_with_comma(artist_roles),
        target)


def join_with_comma(str_list: list[str]) -> str:
    return ", ".join(str_list if str_list else [])


def set_featured(obj: Any | None, target: dict[str, Any]):
    if obj is None:
        return
    if isinstance(obj, Album):
        album: Album = obj
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.FEATURED_ALBUM, album.getName(), target)
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.FEATURED_ARTIST, get_album_display_artist(album=album), target)
    elif isinstance(obj, Artist):
        artist: Artist = obj
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.FEATURED_ARTIST, artist.getName(), target)
    elif isinstance(obj, Playlist):
        playlist: Playlist = obj
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.FEATURED_PLAYLIST, playlist.getName(), target)
    elif isinstance(obj, AlbumMetadata):
        album_metadata: AlbumMetadata = obj
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ALBUM,
            metadata_value=album_metadata.album_name,
            target=target)
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ARTIST,
            metadata_value=album_metadata.album_display_artist,
            target=target)
    elif isinstance(obj, ArtistMetadata):
        artist_metadata: ArtistMetadata = obj
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ARTIST,
            metadata_value=artist_metadata.artist_name,
            target=target)


def set_featured_artist(artist_name: str, target: dict[str, Any]):
    upnp_util.set_upmpd_meta(
        metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ARTIST,
        metadata_value=artist_name,
        target=target)


class _KnownRoleMatch(NamedTuple):
    role: str
    metadata: upmpdmeta.UpMpdMeta


class _KnownRoles(Enum):
    ARTIST = _KnownRoleMatch("artist", upmpdmeta.UpMpdMeta.TRACK_ARTIST)
    ALBUM_ARTIST = _KnownRoleMatch("albumartist", upmpdmeta.UpMpdMeta.TRACK_ALBUM_ARTIST)
    COMPOSER = _KnownRoleMatch("composer", upmpdmeta.UpMpdMeta.TRACK_COMPOSER)
    PERFORMER = _KnownRoleMatch("performer", upmpdmeta.UpMpdMeta.TRACK_PERFORMER)
    PRODUCER = _KnownRoleMatch("producer", upmpdmeta.UpMpdMeta.TRACK_PRODUCER)
    LYRICIST = _KnownRoleMatch("lyricist", upmpdmeta.UpMpdMeta.TRACK_LYRICIST)
    ARRANGER = _KnownRoleMatch("arranger", upmpdmeta.UpMpdMeta.TRACK_ARRANGER)
    CONDUCTOR = _KnownRoleMatch("conductor", upmpdmeta.UpMpdMeta.TRACK_CONDUCTOR)
    MIXER = _KnownRoleMatch("mixer", upmpdmeta.UpMpdMeta.TRACK_MIXER)
    REMIXER = _KnownRoleMatch("remixer", upmpdmeta.UpMpdMeta.TRACK_REMIXER)


def set_song_metadata(
        song: Song,
        target: dict,
        album_metadata: AlbumMetadata | None = None):
    verbose: bool = config.get_verbose_logging()
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_ID, song.getId(), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_ID, song.getAlbumId(), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ARTIST_ID, song.getArtistId(), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_ARTIST, join_with_comma(__get_song_album_artist_id_list(song)), target)
    # the following results in duplicate information for the album title
    # upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_TITLE, song.getAlbum(), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_MUSICBRAINZ_ID, get_song_musicbrainz_id(song=song), target)
    joined_genres: str = join_with_comma(song.getGenres())
    upnp_util.set_upnp_meta(constants.UpnpMeta.GENRE, joined_genres, target)
    joined_moods: str = join_with_comma(get_song_moods(song))
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.MOOD, joined_moods, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_DURATION, get_song_duration_display(song), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.DISC_NUMBER, song.getDiscNumber(), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_NUMBER, song.getTrack(), target)
    # year
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_YEAR, song.getYear(), target)
    # last played
    last_played: str | None = song.getPlayed()
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_PLAY_COUNT, song.getPlayCount(), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_LAST_PLAYED, last_played, target)
    # album quality if available
    album_id: str = song.getAlbumId()
    album_metadata = (persistence.get_album_metadata(album_id=album_id)
                      if album_metadata is None
                      else album_metadata)
    if album_metadata:
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_QUALITY, album_metadata.quality_badge, target)
    # bitrate
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.BITRATE, str(song.getBitRate()), target)
    # sample rate
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.SAMPLE_RATE, get_song_sampling_rate(song=song), target)
    # bit depth
    bd: int | None = get_song_bit_depth(song=song)
    bd_str: str | None = None if (bd is None) else ("0 (lossy)" if bd == 0 else str(bd))
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.BIT_DEPTH, bd_str, target)
    # suffix
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.SUFFIX, song.getSuffix(), target)
    # single track quality badge
    track_quality_bade: str | None = calc_song_list_quality_badge(song_list=[song])
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_QUALITY, track_quality_bade, target)
    # replay gain
    rg: ReplayGain | None = get_song_replaygain(song=song)
    # explicit status
    track_explicit_status: str | None = get_explicit_status_display_value(get_explicit_status(obj=song))
    es: constants.ExplicitStatus | None = constants.get_explicit_status_by_display_value_short(short_explicit_status=track_explicit_status)
    explicit_status: str | None = get_explicit_status_display_value(
        explicit_status=es.value.tag_value if es else None,
        display_mode=constants.ExplicitDisplayMode.LONG)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_EXPLICIT_STATUS, explicit_status, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_COMMENT, get_song_comment(song=song), target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_PATH, song.getPath(), target)
    if verbose:
        msgproc.log(f"track [{song.getId()}] "
                    f"album rg [{rg.album_gain if rg else None}] "
                    f"track rg [{rg.track_gain if rg else None}]")
    if rg:
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.ALBUM_GAIN,
            str(rg.album_gain) if rg.album_gain else '',
            target)
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.TRACK_GAIN,
            str(rg.track_gain) if rg.track_gain else '',
            target)
    # contributors
    contributor_list: list[SongContributor] = get_song_contributors(song=song)
    # avoid subroles
    if not config.get_config_param_as_bool(constants.ConfigParam.METADATA_USE_CONTRIBUTOR_SUBROLE):
        contributor_list = _get_song_contributors_without_subrole(contributor_list=contributor_list)
    # set contributors
    for know_role in _KnownRoles:
        role_values: str = ", ".join([_get_song_contributor_display_value(x) for x in contributor_list if x.role == know_role.value.role])
        upnp_util.set_upmpd_meta(
            know_role.value.metadata,
            role_values,
            target)


def _get_song_contributors_without_subrole(contributor_list: list[SongContributor]) -> list[SongContributor]:
    by_id_and_role: set[tuple[str, str]] = set()
    res: list[SongContributor] = []
    for contributor in contributor_list:
        if (contributor.artist_id, contributor.role) not in by_id_and_role:
            by_id_and_role.add((contributor.artist_id, contributor.role))
            res.append(SongContributor(
                song_id=contributor.song_id,
                role=contributor.role,
                artist_id=contributor.artist_id,
                artist_name=contributor.artist_name,
                sub_role=None))
    return res


def _get_song_contributor_display_value(contributor: SongContributor) -> str:
    if contributor.sub_role:
        return f"{contributor.artist_name} ({contributor.sub_role})"
    else:
        return contributor.artist_name


def _reduce_path_list(path_list: list[str]) -> list[str]:
    # reduce to single path possibly
    if path_list is None or len(path_list) < 2:
        return path_list
    try:
        common_path: str = os.path.commonpath(path_list)
    except ValueError:
        # e.g. mixed absolute and relative paths: cannot compute a common path
        return path_list
    # an empty common path means the paths have nothing in common, so keep
    # the original list
    if not common_path:
        return path_list
    return [common_path]


def set_album_metadata(
        album_metadata: AlbumMetadata | None,
        target: dict):
    if album_metadata is None:
        return
    album_artist_value: str | None = album_metadata.album_display_artist
    # use upmpdmeta.UpMpdMeta.ALBUM_ARTIST only if different from what's already stored as upnp:artist
    if album_artist_value != target.get("upnp:artist", None):
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_ARTIST, album_artist_value, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ARTIST_ID, album_metadata.album_artist_id, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ARTIST_MUSICBRAINZ_ID, album_metadata.album_artist_musicbrainz_id, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_TITLE, album_metadata.album_name, target)
    # year
    album_year: str | None = str(album_metadata.album_year) if album_metadata.album_year else None
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_YEAR, album_year, target)
    # release date
    upnp_util.set_upmpd_meta(
        metadata_name=upmpdmeta.UpMpdMeta.ALBUM_RELEASE_DATE,
        metadata_value=album_util.get_formatted_album_date_from_metadata(
            album_metadata=album_metadata,
            release_date_type=album_util.AlbumReleaseDateType.RELEASE_DATE),
        target=target)
    # original release date
    upnp_util.set_upmpd_meta(
        metadata_name=upmpdmeta.UpMpdMeta.ALBUM_ORIGINAL_RELEASE_DATE,
        metadata_value=album_util.get_formatted_album_date_from_metadata(
            album_metadata=album_metadata,
            release_date_type=album_util.AlbumReleaseDateType.ORIGINAL_RELEASE_DATE),
        target=target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_VERSION, album_metadata.album_version, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_PLAY_COUNT, album_metadata.get_value(AlbumMetadataModel.ALBUM_PLAY_COUNT, 0), target)
    album_played: Any | None = album_metadata.get_value(AlbumMetadataModel.ALBUM_PLAYED)
    if album_played is not None:
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.ALBUM_LAST_PLAYED,
            album_played,
            target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_ID, album_metadata.album_id, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_MUSICBRAINZ_ID, album_metadata.album_musicbrainz_id, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_COMMENT, album_metadata.album_comment, target)
    # album groupings
    album_groupings: list[str] = album_metadata.album_grouping_list
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_GROUPING, ", ".join(album_groupings if album_groupings else []), target)
    explicit_status: str | None = get_explicit_status_display_value(
        explicit_status=album_metadata.album_explicit_status,
        display_mode=constants.ExplicitDisplayMode.LONG)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_EXPLICIT_STATUS, explicit_status, target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ALBUM_DURATION,
        upmpdmeta.get_duration_display_from_sec(album_metadata.album_duration) if album_metadata.album_duration else None,
        target)
    is_compilation: str = "yes" if album_metadata.get_value(AlbumMetadataModel.ALBUM_IS_COMPILATION) == 1 else "no"
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.IS_COMPILATION, is_compilation, target)
    # album path.
    album_path_list: list[str] = album_metadata.album_path
    if album_path_list is None or len(album_path_list) == 0:
        album_path_list = ["<unknown>"]
    else:
        album_path_list = _reduce_path_list(album_path_list)
    truncated_album_path: _MaybeTruncatedAlbumPath | None = _maybe_truncate_album_path(album_path_list=album_path_list)
    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ALBUM_PATHS_IN_LOG):
        if truncated_album_path is not None and truncated_album_path.truncated:
            msgproc.log(f"set_album_metadata album_id: [{album_metadata.album_id}] Path before possible truncation: "
                        f"[{len(album_path_list)}] [{album_path_list}] -> [{truncated_album_path.truncated_path}]")
        else:
            msgproc.log(f"set_album_metadata album_id: [{album_metadata.album_id}] Path before possible truncation: "
                        f"[{len(album_path_list)}] [{album_path_list}]")
    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_META_ALBUM_PATH):
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_PATH, truncated_album_path.truncated_path if truncated_album_path else None, target)
    album_genre_list: list[str] = album_metadata.album_genre_list
    if album_genre_list:
        upnp_util.set_upnp_meta(constants.UpnpMeta.GENRE, ", ".join(sorted(set(album_genre_list))), target)
    else:
        upnp_util.set_upnp_meta(constants.UpnpMeta.GENRE, album_metadata.album_genre, target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.MOOD,
        album_metadata.album_mood_list,
        target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ALBUM_QUALITY_OF_TRACKS,
        album_metadata.album_track_quality_summary,
        target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ALBUM_COMPRESSION_TYPE,
        album_metadata.album_lossless_status,
        target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ALBUM_AVERAGE_BITRATE,
        album_metadata.album_average_bitrate,
        target)
    upnp_util.set_upmpd_meta(
        upmpdmeta.UpMpdMeta.ALBUM_RECORD_LABELS,
        album_metadata.album_record_label_list,
        target)
    album_rg: float | None = album_metadata.get_value(AlbumMetadataModel.ALBUM_REPLAY_GAIN)
    if album_rg is not None:
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.ALBUM_GAIN,
            str(album_rg),
            target)
    release_type_list: str | None = album_metadata.album_release_type_list
    if release_type_list:
        rtl_list: list[str] = release_type_list.split(", ")
        art: AlbumReleaseTypes = AlbumReleaseTypes(rtl_list)
        upnp_util.set_upmpd_meta(
            upmpdmeta.UpMpdMeta.RELEASE_TYPES,
            art.display_name,
            target)
    disc_count: int = album_metadata.album_disc_count if album_metadata.album_disc_count else 1
    song_count: int | None = album_metadata.album_song_count if album_metadata.album_song_count else None
    if song_count is not None:
        disc_track_counters: str = get_album_disc_and_track_counters_raw(
            disc_count=disc_count,
            song_count=song_count)
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_DISC_AND_TRACK_COUNTERS, disc_track_counters, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_MEDIA_TYPE, album_metadata.album_media_type, target)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_QUALITY, album_metadata.quality_badge, target)


def calc_album_comment(song_list: list[Song] | None) -> str | None:
    if song_list is None or len(song_list) == 0:
        return None
    track_comment_set: set[str] = {comment
        for x in song_list
        if (comment := get_song_comment(song=x)) is not None and comment != ""}
    return next(iter(track_comment_set)) if len(track_comment_set) == 1 else None


def calc_song_quality_summary(song_list: list[Song]) -> str | None:
    if song_list is None or len(song_list) == 0:
        # nothing to do as we don't have tracks available
        return None
    # go on!
    q_dict: dict[str, int] = {}
    display_result: str | None = None
    lossy_count: int = 0
    lossless_count: int = 0
    lossy_key_count: int = 0
    lossless_key_count: int = 0
    song: Song
    for song in song_list:
        # get song quality badge
        song_is_lossy: bool = is_lossy(
            suffix=song.getSuffix(),
            bit_depth=get_song_bit_depth(song=song))
        if song_is_lossy:
            lossy_count += 1
        else:
            lossless_count += 1
        song_quality_badge: str | None = calc_song_list_quality_badge(song_list=[song])
        if song_quality_badge is not None:
            # get current count, 0 if still not in dict
            count: int = q_dict.get(song_quality_badge, 0)
            if count == 0:
                # keep track of new key for lossy or lossless
                if song_is_lossy:
                    lossy_key_count += 1
                else:
                    lossless_key_count += 1
            # store count
            q_dict[song_quality_badge] = count + 1
    if lossy_count > 0 and lossless_count > 0:
        # mixed, return a constant string
        display_result = __mixed_lossless_lossy(
            lossless_count=lossless_count,
            lossy_count=lossy_count)
    # not too many lossy/lossless types allowed
    if lossy_key_count > 3 or lossless_key_count > 3:
        display_result = __mixed_lossless_lossy(
            lossless_count=lossless_count,
            lossy_count=lossy_count)
    if not display_result:
        if len(q_dict) > 1:
            to_display: list[str] = []
            k: str
            v: int
            for k, v in q_dict.items():
                to_display.append(f"{k} ({v} {'songs' if v > 1 else 'song'})")
            display_result = join_with_comma(to_display)
        else:
            # use the unique value
            display_result = next(iter(q_dict.keys()))
    return display_result


def __mixed_lossless_lossy(lossless_count: int, lossy_count: int) -> str | None:
    if lossy_count == 0 and lossless_count == 0:
        return None
    if lossless_count == 0:
        return f"lossy ({lossy_count} {'songs' if lossy_count > 1 else 'song'})"
    if lossy_count == 0:
        return f"lossless ({lossless_count})"
    return (f"lossless ({lossless_count} {'songs' if lossless_count > 1 else 'song'}), "
            f"lossy ({lossy_count} {'songs' if lossy_count > 1 else 'song'})")


def id_list_join(id_list: list[str]) -> str:
    return ",".join(id_list)


def id_list_split(id_list: str) -> list[str]:
    return id_list.split(",")


def get_mime_type_from_extension(extension: str) -> str | None:
    mimetypes.init()
    """
    Guesses the MIME type for a given file extension.
    Args:
        extension: The file extension (e.g., 'mp3', 'flac').
    Returns:
        The MIME type string, or None if not found.
    """
    # 1. Ensure the extension has a leading dot, as guess_type
    #    expects a filename/path (e.g., 'dummy.flac').
    if not extension.startswith('.'):
        extension = '.' + extension
    # 2. Create a dummy filename using the extension
    #    os.path.join handles path separators correctly.
    dummy_filename = 'dummy' + extension
    # 3. Use guess_type()
    #    It returns a tuple (mimetype, encoding)
    mimetype, _ = mimetypes.guess_type(dummy_filename, strict=True)
    return mimetype


def choose_best_track_by_format(song_list: list[Song]) -> Song | None:
    if not song_list:
        return None
    if len(song_list) == 1:
        # just pick first
        return song_list[0]
    def sort_key(song: Song):
        bit_depth = get_song_bit_depth(song) or 0
        is_lossless = 0 if is_lossy(song.getSuffix(), bit_depth) else 1
        sample_rate = get_song_sampling_rate(song) or 0
        bitrate = song.getBitRate() or 0
        length = song.getDuration() or 0
        return (is_lossless, bit_depth, sample_rate, bitrate, length)
    return max(song_list, key=sort_key)


class _MaybeTruncatedAlbumPath(NamedTuple):
    original_path_list: list[str] | None
    truncated_path: str | None
    truncated: bool


def _maybe_truncate_album_path(album_path_list: list[str] | None) -> _MaybeTruncatedAlbumPath | None:
    path_list: list[str] = [x for x in dict.fromkeys(album_path_list or []) if x]
    if not path_list:
        return None
    max_len: int = constants.MetadataMaxLength.ALBUM_PATH.value
    parts: list[str] = [f"[{x}]" for x in path_list]
    full: str = "".join(parts)
    if len(full) <= max_len:
        return _MaybeTruncatedAlbumPath(
            original_path_list=album_path_list,
            truncated_path=full,
            truncated=False)
    # truncated output: keep the trailing directories (the album leaf is the
    # most significant part) and drop leading ones until it fits
    marker: str = "<TRUNCATED> "
    budget: int = max_len - len(marker)
    if budget <= 2:
        return None
    selected: list[str] = []
    used: int = 0
    part: str
    for part in reversed(parts):
        if (used + len(part)) > budget:
            break
        selected.insert(0, part)
        used += len(part)
    if selected:
        return _MaybeTruncatedAlbumPath(
            original_path_list=album_path_list,
            truncated_path=f"{marker}{''.join(selected)}",
            truncated=True)
    # a single directory does not fit: keep the tail, preferably from a
    # component boundary so we don't show half a directory name
    tail: str = path_list[-1][-(budget - 2):]
    slash_index: int = tail.find("/")
    if 0 <= slash_index < (len(tail) - 1):
        tail = tail[slash_index + 1:]
    return _MaybeTruncatedAlbumPath(
        original_path_list=album_path_list,
        truncated_path=f"{marker}[{tail}]",
        truncated=True)
