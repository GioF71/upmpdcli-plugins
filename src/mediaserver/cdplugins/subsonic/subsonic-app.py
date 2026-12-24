#!/usr/bin/env python3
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

import datetime
import json
import mimetypes
import os
import posixpath
import re
import secrets
import statistics
import time
from collections import defaultdict
from collections.abc import Callable
from typing import Any, NamedTuple

import datetime_util
import upmpdmeta
import upmplgutils

import art_retriever
import cache_actions
import cache_manager_provider
import codec
import config
import connector_provider
import constants
import entry_creator
import identifier_util
import metadata_converter
import option_util
import persistence
import request_cache
import search_result_rank
import subsonic_init
import subsonic_util
import upnp_util
from album_metadata import AlbumMetadata
from album_property_key import (
    AlbumPropertyKey,
    AlbumPropertyKeyOccurrence,
    AlbumPropertyKeyValue,
    AlbumPropertyValueOccurrence,
    condition_list_contains_negative,
    condition_list_contains_positive,
    condition_list_positive_count,
    get_album_property_key,
    get_filtered_enabled_album_property_key_list,
)
from album_util import (
    AlbumTracks,
    MultiCodecAlbum,
    get_album_base_path,
    get_album_year_str,
    get_dir_from_path,
    has_year,
    sort_song_list,
)
from artist_metadata import ArtistMetadata
from artist_role import get_artist_role_display_value
from common_data_structures import ArtistIdNameCoverArt
from disc_title import DiscTitle
from element_type import ElementType, get_element_type_by_name
from item_identifier import ItemIdentifier
from item_identifier_key import ItemIdentifierKey
from msgproc_provider import dispatcher, msgproc
from option_key import OptionKey
from persistence_tuple import (
    ArtistAlbumCoverArt,
    DuplicateAlbumInfo,
    DuplicateAlbumOccurrence,
    PropertyByValue,
)
from radio_entry_type import RadioEntryType
from retrieved_art import RetrievedArt
from search_type import KindType, SearchType
from subsonic_connector.album import Album
from subsonic_connector.album_list import AlbumList
from subsonic_connector.artist import Artist
from subsonic_connector.artist_info import ArtistInfo
from subsonic_connector.artist_list_item import ArtistListItem
from subsonic_connector.artists import Artists
from subsonic_connector.artists_initial import ArtistsInitial
from subsonic_connector.genre import Genre
from subsonic_connector.genres import Genres
from subsonic_connector.internet_radio_station import InternetRadioStation
from subsonic_connector.internet_radio_stations import InternetRadioStations
from subsonic_connector.list_type import ListType
from subsonic_connector.playlist import Playlist
from subsonic_connector.playlist_entry import PlaylistEntry
from subsonic_connector.playlists import Playlists
from subsonic_connector.random_songs import RandomSongs
from subsonic_connector.response import Response
from subsonic_connector.search_result import SearchResult
from subsonic_connector.similar_artist import SimilarArtist
from subsonic_connector.similar_songs import SimilarSongs
from subsonic_connector.song import Song
from subsonic_connector.starred import Starred
from subsonic_connector.top_songs import TopSongs
from tag_to_entry_context import TagToEntryContext
from tag_type import TagType, get_tag_type_by_name
from value_holder import decode_value_holder, encode_value_holder


class AppException(Exception):
    """Raised when an Application error occurs."""

# Prefix for object Ids. This must be consistent with what contentdirectory.cxx does
_g_myprefix = f"0${constants.PluginConstant.PLUGIN_NAME.value}$"
upmplgutils.setidprefix(constants.PluginConstant.PLUGIN_NAME.value)

__tag_initial_page_enabled_default: dict[str, bool] = {
    TagType.RECENTLY_ADDED_ALBUMS.tag_name: False,
    TagType.NEWEST_ALBUMS.tag_name: False,
    TagType.OLDEST_ALBUMS.tag_name: False,
    TagType.RECENTLY_PLAYED_ALBUMS.tag_name: False,
    TagType.HIGHEST_RATED_ALBUMS.tag_name: False,
    TagType.MOST_PLAYED_ALBUMS.tag_name: False,
    TagType.ALPHABETICAL_BY_NAME_ALBUMS.tag_name: False,
    TagType.ALPHABETICAL_BY_ARTIST_ALBUMS.tag_name: False,
    TagType.RANDOM.tag_name: False,
    TagType.FAVORITE_ALBUMS.tag_name: False,
    TagType.ALL_ARTISTS.tag_name: False,
    TagType.ARTIST_ROLES.tag_name: False,
    TagType.ALL_ARTISTS_INDEXED.tag_name: False,
    TagType.ALL_ARTISTS_UNSORTED.tag_name: False,
    TagType.ALL_ALBUM_ARTISTS_UNSORTED.tag_name: False,
    TagType.ALL_COMPOSERS_UNSORTED.tag_name: False,
    TagType.ALL_CONDUCTORS_UNSORTED.tag_name: False,
    TagType.FAVORITE_ARTISTS.tag_name: False,
    TagType.RANDOM_SONGS_LIST.tag_name: False,
    TagType.FAVORITE_SONGS.tag_name: False,
    TagType.FAVORITE_SONGS_LIST.tag_name: False,
    TagType.RECENTLY_PLAYED_SONGS.tag_name: False,
    TagType.INTERNET_RADIOS.tag_name: False,
    TagType.ALBUM_BROWSER.tag_name: False,
    TagType.DUPLICATE_ALBUMS_BY_TITLE.tag_name: False,
    TagType.DUPLICATE_ALBUMS_BY_TITLE_VERSION.tag_name: False
}


def __tag_playlists_precondition() -> bool:
    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_EMPTY_PLAYLISTS):
        return True
    response: Response[Playlists] = connector_provider.get().getPlaylists()
    if not response or not response.isOk():
        return False
    return len(response.getObj().getPlaylists()) > 0


__tag_show_precondition: dict[str, Callable[[], bool]] = {
    TagType.PLAYLISTS.tag_name: __tag_playlists_precondition
}


def tag_enabled_in_initial_page(tag_type: TagType) -> bool:
    enabled_default: bool = (__tag_initial_page_enabled_default.get(tag_type.tag_name, True))
    v: Any = (upmplgutils.getOptionValue(
                f"{config.get_plugin_config_variable_name('taginitialpageenabled')}{tag_type.tag_name}",
                "1" if enabled_default else "0"))
    enabled_int: int = (int(v))
    return enabled_int == 1


# Possible once initialisation. Always called by browse() or search(), should remember if it has
# something to do (e.g. the _g_init thing, but this could be something else).
_g_init = False


def _initsubsonic():
    global _g_init
    if _g_init:
        return True
    # Do whatever is needed here
    msgproc.log(f"Subsonic Plugin Release {constants.PluginConstant.PLUGIN_RELEASE.value}")
    _g_init = True
    return True


def build_streaming_url(track_id: str) -> str:
    streaming_url: str = connector_provider.get().buildSongUrl(
        song_id=track_id,
        format=config.get_transcode_codec(),
        max_bitrate=config.get_transcode_max_bitrate())
    msgproc.log(f"build_streaming_url for track_id: [{track_id}] -> [{streaming_url}]")
    return streaming_url


def __resource_id_from_urlpath(pathprefix, a, resource_name, id_name):
    if "path" not in a:
        raise AppException("coverartid_from_urlpath: no 'path' in args")
    path = a["path"]
    # Updated to use dynamic resource_name and id_name
    # Pattern 1: pathprefix/resource_name/version/1/id_name/value
    exp = posixpath.join(pathprefix, rf"{resource_name}/version/1/{id_name}/(.+)$")
    m = re.match(exp, path)
    if m is None:
        # Pattern 2: pathprefix/resource_name?version=1&id_name=value
        exp_old = posixpath.join(pathprefix, rf"{resource_name}\?version=1&{id_name}=(.+)$")
        m = re.match(exp_old, path)
    if m is None:
        raise AppException(f"coverartid_from_urlpath: path [{path}] does not match expected patterns")
    return m.group(1)


def __trackid_from_urlpath(pathprefix, a):
    return __resource_id_from_urlpath(pathprefix=pathprefix, a=a, resource_name="track", id_name="trackId")


def __coverartid_from_urlpath(pathprefix, a):
    return __resource_id_from_urlpath(pathprefix=pathprefix, a=a, resource_name="coverart", id_name="coverartId")


@dispatcher.record('trackuri')
def trackuri(a):
    verbose: bool = config.get_verbose_logging()
    if verbose:
        msgproc.log(f"trackuri --- {a} ---")
    upmpd_pathprefix = os.environ["UPMPD_PATHPREFIX"]
    path: str = a.get("path", None)
    if not path:
        msgproc.log("trackuri: path is missing!")
        return {}
    # must start with /subsonic
    starts_with_subsonic: str = "/subsonic"
    if not path.startswith(starts_with_subsonic):
        msgproc.log(f"trackuri: {path} is expected to start with [{starts_with_subsonic}]")
        return {}
    after_subsonic: str = path[len(starts_with_subsonic) + 1:]
    if verbose:
        msgproc.log(f"path after [{starts_with_subsonic}]: [{after_subsonic}]")
    track_id_path_prefix: str = "track/version/1/trackId"
    cover_art_path_prefix: str = "coverart/version/1/coverartId"
    result: dict[str, Any] = {}
    if after_subsonic.startswith(track_id_path_prefix):
        track_id: str = __trackid_from_urlpath(upmpd_pathprefix, a)
        result = song_trackuri(track_id)
    elif after_subsonic.startswith(cover_art_path_prefix):
        cover_art_id: str = __coverartid_from_urlpath(upmpd_pathprefix, a)
        result = cover_art_trackuri(cover_art_id)
    else:
        msgproc.log(f"Invalid path [{path}]")
    custom_headers: dict[str, str] = config.get_custom_headers()
    if verbose:
        msgproc.log(f"trackuri custom_headers [{len(custom_headers)}]")
    for k, v in custom_headers.items():
        if verbose:
            redacted_header_value: str | None = v
            if config.get_config_param_as_bool(constants.ConfigParam.REDACT_CUSTOM_HEADERS):
                redacted_header_value = "redacted"
            msgproc.log(f"trackuri setting header [{k}] [{redacted_header_value}]")
        result[f"header:{k}"] = v
    return result


def cover_art_trackuri(item_id: str):
    verbose: bool = config.get_verbose_logging()
    if verbose:
        msgproc.log(f"cover_art_trackuri for item_id [{item_id}]")
    cover_art_url: str | None = subsonic_util.build_cover_art_url(item_id=item_id, force_final_url=True)
    result: dict[str, Any] = {}
    if cover_art_url:
        if verbose:
            msgproc.log(f"cover_art_trackuri for item_id [{item_id}] -> [{cover_art_url}]")
        result["media_url"] = cover_art_url
    return result


def song_trackuri(track_id: str):
    verbose: bool = config.get_verbose_logging()
    song: Song | None = None
    try:
        res: Response[Song] = connector_provider.get().getSong(song_id=track_id)
        song = res.getObj() if res and res.isOk() else None
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"Cannot get a song from id [{track_id}] [{type(ex)}] [{ex}]")
    if not song:
        return {"media_url": ""}
    song_suffix: str = song.getSuffix()
    # scrobble if allowed
    scrobble_msg: str = "no"
    if config.get_config_param_as_bool(constants.ConfigParam.SERVER_SIDE_SCROBBLING):
        scrobble_time: float = 0.0
        scrobble_start: float = time.time()
        scrobble_success: bool = False
        try:
            connector_provider.get().scrobble(song_id=song.getId())
            scrobble_success = True
        except Exception as ex:  # noqa: BLE001
            msgproc.log(f"trackuri scrobble failed [{type(ex)}] [{ex}]")
        scrobble_time = time.time() - scrobble_start
        scrobble_msg = f"Success: ({'yes' if scrobble_success else 'no'}) Elapsed ({scrobble_time:.3f})]"
    tr_format: str | None = config.get_transcode_codec()
    tr_bitrate: int | None = config.get_transcode_max_bitrate()
    msgproc.log(f"song_trackuri for track_id [{track_id}] using format [{tr_format}] and bitrate [{tr_bitrate}]")
    if tr_format and song.getSuffix() and tr_format.lower() == song.getSuffix().lower():
        # skip transcoding when not needed
        if verbose:
            msgproc.log(f"trackuri transcoding skipped because suffix is [{song.getSuffix()}] "
                        f"and transcoding format is [{tr_format}]")
        msgproc.log(f"song_trackuri for track_id [{track_id}] setting tr_format and tr_bitrate to None")
        tr_format = None
        tr_bitrate = None
    media_url: str = connector_provider.get().buildSongUrlBySong(
        song=song,
        format=tr_format,
        max_bitrate=tr_bitrate)
    # media_url is now set, we can now start collecting information
    # just to show metadata from the subsonic server
    mimetype: str | None = song.getContentType()
    bitrate: str | None = str(song.getBitRate()) if song.getBitRate() else None
    duration: str | None = str(d) if (d := song.getDuration()) else None
    msgproc.log(f"trackuri for track_id [{track_id}] "
                f"tr_format [{tr_format}] "
                f"tr_bitrate [{tr_bitrate}] "
                f"media_url [{media_url}] "
                f"source mimetype [{mimetype}] "
                f"source suffix [{song_suffix}] "
                f"source bitRate [{bitrate}] "
                f"source bitDepth [{subsonic_util.get_song_bit_depth(song=song)}] "
                f"source samplingRate [{subsonic_util.get_song_sampling_rate(song=song)}] "
                f"duration [{duration}] "
                f"scrobble [{scrobble_msg}]")
    result: dict[str, str] = {}
    # only media_url is necessary
    # anything else would be ignored
    result["media_url"] = media_url
    return result


def _returnentries(entries, no_cache: bool = False):
    """Helper function: build plugin browse or search return value from items list"""
    return {
        "entries": json.dumps(entries),
        "nocache": "1" if no_cache else "0",
        "offset": "0",
        "total": str(len(entries if entries else []))}


def _station_to_entry(
        objid,
        station: InternetRadioStation) -> dict[str, Any] | None:
    stream_url: str | None = station.getStreamUrl()
    if stream_url is None or len(stream_url) == 0:
        return None
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.INTERNET_RADIO.element_name,
        station.getId())
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = {}
    entry['id'] = id
    entry['pid'] = station.getId()
    upnp_util.set_class('object.item.audioItem.audioBroadcast', entry)
    entry['uri'] = stream_url
    upnp_util.set_track_title(station.getName(), entry)
    entry['tp'] = 'it'
    upnp_util.set_artist("Internet Radio", entry)
    guess_mimetype_tuple = mimetypes.guess_type(stream_url)
    mimetype: str | None = guess_mimetype_tuple[0] if guess_mimetype_tuple else None
    msgproc.log(f"_station_to_entry guessed mimetype [{mimetype}] for stream_url [{stream_url}]")
    upnp_util.set_mimetype(mimetype if mimetype else "audio/mpeg", entry)
    return entry


def _song_data_to_entry(objid, entry_id: str, song: Song) -> dict:
    verbose: bool = config.get_verbose_logging()
    if verbose:
        msgproc.log(f"entering _song_data_to_entry for song id [{song.getId()}] ...")
    entry: dict[str, Any] = {}
    entry['id'] = entry_id
    entry['pid'] = song.getId()
    upnp_util.set_class_music_track(entry)
    entry['uri'] = entry_creator.build_intermediate_url(track_id=song.getId(), suffix=song.getSuffix())
    title: str | None = song.getTitle()
    upnp_util.set_track_title(title, entry)
    entry['tp'] = 'it'
    entry['discnumber'] = song.getDiscNumber()
    upnp_util.set_track_number(song.getTrack(), entry)
    upnp_util.set_artist(
        artist=subsonic_util.get_song_display_artist(song=song),
        target=entry)
    entry['upnp:album'] = song.getAlbum()
    upnp_util.set_mimetype(song.getContentType(), entry)
    entry['upnp:genre'] = song.getGenre()
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=song.getCoverArt()),
        target=entry)
    if (duration := song.getDuration()) is not None:
        entry["duration"] = str(duration)
    entry_creator.set_song_quality_flags(song=song, entry=entry)
    if verbose:
        msgproc.log(f"_song_data_to_entry song id [{song.getId()}] -> [{entry}]")
    return entry


def present_album_version(
        objid,
        item_identifier: ItemIdentifier,
        album_id: str,
        album_version_path: str | None,
        entries: list[dict[str, Any]],
        album_and_tracks: subsonic_util.GetAlbumTracksResult | None = None) -> list[dict[str, Any]]:
    def msgproc_log(msg: str):
        msgproc.log(f"present_album_version {msg}")
    get_album_tracks_result: subsonic_util.GetAlbumTracksResult = album_and_tracks if album_and_tracks else subsonic_util.get_album_tracks(album_id)
    album: Album | None = get_album_tracks_result.album
    album_tracks: AlbumTracks | None = get_album_tracks_result.tracks
    if album is None or album_tracks is None:
        return entries
    discnumber_list: list[int] = subsonic_util.get_album_disc_numbers(album)
    disc_count: int = len(discnumber_list) if discnumber_list else 1
    is_multi_disc: bool = disc_count > 1
    disc_title_dict: dict[int, str] = subsonic_util.get_disc_titles_from_album_as_dict(album)
    has_disc_titles: bool = is_multi_disc and len(disc_title_dict) > 0
    max_tracks: int = config.get_config_param_as_int(constants.ConfigParam.MAX_TRACKS_FOR_NO_DISC_SPLIT)
    too_many_songs: bool = album.getSongCount() > max_tracks
    show_as_multidisc = (is_multi_disc) and (has_disc_titles or too_many_songs)
    ignore_multidisc: bool = item_identifier.get(ItemIdentifierKey.ALBUM_IGNORE_DISCNUMBERS, "0") == "1"
    if show_as_multidisc and not ignore_multidisc:
        # we should present discs here, passing for now.
        # we will need avp_enc possibly
        avp_enc: str = item_identifier.get(ItemIdentifierKey.ALBUM_VERSION_PATH_BASE64, None)
        songs_by_disc_number: dict[int, list[Song]] = subsonic_util.get_songs_by_album_disc_numbers(album)
        dn: int
        for dn in discnumber_list:
            disc_title: str = disc_title_dict.get(dn, "")
            entry_name: str = f"Disc {dn}/{len(discnumber_list)}{': ' + disc_title if disc_title else ''}"
            # create disc entry.
            disc_identifier: ItemIdentifier = ItemIdentifier(ElementType.ALBUM_DISC.element_name, album_id)
            if avp_enc:
                disc_identifier.set(ItemIdentifierKey.ALBUM_VERSION_PATH_BASE64, avp_enc)
            disc_identifier.set(ItemIdentifierKey.ALBUM_DISC_NUMBERS, str(dn))
            disc_id: str = identifier_util.create_objid(
                objid=objid,
                id=identifier_util.create_id_from_identifier(disc_identifier))
            entry: dict[str, Any] = upmplgutils.direntry(
                disc_id,
                objid,
                title=entry_name)
            cover_art_songs: list[Song] = songs_by_disc_number.get(dn, [])
            cover_art_song: Song | None = cover_art_songs[0] if len(cover_art_songs) > 0 else None
            upnp_util.set_album_art_from_uri(
                album_art_uri=subsonic_util.get_cover_art_url_by_song(cover_art_song),
                target=entry)
            entries.append(entry)
        return entries
    album_mbid: str | None = subsonic_util.get_album_musicbrainz_id(album)
    song_list: list[Song] = album_tracks.getSongList()
    multi_codec_album: MultiCodecAlbum = album_tracks.getMultiCodecAlbum()
    current_base_path: str | None = None
    track_num: int = 0
    album_path_set: set[str] = set()
    force_cover_art_save_trackid_set: set[str] = set()
    current_song: Song
    for current_song in song_list:
        song_path: str = get_dir_from_path(current_song.getPath())
        song_path = get_album_base_path(song_path)
        # keep track of album path(s)
        if song_path not in album_path_set:
            album_path_set.add(song_path)
        if album_version_path is None or album_version_path == song_path:
            new_base_path: str = get_album_base_path(get_dir_from_path(current_song.getPath()))
            if current_base_path is None:
                track_num = 1
            elif current_base_path == new_base_path:
                track_num += 1
            # maybe incorporate this in first condition in or
            # Wait for a test case to make sure it still works...
            elif current_base_path != new_base_path:
                track_num = 1
            current_base_path = new_base_path
            options: dict[str, Any] = {}
            option_util.set_option(
                options=options,
                option_key=OptionKey.FORCE_TRACK_NUMBER,
                option_value=track_num)
            option_util.set_option(
                options=options,
                option_key=OptionKey.MULTI_CODEC_ALBUM,
                option_value=multi_codec_album)
            # try to force-save each track cover art once
            force_cover_art_save: bool = False
            song_cover_art: str | None = current_song.getCoverArt()
            if song_cover_art is not None and song_cover_art not in force_cover_art_save_trackid_set:
                force_cover_art_save = True
            entry = entry_creator.song_to_entry(
                objid=objid,
                song=current_song,
                force_cover_art_save=force_cover_art_save,
                options=options)
            if force_cover_art_save and song_cover_art is not None:
                force_cover_art_save_trackid_set.add(song_cover_art)
            entries.append(entry)
    # show paths if requested
    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ALBUM_PATHS_IN_LOG):
        curr_album_path: str
        cnt: int = 1
        for curr_album_path in album_path_set:
            msgproc_log(f"album_paths for [{album_id}] album_mbid [{album_mbid}]"
                        f"-> [{curr_album_path}] [{cnt}/{len(album_path_set)}]")
            cnt += 1
    return entries


def _load_albums_by_type(
        objid: Any,
        entries: list,
        tag_type: TagType,
        offset: int = 0,
        size: int = config.get_items_per_page(),
        fromYear: Any | None = None,
        toYear: Any | None = None,
        options: dict[str, Any] | None = None) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"_load_albums_by_type {msg}")
    # sanity check: query_type is required here
    if tag_type.query_type is None:
        msgproc_log("missing query_type")
        return []
    roundtrip_start: float = time.time()
    use_last_for_next: bool = option_util.get_option(options=options, option_key=OptionKey.USE_LAST_FOR_NEXT)
    request_size: int = size + 1 if use_last_for_next else size
    req_start: float = time.time()
    albumList: list[Album] = subsonic_util.get_albums(
        tag_type.query_type,
        size=request_size,
        offset=offset,
        fromYear=fromYear if tag_type != TagType.OLDEST_ALBUMS else toYear,
        toYear=toYear if tag_type != TagType.OLDEST_ALBUMS else fromYear)
    req_elapsed: float = time.time() - req_start
    msgproc_log(f"Requested [{request_size}] albums from offset [{offset}] -> received [{len(albumList)}] in [{req_elapsed:.3f}]")
    current_album: Album
    tag_cached: bool = False
    counter: int = offset
    to_show: list[Album] = albumList[0:min(len(albumList), size)] if len(albumList) > 0 else []
    add_next: bool = len(albumList) == request_size
    total_elapsed_list: list[float] = []
    caching_elapsed_list: list[float] = []
    out_options: dict[str, Any] = {}
    if options:
        out_options.update(options)
    for current_album in to_show:
        current_total_start: float = time.time()
        try:
            counter += 1
            if config.get_config_param_as_bool(constants.ConfigParam.PREPEND_NUMBER_IN_ALBUM_LIST):
                option_util.set_option(
                    options=out_options,
                    option_key=OptionKey.PREPEND_ENTRY_NUMBER_IN_ALBUM_TITLE,
                    option_value=counter)
            current_caching_start: float = time.time()
            if tag_type and (not tag_cached) and (offset == 0):
                cache_manager_provider.get().cache_element_value(
                    ElementType.TAG.name,
                    tag_type.tag_name,
                    current_album.getId())
                tag_cached = True
            current_caching_elapsed: float = time.time() - current_caching_start
            caching_elapsed_list.append(current_caching_elapsed)
            if config.get_config_param_as_bool(constants.ConfigParam.DISABLE_NAVIGABLE_ALBUM):
                entries.append(entry_creator.album_to_entry(
                    objid=objid,
                    album=current_album,
                    options=out_options))
            else:
                entries.append(entry_creator.album_to_navigable_entry(
                    objid=objid,
                    album=current_album,
                    options=out_options))
        except Exception as add_entry_ex:  # noqa: BLE001
            msgproc_log(f"[{tag_type.query_type}] "
                        f"cannot add album with album_id [{current_album.getId()}] "
                        f"counter [{counter}] "
                        f"due to [{type(add_entry_ex)}] [{add_entry_ex}]")
        current_total_elapsed: float = time.time() - current_total_start
        total_elapsed_list.append(current_total_elapsed)
    if add_next:
        next_start: float = time.time()
        for_next: Album = albumList[len(albumList) - 1]
        try:
            next_page: dict[str, Any] = _create_tag_next_entry(
                objid=objid,
                tag=tag_type,
                offset=offset + len(entries))
            next_cover_art: str | None = subsonic_util.build_cover_art_url(item_id=for_next.getCoverArt())
            upnp_util.set_album_art_from_uri(next_cover_art, next_page)
            subsonic_util.set_featured(obj=for_next, target=next_page)
            entries.append(next_page)
        except Exception as add_next_exc:  # noqa: BLE001
            msgproc_log(f"[{tag_type.query_type}] "
                        f"cannot add album_id [{for_next.getId()}] "
                        f"as next entry due to [{type(add_next_exc)}] [{add_next_exc}]")
        next_total_elapsed: float = time.time() - next_start
        total_elapsed_list.append(next_total_elapsed)
    roundtrip_elapsed: float = time.time() - roundtrip_start
    if len(entries) > 0:
        msgproc_log(f"roundtrip [{roundtrip_elapsed:.3f}] "
                    f"api [{req_elapsed:.3f}] "
                    f"proc total [{sum(total_elapsed_list):.3f}] (cnt [{len(total_elapsed_list)}] "
                    f"avg [{statistics.fmean(total_elapsed_list):.3f}] "
                    f"min [{min(total_elapsed_list):.3f}] "
                    f"max [{max(total_elapsed_list):.3f}]) "
                    f"proc caching (portion of proc) [{sum(caching_elapsed_list):.3f}] (cnt [{len(caching_elapsed_list)}] "
                    f"avg [{statistics.fmean(caching_elapsed_list):.3f}] "
                    f"min [{min(caching_elapsed_list):.3f}] "
                    f"max [{max(caching_elapsed_list):.3f}])")
    return entries


def _load_albums_by_artist(artist_id: str, release_types: subsonic_util.AlbumReleaseTypes | None) -> list[Album]:
    artist_response: Response[Artist] = connector_provider.get().getArtist(artist_id)
    if not artist_response.isOk():
        raise AppException(f"Cannot get albums for artist_id {artist_id}")
    album_list: list[Album] = artist_response.getObj().getAlbumList()
    msgproc.log(f"_load_albums_by_artist [{artist_id}] -> [{len(album_list)}] albums")
    if release_types is not None:
        album_list = albums_by_release_type(artist_id, album_list, release_types)
    return album_list


def _albums_by_artist_to_entries(
        objid: Any,
        artist_id: str,
        album_list: list[Album],
        offset: int,
        entries: list) -> list:
    current_album: Album
    # load existing metadata upfront
    album_metadata_list: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=[a.getId() for a in album_list])
    counter: int = offset
    for current_album in album_list if album_list else []:
        counter += 1
        options: dict[str, Any] = {}
        option_util.set_option(
            options=options,
            option_key=OptionKey.APPEND_ARTIST_IN_ALBUM_TITLE,
            option_value=False)
        option_util.set_option(
            options=options,
            option_key=OptionKey.SKIP_ARTIST_ID,
            option_value=artist_id)
        if config.get_config_param_as_bool(constants.ConfigParam.PREPEND_NUMBER_IN_ALBUM_LIST):
            option_util.set_option(
                options=options,
                option_key=OptionKey.PREPEND_ENTRY_NUMBER_IN_ALBUM_TITLE,
                option_value=counter)
        if config.get_config_param_as_bool(constants.ConfigParam.DISABLE_NAVIGABLE_ALBUM):
            entries.append(entry_creator.album_to_entry(
                objid=objid,
                album=current_album,
                options=options))
        else:
            entries.append(entry_creator.album_to_navigable_entry(
                objid=objid,
                album=current_album,
                album_metadata=album_metadata_list.get(current_album.getId()),
                options=options))
    return entries


def __load_artists_by_initial(
        objid,
        artist_initial: str,
        entries: list,
        element_type: ElementType,
        options: dict[str, Any] | None = None) -> list:
    offset: int = option_util.get_option(options=options, option_key=OptionKey.OFFSET)
    artists_response: Response[Artists] = request_cache.get_artists()
    if not artists_response.isOk():
        return entries
    artists_initial: list[ArtistsInitial] = artists_response.getObj().getArtistListInitials()
    current_artists_initial: ArtistsInitial
    broke_out: bool = False
    found_initial: bool = False
    for current_artists_initial in artists_initial:
        # more permissive: provided initial can be in the actual initial
        if current_artists_initial.getName() == artist_initial:
            if not found_initial:
                found_initial = True
            current_artist_list: list[ArtistListItem] = current_artists_initial.getArtistListItems()
            page_size: int = config.get_items_per_page()
            to_display: list[ArtistListItem] = current_artist_list[offset:offset + page_size]
            broke_out = len(current_artist_list) > offset + page_size
            artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
                subsonic_util.load_artist_display_data(
                    artist_id_list=[x.getId() for x in to_display]))
            current_artist: ArtistListItem
            for current_artist in to_display:
                entry: dict[str, Any] = entry_creator.artist_to_entry(
                    objid=objid,
                    artist=current_artist,
                    artist_display_data_dict=artist_display_data_dict)
                entries.append(entry)
        else:
            if found_initial:
                # we are at the next initial
                break
    if broke_out:
        next_identifier: ItemIdentifier = ItemIdentifier(
            element_type.element_name,
            codec.base64_encode(artist_initial))
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        entries.append(next_entry)
    return entries


def create_entries_for_genres_using_api(objid, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"create_entries_for_genres_using_api {msg}")
    genres_response: Response[Genres] = request_cache.get_genres()
    if not genres_response.isOk():
        msgproc_log("invalid response, exiting ...")
        return entries
    genre_list = genres_response.getObj().getGenres()
    msgproc_log(f"got [{len(genre_list)}] genres ...")
    genre_list.sort(key=lambda x: x.getName())
    current_genre: Genre
    for current_genre in genre_list:
        msgproc_log(f"creating entry for [{current_genre.getName()}] ...")
        entry: dict[str, Any] = entry_creator.genre_to_entry(
            objid,
            current_genre)
        entries.append(entry)
    return entries


def __load_artists(
        objid,
        entries: list,
        tag: TagType,
        options: dict[str, Any] | None = None) -> list:
    offset: int = option_util.get_option(options=options, option_key=OptionKey.OFFSET)
    all_artist: list[Artist] = request_cache.get_all_artists()
    msgproc.log(f"Sorting [{len(all_artist)}] artists ...")
    all_artist.sort(key=lambda a: a.getName())
    msgproc.log(f"Slicing at offset [{offset}] ...")
    all_artist = all_artist[offset:]
    last_artist: Artist | None = (all_artist[config.get_items_per_page()]
                                  if len(all_artist) > config.get_items_per_page()
                                  else None)
    to_display: list[Artist] = all_artist[0:min(len(all_artist), config.get_items_per_page())]
    msgproc.log(f"Displaying [{config.get_items_per_page()}] artists, "
                f"next available [{last_artist is not None}]...")
    artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
        subsonic_util.load_artist_display_data(
            artist_id_list=[x.getId() for x in to_display]))
    current_artist: Artist
    for current_artist in to_display:
        entries.append(entry_creator.artist_to_entry(
            objid=objid,
            artist=current_artist,
            options=options,
            artist_display_data_dict=artist_display_data_dict))
    # show next?
    if last_artist:
        next_entry: dict[str, Any] = _create_tag_next_entry(
            objid=objid,
            tag=tag,
            offset=offset + config.get_items_per_page())
        last_artist_album_art_uri: str | None = art_retriever.get_album_cover_art_url_by_artist_id(last_artist.getId())
        upnp_util.set_album_art_from_uri(
            album_art_uri=last_artist_album_art_uri,
            target=next_entry)
        entries.append(next_entry)
    return entries


def _create_list_of_playlist(objid, entries: list) -> list:
    response: Response[Playlists] = connector_provider.get().getPlaylists()
    if not response.isOk():
        return entries
    playlists: Playlists = response.getObj()
    playlist: Playlist
    for playlist in playlists.getPlaylists():
        entry: dict[str, Any] = entry_creator.playlist_to_entry(
            objid,
            playlist)
        entries.append(entry)
    return entries


def _create_list_of_internet_radio(objid, entries: list) -> list:
    response: Response[InternetRadioStations] = connector_provider.get().getInternetRadioStations()
    if not response.isOk():
        return entries
    stations: InternetRadioStations = response.getObj()
    station: InternetRadioStation
    for station in stations.getStations():
        entry: dict[str, Any] | None = _station_to_entry(
            objid,
            station)
        if entry is not None:
            entries.append(entry)
    return entries


def _playlist_entry_to_entry(
        objid,
        playlist_entry: PlaylistEntry) -> dict:
    entry = {}
    identifier: ItemIdentifier = ItemIdentifier(ElementType.SONG.element_name, playlist_entry.getId())
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry['id'] = id
    entry['pid'] = playlist_entry.getId()
    upnp_util.set_class_music_track(entry)
    song_uri: str = entry_creator.build_intermediate_url(track_id=playlist_entry.getId(), suffix=playlist_entry.getSuffix())
    entry['uri'] = song_uri
    title: str | None = playlist_entry.getTitle()
    entry['tt'] = title if title else ""
    entry['tp'] = 'it'
    upnp_util.set_track_number(playlist_entry.getTrack(), entry)
    upnp_util.set_artist(
        artist=subsonic_util.get_playlist_entry_display_artist(playlist_entry=playlist_entry),
        target=entry)
    entry['upnp:album'] = playlist_entry.getAlbum()
    entry['upnp:artist'] = playlist_entry.getArtist()
    upnp_util.set_mimetype(playlist_entry.getContentType(), entry)
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=playlist_entry.getCoverArt()),
        target=entry)
    entry['duration'] = str(playlist_entry.getDuration())
    # add track quality information
    entry_creator.set_song_quality_flags(song=playlist_entry, entry=entry)
    return entry


def _create_list_of_playlist_entries(objid, playlist_id: str, entries: list) -> list:
    verbose: bool = config.get_verbose_logging()
    start_time: float = time.time()
    response: Response[Playlist] = connector_provider.get().getPlaylist(playlist_id)
    get_playlist_elapsed: float = time.time() - start_time
    if not response.isOk():
        msgproc.log(f"_create_list_of_playlist_entries for playlist_id [{playlist_id}] api call failed.")
        return entries
    entry_list: list[PlaylistEntry] = response.getObj().getEntries()
    song_count: int = len(entry_list)
    msgproc.log(f"_create_list_of_playlist_entries for playlist_id [{playlist_id}] count [{song_count}] "
                f"api call took [{get_playlist_elapsed:.3f}]")
    start_time = time.time()
    playlist_entry: PlaylistEntry
    counter: int
    for counter, playlist_entry in enumerate(entry_list, start=1):
        entry_start_time: float = time.time()
        entry: dict[str, Any] = _playlist_entry_to_entry(
            objid,
            playlist_entry)
        entries.append(entry)
        entry_elapsed_time: float = time.time() - entry_start_time
        if verbose:
            msgproc.log(f"_create_list_of_playlist_entries adding song [{counter}/{song_count}] "
                        f"took [{entry_elapsed_time:.3f}]")
    create_entries_elapsed: float = time.time() - start_time
    msgproc.log(f"_create_list_of_playlist_entries add [{song_count}] entries took [{create_entries_elapsed:.3f}]")
    return entries


def _create_list_of_artist_initials(
        objid,
        entries: list) -> list:
    artists_response: Response[Artists] = request_cache.get_artists()
    if not artists_response.isOk():
        return entries
    artists_initial: list[ArtistsInitial] = artists_response.getObj().getArtistListInitials()
    current_artists_initial: ArtistsInitial
    for current_artists_initial in artists_initial:
        entry: dict[str, Any] = entry_creator.artist_initial_to_entry(
            objid=objid,
            artist_initial=current_artists_initial.getName())
        entries.append(entry)
        # populate cache of artist by initial
    return entries


def _create_tag_next_entry(
        objid,
        tag: TagType,
        offset: int) -> dict:
    identifier: ItemIdentifier = ItemIdentifier(ElementType.TAG.element_name, tag.tag_name)
    identifier.set(ItemIdentifierKey.OFFSET, offset)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    tag_entry: dict[str, Any] = upmplgutils.direntry(
        id=id,
        pid=objid,
        title="Next")
    return tag_entry


def __handler_tag_album_listype(objid, item_identifier: ItemIdentifier, tag_type: TagType, entries: list) -> list:
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    counter: int = offset
    try:
        counter += 1
        options: dict[str, Any] = {}
        if config.get_config_param_as_bool(constants.ConfigParam.PREPEND_NUMBER_IN_ALBUM_LIST):
            option_util.set_option(
                options=options,
                option_key=OptionKey.PREPEND_ENTRY_NUMBER_IN_ALBUM_TITLE,
                option_value=counter)
        option_util.set_option(
            options=options,
            option_key=OptionKey.USE_LAST_FOR_NEXT,
            option_value=True)
        entries = _load_albums_by_type(
            objid=objid,
            entries=entries,
            tag_type=tag_type,
            offset=offset,
            fromYear=datetime_util.now().year,
            toYear=0,
            options=options)
        return entries
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"Cannot handle tag [{tag_type.tag_name}] [{type(ex)}] [{ex}]")
        return []


def handler_tag_recently_added_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    music_folder_id: str | None = config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID)
    msgproc.log(f"handler_tag_recently_added_albums using music_folder_id [{music_folder_id}]")
    return __handler_tag_album_listype(objid, item_identifier, TagType.RECENTLY_ADDED_ALBUMS, entries)


def handler_tag_newest_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.NEWEST_ALBUMS, entries)


def handler_tag_alphabetical_by_name_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.ALPHABETICAL_BY_NAME_ALBUMS, entries)


def handler_tag_alphabetical_by_artist_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.ALPHABETICAL_BY_ARTIST_ALBUMS, entries)


def handler_tag_oldest_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.OLDEST_ALBUMS, entries)


def handler_tag_most_played(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.MOST_PLAYED_ALBUMS, entries)


def handler_tag_favourite_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.FAVORITE_ALBUMS, entries)


def handler_tag_highest_rated(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.HIGHEST_RATED_ALBUMS, entries)


def handler_tag_recently_played(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.RECENTLY_PLAYED_ALBUMS, entries)


def handler_tag_random(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return __handler_tag_album_listype(objid, item_identifier, TagType.RANDOM, entries)


def handler_tag_random_songs_list(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    # just show plain songs here
    max_songs: int = min(
        config.get_config_param_as_int(constants.ConfigParam.MAX_RANDOM_SONG_LIST_SIZE),
        constants.Defaults.SUBSONIC_API_MAX_RETURN_SIZE.value)
    res: Response[RandomSongs]
    try:
        res = connector_provider.get().getRandomSongs(
            size=max_songs,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        if not res or not res.isOk():
            msgproc.log("Cannot load random songs")
            return entries
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"Cannot load random songs [{type(ex)}] [{ex}]")
        return entries
    # good to go
    song_options: dict[str, Any] = {}
    song: Song
    for song in res.getObj().getSongs():
        option_util.set_option(
            options=song_options,
            option_key=OptionKey.FORCE_TRACK_NUMBER,
            option_value=len(entries) + 1)
        song_entry: dict[str, Any] = entry_creator.song_to_entry(
            objid=objid,
            song=song,
            options=song_options)
        if song_entry:
            entries.append(song_entry)
    return entries


def handler_tag_favourite_songs(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    item_identifier.set(ItemIdentifierKey.SONG_AS_NAVIGABLE_ENTRY, "0")
    return __handle_favourite_songs_paginated(
        objid=objid,
        item_identifier=item_identifier,
        entries=entries)


def handler_element_favorite_songs_as_containers(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_element_favorite_songs_as_containers {msg}")
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    msgproc_log(f"offset [{offset}]")
    res: Response[Starred]
    try:
        res = request_cache.get_starred()
        if not res or not res.isOk():
            msgproc_log("Cannot load starred")
            return entries
    except Exception as ex:  # noqa: BLE001
        msgproc_log(f"Cannot load starred songs [{type(ex)}] [{ex}]")
        return entries
    # apply offset
    favorite_song_list: list[Song] = res.getObj().getSongs()
    if len(favorite_song_list) <= offset:
        return entries
    # reduce favorite_song_list using offset
    favorite_song_list_at_offset: list[Song] = favorite_song_list[offset:]
    msgproc_log(f"[{len(favorite_song_list)}] available from offet [{offset}]")
    max_fav_songs_per_page: int = config.get_config_param_as_int(constants.ConfigParam.MAX_FAVORITE_SONGS_PER_PAGE)
    max_fav_song_containers_per_page: int = config.get_config_param_as_int(constants.ConfigParam.MAX_FAVORITE_CONTAINERS_PER_PAGE)
    container_count: int = (int(len(favorite_song_list_at_offset) / max_fav_songs_per_page) +
                            (1 if (len(favorite_song_list_at_offset) % max_fav_songs_per_page > 0) else 0))
    msgproc_log(f"[{container_count}] to show "
                f"before checking against max [{max_fav_song_containers_per_page}]")
    container_count = min(container_count, max_fav_song_containers_per_page)
    max_songs_in_displayed_containers: int = container_count * max_fav_song_containers_per_page
    msgproc_log(f"[{container_count}] to show")
    # ok, let's show them!
    for i in range(container_count):
        item_offset: int = offset + (i * max_fav_songs_per_page)
        msgproc_log(f"showing container [{i + 1}] -> "
                    f"offset [{item_offset}]")
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.FAVORITE_SONGS_CONTAINER.element_name,
            ElementType.FAVORITE_SONGS_CONTAINER.element_name)
        identifier.set(ItemIdentifierKey.OFFSET, offset + (i * max_fav_songs_per_page))
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(identifier))
        entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"Favorite songs [{item_offset + 1} to "
                  f"{item_offset + min(len(favorite_song_list[item_offset:]), max_fav_songs_per_page)}]")
        select_song: Song = favorite_song_list[item_offset]
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=select_song.getCoverArt()),
            target=entry)
        entries.append(entry)
    # next?
    if len(favorite_song_list_at_offset) > max_songs_in_displayed_containers:
        msgproc_log("adding next ...")
        next_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.FAVORITE_SONGS_AS_CONTAINERS.element_name,
            ElementType.FAVORITE_SONGS_AS_CONTAINERS.element_name)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + max_songs_in_displayed_containers)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            id=next_id,
            pid=objid,
            title="Next")
        next_song: Song = favorite_song_list_at_offset[max_songs_in_displayed_containers]
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=next_song.getCoverArt()),
            target=next_entry)
        entries.append(next_entry)
    return entries


def handler_element_favorite_songs_container(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    max_fav_songs_per_page: int = config.get_config_param_as_int(constants.ConfigParam.MAX_FAVORITE_SONGS_PER_PAGE)
    msgproc.log(f"handler_element_favorite_songs_container offset [{offset}] max per page [{max_fav_songs_per_page}]")
    res: Response[Starred]
    try:
        res = request_cache.get_starred()
        if not res or not res.isOk():
            msgproc.log("Cannot load starred")
            return entries
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"Cannot load starred songs [{type(ex)}] [{ex}]")
        return entries
    song_list: list[Song] = res.getObj().getSongs()
    if len(song_list) <= offset:
        msgproc.log(f"handler_element_favorite_songs_container we only have [{len(song_list)}] songs")
        return entries
    # slice!
    to_display: list[Song] = song_list[offset:offset + (min(len(song_list[offset:]), max_fav_songs_per_page))]
    song: Song
    for song in to_display:
        song_entry: dict[str, Any] = __create_favorite_song_entry(
            objid=objid,
            song=song,
            track_number=len(entries) + 1)
        if song_entry:
            entries.append(song_entry)
    return entries


def __get_timestamp(song: Song) -> float:
    ts: str | None = song.getPlayed() if song else None
    if ts is not None and len(ts) > 0:
        dt_obj: datetime.datetime = datetime.datetime.fromisoformat(ts)
        return dt_obj.timestamp()
    return float(0)


def handler_tag_recently_played_songs(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    verbose: bool = config.get_verbose_logging()
    song_list: list[Song] = []
    song_limit: int = config.get_config_param_as_int(constants.ConfigParam.RECENTLY_PLAYED_SONGS_MAX_SONGS)
    offset: int = 0
    loaded_album_count: int = 0
    max_albums: int = config.get_config_param_as_int(constants.ConfigParam.RECENTLY_PLAYED_SONGS_MAX_ALBUMS)
    # number of albums from getAlbumList in recent mode to extract
    # should not be worth to go beyond max_albums
    num_album: int = max_albums
    finished: bool = False
    # songs that we are not sure we can add to the list yet
    backlog: list[Song] = []
    while not finished:
        response: Response[AlbumList] = connector_provider.get().getAlbumList(
            ltype=ListType.RECENT,
            offset=offset,
            size=num_album,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        if not response or not response.isOk():
            msgproc.log(f"Cannot load recently played albums at offset [{offset}]")
            return entries
        album_list_obj: AlbumList = response.getObj()
        album_list: list[Album] = album_list_obj.getAlbums()
        loaded_album_count += len(album_list)
        if verbose:
            msgproc.log(f"loaded_album_count [{loaded_album_count}]")
            msgproc.log(f"handler_tag_recently_played_songs loaded [{len(album_list) if album_list else 0}] "
                        f"from offset [{offset}]")
        # examine each album
        curr_album: Album
        for curr_album in album_list:
            # we must load the album because we want "played" data for each song
            load_start: float = time.time()
            loaded = subsonic_util.try_get_album(album_id=curr_album.getId())
            if not loaded:
                msgproc.log(f"Cannot load album [{curr_album.getId()}]")
                continue
            msgproc.log(f"handler_tag_recently_played_songs loaded album [{curr_album.getId()}] "
                        f"[{subsonic_util.get_album_name(curr_album)}] "
                        f"by [{curr_album.getArtist()}] "
                        f"in [{time.time() - load_start:.3f}]")
            #  extract only played songs
            played_songs: list[Song] = list(filter(lambda x: __get_timestamp(song=x), loaded.getSongs()))
            if len(played_songs) == 0:
                # skip? stop?
                continue
            if verbose:
                msgproc.log(f"album [{curr_album.getId()}] [{subsonic_util.get_album_name(curr_album)}] "
                            f"has [{len(played_songs)}] played songs")
            # sort played songs by played time descending
            played_songs.sort(key=lambda x: __get_timestamp(song=x), reverse=True)
            # most recently played from this album?
            most_recently_played_for_album: Song = played_songs[0]
            most_recently_played_for_album_time: float = __get_timestamp(most_recently_played_for_album)
            # extract from backlog the songs played before this
            curr_backlog: Song
            rmv_backlog: int = 0
            for curr_backlog in backlog:
                curr_backlog_time: float = __get_timestamp(curr_backlog)
                if verbose:
                    msgproc.log(f"curr_backlog_time [{curr_backlog_time}] "
                                f"most_recently_played_for_album_time [{most_recently_played_for_album_time}] "
                                f"backlog is after [{curr_backlog_time >= most_recently_played_for_album_time}]")
                if curr_backlog_time >= most_recently_played_for_album_time:
                    if verbose:
                        msgproc.log(f"Adding [{curr_backlog.getId()}] [{curr_backlog.getTitle()}] from backlog")
                    # msgproc.log(f"Adding [{curr_backlog.getId()}] [{curr_backlog.getTitle()}] to song_list")
                    song_list.append(curr_backlog)
                    rmv_backlog += 1
                    if len(song_list) >= song_limit:
                        # good to go
                        msgproc.log(f"handler_tag_recently_played_songs reached limit of [{song_limit}] songs")
                        finished = True
                        break
                else:
                    if verbose:
                        msgproc.log(f"Not adding [{curr_backlog.getId()}] [{curr_backlog.getTitle()}] from backlog")
                    break
            # remove from backlog
            if verbose:
                msgproc.log(f"removing [{rmv_backlog}] songs from backlog")
            backlog = backlog[rmv_backlog:]
            # the collected songs are ready for the backlog, so we add them to the backlog song list
            # those additional songs might be used in the final part if processing the backlog is allowed
            if verbose:
                msgproc.log(f"Adding [{len(played_songs)}] from [{curr_album.getId()}] to backlog")
            backlog.extend(played_songs)
            backlog.sort(key=lambda x: __get_timestamp(song=x), reverse=True)
            if verbose:
                msgproc.log(f"Backlog length is [{len(backlog)}]")
            if finished:
                break
        if loaded_album_count >= max_albums:
            # we are finished (#1)
            msgproc.log(f"handler_tag_recently_played_songs reached limit of [{max_albums}] albums")
            finished = True
            break
        if (not album_list or len(album_list) < num_album):
            # we are finished (#2)
            msgproc.log("handler_tag_recently_played_songs no more recently played albums available")
            finished = True
            break
        offset += num_album
    # process backlog allowed?
    if config.get_config_param_as_bool(constants.ConfigParam.RECENTLY_PLAYED_SONGS_BACKLOG_PROC_AFTER_LAST_ALBUM):
        while len(song_list) < song_limit and len(backlog) > 0:
            curr_from_backlog: Song = backlog[0]
            song_list.append(curr_from_backlog)
            backlog = backlog[1:]
    # cycle on song_list and create entries
    curr_song: Song
    for curr_song in song_list:
        entries.append(entry_creator.song_to_entry(
            objid=objid,
            song=curr_song))
    return entries


def handler_tag_favourite_songs_list(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    # just show plain songs here, unless they are too many
    res: Response[Starred]
    try:
        res = request_cache.get_starred()
        if not res or not res.isOk():
            msgproc.log("Cannot load starred")
            return entries
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"Cannot load starred songs [{type(ex)}] [{ex}]")
        return entries
    favorite_song_list: list[Song] = res.getObj().getSongs()
    max_fav_songs_per_page: int = config.get_config_param_as_int(constants.ConfigParam.MAX_FAVORITE_SONGS_PER_PAGE)
    if len(favorite_song_list) > max_fav_songs_per_page:
        msgproc.log(f"handler_tag_favourite_songs_list too many favorite songs [{len(favorite_song_list)}] "
                    f"for a single page, max is [{max_fav_songs_per_page}]")
        container_count: int = (int(len(favorite_song_list) / max_fav_songs_per_page) +
                                (1 if (len(favorite_song_list) % max_fav_songs_per_page > 0) else 0))
        msgproc.log(f"handler_tag_favourite_songs_list we will have to use [{container_count}] containers")
        # we should show favorite song containers
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.FAVORITE_SONGS_AS_CONTAINERS.element_name,
            ElementType.FAVORITE_SONGS_AS_CONTAINERS.element_name)
        return handler_element_favorite_songs_as_containers(
            objid=objid,
            item_identifier=identifier,
            entries=entries)
    # good to go with favorites shown directly
    song: Song
    for song in favorite_song_list:
        song_entry: dict[str, Any] = __create_favorite_song_entry(
            objid=objid,
            song=song,
            track_number=len(entries) + 1)
        if song_entry:
            entries.append(song_entry)
    return entries


def __create_favorite_song_entry(
        objid,
        song: Song,
        track_number: int | None = None) -> dict[str, Any]:
    song_options: dict[str, Any] = {}
    if track_number:
        option_util.set_option(
            options=song_options,
            option_key=OptionKey.FORCE_TRACK_NUMBER,
            option_value=track_number)
    song_entry: dict[str, Any] = entry_creator.song_to_entry(
        objid=objid,
        song=song,
        options=song_options)
    return song_entry


def handler_tag_duplicate_albums_by_title(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    item_identifier.set(ItemIdentifierKey.INCLUDE_ALBUM_VERSION, "0")
    return handle_tag_duplicate_albums(objid, item_identifier, entries)


def handler_tag_duplicate_albums_by_title_version(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    item_identifier.set(ItemIdentifierKey.INCLUDE_ALBUM_VERSION, "1")
    return handle_tag_duplicate_albums(objid, item_identifier, entries)


def handle_tag_duplicate_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    items_per_page: int = config.get_config_param_as_int(constants.ConfigParam.ITEMS_PER_PAGE)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    limit: int = int(item_identifier.get(ItemIdentifierKey.LIMIT, items_per_page))
    include_version: bool = item_identifier.get(ItemIdentifierKey.INCLUDE_ALBUM_VERSION, "0") == "1"
    msgproc.log(f"handler_tag_duplicate_albums_by_title offset [{offset}] limit [{limit}] include_version [{include_version}]")
    duplicate_albums: list[DuplicateAlbumInfo] = persistence.get_duplicate_albums(
        offset=offset,
        limit=limit + 1,
        use_version=include_version)
    msgproc.log(f"handler_tag_duplicate_albums_by_title offset [{offset}] limit [{limit}] include_version [{include_version}] -> "
                f"got [{len(duplicate_albums)}] duplicate albums")
    next: DuplicateAlbumInfo | None = duplicate_albums[limit] if len(duplicate_albums) > limit else None
    to_display: list[DuplicateAlbumInfo] = duplicate_albums[0:min(len(duplicate_albums), limit)]
    curr: DuplicateAlbumInfo
    for curr in to_display:
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.DUPLICATE_ALBUM.element_name,
            curr.album_name)
        identifier.set(ItemIdentifierKey.ALBUM_ARTIST, curr.album_artist)
        if include_version:
            identifier.set(ItemIdentifierKey.ALBUM_VERSION, curr.album_version)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(identifier))
        title: str = f"{curr.album_artist} - {curr.album_name}"
        if include_version and curr.album_version:
            title = f"{title} [{curr.album_version}]"
        entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"{title} [{curr.occurrence_count}]")
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=curr.album_cover_art),
            target=entry)
        entries.append(entry)
    if next:
        # add next button
        next_tag: TagType = (TagType.DUPLICATE_ALBUMS_BY_TITLE_VERSION if include_version else TagType.DUPLICATE_ALBUMS_BY_TITLE)
        next_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.TAG.element_name,
            next_tag.tag_name)
        if include_version:
            next_identifier.set(ItemIdentifierKey.ALBUM_VERSION, next.album_version)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_identifier.set(ItemIdentifierKey.LIMIT, config.get_items_per_page())
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            id=next_id,
            pid=objid,
            title="Next")
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=next.album_cover_art),
            target=next_entry)
        entries.append(next_entry)
    return entries


def handler_element_duplicate_album(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    album_name: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    album_artist: str = item_identifier.get(ItemIdentifierKey.ALBUM_ARTIST)
    album_version: str = item_identifier.get(ItemIdentifierKey.ALBUM_VERSION, None)
    msgproc.log(f"handler_element_duplicate_album name [{album_name}] artist [{album_artist}] version [{album_version}]")
    occ_list: list[DuplicateAlbumOccurrence] = persistence.get_duplicate_album_occurrences(
        album_artist=album_artist,
        album_name=album_name,
        album_version=album_version)
    msgproc.log(f"handler_element_duplicate_album name [{album_name}] artist [{album_artist}] version [{album_version}] ->"
                f"got [{len(occ_list)}] albums")
    # Show occurrences
    md_dict: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=[x.album_id for x in occ_list])
    msgproc.log(f"handler_element_duplicate_album metadata list size [{len(md_dict)}]")
    curr: DuplicateAlbumOccurrence
    for curr in occ_list:
        # add entry for the occurrence
        album_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM.element_name,
            curr.album_id)
        album_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(album_identifier))
        entry_title: str = curr.album_name
        # version
        if curr.album_version:
            entry_title = f"{entry_title} [{curr.album_version}]"
        # do we have a release date? If so, we can add it to the title
        ard_year: int | None = curr.album_release_date_year
        if ard_year is not None:
            rd: str = f"{int(ard_year):04d}"
            if curr.album_release_date_month is not None:
                rd += f"-{int(curr.album_release_date_month):02d}"
                if curr.album_release_date_day is not None:
                    rd += f"-{int(curr.album_release_date_day):02d}"
            entry_title = f"{entry_title} [{rd}]"
        # show quality badge if available
        if curr.quality_badge is not None:
            entry_title = f"{entry_title} [{curr.quality_badge}]"
        album_entry: dict[str, Any] = upmplgutils.direntry(
            id=album_id,
            pid=objid,
            title=entry_title)
        # upnp_util.set_artist(artist=curr.album_display_artist, target=album_entry)
        upnp_util.set_class_album(target=album_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=curr.album_cover_art),
            target=album_entry)
        subsonic_util.set_album_metadata(
            album_metadata=md_dict.get(curr.album_id),
            target=album_entry)
        entries.append(album_entry)
    return entries


def handler_tag_album_browser(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    verbose: bool = config.get_verbose_logging()
    enabled_album_property_key_list: list[AlbumPropertyKey] = get_filtered_enabled_album_property_key_list()
    # hide those that should be initially not visible
    enabled_album_property_key_list = [x for x in enabled_album_property_key_list if not x.hidden_initially]
    msgproc.log(f"handler_tag_album_browser enabled_album_property_key_list [{len(enabled_album_property_key_list)}]")
    # use jackpot query! Only ask for the keys that are actually going to be used.
    occ_list: list[AlbumPropertyKeyOccurrence] = persistence.get_album_property_key_occurence_list(
        condition_list=[],
        property_key_list=[x.property_key for x in enabled_album_property_key_list])
    curr_occ: AlbumPropertyKeyOccurrence
    if verbose:
        for curr_occ in occ_list:
            msgproc.log(f"Occ [{curr_occ.property_key}] [{curr_occ.property_value_count}] [{curr_occ.is_missing_for_some}] [{curr_occ.representative_album_id}]")
    occ_dict: dict[str, AlbumPropertyKeyOccurrence] = {occ.property_key: occ for occ in occ_list}
    album_id_list: list[str] = [occ.representative_album_id for occ in occ_list]
    album_dict: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=album_id_list)
    curr_key: AlbumPropertyKey
    for curr_key in enabled_album_property_key_list:
        # match occurrence or continue
        occurrence: AlbumPropertyKeyOccurrence | None = occ_dict.get(curr_key.property_key)
        if occurrence is None:
            continue
        # hide if count is one and the are not any album without the property
        if occurrence.property_value_count == 1 and not occurrence.is_missing_for_some:
            continue
        # create entry for property key
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM_BROWSE_FILTER_KEY.element_name,
            curr_key.property_key)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(identifier))
        # value count for the specified key
        to_add: int = (1 if occurrence.is_missing_for_some and not curr_key.hide_none else 0)
        count: int = occurrence.property_value_count + to_add
        entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"{curr_key.display_value} [{count}]")
        # representative album
        occ_album: AlbumMetadata | None = album_dict.get(occurrence.representative_album_id)
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.DESCRIPTION,
            metadata_value=f"Add a filter for [{curr_key.display_value}], then select a value on next screen",
            target=entry)
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ALBUM,
            metadata_value=occ_album.album_name if occ_album else None,
            target=entry)
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ARTIST,
            metadata_value=occ_album.album_display_artist if occ_album else None,
            target=entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=occ_album.album_cover_art if occ_album else None),
            target=entry)
        entries.append(entry)
    return entries


def extract_selection_list(current_selection_list_str: str) -> list[list[str | None]]:
    current_selection_list: list[list[str | None]] = []
    if current_selection_list_str:
        # decode it
        lst: list[list[str | None]] = json.loads(codec.base64_decode(current_selection_list_str))
        # add to main list
        current_selection_list.extend(lst)
    return current_selection_list


def convert_selection_list(selection_list: list[list[str | None]]) -> list[AlbumPropertyKeyValue]:
    verbose: bool = config.get_verbose_logging()
    condition_list: list[AlbumPropertyKeyValue] = []
    for counter, curr_selection in enumerate(selection_list if selection_list else []):
        if len(curr_selection if curr_selection else []) != 2:
            raise AppException("convert_selection_list every list must contain two items")
        # key cannot be empty
        if not curr_selection[0]:
            msgproc.log(f"convert_selection_list key at position [{counter}] is empty")
            continue
        condition: AlbumPropertyKeyValue = AlbumPropertyKeyValue(
            key=curr_selection[0],
            value=curr_selection[1])
        if verbose:
            msgproc.log(f"handler_album_browse_filter_key appending condition [{curr_selection[0]}]:[{curr_selection[1]}]")
        condition_list.append(condition)
    return condition_list


def handler_album_browse_filter_key(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_album_browse_filter_key {msg}")
    verbose: bool = config.get_verbose_logging()
    album_property_key: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    album_property_key_matched: AlbumPropertyKey | None = get_album_property_key(property_key=album_property_key)
    if album_property_key_matched is None:
        msgproc_log(f"handler_album_browse_filter_key no match for [{album_property_key}]")
        return []
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    current_selection_list_str: str = item_identifier.get(ItemIdentifierKey.ALBUM_BROWSE_SELECTION_LIST, codec.base64_encode(json.dumps([])))
    selection_list: list[list[str | None]] = extract_selection_list(current_selection_list_str=current_selection_list_str)
    encoded_selection_list: str = codec.base64_encode(json.dumps(selection_list))
    condition_list: list[AlbumPropertyKeyValue] = convert_selection_list(selection_list=selection_list)
    occ_list: list[AlbumPropertyValueOccurrence] = persistence.get_album_property_value_occurence_list(condition_list=condition_list, property_key=album_property_key)
    # early exit if nothing is available
    if not occ_list:
        # nothing to show
        return entries
    # remove any AlbumPropertyValueOccurrence that already appears in condition_list
    occ_list = list(filter(
        lambda x: not condition_list_contains_positive(
            condition_list=condition_list,
            album_property_key=album_property_key,
            album_property_value=x.property_value),
        occ_list))
    # num_occ: int = len(occ_list)
    # keep track of the album id to load
    album_id_set: set[str] = set()
    # keep track of entries by value
    entry_list_dict_by_album_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    # apply sorting
    occ_list = album_property_key_matched.sort_key_values(occ_list)
    # none is needed in the first page (offset == 0) and if any element has "missing" set to True
    none_entry_needed: bool = offset == 0 and occ_list[0].is_missing_for_some
    values_to_show: list[AlbumPropertyValueOccurrence | None] = ([None, *occ_list] if none_entry_needed else list(occ_list))
    # at offset
    at_offset: list[AlbumPropertyValueOccurrence | None] = values_to_show[offset:] if len(values_to_show) > offset else []
    curr_value: AlbumPropertyValueOccurrence | None
    for curr_value in at_offset[:album_property_key_matched.max_items]:
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM_BROWSE_FILTER_VALUE.element_name,
            encode_value_holder(value=curr_value.property_value if curr_value is not None else None))
        identifier.set(ItemIdentifierKey.ALBUM_BROWSE_FILTER_KEY, album_property_key)
        identifier.set(ItemIdentifierKey.ALBUM_BROWSE_SELECTION_LIST, encoded_selection_list)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(identifier))
        # value_matching_album_count: int = value_frequencies[curr_value] if curr_value in value_frequencies else 0
        match_count: int
        representative_album_id: str | None = None
        if curr_value:
            # regular
            match_count = curr_value.album_count
            representative_album_id = curr_value.representative_album_id
            if verbose:
                msgproc_log(f"handler_album_browse_filter_key [{curr_value.property_value}] -> repr [{representative_album_id}]")
        else:
            # none
            if album_property_key_matched.hide_none:
                # this one is configured to *not* show the None entry
                continue
            none_condition_list: list[AlbumPropertyKeyValue] = condition_list + [AlbumPropertyKeyValue(key=album_property_key, value=None)]
            match_count = persistence.get_album_property_matching_count(condition_list=none_condition_list)
            representative_album_id = persistence.get_one_random_album_property_matching(condition_list=none_condition_list)
            if verbose:
                msgproc_log(f"handler_album_browse_filter_key [None] -> repr [{representative_album_id}]")
        title: str = f"{album_property_key_matched.format_key_value(curr_value.property_value) if curr_value else '[None]'} [{match_count}]"
        entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"{title}")
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.DESCRIPTION,
            metadata_value=(f"Select [{curr_value.property_value if curr_value else 'None'}] "
                            f"as a value for [{album_property_key_matched.display_value}]"),
            target=entry)
        if representative_album_id:
            # add album_id to load of albums to load
            album_id_set.add(representative_album_id)
            # associate that album_id with the entry
            entry_list_dict_by_album_id[representative_album_id].append(entry)
        entries.append(entry)
    next_value: AlbumPropertyValueOccurrence | None = (at_offset[album_property_key_matched.max_items]
                                                       if len(at_offset) > album_property_key_matched.max_items
                                                       else None)
    if next_value is not None:
        # add next button
        next_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM_BROWSE_FILTER_KEY.element_name,
            album_property_key)
        next_identifier.set(ItemIdentifierKey.ALBUM_BROWSE_SELECTION_LIST, current_selection_list_str)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + album_property_key_matched.max_items)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            id=next_id,
            pid=objid,
            title="Next")
        entries.append(next_entry)
        entry_list_dict_by_album_id[next_value.representative_album_id].append(next_entry)
        album_id_set.add(next_value.representative_album_id)
    # load album id list
    msgproc_log(f"Loading [{len(album_id_set)}] albums ...")
    album_dict: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=list(album_id_set))
    # cycle through entries
    entry_album_id: str
    entry_value_list: list[dict[str, Any]]
    # set cover art to entries
    for entry_album_id, entry_value_list in entry_list_dict_by_album_id.items():
        # do we have a cover?
        entry_value: dict[str, Any]
        for entry_value in entry_value_list:
            # set cover art if available
            entry_album: AlbumMetadata | None = album_dict.get(entry_album_id)
            upnp_util.set_upmpd_meta(
                metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ALBUM,
                metadata_value=entry_album.album_name if entry_album else None,
                target=entry_value)
            upnp_util.set_upmpd_meta(
                metadata_name=upmpdmeta.UpMpdMeta.FEATURED_ARTIST,
                metadata_value=entry_album.album_display_artist if entry_album else None,
                target=entry_value)
            upnp_util.set_album_art_from_uri(
                album_art_uri=subsonic_util.build_cover_art_url(item_id=entry_album.album_cover_art) if entry_album else None,
                target=entry_value)
    return entries


def handler_album_browse_filter_value(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_album_browse_filter_value {msg}")
    verbose: bool = config.get_verbose_logging()
    encoded_filter_value: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    filter_value: str | None = decode_value_holder(encoded_filter_value)
    filter_key: str = item_identifier.get(ItemIdentifierKey.ALBUM_BROWSE_FILTER_KEY)
    if verbose:
        msgproc_log(f"filter_key [{filter_key}] "
                    f"filter_value [{encoded_filter_value}] -> [{filter_value}]")
    current_selection_list_str: str = item_identifier.get(ItemIdentifierKey.ALBUM_BROWSE_SELECTION_LIST, codec.base64_encode(json.dumps([])))
    selection_list: list[list[str | None]] = extract_selection_list(current_selection_list_str=current_selection_list_str)
    # add new selection
    selection_list.append([filter_key, filter_value])
    # rebuild filters
    condition_list: list[AlbumPropertyKeyValue] = convert_selection_list(selection_list=selection_list)
    # build encoded selection list to use for entries
    encoded_selection_list: str = codec.base64_encode(json.dumps(selection_list))
    msgproc_log(f"filter list [{selection_list}] encodes to [{encoded_selection_list}]")
    # how many matching albums?
    matching_album_count: int = persistence.get_album_property_matching_count(condition_list=condition_list)
    enabled_key_list: list[AlbumPropertyKey] = get_filtered_enabled_album_property_key_list(condition_list)
    # use jackpot query again, restricted to the keys we are going to use
    occ_list: list[AlbumPropertyKeyOccurrence] = (persistence.get_album_property_key_occurence_list(
        condition_list=condition_list,
        property_key_list=[x.property_key for x in enabled_key_list])
        if matching_album_count > 1
        else [])
    if verbose:
        curr_occ: AlbumPropertyKeyOccurrence
        for curr_occ in occ_list:
            msgproc_log("curr_occ [{curr_occ.property_key}] "
                        f"[{curr_occ.property_value_count}] "
                        f"[{curr_occ.is_missing_for_some}] "
                        f"[{curr_occ.representative_album_id}]")
    occ_dict: dict[str, AlbumPropertyKeyOccurrence] = {occ.property_key: occ for occ in occ_list}
    occ_album_id_list: list[str] = [occ.representative_album_id for occ in occ_list]
    album_dict: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=occ_album_id_list)
    curr_key: AlbumPropertyKey
    if verbose:
        msgproc_log(f"enabled_key_list = [{[x.property_key for x in enabled_key_list]}]")
    for curr_key in enabled_key_list:
        # match occurrence or continue
        occurrence: AlbumPropertyKeyOccurrence | None = occ_dict.get(curr_key.property_key)
        if occurrence is None:
            msgproc_log(f"continuing for [{curr_key.property_key}] (no occurrence)")
            continue
        if verbose:
            msgproc_log(f"processing [{curr_key.property_key}] "
                        f"cnt: [{occurrence.property_value_count}] "
                        f"missing [{occurrence.is_missing_for_some}]")
        # we have the occurrence. Calculate if we need to show it or not
        # if there is already a "None" in filters for curr_key, we do not need to show the key
        if condition_list_contains_negative(condition_list=condition_list, album_property_key=curr_key.property_key):
            msgproc_log(f"continuing for [{curr_key.property_key}] (contains_negative)")
            continue
        pos_filter_count: int = condition_list_positive_count(
                condition_list=condition_list,
                album_property_key=curr_key.property_key)
        msgproc_log(f"[{curr_key.property_key}] -> pos_filter_count [{pos_filter_count}]")
        # if missing is false and we would only have 1 value or we have the same number of positives, we do not need to show the key
        #if not occurrence.is_missing_for_some and (pos_filter_count == 1 or (occurrence.property_value_count == pos_filter_count)):
        if not occurrence.is_missing_for_some and (occurrence.property_value_count == pos_filter_count):
            msgproc_log(f"continuing for [{curr_key.property_key}] "
                        f"(pos_filter_count [{pos_filter_count}]) [{occurrence.property_value_count}]")
            continue
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM_BROWSE_FILTER_KEY.element_name,
            occurrence.property_key)
        identifier.set(ItemIdentifierKey.ALBUM_BROWSE_SELECTION_LIST, encoded_selection_list)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(identifier))
        # size by key?
        property_size_to_display: int = occurrence.property_value_count - pos_filter_count
        # none?
        size_to_add: int = (1 if occurrence.is_missing_for_some and not curr_key.hide_none else 0)
        property_size_to_display += size_to_add
        entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"{curr_key.display_value} [{property_size_to_display}]")
        upnp_util.set_upmpd_meta(
            metadata_name=upmpdmeta.UpMpdMeta.DESCRIPTION,
            metadata_value=f"Add a filter for [{curr_key.display_value}], then select a value on next screen",
            target=entry)
        entry_album_metadata: AlbumMetadata | None = album_dict.get(occurrence.representative_album_id)
        subsonic_util.set_featured(obj=entry_album_metadata, target=entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=entry_album_metadata.album_cover_art if entry_album_metadata else None),
            target=entry)
        entries.append(entry)
    # Add matching albums entry if matching_album_count is > 0
    # things can have changes since when a parent node was created, so we want to verify again
    if matching_album_count > 0:
        msgproc_log(f"Creating matching albums entry with value [{current_selection_list_str}] for [{matching_album_count}] matches")
        matching_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM_BROWSE_MATCHING_ALBUMS.element_name,
            encoded_selection_list)
        matching_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(matching_identifier))
        matching_album_random_id: str | None = persistence.get_one_random_album_property_matching(condition_list=condition_list)
        random_album: AlbumMetadata | None = persistence.get_album_metadata(album_id=matching_album_random_id) if matching_album_random_id else None
        matching_entry: dict[str, Any] = upmplgutils.direntry(
            id=matching_id,
            pid=objid,
            title=f"Matching albums [{matching_album_count}]")
        entries.append(matching_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=random_album.album_cover_art if random_album else None),
            target=matching_entry)
    return entries



def __sort_matching_album_list(album_metadata_list: list[AlbumMetadata]):
    # 1. Sort by the least important (DESC)
    album_metadata_list.sort(key=lambda x: x.album_release_date_str, reverse=True)
    # 2. Sort by the second priority (DESC)
    album_metadata_list.sort(key=lambda x: x.album_original_release_date_str, reverse=True)
    # 3. Sort by the highest priority (ASC)
    album_metadata_list.sort(key=lambda x: x.album_display_artist)


def handler_element_matching_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_element_matching_albums {msg}")
    verbose: bool = config.get_verbose_logging()
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    current_selection_list_str: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    if verbose:
        msgproc_log(f"current_selection_list_str [{current_selection_list_str}]")
    current_selection_list: list[list[str | None]] = []
    if current_selection_list_str:
        # decode
        lst: list[list[str | None]] = json.loads(codec.base64_decode(current_selection_list_str))
        current_selection_list.extend(lst)
    if verbose:
        msgproc_log(f"current_selection_list [{current_selection_list}] "
                    f"offset [{offset}]")
    condition_list: list[AlbumPropertyKeyValue] = []
    curr_selection: list[str | None]
    for counter, curr_selection in enumerate(current_selection_list if current_selection_list else []):
        # key cannot be empty
        if not curr_selection[0]:
            msgproc_log(f"key at position [{counter}] is empty")
            continue
        condition: AlbumPropertyKeyValue = AlbumPropertyKeyValue(
            key=curr_selection[0],
            value=curr_selection[1])
        condition_list.append(condition)
    matching_albums: list[str] = persistence.get_album_property_matching(condition_list=condition_list)
    matching_album_count: int = len(matching_albums)
    msgproc_log(f"matching_album_count [{matching_album_count}]")
    # load albums
    album_metadata_dict: dict[str, AlbumMetadata] = (persistence.get_album_metadata_dict(album_id_list=matching_albums)
                                                     if matching_album_count > 0
                                                     else {})
    msgproc_log(f"loaded {len(album_metadata_dict)} albums")
    # create a list from dict
    loaded_albums: list[AlbumMetadata] = list(album_metadata_dict.values())
    msgproc_log(f"created list of [{len(loaded_albums)}] albums")
    # apply sorting.
    # sorted_albums: list[AlbumMetadata] = loaded_albums
    __sort_matching_album_list(loaded_albums)
    num_albums_to_display: int = config.get_config_param_as_int(constants.ConfigParam.ITEMS_PER_PAGE)
    # get slice?
    to_show: list[AlbumMetadata] | None = None
    if len(loaded_albums) > offset:
        end_offset: int = min(len(loaded_albums), offset + num_albums_to_display + 1)
        to_show = loaded_albums[offset:end_offset]
        msgproc_log(f"to_show [{len(to_show)}] albums")
    else:
        msgproc_log("nothing to show")
        to_show = []
    to_display: list[AlbumMetadata] = (to_show if len(to_show) <= num_albums_to_display
                                       else to_show[0:config.get_config_param_as_int(constants.ConfigParam.ITEMS_PER_PAGE)])
    navigable: bool = not config.get_config_param_as_bool(constants.ConfigParam.DISABLE_NAVIGABLE_ALBUM)
    append_title: bool = config.get_config_param_as_bool(
                            constants.ConfigParam.ALLOW_APPEND_ARTIST_IN_ALBUM_VIEW
                            if not navigable
                            else constants.ConfigParam.ALLOW_APPEND_ARTIST_IN_ALBUM_CONTAINER)
    append_year: bool = config.get_config_param_as_bool(
                            constants.ConfigParam.APPEND_YEAR_TO_ALBUM_VIEW
                            if not navigable
                            else constants.ConfigParam.APPEND_YEAR_TO_ALBUM_CONTAINER)
    append_badge: bool = config.get_config_param_as_bool(
                            constants.ConfigParam.ALLOW_QUALITY_BADGE_IN_ALBUM_VIEW
                            if not navigable
                            else constants.ConfigParam.ALLOW_QUALITY_BADGE_IN_ALBUM_CONTAINER)
    append_version: bool = config.get_config_param_as_bool(
                            constants.ConfigParam.ALLOW_ALBUM_VERSION_IN_ALBUM_VIEW
                            if not navigable
                            else constants.ConfigParam.ALLOW_ALBUM_VERSION_IN_ALBUM_CONTAINER)
    curr: AlbumMetadata
    for curr in to_display:
        album_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.NAVIGABLE_ALBUM.element_name if navigable else ElementType.ALBUM.element_name,
            curr.album_id)
        album_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(album_identifier))
        entry_title: str = curr.album_name if curr.album_name else ""
        # badge
        if append_badge:
            # append the badge
            entry_title = subsonic_util.append_album_badge_to_album_title(
                current_albumtitle=entry_title,
                album_quality_badge=curr.quality_badge,
                album_entry_type=constants.AlbumEntryType.ALBUM_CONTAINER if navigable else constants.AlbumEntryType.ALBUM_VIEW,
                is_search_result=False)
        # version
        if append_version:
            entry_title = subsonic_util.append_album_version_to_album_title(
                current_album_name=entry_title,
                clean_album_name=curr.album_name if curr.album_name else "",
                album_version=curr.album_version,
                album_entry_type=constants.AlbumEntryType.ALBUM_CONTAINER if navigable else constants.AlbumEntryType.ALBUM_VIEW,
                is_search_result=False)
        # year
        if curr.album_year and append_year:
            entry_title = f"{entry_title} [{curr.album_year}]"
        if append_title:
            entry_title = f"{entry_title} - {curr.album_display_artist}"
        album_entry: dict[str, Any] = upmplgutils.direntry(
            id=album_id,
            pid=objid,
            title=entry_title)
        upnp_util.set_artist(artist=curr.album_display_artist, target=album_entry)
        if not navigable:
            upnp_util.set_class_album(target=album_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=curr.album_cover_art),
            target=album_entry)
        subsonic_util.set_album_metadata(
            album_metadata=curr,
            target=album_entry)
        entries.append(album_entry)
    # next if needed?
    if len(to_show) == num_albums_to_display + 1:
        next_album: AlbumMetadata = to_show[len(to_show) - 1]
        next_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM_BROWSE_MATCHING_ALBUMS.element_name,
            current_selection_list_str)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + num_albums_to_display)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            id=next_id,
            pid=objid,
            title="Next")
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=next_album.album_cover_art),
            target=next_entry)
        entries.append(next_entry)
    return entries


def handler_element_next_random_songs(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return _get_random_songs(objid, item_identifier, entries)


def handler_element_song_entry_song(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    msgproc.log("handler_element_song_entry_song start")
    song_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_element_song_entry_song start song_id {song_id}")
    song: Song = connector_provider.get().getSong(song_id).getObj()
    if song:
        entries.append(entry_creator.song_to_entry(
            objid=objid,
            song=song))
    return entries


def handler_radio(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    msgproc.log("handler_radio start")
    iid: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_radio iid {iid}")
    res: Response[SimilarSongs] = connector_provider.get().getSimilarSongs(iid)
    if not res.isOk():
        raise AppException(f"Cannot get similar songs for iid {iid}")
    song: Song
    for song in res.getObj().getSongs():
        entries.append(_song_to_song_entry(
            objid=objid,
            song=song,
            song_navigable=True))
    return entries


def handler_radio_song_list(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    msgproc.log("handler_radio_song_list start")
    iid: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_radio_song_list iid {iid}")
    res: Response[SimilarSongs] = connector_provider.get().getSimilarSongs(iid)
    if not res.isOk():
        raise AppException(f"Cannot get similar songs for iid {iid}")
    song: Song
    cnt: int
    options: dict[str, Any] = {}
    for cnt, song in enumerate(res.getObj().getSongs(), start=1):
        option_util.set_option(
            options=options,
            option_key=OptionKey.FORCE_TRACK_NUMBER,
            option_value=cnt)
        song_entry: dict[str, Any] = entry_creator.song_to_entry(
            objid=objid,
            song=song,
            options=options)
        entries.append(song_entry)
    return entries


def handler_element_artist_top_songs_navigable(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return _handler_element_artist_top_songs_common(
        objid=objid,
        item_identifier=item_identifier,
        list_mode=False,
        entries=entries)


def handler_element_artist_top_songs_song_list(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return _handler_element_artist_top_songs_common(
        objid=objid,
        item_identifier=item_identifier,
        list_mode=True,
        entries=entries)


def _handler_element_artist_top_songs_common(
        objid,
        item_identifier: ItemIdentifier,
        list_mode: bool,
        entries: list) -> list:
    msgproc.log("_handler_element_artist_top_songs_common start")
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"_handler_element_artist_top_songs_common artist_id {artist_id}")
    res: Response[Artist] = connector_provider.get().getArtist(artist_id)
    if not res.isOk():
        raise AppException(f"Cannot find artist by artist_id {artist_id}")
    artist: Artist = res.getObj()
    top_song_res: Response[TopSongs] = connector_provider.get().getTopSongs(artist.getName())
    if not top_song_res.isOk():
        raise AppException(f"Cannot get top songs for artist {artist.getName()}")
    song: Song
    cnt: int
    options: dict[str, Any] = {}
    for cnt, song in enumerate(top_song_res.getObj().getSongs(), start=1):
        if list_mode:
            option_util.set_option(
                options=options,
                option_key=OptionKey.FORCE_TRACK_NUMBER,
                option_value=cnt)
            song_entry: dict[str, Any] = entry_creator.song_to_entry(
                objid=objid,
                song=song,
                options=options)
            entries.append(song_entry)
        else:
            entries.append(_song_to_song_entry(
                objid=objid,
                song=song,
                song_navigable=True))
    return entries


def _song_to_song_entry(objid, song: Song, song_navigable: bool) -> dict[str, Any]:
    name: str = song.getTitle()
    song_artist: str | None = song.getArtist()
    if song_artist:
        name = f"{name} [{song_artist}]"
    song_year: int | None = song.getYear()
    if song_year:
        name = f"{name} [{song_year!s}]"
    song_album: str = song.getAlbum()
    if song_album:
        name = f"{name} [{song_album}]"
    song_cover_art: str | None = song.getCoverArt()
    select_element: ElementType = (
        ElementType.SONG_ENTRY_NAVIGABLE if song_navigable else
        ElementType.SONG_ENTRY_THE_SONG)
    identifier: ItemIdentifier = ItemIdentifier(
        select_element.element_name,
        song.getId())
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = upmplgutils.direntry(id, objid, name)
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=song_cover_art),
        target=entry)
    entry['upnp:album'] = song.getAlbum()
    upnp_util.set_artist(
        artist=subsonic_util.get_song_display_artist(song=song),
        target=entry)
    upnp_util.set_track_number(track_number=song.getTrack(), target=entry)
    subsonic_util.set_song_metadata(
        song=song,
        target=entry)
    return entry


def handler_element_song_entry(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_element_song_entry {msg}")
    msgproc_log("start")
    song_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc_log(f"start song_id {song_id}")
    song: Song = connector_provider.get().getSong(song_id).getObj()
    song_identifier: ItemIdentifier = ItemIdentifier(ElementType.SONG_ENTRY_THE_SONG.element_name, song_id)
    song_entry_id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(song_identifier))
    song_entry = upmplgutils.direntry(song_entry_id, objid, "Song")
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=song.getCoverArt()),
        target=song_entry)
    entries.append(song_entry)
    msgproc_log(f"start song_id {song_id} go on with album")
    album: Album | None = subsonic_util.try_get_album(album_id=song.getAlbumId(), propagate_fail=True)
    if album is None:
        msgproc_log(f"cannot find album [{song.getAlbumId()}]")
        return entries
    options: dict[str, Any] = {}
    entries.append(entry_creator.album_to_entry(
        objid=objid,
        album=album,
        options=options))
    artist_id: str | None = song.getArtistId() if song.getArtistId() else album.getArtistId()
    if artist_id is None:
        msgproc_log(f"artist_id not found for "
                    f"song_id {song.getId()} album_id {song.getAlbumId()} "
                    f"artist {song.getArtist()}")
        return entries
    else:
        msgproc_log(f"searching artist for song_id {song.getId()} "
                    f"artist {song.getArtist()} artist_id {artist_id}")
        artist_response: Response[Artist] = connector_provider.get().getArtist(artist_id)
        artist: Artist | None = artist_response.getObj() if artist_response.isOk() else None
        if artist is None:
            msgproc_log(f"could not find artist for "
                        f"song_id {song.getId()} artist {song.getArtist()} "
                        f"artist_id {artist_id}")
        if artist:
            entries.append(entry_creator.artist_to_entry(
                objid=objid,
                artist=artist))
    return entries


def __handle_favourite_songs_paginated(
        objid,
        item_identifier: ItemIdentifier,
        entries: list) -> list:
    song_as_navigable_entry: bool = item_identifier.get(ItemIdentifierKey.SONG_AS_NAVIGABLE_ENTRY, "1") == "1"
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    response: Response[Starred] = request_cache.get_starred()
    if not response.isOk():
        raise AppException("Cannot retrieve starred items")
    song_list: list[Song] = response.getObj().getSongs()
    need_next: bool = (song_list is not None) and len(song_list) > (offset + config.get_items_per_page())
    song_slice: list[Song] = song_list[offset:min(len(song_list), offset + config.get_items_per_page())]
    next_song: Song | None = song_list[offset + config.get_items_per_page()] if need_next else None
    for current_song in song_slice if song_slice and len(song_slice) > 0 else []:
        entry: dict[str, Any] = _song_to_song_entry(
            objid=objid,
            song=current_song,
            song_navigable=song_as_navigable_entry)
        entries.append(entry)
    if next_song is not None:
        next_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.TAG.element_name,
            TagType.FAVORITE_SONGS.tag_name)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(next_song.getCoverArt()),
            target=next_entry)
        entries.append(next_entry)
    return entries


def _get_random_songs(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    song_navigable: bool = item_identifier.get(ItemIdentifierKey.SONG_AS_NAVIGABLE_ENTRY, "1") == "1"
    req_song_count: int = config.get_items_per_page() + 1
    response: Response[RandomSongs] = connector_provider.get().getRandomSongs(
        size=req_song_count,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    if not response.isOk():
        raise AppException("Cannot get random songs")
    song_list: list[Song] = response.getObj().getSongs()
    next_song: Song | None = song_list[len(song_list) - 1] if len(song_list) == req_song_count else None
    to_display: list[Song] = song_list[0:config.get_items_per_page()] if next_song else song_list
    song: Song
    for song in to_display:
        song_entry = _song_to_song_entry(
            objid=objid,
            song=song,
            song_navigable=song_navigable)
        entries.append(song_entry)
    if next_song is not None:
        # no offset, so we always add next
        next_identifier: ItemIdentifier = ItemIdentifier(ElementType.NEXT_RANDOM_SONGS.element_name, "some_random_song")
        next_identifier.set(ItemIdentifierKey.SONG_AS_NAVIGABLE_ENTRY, song_navigable)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            id=next_id,
            pid=objid,
            title="Next")
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=next_song.getCoverArt()),
            target=next_entry)
        entries.append(next_entry)
    return entries


def handler_tag_genres(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    use_db: bool = (config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ARTISTS)
                    and config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ALBUMS)
                    and config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_SONGS))
    if use_db:
        # use ElementType.ALBUM_BROWSE_FILTER_KEY
        ii: ItemIdentifier = ItemIdentifier(
            ElementType.ALBUM_BROWSE_FILTER_KEY.element_name,
            AlbumPropertyKey.GENRE.property_key)
        return handler_album_browse_filter_key(objid=objid, item_identifier=ii, entries=entries)
    else:
        return create_entries_for_genres_using_api(objid, entries)


def _genre_add_artists_node(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    genre: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"_genre_add_artists_node genre {genre}")
    identifier: ItemIdentifier = ItemIdentifier(ElementType.GENRE_ARTIST_LIST.element_name, genre)
    identifier.set(ItemIdentifierKey.GENRE_NAME, genre)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    name: str = "Artists"  # TODO parametrize maybe?
    artists_entry: dict[str, Any] = upmplgutils.direntry(id, objid, name)
    cover_art: str | None = subsonic_util.get_random_art_by_genre(genre)
    if cover_art:
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=cover_art),
            target=artists_entry)
    entries.append(artists_entry)
    return entries


def _genre_add_albums_node(
        objid,
        item_identifier: ItemIdentifier,
        offset: int,
        entries: list) -> list:
    genre: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"_genre_add_albums_node genre {genre}")
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.GENRE_ALBUM_LIST.element_name,
        genre)
    # identifier.set(ItemIdentifierKey.GENRE_NAME, genre)
    identifier.set(ItemIdentifierKey.OFFSET, offset)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    name: str = "Albums" if offset == 0 else "Next"  # TODO parametrize maybe?
    albums_entry = upmplgutils.direntry(id, objid, name)
    if offset == 0:
        art_id: str | None = subsonic_util.get_random_art_by_genre(genre)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=art_id),
            target=albums_entry)
    entries.append(albums_entry)
    return entries


# to be dismissed?
def handler_element_genre(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    # add nodes for albums by genre
    genre: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_element_genre [{genre}]")
    entries = _genre_add_artists_node(objid, item_identifier, entries)
    entries = _genre_add_albums_node(
        objid=objid,
        item_identifier=item_identifier,
        offset=0,
        entries=entries)
    return entries


def handler_element_genre_artists(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    genre: str = item_identifier.get(ItemIdentifierKey.GENRE_NAME)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    msgproc.log(f"handler_element_genre_artists for [{genre}] offset [{offset}] ...")
    # get all albums by genre and collect a set of artists
    display_size: int = config.get_config_param_as_int(constants.ConfigParam.MAX_ARTISTS_PER_PAGE)
    artist_id_list: list[ArtistIdNameCoverArt] = subsonic_util.load_artists_by_genre(
        genre=genre,
        artist_offset=offset,
        max_artists=display_size + 1)
    msgproc.log(f"handler_element_genre_artists got {len(artist_id_list)} from offset [{offset}] "
                f"display_size [{display_size}] ...")
    list_len: int = len(artist_id_list) if artist_id_list else 0
    to_display: list[ArtistIdNameCoverArt] = artist_id_list[0:min(list_len, display_size)] if list_len > 0 else []
    next_artist: ArtistIdNameCoverArt | None = artist_id_list[display_size] if list_len == display_size + 1 else None
    msgproc.log(f"handler_element_genre_artists for [{genre}] initial offset [{offset}] "
                f"to_display [{len(to_display)}] "
                f"next [{'yes' if next_artist is not None else 'no'}] ...")
    # present the list of artists
    item_count: int = 0
    current: ArtistIdNameCoverArt
    artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
        subsonic_util.load_artist_display_data(
            artist_id_list=[x.artist_id for x in to_display]))
    for current in to_display:
        # load artist if it has an id
        if current.artist_id:
            artist_entry: dict[str, Any] = entry_creator.genre_artist_to_entry(
                objid=objid,
                genre=genre,
                artist_id=current.artist_id,
                artist_name=current.artist_name if current.artist_name else "",
                album_cover_art=current.cover_art,
                artist_display_data_dict=artist_display_data_dict)
            entries.append(artist_entry)
            # was cover art set?
            entry_art_uri: str | None = upnp_util.get_album_art_uri(entry=artist_entry)
            if entry_art_uri is None:
                # fallback to album art
                msgproc.log(f"handler_element_genre_artists cover for [{current.artist_name}] was not set, "
                            f"falling back to album cover art [{current.cover_art}]")
                upnp_util.set_album_art_from_uri(
                    album_art_uri=subsonic_util.build_cover_art_url(item_id=current.cover_art),
                    target=artist_entry)
            item_count += 1
        else:
            msgproc.log(f"Skipping [{current.artist_name}] as there is no id")
    if len(artist_id_list) == config.get_config_param_as_int(constants.ConfigParam.MAX_ARTISTS_PER_PAGE) + 1:
        # we need the next button
        msgproc.log(f"handler_element_genre_artists genre [{genre}] initial offset [{offset}]: next is needed")
    if next_artist is not None:
        next_offset: int = offset + config.get_config_param_as_int(constants.ConfigParam.MAX_ARTISTS_PER_PAGE)
        msgproc.log(f"handler_element_genre_artists for [{genre}] next offset is [{next_offset}] "
                    f"starting from [{next_artist.artist_id}] [{next_artist.artist_name}] ...")
        # add the next button
        next_identifier: ItemIdentifier = ItemIdentifier(ElementType.GENRE_ARTIST_LIST.element_name, genre)
        next_identifier.set(ItemIdentifierKey.OFFSET, next_offset)
        next_identifier.set(ItemIdentifierKey.GENRE_NAME, genre)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        # use next_artist for cover art
        next_cover_art_uri: str | None = art_retriever.get_album_cover_art_url_by_artist_id(artist_id=next_artist.artist_id)
        upnp_util.set_album_art_from_uri(album_art_uri=next_cover_art_uri, target=next_entry)
        entries.append(next_entry)
    return entries


def handler_element_genre_artist_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    genre_name: str = item_identifier.get(ItemIdentifierKey.GENRE_NAME)
    artist_res: Response[Artist] = connector_provider.get().getArtist(artist_id)
    if not artist_res.isOk():
        raise AppException(f"Cannot get artist for id {artist_id}")
    artist: Artist = artist_res.getObj()
    album_list: list[Album] = subsonic_util.get_album_list_by_artist_genre(artist, genre_name)
    need_next: bool = (album_list is not None) and len(album_list) > (offset + config.get_items_per_page())
    album_slice: list[Album] = album_list[offset:min(len(album_list), offset + config.get_items_per_page())]
    current_album: Album
    counter: int = offset
    for current_album in album_slice if album_slice and len(album_slice) > 0 else []:
        counter += 1
        options: dict[str, Any] = {}
        if config.get_config_param_as_bool(constants.ConfigParam.PREPEND_NUMBER_IN_ALBUM_LIST):
            option_util.set_option(
                options=options,
                option_key=OptionKey.PREPEND_ENTRY_NUMBER_IN_ALBUM_TITLE,
                option_value=counter)
        option_util.set_option(
            options=options,
            option_key=OptionKey.APPEND_ARTIST_IN_ALBUM_TITLE,
            option_value=False)
        entry: dict[str, Any] = entry_creator.album_to_entry(
            objid=objid,
            album=current_album,
            options=options)
        entries.append(entry)
    if need_next:
        next_identifier: ItemIdentifier = ItemIdentifier(ElementType.GENRE_ARTIST_ALBUMS.element_name, artist_id)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_identifier.set(ItemIdentifierKey.GENRE_NAME, genre_name)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        entries.append(next_entry)
    return entries


def handler_element_genre_album_list(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    msgproc.log("handler_element_genre_album_list")
    genre: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    msgproc.log(f"handler_element_genre_album_list genre {genre} offset {offset}")
    album_list_response: Response[AlbumList] = connector_provider.get().getAlbumList(
        ltype=ListType.BY_GENRE,
        genre=genre,
        offset=offset,
        size=config.get_items_per_page() + 1,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    if not album_list_response.isOk():
        return entries
    album_list: list[Album] = album_list_response.getObj().getAlbums()
    msgproc.log(f"got {len(album_list)} albums for genre {genre} from offset {offset}")
    counter: int = offset
    current_album: Album
    to_show: list[Album] = (album_list[0:min(len(album_list), config.get_items_per_page())]
                            if len(album_list) > 0 else [])
    for current_album in to_show:
        counter += 1
        options: dict[str, Any] = {}
        if config.get_config_param_as_bool(constants.ConfigParam.PREPEND_NUMBER_IN_ALBUM_LIST):
            option_util.set_option(
                options=options,
                option_key=OptionKey.PREPEND_ENTRY_NUMBER_IN_ALBUM_TITLE,
                option_value=counter)
        if config.get_config_param_as_bool(constants.ConfigParam.DISABLE_NAVIGABLE_ALBUM):
            entries.append(entry_creator.album_to_entry(
                objid=objid,
                album=current_album,
                options=options))
        else:
            entries.append(entry_creator.album_to_navigable_entry(
                objid=objid,
                album=current_album,
                options=options))
    if len(album_list) == (config.get_items_per_page() + 1):
        # create next button
        next_album: Album = album_list[config.get_items_per_page()]
        next_identifier: ItemIdentifier = ItemIdentifier(ElementType.GENRE_ALBUM_LIST.element_name, genre)
        # next_identifier.set(ItemIdentifierKey.GENRE_NAME, genre)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_id: str = identifier_util.create_objid(
            objid,
            identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=next_album.getCoverArt()),
            target=next_entry)
        entries.append(next_entry)
    return entries


def handle_tag_all_artists_unsorted_by_role(
        objid,
        item_identifier: ItemIdentifier,
        tag_type: TagType,
        entries: list,
        role_filter: Callable[[Artist], bool] | None = None) -> list:
    verbose: bool = config.get_verbose_logging()
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    initial_offset: int = offset
    req_count: int = config.get_config_param_as_int(constants.ConfigParam.ITEMS_PER_PAGE)
    selection: list[Artist] = []
    exit_loop: bool = False
    # search_size: int = (req_count + 1) * 2
    search_size: int = 100
    while not exit_loop:
        msgproc.log(f"Searching [{search_size}] artists from offset [{offset}] ...")
        search_result: SearchResult = connector_provider.get().search(
            query="",
            artistCount=search_size,
            artistOffset=offset,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        artist_list: list[Artist] = search_result.getArtists()
        msgproc.log(f"Search for [{search_size}] artists returned [{len(artist_list)}] artists.")
        for current_artist in artist_list:
            increment_offset: bool = True
            if not role_filter or role_filter(current_artist):
                selection.append(current_artist)
                if len(selection) == (req_count + 1):
                    # enough filtered artists have been collected collected
                    exit_loop = True
                    # this artist is for the "next" entry, so we don't increment the offset
                    # because next page must start from this artist
                    increment_offset = False
                    break
            if increment_offset:
                offset += 1
        if not exit_loop and (len(artist_list) < (search_size)):
            # no data
            msgproc.log(f"Retrieved less than [{search_size}] artists, finished.")
            exit_loop = True
    next_artist: Artist | None = selection[len(selection) - 1] if (len(selection) == (req_count + 1)) else None
    to_display: list[Artist] = selection if not next_artist else selection[0:len(selection) - 1]
    msgproc.log(f"Showing [{len(to_display)}] "
                f"artists from initial offset [{initial_offset}] "
                f"to offset [{offset}] "
                f"next available [{next_artist is not None}]")
    current: Artist
    artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
        subsonic_util.load_artist_display_data(
            artist_id_list=[x.getId() for x in to_display]))
    for current in to_display:
        if verbose:
            msgproc.log(f"handle_tag_all_artists_unsorted_by_role showing [{current.getName()}] ...")
        entries.append(entry_creator.artist_to_entry(
            objid=objid,
            artist=current,
            artist_display_data_dict=artist_display_data_dict))
    if next_artist:
        if verbose:
            msgproc.log("handle_tag_all_artists_unsorted_by_role creating entry for "
                        f"next page using artist_id [{next_artist.getId()}] ...")
        next_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.TAG.element_name,
            tag_type.tag_name)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        # image
        next_album_art_uri: str | None = art_retriever.get_album_cover_art_uri_by_artist(artist=next_artist)
        upnp_util.set_album_art_from_uri(
            album_art_uri=next_album_art_uri,
            target=next_entry)
        entries.append(next_entry)
        if verbose:
            msgproc.log("handle_tag_all_artists_unsorted_by_role added entry for next page"
                        f" using artist_id [{next_artist.getId()}]")
    if verbose:
        msgproc.log("handle_tag_all_artists_unsorted_by_role finished creating entries.")
    return entries


def handler_tag_all_album_artists_unsorted(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return handle_tag_all_artists_unsorted_by_role(
        objid=objid,
        item_identifier=item_identifier,
        tag_type=TagType.ALL_ALBUM_ARTISTS_UNSORTED,
        role_filter=lambda a: constants.RoleName.ALBUM_ARTIST.value in subsonic_util.get_artist_roles(a),
        entries=entries)


def handler_tag_all_composers_unsorted(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return handle_tag_all_artists_unsorted_by_role(
        objid=objid,
        item_identifier=item_identifier,
        tag_type=TagType.ALL_COMPOSERS_UNSORTED,
        role_filter=lambda a: constants.RoleName.COMPOSER.value in subsonic_util.get_artist_roles(a),
        entries=entries)


def handler_tag_all_conductors_unsorted(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return handle_tag_all_artists_unsorted_by_role(
        objid=objid,
        item_identifier=item_identifier,
        tag_type=TagType.ALL_CONDUCTORS_UNSORTED,
        role_filter=lambda a: constants.RoleName.CONDUCTOR.value in subsonic_util.get_artist_roles(a),
        entries=entries)


def handler_tag_all_artists_unsorted(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return handle_tag_all_artists_unsorted_by_role(
        objid=objid,
        item_identifier=item_identifier,
        tag_type=TagType.ALL_ARTISTS_UNSORTED,
        entries=entries)


def handler_tag_artist_roles(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_tag_artist_roles {msg}")
    verbose: bool = config.get_verbose_logging()
    roles: list[persistence.ArtistRoleEntry] = persistence.get_artist_roles()
    role_entry: persistence.ArtistRoleEntry
    random_artist_id_set: set[str] = set()
    entries_by_random_artist_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for role_entry in roles if roles else []:
        if role_entry.random_artist_id is not None:
            random_artist_id_set.add(role_entry.random_artist_id)
        if verbose:
            msgproc_log(f"should add [{role_entry.artist_role}] "
                        f"artist [{role_entry.random_artist_id}] [{role_entry.random_artist_name}] "
                        f"cover_art [{role_entry.random_artist_cover_art}]")
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ARTIST_ROLE.element_name,
            role_entry.artist_role)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(identifier))
        entry: dict[str, Any] = upmplgutils.direntry(id=id, pid=objid, title=get_artist_role_display_value(role_entry.artist_role))
        artist_cover_art: str | None = role_entry.random_artist_cover_art
        if role_entry.random_artist_id is not None:
            # keep track of artist id for each entry
            entries_by_random_artist_id[role_entry.random_artist_id].append(entry)
        if artist_cover_art is None:
            if verbose:
                msgproc_log(f"querying db for a cover art "
                            f"for role [{role_entry.artist_role}] using random "
                            f"artist [{role_entry.random_artist_id}] [{role_entry.random_artist_name}]")
            artist_cover_art = art_retriever.get_album_cover_art_by_artist_id(
                artist_id=role_entry.random_artist_id,
                skip_artist_metadata_cache=True)
        if artist_cover_art:
            upnp_util.set_album_art_from_uri(
                album_art_uri=subsonic_util.build_cover_art_url(item_id=artist_cover_art),
                target=entry)
        entries.append(entry)
    # get all artist metadata by random_artist_id_set
    if verbose:
        msgproc_log(f"Loading artist metadata for artist_id_list [{random_artist_id_set}] ...")
    artist_md_dict: dict[str, ArtistMetadata] = persistence.get_artist_metadata_dict(artist_id_list=list(random_artist_id_set))
    if verbose:
        msgproc_log(f"Loaded [{len(artist_md_dict)}] artist metadata for artist_id_list [{random_artist_id_set}].")
    for k, entry_list in entries_by_random_artist_id.items():
        if verbose:
            msgproc_log(f"apply featured for artist_id [{k}] ([{len(entry_list)}] occurrences) ...")
        for entry in entry_list:
            artist_md: ArtistMetadata | None = artist_md_dict.get(k)
            subsonic_util.set_featured(obj=artist_md, target=entry)
    return entries


def handler_tag_all_artists(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    # all album artists, paginated -> no skip art
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    options: dict[str, Any] = {}
    option_util.set_option(
        options=options,
        option_key=OptionKey.SKIP_ART,
        option_value=False)
    option_util.set_option(
        options=options,
        option_key=OptionKey.OFFSET,
        option_value=offset)
    return __load_artists(
        objid=objid,
        tag=TagType.ALL_ARTISTS,
        entries=entries,
        options=options)


def handler_tag_favourite_artists(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    response: Response[Starred] = connector_provider.get().getStarred()
    artist_list: list[Artist] = response.getObj().getArtists()
    need_next: bool = (artist_list is not None) and len(artist_list) > (offset + config.get_items_per_page())
    artist_slice: list[Artist] = artist_list[offset:min(len(artist_list), offset + config.get_items_per_page())]
    current_artist: Artist
    for current_artist in artist_slice if artist_slice and len(artist_slice) > 0 else []:
        entry: dict[str, Any] = entry_creator.artist_to_entry(
            objid=objid,
            artist=current_artist)
        entries.append(entry)
    if need_next:
        next_artist: Artist = artist_list[offset + config.get_items_per_page()]
        next_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.TAG.element_name,
            TagType.FAVORITE_ARTISTS.tag_name)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        # image
        next_album_art_uri: str | None = art_retriever.get_album_cover_art_uri_by_artist(artist=next_artist)
        upnp_util.set_album_art_from_uri(
            album_art_uri=next_album_art_uri,
            target=next_entry)
        entries.append(next_entry)
    return entries


def handler_tag_all_artists_indexed(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return _create_list_of_artist_initials(objid, entries)


def handler_tag_playlists(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return _create_list_of_playlist(objid, entries)


def handler_tag_internet_radios(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    return _create_list_of_internet_radio(objid, entries)


def handler_element_playlist(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    playlist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    return _create_list_of_playlist_entries(objid, playlist_id, entries)


def handler_element_artists_by_initial(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    encoded_artist_initial: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    artist_initial: str = codec.base64_decode(encoded_artist_initial)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    # load album artists only flag from identifier and put in options
    options: dict[str, Any] = {}
    option_util.set_option(
        options=options,
        option_key=OptionKey.OFFSET,
        option_value=offset)
    entries = __load_artists_by_initial(
        objid=objid,
        artist_initial=artist_initial,
        element_type=ElementType.ARTIST_BY_INITIAL,
        entries=entries,
        options=options)
    return entries


def handler_element_artist_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    verbose: bool = config.get_verbose_logging()
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    release_types: str = item_identifier.get(ItemIdentifierKey.ALBUM_RELEASE_TYPE, "")
    msgproc.log(f"handler_element_artist_albums artist_id {artist_id} "
                f"release_types [{release_types}] "
                f"items per page [{config.get_items_per_page()}] "
                f"offset [{offset}]")
    album_list: list[Album]
    try:
        album_list = _load_albums_by_artist(
            artist_id,
            subsonic_util.AlbumReleaseTypes([release_types]) if release_types else None)
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"Cannot get albums for artistId {artist_id} [{type(ex)}] [{ex}]")
        album_list = []
    if verbose:
        msgproc.log(f"handler_element_artist_albums artist_id {artist_id} found {len(album_list)} albums")
    # sort albums by date ...
    subsonic_util.sort_albums_by_date(album_list)
    # next_needed: bool = len(album_list) > (config.get_items_per_page() + offset)
    # slice at offset
    at_offset: list[Album] = (album_list[offset:min(len(album_list), offset + config.get_items_per_page() + 1)]
                              if len(album_list) > offset else [])
    msgproc.log(f"handler_element_artist_albums at_offset length [{len(at_offset)}]")
    # to show?
    to_show: list[Album] = at_offset[0:min(config.get_items_per_page(), len(at_offset))]
    next_album: Album | None = at_offset[config.get_items_per_page()] if len(at_offset) > config.get_items_per_page() else None
    msgproc.log(f"handler_element_artist_albums artist_id {artist_id} "
                f"next_needed {next_album is not None} num_albums_to_show {len(to_show)}")
    # if len(to_show) == 0:
    #     # nothing to show
    #     return []
    entries = _albums_by_artist_to_entries(
        objid=objid,
        artist_id=artist_id,
        album_list=to_show,
        offset=offset,
        entries=entries)
    if verbose:
        msgproc.log(f"Found {len(entries)} albums for artist_id {artist_id}")
    if next_album is not None:
        next_identifier: ItemIdentifier = ItemIdentifier(ElementType.ARTIST_ALBUMS.element_name, artist_id)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_id: str = identifier_util.create_objid(
            objid,
            identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        # next_album: Album = album_list[offset + num_albums_to_show]
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=next_album.getCoverArt()),
            target=next_entry)
        entries.append(next_entry)
    return entries


def handler_artist_appearances(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    verbose: bool = config.get_verbose_logging()
    # show artist appearances
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    if verbose:
        msgproc.log(f"handler_artist_appearances artist_id {artist_id} "
                    f"offset {offset}")
    # load artist
    artist: Artist | None = subsonic_util.try_get_artist(artist_id=artist_id)
    album_list: list[Album] = subsonic_util.get_artist_albums_as_appears_on(
        artist_id=artist_id,
        album_list=artist.getAlbumList(),
        opposite=False) if artist else []
    # sort albums by date ...
    subsonic_util.sort_albums_by_date(album_list)
    # slice at offset
    album_list = album_list[offset:min(offset + config.get_items_per_page() + 1, len(album_list))]
    next_album: Album | None = album_list[config.get_items_per_page()] if len(album_list) > config.get_items_per_page() else None
    to_show: list[Album] = album_list[0: min(config.get_items_per_page(), len(album_list))]
    if verbose:
        msgproc.log(f"handler_artist_appearances artist_id {artist_id} "
                    f"next_needed {next_album is not None} "
                    f"num_albums_to_show {len(to_show)}")
    entries = _albums_by_artist_to_entries(
        objid=objid,
        artist_id=artist_id,
        album_list=to_show,
        offset=offset,
        entries=entries)
    if verbose:
        msgproc.log(f"Found {len(entries)} albums for artist_id {artist_id}")
    if next_album:
        next_identifier: ItemIdentifier = ItemIdentifier(ElementType.ARTIST_APPEARANCES.element_name, artist_id)
        next_identifier.set(ItemIdentifierKey.OFFSET, offset + config.get_items_per_page())
        next_id: str = identifier_util.create_objid(
            objid,
            identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=next_album.getCoverArt()),
            target=next_entry)
        entries.append(next_entry)
    return entries


def handler_element_artist_role(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_element_artist_role {msg}")
    verbose: bool = config.get_verbose_logging()
    artist_role: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    roles_initials: list[persistence.ArtistRoleInitialEntry] = persistence.get_artist_role_initials(artist_role=artist_role)
    role_initial_entry: persistence.ArtistRoleInitialEntry
    for role_initial_entry in roles_initials if roles_initials else []:
        if verbose:
            msgproc_log(f"for [{artist_role}] "
                        f"should add [{role_initial_entry.artist_initial}] "
                        f"artist [{role_initial_entry.random_artist_id}] [{role_initial_entry.random_artist_sort_name}] "
                        f"cover_art [{role_initial_entry.random_artist_cover_art}]")
        identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ARTIST_ROLE_INITIAL.element_name,
            role_initial_entry.artist_initial)
        identifier.set(key=ItemIdentifierKey.ARTIST_ROLE, value=artist_role)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(identifier))
        entry: dict[str, Any] = upmplgutils.direntry(id=id, pid=objid, title=role_initial_entry.artist_initial)
        if role_initial_entry.random_artist_sort_name:
            # set as featured
            subsonic_util.set_featured_artist(
                artist_name=role_initial_entry.random_artist_sort_name,
                target=entry)
        artist_cover_art: str | None = role_initial_entry.random_artist_cover_art
        if not artist_cover_art:
            msgproc_log(f"no cover art for artist [{role_initial_entry.random_artist_id}] [{role_initial_entry.random_artist_sort_name}], "
                        "falling back to another strategy ...")
            if verbose:
                msgproc_log(f"querying db for a cover art "
                            f"for role [{artist_role}] using random "
                            f"artist [{role_initial_entry.random_artist_id}] [{role_initial_entry.random_artist_sort_name}]")
            artist_cover_art = art_retriever.get_album_cover_art_by_artist_id(
                artist_id=role_initial_entry.random_artist_id,
                skip_artist_metadata_cache=True)
        if artist_cover_art:
            upnp_util.set_album_art_from_uri(
                album_art_uri=subsonic_util.build_cover_art_url(item_id=artist_cover_art),
                target=entry)
        entries.append(entry)
    return entries


def handler_element_artist_role_initial(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_element_artist_role_initial {msg}")
    verbose: bool = config.get_verbose_logging()
    artist_initial: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    artist_role: str = item_identifier.get(ItemIdentifierKey.ARTIST_ROLE)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    if verbose:
        msgproc_log(f"role [{artist_role}] "
                    f"initial [{artist_initial}] "
                    f"offset [{offset}]")
    page_size: int = config.get_config_param_as_int(constants.ConfigParam.MAX_ARTISTS_PER_PAGE)
    artists: list[persistence.ArtistEntry] = persistence.get_artist_by_role_and_initial(
        artist_role=artist_role,
        initial=artist_initial,
        offset=offset,
        limit=page_size + 1)
    if verbose:
        msgproc_log(f"role [{artist_role}] "
                    f"initial [{artist_initial}] "
                    f"offset [{offset}] "
                    f"got [{len(artists)}] artists")
    cover_arts_by_artist_id: dict[str, str] = {}
    artist_id_list_missing_cover: list[str] = []
    # iterate all extracted artists
    for curr_artist in artists:
        if curr_artist.artist_cover_art:
            # ok, store.
            cover_arts_by_artist_id[curr_artist.artist_id] = curr_artist.artist_cover_art
        else:
            # keep track of artist id with missing cover art
            artist_id_list_missing_cover.append(curr_artist.artist_id)
    if verbose:
        msgproc_log(f"missing [{len(artist_id_list_missing_cover)}] "
                    f"cover arts out of [{len(artists)}] "
                    f"missing [{artist_id_list_missing_cover}]")
    # see if we can get cover arts where missing
    cover_list_dict: dict[str, list[ArtistAlbumCoverArt]] = persistence.get_cover_art_list_by_artist_id_list(
        artist_id_list=artist_id_list_missing_cover)
    curr_artist_id_missing_cover: str
    for curr_artist_id_missing_cover in artist_id_list_missing_cover:
        # cover art list if available
        lst: list[ArtistAlbumCoverArt] = cover_list_dict.get(curr_artist_id_missing_cover, [])
        if lst is None or len(lst) == 0:
            if verbose:
                msgproc_log(f"still no cover art for [{curr_artist_id_missing_cover}]")
            continue
        # just select one and store it
        selected: ArtistAlbumCoverArt | None = persistence.choose_artist_album_cover_art(lst=lst)
        select_cover_art: str | None = selected.cover_art if selected else None
        if verbose:
            msgproc_log(f"artist_id [{curr_artist_id_missing_cover}] -> [{select_cover_art}]")
        if select_cover_art is not None:
            cover_arts_by_artist_id[curr_artist_id_missing_cover] = select_cover_art
    initially_missing_cnt: int = len(artist_id_list_missing_cover)
    artist_id_list_missing_cover = list(filter(lambda x: x not in cover_arts_by_artist_id, artist_id_list_missing_cover))
    if verbose and len(artist_id_list_missing_cover) > 0:
        msgproc_log(f"still missing [{len(artist_id_list_missing_cover)}] "
                    f"cover arts out of [{len(artists)}] "
                    f"initially [{initially_missing_cnt}] "
                    "after get_cover_art_list_by_artist_id_list "
                    f"[{artist_id_list_missing_cover}]")
    display_size: int = min(len(artists), page_size)
    has_next: bool = len(artists) == (page_size + 1)
    if verbose:
        msgproc_log(f"role [{artist_role}] "
                    f"initial [{artist_initial}] "
                    f"offset [{offset}] "
                    f"got [{len(artists)}] artists "
                    f"display_size [{display_size}] "
                    f"has_next [{has_next}]")
    artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
        subsonic_util.load_artist_display_data(
            artist_id_list=[x.artist_id for x in artists[0:display_size]]))
    for curr_artist in artists[0:display_size]:
        cover_art: str | None = cover_arts_by_artist_id.get(curr_artist.artist_id, None)
        if verbose:
            msgproc_log(f"for [{artist_role}] "
                        f"should add [{curr_artist.artist_id}] [{curr_artist.artist_name}] "
                        f"cover_art [{cover_art}]")
        # add entry
        entries.append(entry_creator.artist_to_entry_raw(
            objid=objid,
            artist_id=curr_artist.artist_id,
            artist_entry_name=(curr_artist.artist_sort_name if curr_artist.artist_sort_name else curr_artist.artist_name),
            artist_cover_art=cover_art,
            artist_display_data_dict=artist_display_data_dict))
    if has_next:
        # get last.
        next_identifier: ItemIdentifier = ItemIdentifier(
            name=ElementType.ARTIST_ROLE_INITIAL.element_name,
            value=artist_initial)
        next_identifier.set(
            key=ItemIdentifierKey.OFFSET,
            value=offset + page_size)
        next_identifier.set(
            key=ItemIdentifierKey.ARTIST_ROLE,
            value=artist_role)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        next_artist: persistence.ArtistEntry = artists[len(artists) - 1]
        if next_artist.artist_cover_art:
            upnp_util.set_album_art_from_uri(
                album_art_uri=subsonic_util.build_cover_art_url(item_id=next_artist.artist_cover_art),
                target=next_entry)
        elif next_artist.artist_id in cover_arts_by_artist_id:
            next_album_art_uri: str | None = subsonic_util.build_cover_art_url(item_id=cover_arts_by_artist_id[next_artist.artist_id])
            upnp_util.set_album_art_from_uri(album_art_uri=next_album_art_uri, target=next_entry)
        entries.append(next_entry)
    return entries


def _create_browse_filter_value_entry(
        objid: Any,
        album_property_key: AlbumPropertyKey,
        value: str,
        entry_title: str) -> dict[str, Any]:
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.ALBUM_BROWSE_FILTER_VALUE.element_name,
        encode_value_holder(value=value))
    identifier.set(ItemIdentifierKey.ALBUM_BROWSE_FILTER_KEY, album_property_key.property_key)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = upmplgutils.direntry(
        id=id,
        pid=objid,
        title=entry_title)
    return entry


def handler_element_artist(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"on_album {msg}")
    verbose: bool = config.get_verbose_logging()
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    ref_album_id: str = item_identifier.get(ItemIdentifierKey.ALBUM_ID_REF_FOR_ARTIST, None)
    if ref_album_id:
        msgproc_log(f"Artist entry for artist_id [{artist_id}] "
                    f"created with reference to album_id [{ref_album_id}]")
        # create entry for album song selection
        songsel_identifier: ItemIdentifier = ItemIdentifier(
            name=ElementType.ALBUM_SONG_SELECTION_BY_ARTIST.element_name,
            value=artist_id)
        songsel_identifier.set(ItemIdentifierKey.ALBUM_ID_REF_FOR_ARTIST, ref_album_id)
        songsel_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(songsel_identifier))
        ref_album: Album | None = subsonic_util.try_get_album(album_id=ref_album_id)
        # can we find the referenced album?
        if ref_album:
            contributed_songs: list[Song] = subsonic_util.get_authored_or_contributed_songs(album=ref_album, artist_id=artist_id)
            partial: bool = (len(contributed_songs) > 0 and len(contributed_songs) < ref_album.getSongCount())
            msgproc_log(f"Show song selection if partial: [{partial}]")
            if partial:
                songsel_entry: dict[str, Any] = upmplgutils.direntry(
                    songsel_id,
                    objid,
                    f"Song selection in [{subsonic_util.get_album_with_version(ref_album)}]")
                upnp_util.set_album_art_from_uri(
                    album_art_uri=subsonic_util.get_cover_art_url_by_album(album=ref_album),
                    target=songsel_entry)
                entries.append(songsel_entry)
        else:
            msgproc_log(f"Cannot retrieve referenced album by its id [{ref_album_id}]")
    artist: Artist | None = subsonic_util.try_get_artist(artist_id=artist_id)
    if not artist:
        # this is a dealbreaker
        msgproc_log(f"Cannot retrieve artist by id {artist_id}")
        persistence.delete_artist_metadata(artist_id=artist_id)
        return entries
    album_list: list[Album] = artist.getAlbumList()
    album_id_list: list[str] = [x.getId() for x in album_list]
    artist_mb_id: str | None = subsonic_util.get_artist_musicbrainz_id(artist)
    artist_cover_art_from_artist_api: bool = True
    # split album list in albums_as_main_artist and albums_as_appears_on
    albums_as_main_artist: list[Album] = subsonic_util.get_artist_albums_as_main_artist(
        artist_id=artist.getId(),
        album_list=album_list)
    subsonic_util.sort_albums_by_date(albums_as_main_artist)
    albums_as_appears_on: list[Album] = subsonic_util.get_artist_albums_as_appears_on(
        artist_id=artist.getId(),
        album_list=album_list)
    subsonic_util.sort_albums_by_date(albums_as_appears_on)
    artist_cover_art: str | None = subsonic_util.get_artist_cover_art(artist)
    if not artist_cover_art:
        artist_cover_art_from_artist_api = False
        # try from albums, as main artist first
        artist_cover_art = get_valid_cover_art_from_album_list(albums_as_main_artist)
    if not artist_cover_art:
        # try again from albums, as but also appearances
        artist_cover_art = get_valid_cover_art_from_album_list(albums_as_appears_on)
    msgproc_log(f"artist_cover_art [{artist_cover_art}] "
                f"from api [{'yes' if artist_cover_art_from_artist_api else 'no'}]")
    # store artist metadata
    artist_metadata: persistence.ArtistMetadata = metadata_converter.build_artist_metadata(artist=artist)
    persistence.save_artist_metadata(artist_metadata)
    artist_roles: list[str] = subsonic_util.get_artist_roles(artist=artist)
    persistence.update_artist_roles(artist_id=artist_id, artist_roles=artist_roles, do_commit=True)
    if artist_mb_id:
        # at least the musicbrainz artist id is logged
        msgproc_log(f"Artist [{artist_id}] -> [{artist.getName()}] [{artist_mb_id}]")
    # do other artist by the same name exist?
    by_same_name_list: list[Artist] = (subsonic_util.get_artists_by_same_name(artist)
                                       if artist_mb_id is not None and len(artist_mb_id) > 0
                                       else [])
    msgproc_log(f"Count of artists by same name: [{len(by_same_name_list)}]")
    if len(by_same_name_list) > 0:
        by_same_name: Artist
        cnt: int
        for cnt, by_same_name in enumerate(by_same_name_list, start=1):
            by_name_name_mb_id: str | None = subsonic_util.get_artist_musicbrainz_id(by_same_name)
            msgproc_log(f"Found artist #{cnt} by same name: [{by_same_name.getId()}] "
                        f"mbid [{by_name_name_mb_id}] -> "
                        f"[{by_same_name.getName()}] with [{by_same_name.getAlbumCount()}] albums")
            # we skip if there is a different mb id
            if by_name_name_mb_id and by_name_name_mb_id != artist_mb_id:
                # it's definitely a different artist
                msgproc_log(f"Found artist #{cnt} by same name with id [{by_same_name.getId()}] "
                            f"but different musicbrainz id [{by_name_name_mb_id}]")
                continue
            # skip if albumCount is 0
            if by_same_name.getAlbumCount() == 0:
                msgproc_log(f"Skipping artist #{cnt} by same name: [{by_same_name.getId()}] -> "
                            f"[{by_same_name.getName()}] because it doesn't have any album")
                continue
            # if the release by this artist are included in the albums of artist_id, we can safely skip it
            # so we want to load the artist
            msgproc_log(f"loading artist [{by_same_name.getId()}] [{by_same_name.getName()}] ...")
            by_same_name_loaded: Artist | None = subsonic_util.try_get_artist(artist_id=by_same_name.getId())
            if by_same_name_loaded is None:
                # could not load, log and skip
                msgproc_log(f"could not load artist_id [{by_same_name.getId()}], skipping.")
                continue
            msgproc_log(f"loaded artist [{by_same_name.getId()}] [{by_same_name.getName()}].")
            # artist is loaded, so we use data
            curr_artist_album_id_list: list[str] = [x.getId() for x in by_same_name_loaded.getAlbumList()]
            # all albums by this artist are included in albums by artist_id?
            if set(curr_artist_album_id_list).issubset(album_id_list):
                # yes, albums are included, so we log and skip the current additional artist
                msgproc_log(f"All the albums by [{by_same_name.getId()}] [{by_same_name.getName()}] "
                            f"are included in albums by [{artist_id}] [{artist.getName()}], skipping.")
                continue
            # msgproc_log(f"[{by_same_name.getId()}] -> [{artist.getName()}] albums [{curr_artist_album_id_list}]")
            bsn_entry_name: str = f"{by_same_name.getName()} [{by_same_name.getId()}] [{by_same_name.getAlbumCount()}]"
            bsn_entry: dict[str, Any] = entry_creator.artist_to_entry(
                objid=objid,
                artist=by_same_name,
                entry_name=bsn_entry_name)
            if bsn_entry:
                entries.append(bsn_entry)
    # use one album for this entry image
    # understand release types.
    has_appearances: bool = len(albums_as_appears_on) > 0
    msgproc_log(f"Artist [{artist_id}] [{artist.getName()}] has 'Appears on' albums: [{len(albums_as_appears_on)}]")
    artist_release_types: dict[str, int] = subsonic_util.get_album_list_release_types(album_list)
    msgproc_log(f"Artist [{artist_id}] [{artist.getName()}] release types counters are: [{artist_release_types}]")
    one_release_type: bool = len(artist_release_types.keys()) == 1
    single_release_type: str | None = next(iter(artist_release_types)) if one_release_type else None
    if single_release_type is not None:
        msgproc_log(f"Artist [{artist_id}] [{artist.getName()}] has one release type only: [{single_release_type}] "
                    "so there is no need for by-releasetype album entries.")
    else:
        msgproc_log(f"Artist [{artist_id}] [{artist.getName()}] has [({len(artist_release_types.keys())})] "
                    f"release types: [{artist_release_types}] "
                    "so we can add by-releasetype album entries!")
    cover_art_album: Album | None
    if len(albums_as_main_artist) > 0:
        # to rule out album where artist just appears on
        cover_art_album = secrets.choice(albums_as_main_artist)
    else:
        # choose randomly in all albums
        cover_art_album = secrets.choice(album_list) if album_list and len(album_list) > 0 else None
    msgproc_log(f"artist_release_types [{artist_release_types}] -> "
                f"just one release type [{single_release_type is not None}] "
                f"single_release_type [{single_release_type}]")
    albums_entry: dict[str, Any] = create_artist_albums_entry(
        objid=objid,
        artist_id=artist_id,
        cover_art_album=cover_art_album,
        album_entry_name=(subsonic_util.release_type_to_album_list_label(single_release_type, len(album_list))
                            if single_release_type is not None
                            else f"All Releases [{len(album_list)}]"))
    msgproc_log(f"for [{artist_id}] [{artist.getName()}] -> "
                f"selected album_id: {cover_art_album.getId() if cover_art_album else None}")
    if single_release_type is None:
        # add by release type.
        current_rt_str: str
        for current_rt_str in artist_release_types:
            release_types: subsonic_util.AlbumReleaseTypes = subsonic_util.AlbumReleaseTypes(current_rt_str.split("/"))
            msgproc.log(f"Processing release type [{release_types.key}] [{release_types.display_name}] ...")
            by_rt_list: list[Album] = albums_by_release_type(artist_id, album_list, release_types)
            by_type_album: Album | None = secrets.choice(by_rt_list) if len(by_rt_list) > 0 else None
            by_type_album_count: int = len(by_rt_list)
            if by_type_album_count == 0:
                # skip release type, no albums (should appear among "Appearances")
                msgproc.log(f"Skipping release type [{release_types.key}] [{release_types.display_name}] "
                            f"because there are no albums for artist_id [{artist_id}], look in the Appearances")
                continue
            by_type_entry_name: str = subsonic_util.release_type_to_album_list_label(
                release_type=release_types.display_name,
                album_count=by_type_album_count)
            rt_entry: dict[str, Any] = create_artist_albums_entry(
                objid=objid,
                artist_id=artist_id,
                cover_art_album=by_type_album,
                album_entry_name=by_type_entry_name,
                release_types=release_types)
            entries.append(rt_entry)
        # do we have appearances?
        if has_appearances:
            # we have appearances
            msgproc_log(f"We add the 'Appears on' entry as we have [{len(albums_as_appears_on)}] appearances")
            appearances_entry: dict[str, Any] = create_artist_albums_entry_for_appearances(
                objid=objid,
                artist_id=artist_id,
                album_entry_name=f"Appearances [{len(albums_as_appears_on)}]",
                cover_art_album=secrets.choice(albums_as_appears_on))
            entries.append(appearances_entry)
        # add albums entry for "all releases"
        entries.append(albums_entry)
    else:
        # create the entry for that one release type
        msgproc_log(f"create entry for single_release_type [{single_release_type}]")
        entries.append(albums_entry)
    # add albums by title
    __add_artist_albums_by_title(
        objid=objid,
        artist_id=artist_id,
        album_list=album_list,
        entries=entries)
    # add albums by title and version
    __add_artist_albums_by_title_version(
        objid=objid,
        artist_id=artist_id,
        album_list=album_list,
        entries=entries)
    # add artist focus entry ...
    __add_artist_focus_entry(
        objid=objid,
        artist_id=artist_id,
        album_list=album_list,
        albums_as_main_artist=albums_as_main_artist,
        entries=entries)
    # add browser entry fixed at the current artist
    contributions: list[PropertyByValue] = persistence.find_properties_by_value(
        property_value=artist.getId(),
        album_property_keys=[
            AlbumPropertyKey.ALBUM_ARTIST_ID,
            AlbumPropertyKey.ARTIST_ID,
            AlbumPropertyKey.CONTRIBUTOR_ID])
    artist_cover_art = subsonic_util.get_artist_cover_art(artist=artist)
    artist_cover_art_url: str | None = subsonic_util.build_cover_art_url(item_id=artist_cover_art) if artist_cover_art else None
    album_id_set: set[str] = {x.album_id for x in contributions}
    contributed_albums: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=list(album_id_set))
    if verbose:
        msgproc_log(f"contributions artist_cover_art [{artist_cover_art}]")
        msgproc_log(f"contributions artist_cover_art_url [{artist_cover_art_url}]")
        msgproc_log(f"contributions album_id_set [{album_id_set}]")
        msgproc_log(f"contributions loaded_md_count [{len(contributed_albums)}]")
    # album artist?
    by_album_artist: list[str] = [x.album_id for x in contributions if x.album_property_key == AlbumPropertyKey.ALBUM_ARTIST_ID.property_key]
    if len(by_album_artist) > 0:
        album_artist_entry: dict[str, Any] = _create_browse_filter_value_entry(
            objid=objid,
            album_property_key=AlbumPropertyKey.ALBUM_ARTIST_ID,
            value=artist.getId(),
            entry_title=f"Browse as Album Artist [{len(by_album_artist)}]")
        upnp_util.set_album_art_from_uri(
            target=album_artist_entry,
            album_art_uri=_pick_contributor_cover_art_url(
                artist_cover_art_url=artist_cover_art_url,
                album_id_list=by_album_artist,
                album_metadata_dict=contributed_albums))
        entries.append(album_artist_entry)
    by_artist: list[str] = [x.album_id for x in contributions if x.album_property_key == AlbumPropertyKey.ARTIST_ID.property_key]
    if len(by_artist) > 0:
        artist_entry: dict[str, Any] = _create_browse_filter_value_entry(
            objid=objid,
            album_property_key=AlbumPropertyKey.ARTIST_ID,
            value=artist.getId(),
            entry_title=f"Browse as Artist [{len(by_artist)}]")
        upnp_util.set_album_art_from_uri(
            target=artist_entry,
            album_art_uri=_pick_contributor_cover_art_url(
                artist_cover_art_url=None,
                album_id_list=by_artist,
                album_metadata_dict=contributed_albums))
        entries.append(artist_entry)
    by_contributor: list[str] = [x.album_id for x in contributions if x.album_property_key == AlbumPropertyKey.CONTRIBUTOR_ID.property_key]
    if len(by_contributor) > 0:
        contributor_entry: dict[str, Any] = _create_browse_filter_value_entry(
            objid=objid,
            album_property_key=AlbumPropertyKey.CONTRIBUTOR_ID,
            value=artist.getId(),
            entry_title=f"Browse as Contributor [{len(by_contributor)}]")
        upnp_util.set_album_art_from_uri(
            target=contributor_entry,
            album_art_uri=_pick_contributor_cover_art_url(
                artist_cover_art_url=None,
                album_id_list=by_contributor,
                album_metadata_dict=contributed_albums))
        entries.append(contributor_entry)
    return entries


def _pick_contributor_cover_art_url(
        artist_cover_art_url: str | None,
        album_id_list: list[str],
        album_metadata_dict: dict[str, AlbumMetadata]) -> str | None:
    if artist_cover_art_url is not None and len(artist_cover_art_url) > 0:
        return artist_cover_art_url
    # otherwise we choose from album_id_list and get cover art from album_metadata_dict if available
    select_id: str | None = secrets.choice(album_id_list) if album_id_list and len(album_id_list) > 0 else None
    select_md: AlbumMetadata | None = album_metadata_dict.get(select_id, None) if select_id else None
    cover_art: str | None = select_md.album_cover_art if select_md else None
    cover_art_uri: str | None = subsonic_util.build_cover_art_url(item_id=cover_art) if cover_art else None
    return cover_art_uri


def __get_albums_by_title(album_list: list[Album]) -> dict[str, list[Album]]:
    # Initialize a dictionary that defaults to an empty list
    by_title: dict[str, list[Album]] = defaultdict(list)
    for album in album_list:
        title = subsonic_util.get_album_name(album)
        by_title[title].append(album)
    # If you need it back as a standard dict:
    return dict(by_title)


def _get_albums_by_title_and_version(album_list: list[Album]) -> dict[tuple[str, str], list[Album]]:
    # Initialize a dictionary that defaults to an empty list
    by_title: dict[tuple[str, str], list[Album]] = defaultdict(list)
    for album in album_list:
        version: str | None = album.getVersion()
        if version is not None and len(version) > 0:
            key: tuple[str, str] = (subsonic_util.get_album_name(album), version)
            by_title[key].append(album)
    # If you need it back as a standard dict:
    return dict(by_title)


def __add_artist_albums_by_title(
        objid,
        artist_id: str,
        album_list: list[Album],
        entries: list[Any]) -> list[Any]:
    if not config.get_config_param_as_bool(constants.ConfigParam.ALLOW_ARTIST_DUPLICATE_ALBUM_TITLE):
        return entries
    by_title: dict[str, list[Album]] = __get_albums_by_title(album_list=album_list)
    # any titles with more than one entry?
    titles_with_duplicates: list[str] = [title for title, albums in by_title.items() if len(albums) > 1]
    if titles_with_duplicates:
        msgproc.log(f"Artist [{artist_id}] has titles with duplicates: [{titles_with_duplicates}]")
        # create the entry
        item_identifier: ItemIdentifier = ItemIdentifier(
            name=ElementType.ARTIST_ALBUMS_WITH_DUPLICATE_TITLES.element_name,
            value=artist_id)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(item_identifier))
        albums_w_dupl_titles_entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"Albums with same title [{len(titles_with_duplicates)}]")
        # pick one of the titles with duplications
        select_album_title: str = secrets.choice(titles_with_duplicates)
        select_album: Album = secrets.choice(by_title[select_album_title])
        entries.append(albums_w_dupl_titles_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=select_album.getCoverArt()) if select_album else None,
            target=albums_w_dupl_titles_entry)
    return entries


def __add_artist_albums_by_title_version(
        objid,
        artist_id: str,
        album_list: list[Album],
        entries: list[Any]) -> list[Any]:
    if not config.get_config_param_as_bool(constants.ConfigParam.ALLOW_ARTIST_DUPLICATE_ALBUM_TITLE_VERSION):
        return entries
    by_title_and_version: dict[tuple[str, str], list[Album]] = _get_albums_by_title_and_version(album_list=album_list)
    # any titles with more than one entry?
    titles_with_duplicates: list[tuple[str, str]] = [(key[0], key[1]) for key, albums in by_title_and_version.items() if len(albums) > 1]
    if titles_with_duplicates:
        msgproc.log(f"Artist [{artist_id}] has title/version pairs with duplicates: [{titles_with_duplicates}]")
        # create the entry
        item_identifier: ItemIdentifier = ItemIdentifier(
           name=ElementType.ARTIST_ALBUMS_WITH_DUPLICATE_TITLE_VERSION_PAIR.element_name,
           value=artist_id)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(item_identifier))
        albums_w_dupl_titles_entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"Albums with same title/version [{len(titles_with_duplicates)}]")
        # pick one of the titles with duplications
        select_album_title_v_pair: tuple[str, str] = secrets.choice(titles_with_duplicates)
        select_album: Album = secrets.choice(by_title_and_version[select_album_title_v_pair])
        entries.append(albums_w_dupl_titles_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=select_album.getCoverArt()) if select_album else None,
            target=albums_w_dupl_titles_entry)
    return entries


def handler_element_albums_with_duplicate_titles(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_element_albums_with_duplicate_titles for artist_id [{artist_id}]")
    artist: Artist | None = subsonic_util.try_get_artist(artist_id=artist_id)
    if not artist:
        msgproc.log(f"handler_element_albums_with_duplicate_titles cannot retrieve artist by id {artist_id}")
        persistence.delete_artist_metadata(artist_id=artist_id)
        return entries
    album_list: list[Album] = artist.getAlbumList()
    by_title: dict[str, list[Album]] = __get_albums_by_title(album_list=album_list)
    # any titles with more than one entry?
    titles_with_duplicates: list[str] = [title for title, albums in by_title.items() if len(albums) > 1]
    if not titles_with_duplicates:
        return entries
    msgproc.log(f"Artist [{artist_id}] has titles with duplicates: [{titles_with_duplicates}]")
    # display an entry for each title
    titles_with_duplicates.sort()
    curr_title: str
    for curr_title in titles_with_duplicates:
        # create entry
        ii: ItemIdentifier = ItemIdentifier(
            name=ElementType.ARTIST_ALBUMS_FILTERED_BY_TITLE.element_name,
            value=artist_id)
        ii.set(key=ItemIdentifierKey.ALBUM_TITLE, value=curr_title)
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(ii))
        curr_entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"{curr_title} [{len(by_title[curr_title])}]")
        # pick one of the albums by the current title
        select_album: Album = secrets.choice(by_title[curr_title])
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=select_album.getCoverArt()) if select_album else None,
            target=curr_entry)
        # append entry
        entries.append(curr_entry)
    return entries


def handler_element_albums_with_duplicate_title_version(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_element_albums_with_duplicate_titles for artist_id [{artist_id}]")
    artist: Artist | None = subsonic_util.try_get_artist(artist_id=artist_id)
    if not artist:
        msgproc.log(f"handler_element_albums_with_duplicate_titles cannot retrieve artist by id {artist_id}")
        persistence.delete_artist_metadata(artist_id=artist_id)
        return entries
    album_list: list[Album] = artist.getAlbumList()
    by_title_version: dict[tuple[str, str], list[Album]] = _get_albums_by_title_and_version(album_list=album_list)
    # any title/version pair with more than one entry?
    titles_with_duplicates: list[tuple[str, str]] = [(key[0], key[1]) for key, albums in by_title_version.items() if len(albums) > 1]
    if not titles_with_duplicates:
        return entries
    msgproc.log(f"Artist [{artist_id}] has titles with duplicates: [{titles_with_duplicates}]")
    # display an entry for each title
    titles_with_duplicates.sort()
    curr: tuple[str, str]
    for curr in titles_with_duplicates:
        # create entry
        ii: ItemIdentifier = ItemIdentifier(
            name=ElementType.ARTIST_ALBUMS_FILTERED_BY_TITLE_VERSION.element_name,
            value=artist_id)
        ii.set(key=ItemIdentifierKey.ALBUM_TITLE, value=curr[0])
        ii.set(key=ItemIdentifierKey.ALBUM_VERSION, value=curr[1])
        id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(ii))
        curr_entry: dict[str, Any] = upmplgutils.direntry(
            id=id,
            pid=objid,
            title=f"{curr[0]} ({curr[1]}) [{len(by_title_version[curr])}]")
        # pick one of the albums by the current title
        select_album: Album = secrets.choice(by_title_version[(curr[0], curr[1])])
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=select_album.getCoverArt()) if select_album else None,
            target=curr_entry)
        # append entry
        entries.append(curr_entry)
    return entries


def handler_element_artist_albums_filtered_by_title(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    title: str = item_identifier.get(ItemIdentifierKey.ALBUM_TITLE)
    msgproc.log(f"handler_element_artist_albums_filtered_by_title for artist_id [{artist_id}] title [{title}]")
    artist: Artist | None = subsonic_util.try_get_artist(artist_id=artist_id)
    if not artist:
        msgproc.log(f"handler_element_artist_albums_filtered_by_title cannot retrieve artist by id {artist_id}")
        persistence.delete_artist_metadata(artist_id=artist_id)
        return entries
    album_list: list[Album] = [x for x in artist.getAlbumList() if x.getName() == title]
    curr: Album
    for curr in album_list:
        entries.append(entry_creator.album_to_entry(
            objid=objid,
            album=curr))
    return entries


def handler_element_artist_albums_filtered_by_title_version(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    title: str = item_identifier.get(ItemIdentifierKey.ALBUM_TITLE)
    version: str = item_identifier.get(ItemIdentifierKey.ALBUM_VERSION)
    msgproc.log(f"handler_element_artist_albums_filtered_by_title_version for artist_id [{artist_id}] title [{title}] [{version}]")
    artist: Artist | None = subsonic_util.try_get_artist(artist_id=artist_id)
    if artist is None:
        msgproc.log(f"handler_element_artist_albums_filtered_by_title_version cannot retrieve artist by id {artist_id}")
        persistence.delete_artist_metadata(artist_id=artist_id)
        return entries
    album_list: list[Album] = [x for x in artist.getAlbumList() if x.getName() == title and x.getVersion() == version]
    curr: Album
    for curr in album_list:
        entries.append(entry_creator.album_to_entry(
            objid=objid,
            album=curr))
    return entries


def __add_artist_focus_entry(
        objid,
        artist_id: str,
        album_list: list[Album],
        albums_as_main_artist: list[Album],
        entries: list[Any]) -> list[Any]:
    artist_focus_entry = entry_creator.artist_id_to_artist_focus(objid, artist_id)
    # possibly select another album for artist focus, preferring albums as main artist
    focus_select_album = (secrets.choice(albums_as_main_artist)
                          if len(albums_as_main_artist) > 0
                          else secrets.choice(album_list)
                          if album_list and len(album_list) > 0
                          else None)
    focus_select_album_cover_art: str | None = focus_select_album.getCoverArt() if focus_select_album else None
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=focus_select_album_cover_art),
        target=artist_focus_entry)
    entries.append(artist_focus_entry)
    return entries


def get_valid_cover_art_from_album_list(album_list: list[Album]) -> str | None:
    curr_album: Album
    for curr_album in album_list:
        curr_album_art: str | None = curr_album.getCoverArt()
        if curr_album_art and len(curr_album_art) > 0:
            # found.
            return curr_album_art
    return None


def albums_by_release_type(
        artist_id: str,
        album_list: list[Album],
        release_types: subsonic_util.AlbumReleaseTypes) -> list[Album]:
    msgproc.log(f"albums_by_release_type with release_types=[{release_types.key}]")
    result: list[Album] = []
    rt_key: str = release_types.key
    current: Album
    for current in album_list if album_list else []:
        # artist id must be among the album main artists, otherwise it's a contributor (shown separately)
        if not subsonic_util.artist_id_among_main_artists(artist_id=artist_id, album=current):
            continue
        # check release type
        if subsonic_util.album_has_release_types(current):
            current_rt: subsonic_util.AlbumReleaseTypes = subsonic_util.get_album_release_types(
                album=current,
                print_function=None)
            if current_rt.key.lower() == rt_key.lower():
                result.append(current)
    return result


def create_artist_albums_entry(
        objid: Any,
        artist_id: str,
        cover_art_album: Album | None,
        album_entry_name: str,
        release_types: subsonic_util.AlbumReleaseTypes | None = None) -> dict[str, Any]:
    msgproc.log(f"create_artist_albums_entry for [{artist_id}] "
                f"release_types [{release_types.key if release_types else None}] "
                f"album_entry_name [{album_entry_name}]")
    item_identifier: ItemIdentifier = ItemIdentifier(
        name=ElementType.ARTIST_ALBUMS.element_name,
        value=artist_id)
    if release_types:
        item_identifier.set(ItemIdentifierKey.ALBUM_RELEASE_TYPE, release_types.key)
    artist_album_id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(item_identifier))
    albums_entry: dict[str, Any] = upmplgutils.direntry(
        id=artist_album_id,
        pid=objid,
        title=album_entry_name)
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=cover_art_album.getCoverArt()) if cover_art_album else None,
        target=albums_entry)
    return albums_entry


def create_artist_albums_entry_for_appearances(
        objid: Any,
        artist_id: str,
        cover_art_album: Album,
        album_entry_name: str) -> dict[str, Any]:
    msgproc.log(f"create_artist_albums_entry_for_appearances for [{artist_id}]")
    item_identifier: ItemIdentifier = ItemIdentifier(
        name=ElementType.ARTIST_APPEARANCES.element_name,
        value=artist_id)
    artist_album_id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(item_identifier))
    albums_entry: dict[str, Any] = upmplgutils.direntry(
        id=artist_album_id,
        pid=objid,
        title=album_entry_name)
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=cover_art_album.getCoverArt()) if cover_art_album else None,
        target=albums_entry)
    return albums_entry


def handler_element_artist_focus(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_element_artist_focus for artist_id [{artist_id}]")
    artist: Artist | None = subsonic_util.try_get_artist(artist_id)
    if artist is None:
        return entries
    try:
        top_songs_entry_list: list[dict[str, Any]] = create_artist_top_songs_entry(
            objid=objid,
            artist_id=artist_id,
            artist_name=artist.getName())
        entries.extend(top_songs_entry_list)
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"Cannot get top songs for artist_id [{artist_id}] [{type(ex)}] [{ex}]")
    similar_artists_entry: dict[str, Any] = create_similar_artists_entry(objid, artist_id)
    if similar_artists_entry:
        entries.append(similar_artists_entry)
    radio_entry_list: list[dict[str, Any]] = create_artist_radio_entries(
        objid=objid,
        iid=artist.getId(),
        radio_entry_type=RadioEntryType.ARTIST_RADIO)
    entries.extend(radio_entry_list)
    return entries


def handler_element_genre_artist(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    genre: str = item_identifier.get(ItemIdentifierKey.GENRE_NAME)
    artist_response: Response[Artist] = connector_provider.get().getArtist(artist_id)
    if not artist_response.isOk():
        raise AppException(f"handler_element_genre_artist cannot retrieve artist by id {artist_id}")
    artist: Artist = artist_response.getObj()
    album_list: list[Album] = subsonic_util.get_album_list_by_artist_genre(artist, genre)
    artist_entry: dict[str, Any] = entry_creator.artist_to_entry(
        objid=objid,
        artist=artist)
    # select first cover from album selection for artist within genre
    artist_entry_album_id: str | None = album_list[0].getId() if album_list and len(album_list) > 0 else None
    # load the album
    album: Album | None = subsonic_util.try_get_album(artist_entry_album_id) if artist_entry_album_id is not None else None
    album_cover_art: str | None = album.getCoverArt() if album is not None else None
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.build_cover_art_url(item_id=album_cover_art),
        target=artist_entry)
    entries.append(artist_entry)
    # entry for albums from artist within genre
    album_list_identifier: ItemIdentifier = ItemIdentifier(ElementType.GENRE_ARTIST_ALBUMS.element_name, artist_id)
    album_list_identifier.set(ItemIdentifierKey.GENRE_NAME, genre)
    album_list_id: str = identifier_util.create_objid(
        objid,
        identifier_util.create_id_from_identifier(album_list_identifier))
    album_list_entry: dict[str, Any] = upmplgutils.direntry(
        album_list_id,
        objid,
        title=f"Albums for genre: [{genre}]")
    album_list_entry_album_id: str | None = artist_entry_album_id  # fallback to first
    if len(album_list) > 1:
        album_list_entry_album_id = album_list[1].getId()
    upnp_util.set_album_art_from_uri(
        album_art_uri=subsonic_util.get_cover_art_url_by_album_id(album_list_entry_album_id),
        target=album_list_entry)
    entries.append(album_list_entry)
    return entries


def handler_element_album_focus(
        objid,
        item_identifier: ItemIdentifier,
        entries: list) -> list:
    album_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    album: Album | None = subsonic_util.try_get_album(album_id=album_id)
    if album is None:
        return entries
    start_time: float = time.time()
    get_top_songs_start_time: float = time.time()
    get_top_songs_elapsed_time: float | None = None
    artist_id: str | None = album.getArtistId()
    if artist_id is not None:
        try:
            if artist_id is not None:
                display_artist: str | None = subsonic_util.get_album_display_artist(album=album)
                top_songs_entry_list: list[dict[str, Any]] = create_artist_top_songs_entry(
                    objid=objid,
                    artist_id=artist_id,
                    artist_name=display_artist if display_artist else "")
                entries.extend(top_songs_entry_list)
            get_top_songs_elapsed_time = time.time() - get_top_songs_start_time
        except Exception as ex:  # noqa: BLE001
            msgproc.log(f"handler_element_album_focus cannot add top songs entry [{type(ex)}] [{ex}]")
    else:
        msgproc.log("handler_element_album_focus no artistId for "
                    f"album [{album.getId()}] [{subsonic_util.get_album_with_version(album)}], "
                    "not creating top songs entry")
    get_similar_artists_start_time: float = time.time()
    get_similar_artists_elapsed_time: float = float(0)
    if artist_id is not None:
        similar_artist_entry: dict[str, Any] = create_similar_artists_entry(objid, artist_id)
        get_similar_artists_elapsed_time = time.time() - get_similar_artists_start_time
        if similar_artist_entry:
            entries.append(similar_artist_entry)
    else:
        msgproc.log(f"handler_element_album_focus no artistId for "
                    f"album [{album.getId()}] [{subsonic_util.get_album_with_version(album)}], "
                    "not creating similar artists entry")
    get_radio_entry_list_start_time: float = time.time()
    get_radio_entry_list_elapsed_time: float = float(0)
    radio_entry_list: list[dict[str, Any]] = create_artist_radio_entries(
        objid=objid,
        iid=album.getId(),
        radio_entry_type=RadioEntryType.ALBUM_RADIO)
    get_radio_entry_list_elapsed_time = time.time() - get_radio_entry_list_start_time
    entries.extend(radio_entry_list)
    elapsed_time: float = time.time() - start_time
    msgproc.log(f"handler_element_album_focus for album_id {album_id} took [{elapsed_time:.3f}] seconds")
    if get_top_songs_elapsed_time:
        msgproc.log(f"  top songs:       [{get_top_songs_elapsed_time:.3f}])")
    if get_similar_artists_elapsed_time:
        msgproc.log(f"  similar artists: [{get_similar_artists_elapsed_time:.3f}])")
    if get_radio_entry_list_elapsed_time:
        msgproc.log(f"  radio:           [{get_radio_entry_list_elapsed_time:.3f}])")
    return entries


def _dump_album_navigable_metadata(album: Album, album_metadata: AlbumMetadata | None):
    def msgproc_log(msg: str):
        msgproc.log(f"_dump_album_navigable_metadata {msg}")
    verbose: bool = config.get_verbose_logging()
    if verbose:
        album_id: str = album.getId()
        msgproc_log(f"album [{album_id}] -> artist_id: [{album.getArtistId()}]")
        album_mb_id: str | None = subsonic_util.get_album_musicbrainz_id(album)
        msgproc_log(f"album [{album_id}] -> album_mbid: [{album_mb_id}]")
        media_type: str | None = subsonic_util.get_media_type(album)
        msgproc_log(f"album [{album_id}] -> media type [{media_type}]")
        release_types: list[str] | None = album.getItem().getByName(constants.ItemKey.RELEASE_TYPES.value, [])
        msgproc_log(f"album [{album_id}] -> release types [{release_types}]")
        genres: list[str] = subsonic_util.get_album_genres(
            album=album,
            album_metadata=album_metadata)
        msgproc_log(f"album [{album_id}] -> genres [{genres}]")
        album_version: str | None = album.getVersion()
        msgproc_log(f"album [{album_id}] -> version [{album_version}]")
        album_last_played: str | None = subsonic_util.get_album_played(album)
        msgproc_log(f"album [{album_id}] -> last played [{album_last_played}]")
        record_label_names: list[str] = subsonic_util.get_album_record_label_names(album)
        msgproc_log(f"album [{album_id}] -> record label names [{record_label_names}]")


def _add_other_album_versions_entries(
        objid: Any,
        album: Album,
        album_artist_id: str | None,
        entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"_add_other_album_versions_entries {msg}")
    # other versions of the same album? only if album has artist id
    if album_artist_id is None:
        return entries
    other_albums: list[DuplicateAlbumOccurrence] = persistence.get_other_albums_by_name(
        artist_id=album_artist_id,
        album_name=album.getName(),
        other_than_album_id=album.getId())
    msgproc_log(f"found {len(other_albums)} other albums with same title for album [{album.getId()}] [{album.getName()}]")
    md_dict: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=[x.album_id for x in other_albums])
    for curr in other_albums:
        # add entry for the occurrence
        # we are in a navigable album, so we create another navigable album
        album_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.NAVIGABLE_ALBUM.element_name,
            curr.album_id)
        album_obj_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(album_identifier))
        entry_title: str = f"{curr.album_name} [{curr.album_version}]" if curr.album_version else curr.album_name
        # do we have a release date? If so, we can add it to the title
        ard_year: int | None = curr.album_release_date_year
        if ard_year is not None:
            rd: str = f"{int(ard_year):04d}"
            if curr.album_release_date_month is not None:
                rd += f"-{int(curr.album_release_date_month):02d}"
                if curr.album_release_date_day is not None:
                    rd += f"-{int(curr.album_release_date_day):02d}"
            entry_title = f"{entry_title} [{rd}]"
        # show quality badge if available
        if curr.quality_badge is not None:
            entry_title = f"{entry_title} [{curr.quality_badge}]"
        other_album_entry: dict[str, Any] = upmplgutils.direntry(
            id=album_obj_id,
            pid=objid,
            title=entry_title)
        upnp_util.set_artist(artist=curr.album_display_artist, target=other_album_entry)
        # upnp_util.set_class_album(target=album_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=curr.album_cover_art),
            target=other_album_entry)
        subsonic_util.set_album_metadata(
            album_metadata=md_dict.get(curr.album_id),
            target=other_album_entry)
        # change the title prepending a string to indicate that this is a different album with the same title
        other_album_entry["tt"] = f"Other Version: {other_album_entry['tt']}"
        entries.append(other_album_entry)
    return entries


def _add_album_artists_entries(
        objid: Any,
        album: Album,
        album_id: str,
        album_artist_id: str | None,
        entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"_add_album_artists_entries {msg}")
    verbose: bool = config.get_verbose_logging()
    # add artist if needed
    skip_artist_id_set: set[str] = set()
    # additional...
    inline_additional_artists_for_album: bool = True
    additional: list[subsonic_util.ArtistsOccurrence] = subsonic_util.get_all_artists_in_album(album=album)
    additional_artist_len: int = len(additional)
    additional_artists_max: int = config.get_config_param_as_int(constants.ConfigParam.MAX_ADDITIONAL_ARTISTS)
    if additional_artist_len > additional_artists_max:
        msgproc_log("Suppressing additional artists because there are too many "
                    f"for album [{album.getId()}], "
                    f"limit is [{additional_artists_max}], "
                    f"but we have [{additional_artist_len}]")
        # reset additional so they are not presented
        inline_additional_artists_for_album = False
    if verbose:
        for curr_additional in additional:
            msgproc_log(f"for album_id [{album.getId()}] "
                        f"found artist_id:[{curr_additional.artist_id}] "
                        f"name:[{curr_additional.artist_name}]")
    if inline_additional_artists_for_album and len(additional) > 0:
        msgproc_log(f"adding {len(additional)} additional artists "
                    f"[{[c.artist_id for c in additional]}] "
                    f"skip_artist_id_set [{skip_artist_id_set}] "
                    "before create_entries_for_album_additional_artists ...")
        additional_artist_entries: list[dict[str, Any]] = _create_entries_for_album_additional_artists(
            objid=objid,
            album_id=album_id,
            additional=additional,
            skip_artist_id_set=skip_artist_id_set,
            fallback_cover_art=album.getCoverArt())
        msgproc_log("after create_entries_for_album_additional_artists")
        entries.extend(additional_artist_entries)
    elif len(additional) > 0:
        # create main artist entry if album has artist id
        if album_artist_id is not None:
            main_artist: Artist | None = subsonic_util.try_get_artist(artist_id=album_artist_id)
            if main_artist is not None:
                entries.append(
                    entry_creator.artist_to_entry(
                        objid=objid,
                        artist=main_artist))
            else:
                msgproc_log(f"cannot load main artist [{album.getArtistId()}] "
                            f"for album_id [{album.getId()}]")
        # create dedicated entry for additional album artists
        msgproc_log(f"creating entry for {len(additional)} additional artists ...")
        additional_album_artists_identifier: ItemIdentifier = ItemIdentifier(
            name=ElementType.ADDITIONAL_ALBUM_ARTISTS.element_name,
            value=album_id)
        additional_album_artists_identifier_id: str = identifier_util.create_objid(
                objid=objid,
                id=identifier_util.create_id_from_identifier(additional_album_artists_identifier))
        additional_album_artists_entry: dict[str, Any] = upmplgutils.direntry(
            id=additional_album_artists_identifier_id,
            pid=objid,
            title="Additional Artists")
        # select random artist
        select_random_artist: subsonic_util.ArtistsOccurrence = secrets.choice(additional)
        msgproc_log("selected for additional artist entry "
                    f"[{select_random_artist.artist_name}] "
                    f"[{select_random_artist.artist_id}]")
        random_artist_cover_art_uri: str | None = art_retriever.get_album_cover_art_url_by_artist_id(select_random_artist.artist_id)
        upnp_util.set_album_art_from_uri(
            album_art_uri=random_artist_cover_art_uri,
            target=additional_album_artists_entry)
        entries.append(additional_album_artists_entry)
    return entries


def handler_element_album_navigable(
        objid,
        item_identifier: ItemIdentifier,
        entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_element_album_navigable {msg}")
    album_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    album: Album | None = subsonic_util.try_get_album(album_id=album_id)
    if album is None:
        msgproc_log(f"Album [{album_id}] not found")
        persistence.delete_album_metadata(album_id=album_id)
        return entries
    album_artist_id: str | None = album.getArtistId()
    album_metadata: AlbumMetadata | None = cache_actions.on_album(album=album)
    album_groupings: list[str] = subsonic_util.get_album_groupings(
        album=album,
        album_metadata=album_metadata)
    msgproc_log(f"album [{album_id}] -> groupings [{album_groupings}]")
    _dump_album_navigable_metadata(album=album, album_metadata=album_metadata)
    album_entry: dict[str, Any] = entry_creator.album_to_entry(
        objid=objid,
        album=album,
        album_metadata=album_metadata)
    # set title a little differently here ...
    title: str = subsonic_util.get_album_name(album)
    # album year if available
    if config.get_config_param_as_bool(constants.ConfigParam.APPEND_YEAR_TO_ALBUM_VIEW) and has_year(album):
        title = f"{title} [{get_album_year_str(album)}]"
    # add genre if allowed
    title = subsonic_util.append_genre_to_artist_entry_name_if_allowed(
        entry_name=title,
        album=album,
        config_getter=(lambda: config.get_config_param_as_bool(constants.ConfigParam.ALLOW_GENRE_IN_ALBUM_VIEW)),
        album_metadata=album_metadata)
    # badge if available
    album_quality_badge: str | None = album_metadata.quality_badge if album_metadata else None
    title = subsonic_util.append_album_badge_to_album_title(
        current_albumtitle=title,
        album_quality_badge=album_quality_badge,
        album_entry_type=constants.AlbumEntryType.ALBUM_VIEW,
        is_search_result=False)
    title = subsonic_util.append_album_version_to_album_title(
        current_album_name=title,
        clean_album_name=subsonic_util.get_album_name(album),
        album_version=album.getVersion(),
        album_entry_type=constants.AlbumEntryType.ALBUM_VIEW,
        is_search_result=False)
    album_mb_id: str | None = subsonic_util.get_album_musicbrainz_id(album)
    if album_mb_id and config.get_config_param_as_bool(constants.ConfigParam.SHOW_ALBUM_MBID_IN_ALBUM_VIEW):
        if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ALBUM_MB_ID_AS_PLACEHOLDER):
            title = f"{title} [mb]"
        else:
            title = f"{title} [mb:{album_mb_id}]"
    upnp_util.set_track_title(title, album_entry)
    subsonic_util.set_album_metadata(
        album_metadata=album_metadata,
        target=album_entry)
    entries.append(album_entry)
    # add additional artists if needed
    entries = _add_album_artists_entries(
        objid=objid,
        album=album,
        album_id=album_id,
        album_artist_id=album_artist_id,
        entries=entries)
    # other versions of the same album?
    entries = _add_other_album_versions_entries(
        objid=objid,
        album=album,
        album_artist_id=album_artist_id,
        entries=entries)
    # add focus
    entry: dict[str, Any] = entry_creator.album_id_to_album_focus(objid=objid, album=album)
    entries.append(entry)
    return entries


def handler_additional_album_artists(
        objid,
        item_identifier: ItemIdentifier,
        entries: list) -> list:
    album_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    offset: int = int(item_identifier.get(ItemIdentifierKey.OFFSET, 0))
    page_size: int = config.get_config_param_as_int(constants.ConfigParam.MAX_ADDITIONAL_ALBUM_ARTISTS_PER_PAGE)
    msgproc.log(f"handler_additional_album_artists for album_id [{album_id}] offset [{offset}]")
    album: Album | None = subsonic_util.try_get_album(album_id=album_id)
    if album is None:
        return entries
    skip_artist_id_set: set[str] = set()
    album_artist_id: str | None = album.getArtistId()
    if album_artist_id is not None:
        skip_artist_id_set.add(album_artist_id)
    additional: list[subsonic_util.ArtistsOccurrence] = subsonic_util.filter_out_artist_id(
        artist_list=subsonic_util.get_all_artists_in_album(album=album),
        artist_id=album_artist_id)
    current: subsonic_util.ArtistsOccurrence
    # apply offset
    additional = additional[offset:] if len(additional) > offset else []
    next_artist: subsonic_util.ArtistsOccurrence | None = (additional[page_size]
                                                            if len(additional) > page_size
                                                            else None)
    sliced: list[subsonic_util.ArtistsOccurrence] = additional[0:min(len(additional), page_size)]
    artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
        subsonic_util.load_artist_display_data(
            artist_id_list=[x.artist_id for x in sliced]))
    for current in sliced:
        entry_name: str = current.artist_name
        if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_ID):
            entry_name = f"{entry_name} [{current.artist_id}]"
        artist_display_data: subsonic_util.ArtistDisplayData | None = (
            artist_display_data_dict.get(current.artist_id))
        artist_metadata: persistence.ArtistMetadata | None = (
            artist_display_data.artist_metadata
            if artist_display_data is not None
            else None)
        entry_name = subsonic_util.append_mb_id_to_artist_entry_name_if_allowed(
            entry_name=entry_name,
            artist_mb_id=(artist_metadata.artist_musicbrainz_id if artist_metadata else None))
        curr_entry: dict[str, Any] = entry_creator.artist_to_entry_raw(
            objid=objid,
            artist_id=current.artist_id,
            artist_entry_name=current.artist_name,
            additional_identifier_properties={
                ItemIdentifierKey.ALBUM_ID_REF_FOR_ARTIST: album_id},
            artist_display_data_dict=artist_display_data_dict)
        if curr_entry:
            entries.append(curr_entry)
    if next_artist:
        next_offset: int = (offset +
                            config.get_config_param_as_int(constants.ConfigParam.MAX_ADDITIONAL_ALBUM_ARTISTS_PER_PAGE))
        msgproc.log("handler_additional_album_artists "
                    f"Adding next button for album [{album_id}] "
                    "for offset "
                    f"[{next_offset}] ...")
        next_identifier: ItemIdentifier = ItemIdentifier(
            name=ElementType.ADDITIONAL_ALBUM_ARTISTS.element_name,
            value=album_id)
        next_identifier.set(
            key=ItemIdentifierKey.OFFSET,
            value=next_offset)
        next_id: str = identifier_util.create_objid(
            objid=objid,
            id=identifier_util.create_id_from_identifier(next_identifier))
        next_entry: dict[str, Any] = upmplgutils.direntry(
            next_id,
            objid,
            title="Next")
        next_album_art_uri: str | None = art_retriever.get_album_cover_art_url_by_artist_id(next_artist.artist_id)
        upnp_util.set_album_art_from_uri(album_art_uri=next_album_art_uri, target=next_entry)
        entries.append(next_entry)
    return entries


def _create_entries_for_album_additional_artists(
        objid: Any,
        album_id: str,
        additional: list[subsonic_util.ArtistsOccurrence],
        skip_artist_id_set: set[str] | None,
        fallback_cover_art: str | None = None) -> list[dict[str, Any]]:
    def msgproc_log(msg: str):
        msgproc.log(f"_create_entries_for_album_additional_artists {msg}")
    unique_artist_id_set: set[str] = set()
    artist_entries: list[dict[str, Any]] = []
    artist_id_list: list[str] = [x.artist_id for x in additional]
    cover_dict: dict[str, list[ArtistAlbumCoverArt]] = persistence.get_cover_art_list_by_artist_id_list(
        artist_id_list=artist_id_list)
    artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
        subsonic_util.load_artist_display_data(artist_id_list=artist_id_list))
    curr_artist: subsonic_util.ArtistsOccurrence
    for curr_artist in additional:
        msgproc_log(f"Processing curr_artist [{curr_artist.artist_id}] [{curr_artist.artist_name}] ...")
        # avoid to present the same artist multiple times
        add_current: bool = curr_artist.artist_id not in unique_artist_id_set
        # avoid to present artist id in the skip_artist_id_set
        add_current = add_current and (skip_artist_id_set is None or curr_artist.artist_id not in skip_artist_id_set)
        msgproc_log(f"handling [{curr_artist.artist_id}] [{curr_artist.artist_name}] "
                    f"adding [{'yes' if add_current else 'no'}]")
        if add_current:
            entry_name: str = curr_artist.artist_name
            if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_ID):
                entry_name = f"{entry_name} [{curr_artist.artist_id}]"
            # do we know the artist mb id?
            if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID):
                # see if we have it cached.
                artist_display_data: subsonic_util.ArtistDisplayData | None = (
                    artist_display_data_dict.get(curr_artist.artist_id))
                artist_metadata: persistence.ArtistMetadata | None = (
                    artist_display_data.artist_metadata
                    if artist_display_data is not None
                    else None)
                artist_mb_id: str | None = artist_metadata.artist_musicbrainz_id if artist_metadata else None
                if artist_mb_id:
                    if config.get_config_param_as_bool(constants.ConfigParam.DUMP_ACTION_ON_MB_ALBUM_CACHE):
                        msgproc_log(f"found mbid for artist_id [{curr_artist.artist_id}] -> [{artist_mb_id}]")
                    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID_AS_PLACEHOLDER):
                        entry_name = f"{entry_name} [mb]"
                    else:
                        entry_name = f"{entry_name} [{artist_mb_id}]"
                else:
                    if config.get_config_param_as_bool(constants.ConfigParam.DUMP_ACTION_ON_MB_ALBUM_CACHE):
                        msgproc_log(f"Cannot find mbid for artist_id [{curr_artist.artist_id}]")
            msgproc_log(f"adding artist entry: [{entry_name}] for artist_id: [{curr_artist.artist_id}] ...")
            additional_identifier_properties: dict[ItemIdentifierKey, Any] = {}
            if skip_artist_id_set is None or curr_artist.artist_id not in skip_artist_id_set:
                additional_identifier_properties[ItemIdentifierKey.ALBUM_ID_REF_FOR_ARTIST] = album_id
            # load the artist
            cover_lst: list[ArtistAlbumCoverArt] = (cover_dict.get(curr_artist.artist_id, []))
            artist_cover_art: ArtistAlbumCoverArt | None = persistence.choose_artist_album_cover_art(cover_lst)
            cover_art: str | None = artist_cover_art.cover_art if artist_cover_art else None
            msgproc_log(f"cover art for additional [{curr_artist.artist_id}] [{curr_artist.artist_name}] -> "
                        f"[{cover_art}] with fallback [{fallback_cover_art}]")
            artist_entries.append(entry_creator.artist_to_entry_raw(
                objid=objid,
                artist_id=curr_artist.artist_id,
                artist_entry_name=curr_artist.artist_name,
                artist_cover_art=cover_art,
                album_cover_art=fallback_cover_art,
                additional_identifier_properties=additional_identifier_properties,
                artist_display_data_dict=artist_display_data_dict))
            msgproc_log(f"Adding artist_id: [{curr_artist.artist_id}] to unique_artist_id_set ...")
            unique_artist_id_set.add(curr_artist.artist_id)
        else:
            msgproc_log(f"handling [{curr_artist.artist_id}] "
                        f"[{curr_artist.artist_name}] -> not adding!")
    return artist_entries


def create_artist_radio_entries(objid, iid: str, radio_entry_type: RadioEntryType) -> list[dict[str, Any]]:
    msgproc.log(f"create_artist_radio_entries for {iid} [{radio_entry_type}]")
    radio_identifier: ItemIdentifier = ItemIdentifier(ElementType.RADIO.element_name, iid)
    radio_id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(radio_identifier))
    radio_entry: dict[str, Any] = upmplgutils.direntry(
        radio_id,
        objid,
        title="Radio")
    radio_song_list_identifier: ItemIdentifier = ItemIdentifier(ElementType.RADIO_SONG_LIST.element_name, iid)
    radio_song_list_id: str = identifier_util.create_objid(
        objid,
        identifier_util.create_id_from_identifier(radio_song_list_identifier))
    radio_song_list_entry: dict[str, Any] = upmplgutils.direntry(
        radio_song_list_id,
        objid,
        title="Radio (List)")
    if RadioEntryType.ARTIST_RADIO == radio_entry_type:
        # pick two random albums
        res: Response[Artist] = connector_provider.get().getArtist(artist_id=iid)
        artist: Artist | None = res.getObj() if res and res.isOk() else None
        album_list: list[Album] = artist.getAlbumList() if artist else []
        first_art_album: Album | None = secrets.choice(album_list) if len(album_list) > 0 else None
        second_art_album: Album | None = secrets.choice(album_list) if len(album_list) > 0 else None
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=first_art_album.getCoverArt()) if first_art_album else None,
            target=radio_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=second_art_album.getCoverArt() if second_art_album else None),
            target=radio_song_list_entry)
    else:
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.get_cover_art_url_by_album_id(album_id=iid),
            target=radio_entry)
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.get_cover_art_url_by_album_id(album_id=iid),
            target=radio_song_list_entry)
    return [radio_entry, radio_song_list_entry]


def create_similar_artists_entry(objid, artist_id: str) -> dict[str, Any]:
    verbose: bool = config.get_verbose_logging()
    res_artist_info: Response[ArtistInfo] = connector_provider.get().getArtistInfo(artist_id)
    if not res_artist_info.isOk():
        raise AppException(f"Cannot get artist info for artist_id {artist_id}")
    similar_artists: list[SimilarArtist] = res_artist_info.getObj().getSimilarArtists()
    if len(similar_artists if similar_artists else []) > 0:
        # ok to add similar artists entry
        similar_artist_identifier: ItemIdentifier = ItemIdentifier(ElementType.ARTIST_SIMILAR.element_name, artist_id)
        similar_artist_obj_id: str = identifier_util.create_objid(
            objid,
            identifier_util.create_id_from_identifier(similar_artist_identifier))
        similar_artists_entry: dict[str, Any] = upmplgutils.direntry(
            similar_artist_obj_id,
            objid,
            title="Similar Artists")
        # artist_art
        select_similar_artist: SimilarArtist = res_artist_info.getObj().getSimilarArtists()[0]
        similar_artist_id: str = select_similar_artist.getId()
        if verbose:
            msgproc.log(f"create_similar_artists_entry for artist [{artist_id}] "
                        f"selected similar artist [{similar_artist_id}] "
                        f"[{select_similar_artist.getName()}]")
        # show art for similar_artist_id if available
        if similar_artist_id:
            upnp_util.set_album_art_from_uri(
                album_art_uri=art_retriever.get_album_cover_art_url_by_artist_id(artist_id=similar_artist_id),
                target=similar_artists_entry)
        return similar_artists_entry
    else:
        # no similar artists.
        msgproc.log(f"Similar artists not available for [{artist_id}]")
        return {}


def create_artist_top_songs_entry(objid, artist_id: str, artist_name: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    res_top_songs: Response[TopSongs] = connector_provider.get().getTopSongs(artist_name)
    if not res_top_songs.isOk():
        raise AppException(f"Cannot load top songs for artist {artist_name}")
    if len(res_top_songs.getObj().getSongs()) > 0:
        # ok to create top songs entry, else None
        top_songs_identifier: ItemIdentifier = ItemIdentifier(ElementType.ARTIST_TOP_SONGS.element_name, artist_id)
        top_songs_id: str = identifier_util.create_objid(
            objid,
            identifier_util.create_id_from_identifier(top_songs_identifier))
        top_songs_entry: dict[str, Any] = upmplgutils.direntry(
            top_songs_id,
            objid,
            title=f"Top Songs by {artist_name}")
        top_songs: list[Song] = res_top_songs.getObj().getSongs()
        art_select_song: Song | None = secrets.choice(top_songs) if top_songs and len(top_songs) > 0 else None
        art_select_song_art: str | None = art_select_song.getCoverArt() if art_select_song else None
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=art_select_song_art),
            target=top_songs_entry)
        result.append(top_songs_entry)
        top_songs_list_identifier: ItemIdentifier = ItemIdentifier(
            ElementType.ARTIST_TOP_SONGS_LIST.element_name,
            artist_id)
        top_songs_list_id: str = identifier_util.create_objid(
            objid,
            identifier_util.create_id_from_identifier(top_songs_list_identifier))
        top_songs_list_entry: dict[str, Any] = upmplgutils.direntry(
            top_songs_list_id,
            objid,
            title=f"Top Songs (List) by {artist_name}")
        art_select_song = secrets.choice(res_top_songs.getObj().getSongs())
        upnp_util.set_album_art_from_uri(
            album_art_uri=subsonic_util.build_cover_art_url(item_id=art_select_song.getCoverArt()),
            target=top_songs_list_entry)
        result.append(top_songs_list_entry)
    return result


def handler_element_similar_artists(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_element_similar_artists for artist_id {artist_id}")
    res: Response[ArtistInfo] = connector_provider.get().getArtistInfo(artist_id)
    if not res.isOk():
        raise AppException(f"Cannot get artist info for artist_id {artist_id}")
    sim_artist_list: list[SimilarArtist] = res.getObj().getSimilarArtists()
    artist_display_data_dict: dict[str, subsonic_util.ArtistDisplayData] = (
        subsonic_util.load_artist_display_data(
            artist_id_list=[x.getId() for x in sim_artist_list]))
    sim_artist: SimilarArtist
    for sim_artist in sim_artist_list:
        entries.append(entry_creator.artist_to_entry_raw(
            objid=objid,
            artist_id=sim_artist.getId(),
            artist_cover_art=subsonic_util.get_artist_cover_art(artist=sim_artist),
            artist_entry_name=sim_artist.getName(),
            artist_display_data_dict=artist_display_data_dict))
    return entries


def handler_album_song_selection_by_artist(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    artist_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    ref_album_id: str = item_identifier.get(ItemIdentifierKey.ALBUM_ID_REF_FOR_ARTIST)
    msgproc.log(f"handler_album_song_selection_by_artist for artist_id [{artist_id}] "
                f"ref_album_id [{ref_album_id}]")
    # load album.
    album: Album | None = subsonic_util.try_get_album(album_id=ref_album_id)
    if album is None:
        return entries
    song_selection: list[Song] = subsonic_util.get_authored_or_contributed_songs(
        album=album,
        artist_id=artist_id)
    curr: Song
    # display the song selection
    for curr in song_selection:
        song_entry: dict[str, Any] = entry_creator.song_to_entry(
            objid=objid,
            song=curr)
        if song_entry:
            entries.append(song_entry)
    return entries


def handler_element_album_disc(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    album_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    avp_enc: str = item_identifier.get(ItemIdentifierKey.ALBUM_VERSION_PATH_BASE64, None)
    disc_num_str: str = item_identifier.get(ItemIdentifierKey.ALBUM_DISC_NUMBERS, None)
    msgproc.log(f"handler_element_album_disc for album_id [{album_id}] "
                f"avp_enc [{avp_enc}] disc_num [{disc_num_str}]")
    if not disc_num_str:
        msgproc.log(f"handler_element_album_disc for album_id [{album_id}] missing disc number")
        return entries
    # split disc numbers
    disc_number_str_list: list[str] = disc_num_str.split(constants.Separator.DISC_NUMBER_SEPARATOR)
    disc_number_list: list[int] = list(map(int, disc_number_str_list))
    # get the album tracks
    album_version_path: str | None = codec.base64_decode(avp_enc) if avp_enc else None
    album: Album | None = subsonic_util.try_get_album(album_id=album_id)
    if album is None:
        msgproc.log(f"handler_element_album_disc cannot get album by album_id [{album_id}]")
        return entries
    song_list: list[Song] = album.getSongs()
    to_display: list[Song] = song_list if not album_version_path else []
    if album_version_path:
        # filter
        current: Song
        for current in song_list:
            if current.getPath().startswith(album_version_path):
                to_display.append(current)
    song: Song
    for song in to_display:
        if song.getDiscNumber() in disc_number_list:
            # add to entries ...
            song_entry: dict[str, Any] = entry_creator.song_to_entry(
                objid=objid,
                song=song)
            if song_entry:
                entries.append(song_entry)
    return entries


def handler_element_album_simple(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_element_album_simple {msg}")
    verbose: bool = config.get_verbose_logging()
    album_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    avp_enc: str = item_identifier.get(ItemIdentifierKey.ALBUM_VERSION_PATH_BASE64, None)
    msgproc_log(f"for album_id [{album_id}] avp_enc [{avp_enc}]")
    album_version_path: str | None = codec.base64_decode(avp_enc) if avp_enc else None
    msgproc_log(f"for album_id [{album_id}] "
                f"album_version_path [{album_version_path}]")
    get_album_tracks_res: subsonic_util.GetAlbumTracksResult = (subsonic_util.get_album_tracks(album_id)
                                                                if not album_version_path
                                                                else subsonic_util.GetAlbumTracksResult(None, None))
    album: Album | None = get_album_tracks_res.album if get_album_tracks_res else None
    album_tracks: AlbumTracks | None = get_album_tracks_res.tracks if get_album_tracks_res else None
    if not album:
        msgproc_log(f"Album [{album_id}] not found")
        # remove from local database!
        persistence.delete_album_metadata(album_id=album_id)
        return entries
    # update metadata using on_album
    # we don't need the resulting AlbumMetadata here
    cache_actions.on_album(album=album)
    # mix tracks?
    if config.get_config_param_as_bool(constants.ConfigParam.ALLOW_MIX_ALBUM_VERSIONS):
        # keep track of disc title by number
        disc_titles: list[DiscTitle] = subsonic_util.get_disc_titles_from_album(album=album)
        disc_tytle_by_number: dict[int, DiscTitle] = {x.disc_num: x for x in disc_titles}
        # we always present tracks, otherwise we fall back to presenting versions (if there are multiple versions)
        if verbose:
            msgproc_log(f"preparing mixed content for album_id [{album_id}] ...")
        # collect by disc number and track
        song_dict: dict[tuple[int, int, str], list[Song]] = defaultdict(list)
        curr: Song
        # we can mix songs from the same album
        for curr in album.getSongs():
            if verbose:
                msgproc_log(f"{album_id} [{curr.getDiscNumber()}].[{curr.getTrack()}] -> "
                            f"adding song [{curr.getTitle()}] ...")
            clean_title: str = curr.getTitle().upper().replace("’", "'")
            # msgproc_log(f"adding tuple({curr.getDiscNumber()}, {curr.getTrack()}, {clean_title}) ...")
            dn: int | None = curr.getDiscNumber()
            tn: int | None = curr.getTrack()
            song_dict[(
                dn if dn else 1,
                tn if tn else 1,
                clean_title if clean_title else "")].append(curr)
        # present songs.
        key_list: list[tuple[int, int, str]] = sorted(song_dict.keys())
        curr_key: tuple[int, int, str]
        track_count: int
        for track_count, curr_key in enumerate(key_list, start=1):
            song_versions: list[Song] | None = song_dict[curr_key]
            best_version: Song | None = subsonic_util.choose_best_track_by_format(song_versions)
            if len(song_versions) > 1:
                msgproc_log(f"{album_id} [{curr_key[0]}].[{curr_key[1]}] [{curr_key[2]}] -> select best from [{len(song_versions)}] "
                            f"[{sorted([s.getId() for s in song_versions])}] -> "
                            f"[{best_version.getId() if best_version else ''}]")
            if best_version:
                options: dict[str, str] = {}
                option_util.set_option(
                    options=options,
                    option_key=OptionKey.FORCE_TRACK_NUMBER,
                    option_value=track_count)
                track_entry: dict[str, Any] = entry_creator.song_to_entry(
                    objid=objid,
                    song=best_version,
                    options=options)
                curr_dn: int | None = best_version.getDiscNumber()
                if curr_dn is not None and curr_dn in disc_tytle_by_number:
                    disc_title: DiscTitle = disc_tytle_by_number[curr_dn]
                    if disc_title.has_title:
                        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.TRACK_DISC_TITLE, disc_title.title, track_entry)
                entries.append(track_entry)
        return entries
    if album_tracks and album_tracks.getAlbumVersionCount() > 1:
        msgproc_log(f"album_id [{album_id}] -> [{album_tracks.getAlbumVersionCount()}] versions")
        version_counter: int
        avp: str
        for version_counter, avp in enumerate(album_tracks.getCodecSetByPath()):
            msgproc.log(f"Presenting version [{version_counter + 1}/{album_tracks.getAlbumVersionCount()}] "
                        f"album_version_path [{avp}]...")
            codec_set: set[str] = album_tracks.getCodecSetByPath()[avp]
            album_version_entry: dict[str, Any] = entry_creator.album_version_to_entry(
                objid=objid,
                current_album=album_tracks.getAlbum(),
                version_number=version_counter + 1,
                album_version_path=avp,
                codec_set=codec_set)
            entries.append(album_version_entry)
        return entries
    # one version only
    if album:
        msgproc.log(f"One version only for album [{album.getId()}] "
                    f"mb [{subsonic_util.get_album_musicbrainz_id(album)}], presenting ...")
    return present_album_version(
        objid=objid,
        item_identifier=item_identifier,
        album_id=album_id,
        album_version_path=album_version_path,
        album_and_tracks=subsonic_util.GetAlbumTracksResult(album=album, tracks=album_tracks),
        entries=entries)


def handler_element_album_version(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    album_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    album_version_path: str | None = None
    if item_identifier.has(ItemIdentifierKey.ALBUM_VERSION_PATH_BASE64):
        avp_encoded: str = item_identifier.get(ItemIdentifierKey.ALBUM_VERSION_PATH_BASE64)
        album_version_path = codec.base64_decode(avp_encoded)
        msgproc.log(f"handler_element_album_version for album_id [{album_id}] "
                    f"avp_enc [{avp_encoded}] "
                    f"album_version_path [{album_version_path}]")
    return present_album_version(
        objid=objid,
        item_identifier=item_identifier,
        album_id=album_id,
        album_version_path=album_version_path,
        entries=entries)


def handler_element_radio_station(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    station_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    response: Response[InternetRadioStations] = connector_provider.get().getInternetRadioStations()
    if not response.isOk():
        raise AppException("Cannot get the internet radio stations")
    select_station: InternetRadioStation | None = None
    station: InternetRadioStation
    for station in response.getObj().getStations():
        if station.getId() == station_id:
            select_station = station
            break
    if select_station is not None:
        station_entry: dict[str, Any] | None = _station_to_entry(objid, select_station)
        if station_entry is not None:
            entries.append(station_entry)
    return entries


def handler_element_song(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    song_id: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
    msgproc.log(f"handler_element_song should serve song_id {song_id}")
    song_response: Response[Song] = connector_provider.get().getSong(song_id)
    if not song_response.isOk():
        raise AppException(f"Cannot find song with id {song_id}")
    identifier: ItemIdentifier = ItemIdentifier(ElementType.SONG.element_name, song_id)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    song_entry: dict[str, Any] = _song_data_to_entry(objid, id, song_response.getObj())
    entries.append(song_entry)
    return entries


class _TagTypeAndOptionalCoverArt(NamedTuple):
    tag_type: TagType
    cover_art: str | None = None


def handler_tag_group_albums(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    tag_list: list[_TagTypeAndOptionalCoverArt] = [
        _TagTypeAndOptionalCoverArt(tag_type=TagType.NEWEST_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.OLDEST_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.RECENTLY_ADDED_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.RECENTLY_PLAYED_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.HIGHEST_RATED_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.MOST_PLAYED_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.ALPHABETICAL_BY_NAME_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.ALPHABETICAL_BY_ARTIST_ALBUMS),
        _TagTypeAndOptionalCoverArt(tag_type=TagType.RANDOM)]
    add_fav: bool = config.get_config_param_as_bool(constants.ConfigParam.SHOW_EMPTY_FAVORITES)
    if not add_fav:
        msgproc.log("handler_tag_group_albums loading favorites ...")
        res: Response[Starred] = request_cache.get_starred()
        if res.isOk:
            fav_albums: list[Album] = res.getObj().getAlbums()
            msgproc.log(f"handler_tag_group_albums favorite albums [{len(fav_albums) if fav_albums else 0}] ...")
            if fav_albums and len(fav_albums) > 0:
                # add fav tags
                add_fav = True
    if add_fav:
        tag_list.append(_TagTypeAndOptionalCoverArt(tag_type=TagType.FAVORITE_ALBUMS))
    if config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ALBUMS):
        tag_list.append(_TagTypeAndOptionalCoverArt(tag_type=TagType.ALBUM_BROWSER))
        if config.get_config_param_as_bool(constants.ConfigParam.ALLOW_DUPLICATE_ALBUMS):
            # add only if the duplicates (by title) actually exist
            duplicate_by_title: list[DuplicateAlbumInfo] = persistence.get_duplicate_albums(
                offset=0,
                limit=1,
                use_version=False)
            msgproc.log(f"handler_tag_group_albums duplicate albums by title exist: [{'yes' if len(duplicate_by_title) > 0 else 'no'}]")
            if len(duplicate_by_title) > 0:
                tag_list.append(_TagTypeAndOptionalCoverArt(
                    tag_type=TagType.DUPLICATE_ALBUMS_BY_TITLE,
                    cover_art=duplicate_by_title[0].album_cover_art))
            # add only if the duplicates (by title and version) actually exist
            duplicate_by_title_and_version: list[DuplicateAlbumInfo] = persistence.get_duplicate_albums(
                offset=0,
                limit=1,
                use_version=True)
            msgproc.log(f"handler_tag_group_albums duplicate albums by title and version exist: [{'yes' if len(duplicate_by_title_and_version) > 0 else 'no'}]")
            if len(duplicate_by_title_and_version) > 0:
                tag_list.append(_TagTypeAndOptionalCoverArt(
                    tag_type=TagType.DUPLICATE_ALBUMS_BY_TITLE_VERSION,
                    cover_art=duplicate_by_title_and_version[0].album_cover_art))
    # add maintenance features
    if config.get_config_param_as_bool(constants.ConfigParam.ENABLE_MAINTENANCE_FEATURES):
        tag_list.extend([])
    context: TagToEntryContext = TagToEntryContext()
    curr_entry: _TagTypeAndOptionalCoverArt
    current: TagType
    for curr_entry in tag_list:
        current = curr_entry.tag_type
        if config.is_tag_supported(current):
            try:
                tag_to_entry_res: _TagToEntryResult = tag_to_entry(
                    objid=objid,
                    tag=current,
                    context=context)
                entry: dict[str, Any] = tag_to_entry_res.entry
                entries.append(entry)
                tag_desc: str | None = curr_entry.tag_type.description
                msgproc.log(f"Setting description for [{curr_entry.tag_type.tag_title}] to [{tag_desc}]")
                upnp_util.set_upmpd_meta(
                    upmpdmeta.UpMpdMeta.DESCRIPTION, tag_desc, entry)
                if curr_entry.cover_art:
                    msgproc.log(f"handler_tag_group_albums using [{curr_entry.cover_art}] for [{current}] ...")
                    upnp_util.set_album_art_from_uri(
                        target=entry,
                        album_art_uri=subsonic_util.build_cover_art_url(item_id=curr_entry.cover_art))
            except Exception as ex:  # noqa: BLE001
                msgproc.log(f"Cannot create entry for tag [{current.tag_name}] "
                            f"[{type(ex)}] [{ex}]")
        else:
            msgproc.log(f"handler_tag_group_albums skipping unsupported [{current}]")
    return entries


def get_group_artists_item_list() -> list[Any]:
    if config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ARTISTS):
        return [
            TagType.ARTIST_ROLES]
    else:
        return [
            TagType.ALL_ARTISTS,
            TagType.ALL_ARTISTS_INDEXED,
            TagType.ALL_ARTISTS_UNSORTED,
            TagType.ALL_ALBUM_ARTISTS_UNSORTED,
            TagType.ALL_COMPOSERS_UNSORTED,
            TagType.ALL_CONDUCTORS_UNSORTED]


def handler_tag_group_artists(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"handler_tag_group_artists {msg}")
    tag_list: list[Any] = get_group_artists_item_list()
    verbose: bool = config.get_verbose_logging()
    random_size: int = 100
    msgproc_log(f"getting [{random_size}] random songs ...")
    res: Response[AlbumList] = connector_provider.get().getRandomAlbumList(
        size=random_size,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    album_list: list[Album] = res.getObj().getAlbums() if res and res.isOk() else []
    msgproc_log(f"got [{len(album_list)}] random songs")
    # filter out songs without cover art
    album_list = list(filter(lambda x: x.getCoverArt() is not None, album_list))
    # unique cover arts
    unique_cover_art_set: set[Album] = set()
    album: Album
    for album in album_list if album_list else []:
        album_cover_art: str | None = album.getCoverArt()
        if album_cover_art is not None and album_cover_art not in unique_cover_art_set:
            unique_cover_art_set.add(album)
    current_tag: TagType
    for current_tag in tag_list:
        if isinstance(current_tag, TagType):
            msgproc_log(f"current_tag [{current_tag.tag_name}] ...")
            entry: dict[str, Any] = create_entry_for_tag(objid, current_tag)
            upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.DESCRIPTION, current_tag.description, entry)
            in_set: bool = len(unique_cover_art_set) > 0
            select_cover_art_album: Album | None = unique_cover_art_set.pop() if in_set else None
            select_cover_art: str | None = select_cover_art_album.getCoverArt() if select_cover_art_album is not None else None
            if select_cover_art is None:
                # use random album from album list
                select_album: Album = secrets.choice(album_list)
                select_cover_art = RetrievedArt(obj=select_album).obj_cover_art if select_album else None
                subsonic_util.set_featured(obj=select_album, target=entry)
            else:
                subsonic_util.set_featured(obj=select_cover_art_album, target=entry)
            upnp_util.set_album_art_from_uri(
                album_art_uri=subsonic_util.build_cover_art_url(item_id=select_cover_art),
                target=entry)
            entries.append(entry)
    # more entries ...
    fav_artists: list[Artist] = []
    fav_res: Response[Starred] = request_cache.get_starred()
    fav_artists = fav_res.getObj().getArtists() if fav_res.isOk() else []
    msgproc_log(f"favorite artists count: [{len(fav_artists)}]")
    select_fav: Artist | None = secrets.choice(fav_artists) if fav_artists and len(fav_artists) > 0 else None
    add_fav: bool = (config.get_config_param_as_bool(constants.ConfigParam.SHOW_EMPTY_FAVORITES)
                     or select_fav is not None)
    if add_fav:
        fav_artist_entry: dict[str, Any] = create_entry_for_tag(objid, TagType.FAVORITE_ARTISTS)
        upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.DESCRIPTION, TagType.FAVORITE_ARTISTS.description, fav_artist_entry)
        if select_fav:
            msgproc_log(f"fav_artist [{select_fav.getId()}] "
                        f"[{select_fav.getName() if select_fav else None}]")
            fav_art_uri: str | None = None
            artist_cover_art: str | None = subsonic_util.get_artist_cover_art(artist=select_fav)
            if verbose:
                msgproc.log(f"got cover art from artist: [{'yes' if artist_cover_art else 'no'}] "
                            f"CoverArt: [{artist_cover_art}]")
            if not artist_cover_art:
                if config.get_verbose_logging():
                    msgproc_log(f"artist [{select_fav.getId()}] [{select_fav.getName()}] "
                                "has no cover art, using albums (slower) ...")
                fav_art_uri = art_retriever.get_album_cover_art_url_by_artist_id(artist_id=select_fav.getId())
            else:
                fav_art_uri = subsonic_util.build_cover_art_url(item_id=artist_cover_art)
            upnp_util.set_album_art_from_uri(
                album_art_uri=fav_art_uri,
                target=fav_artist_entry)
        subsonic_util.set_featured(obj=select_fav, target=fav_artist_entry)
        entries.append(fav_artist_entry)
    return entries


def handler_tag_group_songs(objid, item_identifier: ItemIdentifier, entries: list) -> list:
    tag_list: list[TagType] = [
        TagType.RANDOM_SONGS_LIST]
    add_fav: bool = config.get_config_param_as_bool(constants.ConfigParam.SHOW_EMPTY_FAVORITES)
    if not add_fav:
        res: Response[Starred] = request_cache.get_starred()
        if res.isOk:
            fav_songs: list[Song] = res.getObj().getSongs()
            if fav_songs and len(fav_songs) > 0:
                # add fav tags
                add_fav = True
    if add_fav:
        tag_list.append(TagType.FAVORITE_SONGS_LIST)
        if config.get_config_param_as_bool(constants.ConfigParam.ENABLE_FAVORITE_SONGS_PAGINATED_VIEW):
            tag_list.append(TagType.FAVORITE_SONGS)
    # add recently played songs
    tag_list.append(TagType.RECENTLY_PLAYED_SONGS)
    entry_list: list[dict[str, Any]] = tag_list_to_entries(
        objid,
        tag_list)
    entries.extend(entry_list)
    return entries


__tag_action_dict: dict = {
    TagType.ALBUMS.tag_name: handler_tag_group_albums,
    TagType.ARTISTS.tag_name: handler_tag_group_artists,
    TagType.SONGS.tag_name: handler_tag_group_songs,
    TagType.RECENTLY_ADDED_ALBUMS.tag_name: handler_tag_recently_added_albums,
    TagType.NEWEST_ALBUMS.tag_name: handler_tag_newest_albums,
    TagType.ALPHABETICAL_BY_NAME_ALBUMS.tag_name: handler_tag_alphabetical_by_name_albums,
    TagType.ALPHABETICAL_BY_ARTIST_ALBUMS.tag_name: handler_tag_alphabetical_by_artist_albums,
    TagType.OLDEST_ALBUMS.tag_name: handler_tag_oldest_albums,
    TagType.RECENTLY_PLAYED_ALBUMS.tag_name: handler_tag_recently_played,
    TagType.HIGHEST_RATED_ALBUMS.tag_name: handler_tag_highest_rated,
    TagType.MOST_PLAYED_ALBUMS.tag_name: handler_tag_most_played,
    TagType.FAVORITE_ALBUMS.tag_name: handler_tag_favourite_albums,
    TagType.RANDOM.tag_name: handler_tag_random,
    TagType.GENRES.tag_name: handler_tag_genres,
    TagType.ARTIST_ROLES.tag_name: handler_tag_artist_roles,
    TagType.ALL_ARTISTS.tag_name: handler_tag_all_artists,
    TagType.ALL_ARTISTS_INDEXED.tag_name: handler_tag_all_artists_indexed,
    TagType.ALL_ARTISTS_UNSORTED.tag_name: handler_tag_all_artists_unsorted,
    TagType.ALL_ALBUM_ARTISTS_UNSORTED.tag_name: handler_tag_all_album_artists_unsorted,
    TagType.ALL_COMPOSERS_UNSORTED.tag_name: handler_tag_all_composers_unsorted,
    TagType.ALL_CONDUCTORS_UNSORTED.tag_name: handler_tag_all_conductors_unsorted,
    TagType.FAVORITE_ARTISTS.tag_name: handler_tag_favourite_artists,
    TagType.PLAYLISTS.tag_name: handler_tag_playlists,
    TagType.INTERNET_RADIOS.tag_name: handler_tag_internet_radios,
    TagType.RANDOM_SONGS_LIST.tag_name: handler_tag_random_songs_list,
    TagType.FAVORITE_SONGS.tag_name: handler_tag_favourite_songs,
    TagType.FAVORITE_SONGS_LIST.tag_name: handler_tag_favourite_songs_list,
    TagType.RECENTLY_PLAYED_SONGS.tag_name: handler_tag_recently_played_songs,
    TagType.ALBUM_BROWSER.tag_name: handler_tag_album_browser,
    TagType.DUPLICATE_ALBUMS_BY_TITLE.tag_name: handler_tag_duplicate_albums_by_title,
    TagType.DUPLICATE_ALBUMS_BY_TITLE_VERSION.tag_name: handler_tag_duplicate_albums_by_title_version
}

__elem_action_dict: dict = {
    ElementType.GENRE.element_name: handler_element_genre,
    ElementType.ARTIST_BY_INITIAL.element_name: handler_element_artists_by_initial,
    ElementType.ARTIST.element_name: handler_element_artist,
    ElementType.ARTIST_ROLE.element_name: handler_element_artist_role,
    ElementType.ARTIST_ROLE_INITIAL.element_name: handler_element_artist_role_initial,
    ElementType.ARTIST_FOCUS.element_name: handler_element_artist_focus,
    ElementType.GENRE_ARTIST.element_name: handler_element_genre_artist,
    ElementType.ALBUM.element_name: handler_element_album_simple,
    ElementType.ALBUM_VERSION.element_name: handler_element_album_version,
    ElementType.ALBUM_DISC.element_name: handler_element_album_disc,
    ElementType.ALBUM_SONG_SELECTION_BY_ARTIST.element_name: handler_album_song_selection_by_artist,
    ElementType.NAVIGABLE_ALBUM.element_name: handler_element_album_navigable,
    ElementType.ADDITIONAL_ALBUM_ARTISTS.element_name: handler_additional_album_artists,
    ElementType.ALBUM_FOCUS.element_name: handler_element_album_focus,
    ElementType.GENRE_ARTIST_LIST.element_name: handler_element_genre_artists,
    ElementType.GENRE_ALBUM_LIST.element_name: handler_element_genre_album_list,
    ElementType.GENRE_ARTIST_ALBUMS.element_name: handler_element_genre_artist_albums,
    ElementType.PLAYLIST.element_name: handler_element_playlist,
    ElementType.SONG.element_name: handler_element_song,
    ElementType.SONG_ENTRY_NAVIGABLE.element_name: handler_element_song_entry,
    ElementType.SONG_ENTRY_THE_SONG.element_name: handler_element_song_entry_song,
    ElementType.NEXT_RANDOM_SONGS.element_name: handler_element_next_random_songs,
    ElementType.INTERNET_RADIO.element_name: handler_element_radio_station,
    ElementType.ARTIST_TOP_SONGS.element_name: handler_element_artist_top_songs_navigable,
    ElementType.ARTIST_TOP_SONGS_LIST.element_name: handler_element_artist_top_songs_song_list,
    ElementType.ARTIST_SIMILAR.element_name: handler_element_similar_artists,
    ElementType.ARTIST_ALBUMS.element_name: handler_element_artist_albums,
    ElementType.ARTIST_APPEARANCES.element_name: handler_artist_appearances,
    ElementType.RADIO.element_name: handler_radio,
    ElementType.RADIO_SONG_LIST.element_name: handler_radio_song_list,
    ElementType.ALBUM_BROWSE_FILTER_KEY.element_name: handler_album_browse_filter_key,
    ElementType.ALBUM_BROWSE_FILTER_VALUE.element_name: handler_album_browse_filter_value,
    ElementType.ALBUM_BROWSE_MATCHING_ALBUMS.element_name: handler_element_matching_albums,
    ElementType.FAVORITE_SONGS_AS_CONTAINERS.element_name: handler_element_favorite_songs_as_containers,
    ElementType.FAVORITE_SONGS_CONTAINER.element_name: handler_element_favorite_songs_container,
    ElementType.ARTIST_ALBUMS_WITH_DUPLICATE_TITLES.element_name: handler_element_albums_with_duplicate_titles,
    ElementType.ARTIST_ALBUMS_WITH_DUPLICATE_TITLE_VERSION_PAIR.element_name: handler_element_albums_with_duplicate_title_version,
    ElementType.ARTIST_ALBUMS_FILTERED_BY_TITLE.element_name: handler_element_artist_albums_filtered_by_title,
    ElementType.ARTIST_ALBUMS_FILTERED_BY_TITLE_VERSION.element_name: handler_element_artist_albums_filtered_by_title_version,
    ElementType.DUPLICATE_ALBUM.element_name: handler_element_duplicate_album
}


def tag_list_to_entries(
        objid,
        tag_list: list[TagType],
        context: TagToEntryContext | None = None) -> list[dict[str, Any]]:
    entry_list: list[dict[str, Any]] = []
    tag: TagType
    for tag in tag_list:
        tag_to_entry_res: _TagToEntryResult = tag_to_entry(
            objid=objid,
            tag=tag,
            context=context)
        entry: dict[str, Any] = tag_to_entry_res.entry

        entry_list.append(entry)
    return entry_list


def create_entry_for_tag(objid, tag: TagType) -> dict[str, Any]:
    tagname: str = tag.tag_name
    identifier: ItemIdentifier = ItemIdentifier(ElementType.TAG.element_name, tagname)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = upmplgutils.direntry(
        id=id,
        pid=objid,
        title=get_tag_type_by_name(tag.tag_name).tag_title)
    return entry


class _TagToEntryResult(NamedTuple):
    entry: dict[str, Any]
    retrieved_art: RetrievedArt | None = None


def tag_to_entry(
        objid,
        tag: TagType,
        context: TagToEntryContext | None = None) -> _TagToEntryResult:
    entry: dict[str, Any] = create_entry_for_tag(objid, tag)
    retrieved_art: RetrievedArt | None = art_retriever.execute_art_retriever(
        tag=tag,
        context=context)
    upnp_util.set_album_art_from_uri(
        album_art_uri=retrieved_art.art_url if retrieved_art else None,
        target=entry)
    subsonic_util.set_featured(
        obj=retrieved_art.obj if retrieved_art is not None else None,
        target=entry)
    return _TagToEntryResult(entry=entry, retrieved_art=retrieved_art)


def show_tag_entries(objid, entries: list) -> list:
    def msgproc_log(msg: str):
        msgproc.log(f"show_tag_entries {msg}")
    verbose: bool = config.get_verbose_logging()
    if verbose:
        msgproc.log("show_tag_entries starting ...")
    context: TagToEntryContext = TagToEntryContext()
    for tag in TagType:
        if not config.is_tag_supported(tag):
            if verbose:
                msgproc_log(f"skipping unsupported [{tag}]")
            continue
        if not tag_enabled_in_initial_page(tag):
            continue
        if verbose:
            msgproc_log(f"adding tag [{tag}] ...")
        start_time: float = time.time()
        # is there a precondition?
        precondition: Callable[[], bool] | None = (__tag_show_precondition.get(tag.tag_name, None))
        # we show if there is no precondition or if the precondition returns True
        do_show: bool = (precondition is None) or precondition()
        if do_show:
            if verbose:
                msgproc_log(f"actually showing tag [{tag}] ...")
            tag_to_entry_res: _TagToEntryResult = tag_to_entry(
                objid=objid,
                tag=tag,
                context=context)
            tag_entry: dict[str, Any] = tag_to_entry_res.entry
            upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.DESCRIPTION, tag.description, tag_entry)
            entries.append(tag_entry)
            if verbose:
                msgproc_log(f"finished showing tag [{tag}]")
        elapsed: float = time.time() - start_time
        msgproc_log(f"adding tag [{tag}] "
                    f"shown [{'yes' if do_show else 'no'}] "
                    f"took [{elapsed:.3f}].")
    if verbose:
        msgproc_log("finished.")
    return entries


def create_missing_objid_entry(objid: Any) -> dict[str, Any]:
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.INVALID_OBJECT_ID.element_name,
        codec.base64_encode(ElementType.INVALID_OBJECT_ID.element_name))
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = upmplgutils.direntry(
        pid=objid,
        id=id,
        title=f"Missing or invalid object id [{objid}]")
    return entry


@dispatcher.record('browse')
def browse(a):
    start: float = time.time()
    verbose: bool = config.get_verbose_logging()
    without_cache: bool = config.get_config_param_as_bool(constants.ConfigParam.BROWSE_WITHOUT_CACHE)
    msgproc.log(f"browse: args: --{a}--")
    # possibly remove this
    _initsubsonic()
    if 'objid' not in a:
        raise AppException("No objid in args")
    objid = a['objid']
    path_list: list[str] = objid.split("/")
    entries = []
    curr_path: str
    last_decoded_path: str | None = None
    curr_idx: int
    for curr_idx, curr_path in enumerate(path_list):
        if _g_myprefix == curr_path:
            continue
        try:
            last_decoded_path = codec.decode(curr_path)
        except codec.CodecException as ex:
            msgproc.log(f"Could not decode [{curr_path}] [{type(ex)}] [{ex}]")
            # respond with a tile showing the error if we are at the last path item, otherwise we just skip it
            if curr_idx == len(path_list) - 1:
                entries.append(create_missing_objid_entry(objid))
                return _returnentries(entries, no_cache=without_cache)
    last_path_item: str | None = path_list[len(path_list) - 1] if path_list and len(path_list) > 0 else None
    if _g_myprefix == last_path_item and (len(path_list) == 1):
        # show tags
        entries = show_tag_entries(objid, entries)
        msgproc.log(f"browse executed (show_tag_entries) collecting [{len(entries if entries else [])}] entries "
                    f"in [{(time.time() - start):.3f}]")
        return _returnentries(entries, no_cache=without_cache)
    else:
        # decode
        decoded_path: str | None = last_decoded_path
        # early return if decoded_path is empty
        if not decoded_path:
            return _returnentries(entries, no_cache=without_cache)
        item_dict: dict[str, Any] = json.loads(decoded_path)
        item_identifier: ItemIdentifier = ItemIdentifier.from_dict(item_dict)
        thing_name: str = item_identifier.get(ItemIdentifierKey.THING_NAME)
        thing_value: str = item_identifier.get(ItemIdentifierKey.THING_VALUE)
        msgproc.log(f"browse: item_identifier name: [{thing_name}] value: [{thing_value}]")
        if ElementType.TAG.element_name == thing_name:
            if verbose:
                msgproc.log(f"browse: should serve tag: [{thing_value}]")
            tag_handler = __tag_action_dict.get(thing_value, None)
            if tag_handler:
                current_tag: TagType = get_tag_type_by_name(thing_value)
                msgproc.log(f"browse: found tag handler for [{thing_value}]: [{current_tag}]")
                entries = tag_handler(objid, item_identifier, entries)
                msgproc.log(f"browse executed (tag [{current_tag}]) "
                            f"collecting [{len(entries) if entries else 0}] entries "
                            f"in [{(time.time() - start):.3f}]")
                return _returnentries(entries, no_cache=without_cache)
            else:
                msgproc.log(f"browse: tag handler for [{thing_value}] not found")
                return _returnentries(entries, no_cache=without_cache)
        else:  # it's an element
            msgproc.log(f"browse: should serve element: [{thing_name}] [{thing_value}]")
            elem_handler = __elem_action_dict.get(thing_name, None)
            if elem_handler:
                curr_element: ElementType = get_element_type_by_name(thing_name)
                msgproc.log(f"browse: found elem handler for [{thing_name}]: [{curr_element}]")
                entries = elem_handler(objid, item_identifier, entries)
                msgproc.log(f"browse executed (element [{curr_element}]) "
                            f"collecting [{len(entries) if entries else 0}] entries "
                            f"in [{(time.time() - start):.3f}]")
                return _returnentries(entries, no_cache=without_cache)
            else:
                msgproc.log(f"browse: element handler for [{thing_name}] not found")
                return _returnentries(entries, no_cache=without_cache)


def _objidtopath(objid):
    if objid.find(_g_myprefix) != 0:
        raise AppException(f"subsonic: bad objid {objid}: bad prefix")
    return objid[len(_g_myprefix):].lstrip("/")


def log_search_duration(
        search_type: str,
        what: str,
        how_many: int,
        start: float):
    duration: float = time.time() - start
    msgproc.log(f"Search (api) t:[{search_type}] q:[{what}] "
                f"returned [{how_many}] entries in [{duration:.3f}]")


def search_artist_by_artist_name(artist_name: str) -> list[Artist]:
    verbose: bool = config.get_verbose_logging()
    artist_list: list[Artist] = []
    artist_id_set: set[str] = set()
    # try to search artists by the provided artist_name
    res: SearchResult = connector_provider.get().search(
        query=artist_name,
        artistCount=20,
        albumCount=0,
        songCount=0,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    if verbose:
        msgproc.log(f"search_artist_by_artist_name for [{artist_name}] -> "
                    f"[{len(res.getArtists()) if res else 0}] artists")
    current: Artist
    for current in res.getArtists():
        if current.getId() not in artist_id_set:
            # keep track and store in list
            artist_id_set.add(current.getId())
            if verbose:
                msgproc.log(f"search_artist_by_artist_name for [{artist_name}] "
                            f"adding [{current.getId()}] [{current.getName()}]")
            artist_list.append(current)
    # we also want to see if we have matching artist id by the provided artist_name
    artist_id_list: list[str] = persistence.get_artist_id_list_by_display_name(artist_display_name=artist_name)
    if verbose:
        msgproc.log(f"search_artist_by_artist_name handle display names: [{artist_name}] -> [{artist_id_list}]")
    artist_id: str
    # split it!
    for artist_id in artist_id_list:
        # avoid duplicates
        if artist_id in artist_id_set:
            continue
        artist_id_set.add(artist_id)
        # load the artist and add to artist_list
        artist_res: Response[Artist] = connector_provider.get().getArtist(artist_id=artist_id)
        if not artist_res or not artist_res.isOk():
            msgproc.log(f"search_artist_by_artist_name could not retrieve artist by id [{artist_id}]")
            continue
        found: Artist = artist_res.getObj()
        if verbose:
            msgproc.log(f"search_artist_by_artist_name for [{artist_name}] "
                        f"adding [{found.getId()}] [{found.getName()}]")
        artist_list.append(found)
    return artist_list


def search_songs_by_song_title(song_title: str) -> list[Song]:
    song_list: list[Song] = []
    res: SearchResult = connector_provider.get().search(
        query=song_title,
        artistCount=0,
        albumCount=0,
        songCount=20,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    msgproc.log(f"search_songs_by_song_title for [{song_title}] -> [{len(res.getSongs()) if res else 0}] songs")
    song: Song
    for song in res.getSongs():
        msgproc.log(f"search_songs_by_song_title for song_title [{song_title}] "
                    f"found song_id [{song.getId()}] "
                    f"title [{song.getTitle()}] "
                    f"album_id [{song.getAlbumId()}]")
        # we must load the album
        song_list.append(song)
    return song_list


def search_songs_by_artist(artist_name: str) -> list[Song]:
    verbose: bool = config.get_verbose_logging()
    song_list: list[Song] = []
    album_id_set: set[str] = set()
    song_id_set: set[str] = set()
    # get the artists by the provided name
    artist_list: list[Artist] = search_artist_by_artist_name(artist_name=artist_name)
    current_artist: Artist
    for current_artist in artist_list:
        if verbose:
            msgproc.log(f"search_songs_by_artist for artist_name [{artist_name}] "
                        f"found artist_id [{current_artist.getId()}] [{current_artist.getName()}]")
        # we must load the artist
        artist_res: Response[Artist] = connector_provider.get().getArtist(artist_id=current_artist.getId())
        if not artist_res or not artist_res.isOk():
            if verbose:
                msgproc.log(f"search_songs_by_artist could not retrieve artist by id [{current_artist.getId()}]")
            continue
        artist: Artist = artist_res.getObj()
        # get albums by that artist and append to result list
        artist_album_list: list[Album] = artist.getAlbumList()
        album: Album
        for album in artist_album_list:
            if album.getId() in album_id_set:
                continue
            album_id_set.add(album.getId())
            if verbose:
                msgproc.log(f"search_songs_by_artist for artist_name [{artist_name}] "
                            f"artist_id [{artist.getId()}] [{artist.getName()}] "
                            f"found album_id [{album.getId()}] "
                            f"title [{subsonic_util.get_album_name(album)}]")
            # we must load the album
            album_res: Response[Album] = connector_provider.get().getAlbum(albumId=album.getId())
            if not album_res or not album_res.isOk():
                if verbose:
                    msgproc.log(f"search_songs_by_artist could not retrieve album by id [{album.getId()}]")
                continue
            # add the songs to the list
            song: Song
            for song in album_res.getObj().getSongs():
                if song.getId() in song_id_set:
                    continue
                song_id_set.add(song.getId())
                if verbose:
                    msgproc.log(f"search_songs_by_artist for artist_name [{artist_name}] "
                                f"artist_id [{artist.getId()}] [{artist.getName()}] "
                                f"album_id [{album.getId()}] "
                                f"title [{subsonic_util.get_album_name(album)}] "
                                f"adding song: [{song.getTitle()}]")
                song_list.append(song)
    return song_list[:config.get_config_param_as_int(constants.ConfigParam.SONG_SEARCH_LIMIT)]


def search_albums_by_album_title_using_api(album_title: str) -> list[Album]:
    verbose: bool = config.get_verbose_logging()
    album_list: list[Album] = []
    res: SearchResult = connector_provider.get().search(
        query=album_title,
        artistCount=0,
        albumCount=config.get_config_param_as_int(constants.ConfigParam.ALBUM_SEARCH_LIMIT),
        songCount=0,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    if verbose:
        msgproc.log(f"search_albums_by_album_title_using_api for [{album_title}] -> [{len(res.getAlbums()) if res else 0}] albums")
    album: Album
    for album in res.getAlbums():
        if verbose:
            msgproc.log(f"search_albums_by_album_title_using_api for album_title [{album_title}] "
                        f"found album_id [{album.getId()}] "
                        f"title [{subsonic_util.get_album_name(album)}]")
        album_list.append(album)
    return album_list[:config.get_config_param_as_int(constants.ConfigParam.ALBUM_SEARCH_LIMIT)]


def search_artist_by_name(
        artist_name: str,
        offset: int,
        count: int) -> list[ArtistIdNameCoverArt]:
    if (config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ALBUMS) and
            config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ALBUMS)):
        return search_artist_by_name_using_db(artist_name=artist_name, offset=offset, count=count)
    else:
        return search_artist_by_name_using_api(artist_name=artist_name, offset=offset, count=count)


def search_artist_by_name_using_db(artist_name: str, offset: int, count: int) -> list[ArtistIdNameCoverArt]:
    msgproc.log(f"search_artist_by_name_using_db for [{artist_name}] offset [{offset}] count [{count}] ...")
    result: list[ArtistIdNameCoverArt] = []
    artist_list: list[ArtistMetadata] = persistence.find_artist_metadata_by_name(
        artist_name=artist_name,
        offset=offset,
        count=count)
    if not artist_list or len(artist_list) == 0:
        return []
    # we avoid to show artist with no albums
    # those might still be artist on the server,
    # but clicking their entry would return nothing interesting
    # so I believe it's better to just skip them
    artist_list = [artist for artist in artist_list if artist.artist_album_count is not None and artist.artist_album_count > 0]
    # rank
    artist_list = search_result_rank.sort_artist_list_by_rank(
        search_value=artist_name,
        artist_list=artist_list)
    # limit
    artist_list = artist_list[0:min(config.get_config_param_as_int(constants.ConfigParam.ALBUM_SEARCH_LIMIT), len(artist_list))]
    curr: ArtistMetadata
    for curr in artist_list:
        result.append(ArtistIdNameCoverArt(
            artist_id=curr.artist_id,
            artist_name=curr.artist_name,
            cover_art=curr.artist_cover_art))
    return result


def search_artist_by_name_using_api(artist_name: str, offset: int, count: int) -> list[ArtistIdNameCoverArt]:
    artist_list: list[ArtistIdNameCoverArt] = []
    artist_id_set: set[str] = set()
    res: SearchResult = connector_provider.get().search(
        query=artist_name,
        artistOffset=offset,
        artistCount=count,
        albumCount=min(count, 20),
        songCount=min(count, 20),
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    if not res:
        # it's already over
        return artist_list
    msgproc.log(f"search_artist_by_name for [{artist_name}] -> "
                f"[{len(res.getArtists())}] artists "
                f"[{len(res.getAlbums())}] albums "
                f"[{len(res.getSongs())}] songs")
    # process artists
    loaded: Artist | None = None
    artist: Artist
    for artist in res.getArtists():
        if artist.getId() in artist_id_set:
            continue
        artist_id_set.add(artist.getId())
        loaded = subsonic_util.try_get_artist(artist_id=artist.getId())
        if loaded is not None:
            artist_list.append(ArtistIdNameCoverArt(
                artist_id=loaded.getId(),
                artist_name=loaded.getName(),
                cover_art=subsonic_util.get_artist_cover_art(artist=loaded)))
    # process albums
    album: Album
    for album in res.getAlbums():
        artist_id_list: list[str] = subsonic_util.get_album_artist_id_list_from_album(album=album)
        curr_artist_id: str
        for curr_artist_id in artist_id_list:
            if curr_artist_id in artist_id_set:
                continue
            artist_id_set.add(curr_artist_id)
            loaded = subsonic_util.try_get_artist(artist_id=curr_artist_id)
            if loaded:
                artist_list.append(ArtistIdNameCoverArt(
                    artist_id=loaded.getId(),
                    artist_name=loaded.getName(),
                    cover_art=subsonic_util.get_artist_cover_art(artist=loaded)))
    # process songs
    song: Song
    for song in res.getSongs():
        artist_occ: list[subsonic_util.ArtistsOccurrence] = subsonic_util.get_artists_in_song_or_album_by_artist_type(
            obj=song,
            item_key=constants.ItemKey.ALBUM_ARTISTS)
        artist_occ.extend(subsonic_util.get_artists_in_song_or_album_by_artist_type(
            obj=song,
            item_key=constants.ItemKey.ARTISTS))
        curr_occ: subsonic_util.ArtistsOccurrence
        for curr_occ in artist_occ:
            if curr_occ.artist_id in artist_id_set:
                continue
            artist_id_set.add(curr_occ.artist_id)
            loaded = subsonic_util.try_get_artist(artist_id=curr_occ.artist_id)
            if loaded:
                artist_list.append(ArtistIdNameCoverArt(
                    artist_id=loaded.getId(),
                    artist_name=loaded.getName(),
                    cover_art=subsonic_util.get_artist_cover_art(artist=loaded)))
    return artist_list


def search_albums_by_artist_using_api(artist_name: str) -> list[Album]:
    msgproc.log(f"search_albums_by_artist_using_api for artist_name [{artist_name}] ...")
    verbose: bool = config.get_verbose_logging()
    album_list: list[Album] = []
    album_id_set: set[str] = set()
    # get the artists.
    artist_list: list[Artist] = search_artist_by_artist_name(artist_name=artist_name)
    current_artist: Artist
    for current_artist in artist_list:
        if verbose:
            msgproc.log(f"search_albums_by_artist_using_api for artist_name [{artist_name}] "
                        f"found artist_id [{current_artist.getId()}] [{current_artist.getName()}]")
        # we must load the artist
        artist_res: Response[Artist] = connector_provider.get().getArtist(artist_id=current_artist.getId())
        if not artist_res or not artist_res.isOk():
            msgproc.log(f"search_albums_by_artist_using_api could not retrieve artist by id [{current_artist.getId()}]")
            continue
        artist: Artist = artist_res.getObj()
        # get albums by that artist and append to result list
        artist_album_list: list[Album] = artist.getAlbumList()
        album: Album
        for album in artist_album_list:
            if album.getId() in album_id_set:
                continue
            album_id_set.add(album.getId())
            if verbose:
                msgproc.log(f"search_albums_by_artist_using_api for artist_name [{artist_name}] "
                            f"artist_id [{artist.getId()}] [{artist.getName()}] "
                            f"found album_id [{album.getId()}] "
                            f"title [{subsonic_util.get_album_name(album)}]")
            album_list.append(album)
    return album_list[:config.get_config_param_as_int(constants.ConfigParam.ALBUM_SEARCH_LIMIT)]


@dispatcher.record('search')
def search(a):
    without_cache: bool = config.get_config_param_as_bool(constants.ConfigParam.SEARCH_WITHOUT_CACHE)
    msgproc.log(f"search: [{a}]")
    _initsubsonic()
    objid = a["objid"]
    entries = []
    # Run the search and build a list of entries in the expected format. See for example
    # ../radio-browser/radiotoentry for an example
    raw_value: str = a.get("value")
    value: str = raw_value if raw_value is not None and isinstance(raw_value, str) else ""
    field: str = a.get("field")
    offset: int = int(a.get("offset", "0"))
    count: int = a.get("count", config.get_config_param_as_int(constants.ConfigParam.SEARCH_LIMIT))
    objkind: str = a.get("objkind", None)
    origsearch: str = a.get("origsearch", None)
    msgproc.log(f"origsearch: [{origsearch}]")
    msgproc.log(f"value: [{value}]")
    msgproc.log(f"field: [{field}]")
    msgproc.log(f"objkind: [{objkind}]")
    msgproc.log(f"offset: [{offset}]")
    msgproc.log(f"count: [{count}]")
    # msgproc.log(f"Searching for [{value}] as [{field}] objkind [{objkind}] origsearch [{origsearch}] ...")
    if value is None or not value:
        # required, we return nothing if not set
        msgproc.log("search without a value results in an empty list")
        return _returnentries(entries, no_cache=without_cache)
    kind_specified: bool = objkind is not None and len(objkind) > 0
    field_specified: bool = field is not None and len(field) > 0
    value_specified: bool = value is not None and len(value) > 0
    album_as_container: bool = (config.get_config_param_as_bool(constants.ConfigParam.SEARCH_RESULT_ALBUM_AS_CONTAINER)
                                and not config.get_config_param_as_bool(constants.ConfigParam.DISABLE_NAVIGABLE_ALBUM))
    album_entry_options: dict[str, Any] = {}
    option_util.set_option(
        options=album_entry_options,
        option_key=OptionKey.APPEND_ARTIST_IN_ALBUM_TITLE,
        option_value=False)
    option_util.set_option(
        options=album_entry_options,
        option_key=OptionKey.SEARCH_RESULT,
        option_value=True)
    resultset_length: int = 0
    search_start: float = time.time()
    album_list: list[Album] | None = None
    if kind_specified and field_specified:
        msgproc.log(f"Both specified: kind [{objkind}] field [{field}]")
        if objkind == KindType.ALBUM:
            # looking for albums.
            if not value_specified:
                msgproc.log("A value must be specified")
                return []
            if SearchType.ARTIST.getName() == field:
                # looking for albums by artist
                album_list = search_albums_by_artist_using_api(artist_name=value)
                for current_album in album_list:
                    if album_as_container:
                        entries.append(entry_creator.album_to_navigable_entry(
                            objid=objid,
                            album=current_album))
                    else:
                        entries.append(entry_creator.album_to_entry(
                            objid=objid,
                            album=current_album,
                            options=album_entry_options))
                    resultset_length += 1
            elif SearchType.TRACK.getName() == field or SearchType.TITLE.getName() == field:
                # find albums by title
                album_list = search_albums_by_album_title_using_api(album_title=value)
                for current_album in album_list:
                    if album_as_container:
                        entries.append(entry_creator.album_to_navigable_entry(
                            objid=objid,
                            album=current_album))
                    else:
                        entries.append(entry_creator.album_to_entry(
                            objid=objid,
                            album=current_album,
                            options=album_entry_options))
                    resultset_length += 1
            else:
                msgproc.log(f"unimplemented search schema objkind [{objkind}] field [{field}]")
        elif objkind == KindType.TRACK:
            if not value_specified:
                msgproc.log("A value must be specified")
                return []
            # looking for tracks
            if SearchType.ARTIST.getName() == field:
                # looking for tracks by artist
                for current_song in search_songs_by_artist(artist_name=value):
                    entries.append(entry_creator.song_to_entry(
                        objid=objid,
                        song=current_song))
                    resultset_length += 1
            elif SearchType.TRACK.getName() == field or SearchType.TITLE.getName() == field:
                # looking for track by tracks
                for current_song in search_songs_by_song_title(song_title=value):
                    entries.append(entry_creator.song_to_entry(
                        objid=objid,
                        song=current_song))
                    resultset_length += 1
            else:
                msgproc.log(f"unimplemented search schema objkind [{objkind}] field [{field}]")
        elif objkind == KindType.ARTIST:
            if SearchType.TRACK.getName() == field or SearchType.TITLE.getName() == field:
                # we search artists by any title
                artist_list_by_track: list[ArtistIdNameCoverArt] = search_artist_by_name(
                    artist_name=value,
                    offset=offset,
                    count=count)
                #artist: ArtistIdNameCoverArt
                artist_display_data_by_track: dict[str, subsonic_util.ArtistDisplayData] = (
                    subsonic_util.load_artist_display_data(
                        artist_id_list=[x.artist_id for x in artist_list_by_track]))
                for artist in artist_list_by_track:
                    entries.append(entry_creator.artist_to_entry_raw(
                        objid=objid,
                        artist_id=artist.artist_id,
                        artist_entry_name=artist.artist_name if artist.artist_name else "",
                        artist_cover_art=artist.cover_art,
                        artist_display_data_dict=artist_display_data_by_track))
                    resultset_length += 1
            else:
                msgproc.log(f"unimplemented search schema objkind [{objkind}] field [{field}]")
        elif objkind == KindType.PLAYLIST:
            if SearchType.TRACK.getName() == field or SearchType.TITLE.getName() == field:
                # search playlist by title
                res: Response[Playlists] = connector_provider.get().getPlaylists()
                if not res or not res.isOk():
                    msgproc.log("search cannot load playlists")
                    return []
                pl_list: list[Playlist] = list(filter(
                    lambda x: value.lower() in x.getName().lower(),
                    res.getObj().getPlaylists()))
                ranked_pl_list: list[Playlist] = search_result_rank.sort_obj_by_rank(
                    obj_list=pl_list,
                    search_value=value,
                    key=lambda p: [p.getName()])
                curr_playlist: Playlist
                for curr_playlist in ranked_pl_list if ranked_pl_list else []:
                    entries.append(entry_creator.playlist_to_entry(
                        objid=objid,
                        playlist=curr_playlist))
            else:
                msgproc.log(f"unimplemented search schema objkind [{objkind}] field [{field}]")
        else:
            msgproc.log(f"unimplemented search schema objkind [{objkind}] field [{field}]")
    # if not kind_specified:
    elif field_specified:
        if SearchType.ALBUM.getName() == field:
            # search albums by specified value
            search_result_by_album: SearchResult = connector_provider.get().search(
                query=value,
                artistCount=0,
                songCount=0,
                albumCount=config.get_config_param_as_int(constants.ConfigParam.ALBUM_SEARCH_LIMIT),
                musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
            album_list = search_result_by_album.getAlbums()
            log_search_duration(search_type="album", what=value, how_many=len(album_list), start=search_start)
            for current_album in album_list:
                if album_as_container:
                    entries.append(entry_creator.album_to_navigable_entry(
                        objid=objid,
                        album=current_album))
                else:
                    entries.append(entry_creator.album_to_entry(
                        objid=objid,
                        album=current_album,
                        options=album_entry_options))
                resultset_length += 1
        elif SearchType.TRACK.getName() == field or SearchType.TITLE.getName() == field:
            # search tracks by specified value
            search_result_song_by_track: SearchResult = connector_provider.get().search(
                query=value,
                artistCount=0,
                songCount=config.get_config_param_as_int(constants.ConfigParam.SONG_SEARCH_LIMIT),
                albumCount=0,
                musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
            song_list_by_track: list[Song] = search_result_song_by_track.getSongs()
            log_search_duration(search_type="track", what=value, how_many=len(song_list_by_track), start=search_start)
            sorted_song_list_by_track: list[Song] = sort_song_list(song_list_by_track).getSongList()
            for current_song in sorted_song_list_by_track:
                entries.append(entry_creator.song_to_entry(
                    objid=objid,
                    song=current_song))
                resultset_length += 1
        elif SearchType.ARTIST.getName() == field:
            # search artists
            search_result_by_artist: SearchResult = connector_provider.get().search(
                query=value,
                artistCount=config.get_config_param_as_int(constants.ConfigParam.ARTIST_SEARCH_LIMIT),
                songCount=0,
                albumCount=0,
                musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
            artist_list_by_artist_name: list[Artist] = search_result_by_artist.getArtists()
            log_search_duration(search_type="artist", what=value, how_many=len(artist_list_by_artist_name), start=search_start)
            artist_display_data_by_artist_name: dict[str, subsonic_util.ArtistDisplayData] = (
                subsonic_util.load_artist_display_data(
                    artist_id_list=[x.getId() for x in artist_list_by_artist_name]))
            for current_artist in artist_list_by_artist_name:
                curr_roles: list[str] | None = current_artist.getItem().getByName("roles", [])
                msgproc.log(f"found artist [{current_artist.getName()}] "
                            f"with roles [{curr_roles}] "
                            f"artist art [{subsonic_util.get_artist_cover_art(current_artist)}]")
                entry_title: str = current_artist.getName()
                if curr_roles and len(curr_roles) > 0:
                    entry_title = f"{entry_title} [{', '.join(curr_roles)}]"
                if current_artist.getId() and config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_ID):
                    msgproc.log(f"Adding [{current_artist.getId()}] to [{entry_title}]")
                    entry_title = f"{entry_title} [{current_artist.getId()}]"
                artist_mb_id: str | None = subsonic_util.get_artist_musicbrainz_id(current_artist)
                if artist_mb_id and config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID):
                    msgproc.log(f"Adding [{artist_mb_id}] to [{entry_title}]")
                    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID_AS_PLACEHOLDER):
                        entry_title = f"{entry_title} [mb]"
                    else:
                        entry_title = f"{entry_title} [mb:{artist_mb_id}]"
                entries.append(entry_creator.artist_to_entry(
                    objid=objid,
                    artist=current_artist,
                    artist_display_data_dict=artist_display_data_by_artist_name))
                resultset_length += 1
    else:
        # objkind is set
        if SearchType.ALBUM.getName() == objkind:
            # search albums by specified value
            search_result: SearchResult = connector_provider.get().search(
                query=value,
                artistCount=0,
                songCount=0,
                albumCount=config.get_config_param_as_int(constants.ConfigParam.ALBUM_SEARCH_LIMIT),
                musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
            album_list = search_result.getAlbums()
            log_search_duration(search_type="album", what=value, how_many=len(album_list), start=search_start)
            current_album: Album
            filters: dict[str, str] = {}
            msgproc.log(f"search: filters = {filters}")
            for current_album in album_list:
                if album_as_container:
                    entries.append(entry_creator.album_to_navigable_entry(
                        objid=objid,
                        album=current_album))
                else:
                    entries.append(entry_creator.album_to_entry(
                        objid=objid,
                        album=current_album,
                        options=album_entry_options))
                resultset_length += 1
        elif SearchType.TRACK.getName() == objkind or SearchType.TITLE.getName() == objkind:
            # search tracks by specified value
            search_result_type_track: SearchResult = connector_provider.get().search(
                query=value,
                artistCount=0,
                songCount=config.get_config_param_as_int(constants.ConfigParam.SONG_SEARCH_LIMIT),
                albumCount=0,
                musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
            song_list: list[Song] = search_result_type_track.getSongs()
            log_search_duration(search_type="song", what=value, how_many=len(song_list), start=search_start)
            sorted_song_list: list[Song] = sort_song_list(song_list).getSongList()
            current_song: Song
            for current_song in sorted_song_list:
                entries.append(entry_creator.song_to_entry(
                    objid=objid,
                    song=current_song))
                resultset_length += 1
        elif SearchType.ARTIST.getName() == objkind:
            # search artists
            search_result_type_artist: SearchResult = connector_provider.get().search(
                query=value,
                artistCount=config.get_config_param_as_int(constants.ConfigParam.ARTIST_SEARCH_LIMIT),
                songCount=0,
                albumCount=0,
                musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
            artist_list: list[Artist] = search_result_type_artist.getArtists()
            log_search_duration(search_type="artist", what=value, how_many=len(artist_list), start=search_start)
            artist_display_data_by_objkind: dict[str, subsonic_util.ArtistDisplayData] = (
                subsonic_util.load_artist_display_data(
                    artist_id_list=[x.getId() for x in artist_list]))
            current_artist: Artist
            for current_artist in artist_list:
                roles: list[str] | None = current_artist.getItem().getByName("roles", [])
                msgproc.log(f"found artist [{current_artist.getName()}] "
                            f"with roles [{roles if roles else []}] "
                            f"artist art [{subsonic_util.get_artist_cover_art(current_artist)}]")
                entries.append(entry_creator.artist_to_entry(
                    objid=objid,
                    artist=current_artist,
                    artist_display_data_dict=artist_display_data_by_objkind))
                resultset_length += 1
    msgproc.log(f"Search for [{value}] as [{field}] with objkind [{objkind}] returned [{resultset_length}] entries -> [{len(entries)}]")
    return _returnentries(entries, no_cache=without_cache)


subsonic_init.subsonic_init()
msgproc.log("Subsonic running")
msgproc.mainloop()
