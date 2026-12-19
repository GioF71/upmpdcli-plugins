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
import glob
import json
import os
import pathlib
import shutil
import sqlite3
import threading
import time
from typing import Any, NamedTuple

import datetime_util
import upmplgutils

import album_util
import artist_from_album
import config
import connector_provider
import constants
import metadata_converter
import persistence
import subsonic_util
from album_metadata import AlbumMetadata
from album_property_key import (
    AlbumPropertyKey,
    AlbumPropertyKeyOccurrence,
    get_filtered_enabled_album_property_key_list,
)
from element_type import ElementType
from metadata_model import AlbumMetadataModel
from msgproc_provider import msgproc
from song_data_structures import SongArtistType
from song_info import SongInfo
from subsonic_connector.album import Album
from subsonic_connector.album_list import AlbumList
from subsonic_connector.artist import Artist
from subsonic_connector.internet_radio_stations import InternetRadioStations
from subsonic_connector.list_type import ListType
from subsonic_connector.music_folder import MusicFolder
from subsonic_connector.music_folders import MusicFolders
from subsonic_connector.response import Response
from subsonic_connector.search_result import SearchResult
from subsonic_connector.song import Song
from table_name import TableName


class InitException(Exception):
    """Raised when a Init error occurs."""


def get_image_cache_path_for_pruning(www_image_path: list[str]) -> str | None:
    # check cache dir
    cache_dir: str = upmplgutils.getUpnpWebDocRoot(constants.PluginConstant.PLUGIN_NAME.value)
    if not cache_dir:
        msgproc.log("Cache directory is not set, cannot allow pruning.")
        return None
    candidate: pathlib.Path = pathlib.Path(cache_dir)
    # does the path actually exist?
    if not candidate.exists() or not candidate.is_dir():
        msgproc.log(f"Invalid cache path [{candidate}], cannot allow pruning.")
        return None
    # is the provided argument a valid non-empty list?
    if not www_image_path or not isinstance(www_image_path, list) or len(www_image_path) == 0:
        msgproc.log("Value for www_image_path [{www_image_path}] is not a valid list, cannot allow pruning.")
        return None
    return subsonic_util.ensure_directory(
        upmplgutils.getUpnpWebDocRoot(constants.PluginConstant.PLUGIN_NAME.value),
        www_image_path)


def prune_cache(images_static_dir: str):
    now: float = time.time()
    # list directories
    file_count: int = 0
    deleted_count: int = 0
    max_age_seconds: int = config.get_config_param_as_int(constants.ConfigParam.CACHED_IMAGE_MAX_AGE_DAYS) * (24 * 60 * 60)
    for filename in glob.glob(f"{images_static_dir}/**/*", recursive=True):
        filename_path = os.path.normpath(filename)
        file_count += 1
        time_diff_sec: float = now - os.path.getmtime(filename_path)
        if time_diff_sec >= float(max_age_seconds):
            os.remove(filename_path)
            deleted_count += 1
    msgproc.log(f"Deleted [{deleted_count}] cached images out of [{file_count}]")


def subsonic_init():
    msgproc.log(f"Subsonic [{constants.PluginConstant.PLUGIN_RELEASE.value}] Initializing ...")
    # display element_type(s)
    et: ElementType
    for et in ElementType:
        msgproc.log(f"{ElementType.__name__} [{et.name}] -> [{et.element_name}]")
    # display configuration
    curr: constants.ConfigParam
    for curr in sorted(constants.ConfigParam, key=lambda x: x.key):
        v: str | None = config.get_config_param_as_str(curr, allow_non_str=True)
        msgproc.log(f"Config param [{curr.key}] -> [{v}]")
        # warn when a config parameter is set to a deprecated value
        if curr.deprecated is not None and curr.deprecated(v):
            msgproc.log(f"WARNING: config param [{curr.key}] has deprecated value [{v}]")
    init_success: bool = False
    try:
        cache_dir: str = upmplgutils.getcachedir(constants.PluginConstant.PLUGIN_NAME.value)
        msgproc.log(f"Cache dir for [{constants.PluginConstant.PLUGIN_NAME.value}] is "
                    f"[{cache_dir}]")
        db_version: str | None = persistence.get_db_version()
        msgproc.log(f"DB version for [{constants.PluginConstant.PLUGIN_NAME.value}] is "
            f"[{db_version if db_version is not None else 'None'}]")
        persistence.purge_spurious_caches()
        # display enabled/disabled album property keys
        enabled_album_property_key_list: list[AlbumPropertyKey] = config.get_enabled_album_property_key_list()
        disabled_album_property_key_list: list[AlbumPropertyKey] = [x for x in AlbumPropertyKey if x not in enabled_album_property_key_list]
        msgproc.log(f"subsonic_init enabled album property keys ([{len(enabled_album_property_key_list)}]) -> "
                    f"[{[k.property_key for k in enabled_album_property_key_list]}]")
        msgproc.log(f"subsonic_init disabled album property keys ([{len(disabled_album_property_key_list)}]) -> "
                    f"[{[k.property_key for k in disabled_album_property_key_list]}]")
        # only delete unknown album property keys
        known_key_list: list[str] = [x.property_key for x in AlbumPropertyKey]
        del_unknown: int = persistence.purge_unknown_album_properties(valid_property_key_list=known_key_list)
        msgproc.log(f"subsonic_init purge_unknown_album_properties deleted [{del_unknown}] records")
        # show music folders
        res_mf: Response[MusicFolders] = connector_provider.get().getMusicFolders()
        if res_mf and res_mf.isOk():
            curr_mf: MusicFolder
            for curr_mf in res_mf.getObj().getMusicFolders():
                msgproc.log(f"Music Folder [{curr_mf.getId()}] [{curr_mf.getName()}]")
        maybe_purge_id_cache()
        check_supports()
        detect_anomalies()
        if config.get_config_param_as_bool(constants.ConfigParam.EXECUTE_VACUUM):
            persistence.do_vacuum()
        # execute initial caching in its separate thread
        initial_caching()
        if config.getWebServerDocumentRoot():
            msgproc.log("WebServer is enabled ...")
            path_images_static: list[str] = config.get_webserver_path_images_static()
            images_static_dir: str = subsonic_util.ensure_directory(
                config.getWebServerDocumentRoot(),
                path_images_static)
            msgproc.log(f"Directory for static images [{images_static_dir}] available.")
            path_images_subsonic: list[str] = config.get_webserver_path_images_cache()
            images_cached_dir: str = subsonic_util.ensure_directory(
                config.getWebServerDocumentRoot(),
                path_images_subsonic)
            msgproc.log(f"Directory for cached images [{images_cached_dir}] available.")
            pkg_datadir: Any | None = upmplgutils.getOptionValue('pkgdatadir')
            # pkg_datadir is expected to be non empty
            if not pkg_datadir:
                raise InitException("pkg_datadir cannot be empty")
            pkg_datadir = str(pkg_datadir)
            msgproc.log(f"pkg_datadir: [{pkg_datadir}]")
            src_path: str = (f"{pkg_datadir}/cdplugins/{constants.PluginConstant.PLUGIN_NAME.value}")
            src_static_images_path: str = f"{src_path}/images/static"
            for img in ["unknown-artist.jpg", "unknown-cover.jpg"]:
                msgproc.log(f"subsonic_init copying [{img}] to [{images_static_dir}] ...")
                shutil.copyfile(f"{src_static_images_path}/{img}",
                                f"{images_static_dir}/{img}")
                msgproc.log(f"subsonic_init copied [{img}] to [{images_static_dir}].")
        else:
            msgproc.log("WebServer not available")
        init_success = True
    except Exception as e:  # noqa: BLE001
        msgproc.log(f"Subsonic [{constants.PluginConstant.PLUGIN_RELEASE.value}] "
                    f"Initialization failed [{e}]")
    if config.get_config_param_as_bool(constants.ConfigParam.ENABLE_CACHED_IMAGE_AGE_LIMIT):
        prune_path: str | None = get_image_cache_path_for_pruning(config.get_webserver_path_images_cache())
        if prune_path:
            msgproc.log(f"Pruning image cache at path [{prune_path}] ...")
            prune_cache(images_static_dir=prune_path)
            msgproc.log(f"Pruned image cache at path [{prune_path}].")
    else:
        msgproc.log("Image pruning disabled.")
    msgproc.log(f"Subsonic [{constants.PluginConstant.PLUGIN_RELEASE.value}] "
                f"Initialization success: [{init_success}]")


def _self_test():
    if not config.get_config_param_as_bool(constants.ConfigParam.ENABLE_SELF_TESTING):
        return
    # try to load the initial page of the album browser feature
    _self_test_album_browser()


def _self_test_album_browser():
    def msgproc_log(msg: str):
        msgproc.log(f"_self_test_album_browser {msg}")
    preload_start: float = time.time()
    enabled_album_property_key_list: list[AlbumPropertyKey] = get_filtered_enabled_album_property_key_list()
    # hide those that should be initially not visible
    enabled_album_property_key_list = [x for x in enabled_album_property_key_list if not x.hidden_initially]
    property_key_list: list[str] = [x.property_key for x in enabled_album_property_key_list]
    msgproc_log(f"running with keys [{property_key_list}] ...")
    lst_occ: list[AlbumPropertyKeyOccurrence] = persistence.get_album_property_key_occurence_list(
        condition_list=[],
        property_key_list=property_key_list)
    msgproc_log(f"get_album_property_key_occurence_list returned [{len(lst_occ)}] records")
    preload_elapsed: float = time.time() - preload_start
    msgproc_log(f"executed in [{preload_elapsed:.3f}]")

def detect_anomalies():
    # detect_multiple_artists()
    pass


def check_supports():
    check_supports_highest()
    check_supports_internet_radios()


def check_supports_highest():
    # see if there is support for highest in getAlbumLists2
    supported: bool = False
    try:
        res: Response[AlbumList] = connector_provider.get().getAlbumList(
            ltype=ListType.HIGHEST,
            size=1,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        if res and res.isOk():
            # supported!
            supported = True
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"check_supports_highest highest not supported [{type(ex)}] [{ex}]")
    msgproc.log(f"highest type in getAlbumList supported: [{'yes' if supported else 'no'}]")
    if not supported:
        config.album_list_by_highest_supported = False


def check_supports_internet_radios():
    # see if there is support for highest in getAlbumLists2
    supported: bool = False
    try:
        res: Response[InternetRadioStations] = connector_provider.get().getInternetRadioStations()
        if res and res.isOk():
            # supported!
            supported = True
    except Exception as ex:  # noqa: BLE001
        msgproc.log(f"check_supports_highest highest not supported [{type(ex)}] [{ex}]")
    msgproc.log(f"Internet Radio stations supported: [{'yes' if supported else 'no'}]")
    if not supported:
        config.internet_radio_stations_supported = False


class PreloadedAlbum(NamedTuple):
    album_id: str
    song_count: int
    album: Album
    album_comment: str | None


class PreloadAlbumsResult:

    def __init__(self):
        self.__albums: dict[str, PreloadedAlbum] = {}

    def add_album(self, album: PreloadedAlbum):
        self.__albums[album.album_id] = album

    def get_album(self, album_id: str) -> PreloadedAlbum | None:
        return self.__albums.get(album_id, None)

    @property
    def album_count(self) -> int:
        return len(self.__albums)


def get_loaded_song_list(loaded_by_album_id: dict[str, list[Song]], album_id: str) -> list[Song]:
    existing: list[Song] | None = loaded_by_album_id.get(album_id, None)
    if existing is None:
        existing = []
        loaded_by_album_id[album_id] = existing
    return existing


def preload_songs(counter: int, preload_albums_result: PreloadAlbumsResult, provided_connection: sqlite3.Connection | None = None):
    def msgproc_log(msg: str):
        msgproc.log(f"preload_songs {msg}")
    msgproc_log(f"starting with counter = [{counter}] ...")
    msgproc_log("starting ...")
    verbose_logging: bool = config.get_verbose_logging()
    preload_verbose_logging: bool = (verbose_logging and
                                     config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_VERBOSE_LOGGING))
    start: float = time.time()
    preload_start: datetime.datetime = datetime_util.now()
    song_offset: int = 0
    total_stored: int = 0
    req_count: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_SEARCH_SIZE)
    log_every: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_LOG_EVERY_N_SEARCHES)
    insert_count: int = 0
    update_count: int = 0
    skip_count: int = 0
    album_id_set: set[str] = set()
    missing_album_id_set: set[str] = set()
    loaded_by_album_id: dict[str, list[Song]] = {}
    song_count_by_album_id: dict[str, int] = {}
    matched_album_count: int = 0
    iteration_count: int = 0
    while True:
        res: SearchResult = connector_provider.get().search(
            query="",
            songCount=req_count,
            songOffset=song_offset,
            artistCount=0,
            albumCount=0,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        iteration_count += 1
        retrieved: int = len(res.getSongs())
        connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
        song: Song
        cnt: int = 0
        for song in res.getSongs():
            album_exists: bool = song.getAlbumId() in album_id_set
            if not album_exists and song.getAlbumId() not in missing_album_id_set:
                # try loading.
                album_md: AlbumMetadata | None = persistence.get_album_metadata(
                    album_id=song.getAlbumId(),
                    connection=connection)
                if album_md:
                    album_id_set.add(song.getAlbumId())
                    album_exists = True
                else:
                    missing_album_id_set.add(song.getAlbumId())
            cnt += 1
            if not album_exists:
                msgproc.log(f"Skipping song [{song.getId()}] (missing album [{song.getAlbumId()}])")
                skip_count += 1
                continue
            if preload_verbose_logging:
                msgproc_log(f"for [{song.getId()}] "
                            f"[{cnt}] of [{retrieved}] ([{cnt + song_offset}])...")
            song_save_mode: persistence.SaveMode | None = None
            try:
                _, song_save_mode = persistence.save_song_metadata(
                    song_metadata=metadata_converter.build_song_metadata(song=song),
                    context="preload",
                    connection=connection,
                    do_commit=False)
            except Exception as ex:  # noqa: BLE001
                msgproc_log(f"error while saving song_id [{song.getId()}] [{type(ex)}] [{ex}]")
            if preload_verbose_logging:
                msgproc_log(f"saved song_id [{song.getId()}] as [{song_save_mode}]")
            if song_save_mode is None:
                raise InitException(f"Invalid mode [{song_save_mode}]")
            if song_save_mode == persistence.SaveMode.INSERTED:
                insert_count += 1
            elif song_save_mode == persistence.SaveMode.UPDATED:
                update_count += 1
            persistence.save_song_album_artist_list(
                song_id=song.getId(),
                album_id=song.getAlbumId(),
                song_album_artist_list=subsonic_util.get_song_artists_by_type(
                    song=song,
                    song_artist_type=SongArtistType.SONG_ALBUM_ARTIST),
                connection=connection,
                do_commit=False)
            persistence.save_song_artist_list(
                song_id=song.getId(),
                album_id=song.getAlbumId(),
                song_artist_list=subsonic_util.get_song_artists_by_type(
                    song=song,
                    song_artist_type=SongArtistType.SONG_ARTIST),
                connection=connection,
                do_commit=False)
            persistence.save_song_contributor_list(
                song_id=song.getId(),
                album_id=song.getAlbumId(),
                song_contributor_list=subsonic_util.get_song_contributors(song=song, include_song_artist=False),
                connection=connection,
                do_commit=False)
            loaded_list: list[Song] = get_loaded_song_list(loaded_by_album_id=loaded_by_album_id, album_id=song.getAlbumId())
            loaded_list.append(song)
            curr_album_song_count: int = (song_count_by_album_id[song.getAlbumId()] + 1
                                          if song.getAlbumId() in song_count_by_album_id else 1)
            song_count_by_album_id[song.getAlbumId()] = curr_album_song_count
            preloaded_album: PreloadedAlbum | None = preload_albums_result.get_album(song.getAlbumId()) if preload_albums_result else None
            if preloaded_album and preloaded_album.song_count == curr_album_song_count:
                # song count for album complete, actions?
                # about time to get album_metadata
                album_metadata: AlbumMetadata | None = persistence.get_album_metadata(
                    album_id=preloaded_album.album_id,
                    connection=connection)
                # should definitely exist
                # we might want to update album_metadata with information we can collection now that we have tracks
                # but before we use album_metadata for mappings (like groupings)
                pre_update_dict: dict[AlbumMetadataModel, Any] = {}
                # we recalculate album_comment
                album_comment: str | None = subsonic_util.calc_album_comment(song_list=loaded_list)
                if album_metadata is not None and album_comment != preloaded_album.album_comment:
                    album_metadata.set_value(album_metadata_model=AlbumMetadataModel.ALBUM_COMMENT, value=album_comment)
                    pre_update_dict[AlbumMetadataModel.ALBUM_COMMENT] = album_comment
                # others to be recalculated?
                # we update album_metadata on db if any value is different
                # conditions for an update?
                # update if pre_update_dict has at least one key
                if len(pre_update_dict) > 0:
                    persistence.update_album_metadata_table(
                        album_id=song.getAlbumId(),
                        values=pre_update_dict,
                        connection=connection,
                        do_commit=False)
                # build album properties using songs
                album_properties: dict[str, list[Any]] = subsonic_util.build_album_properties_from_songs(
                    album=preloaded_album.album,
                    song_list=loaded_list,
                    album_metadata=album_metadata)
                # filter album properties based on keys in the enumerated AlbumPropertyKey
                album_properties = {k: v for k, v in album_properties.items() if k in [x.property_key for x in AlbumPropertyKey]}
                persistence.save_album_properties(
                    album_id=song.getAlbumId(),
                    properties=album_properties,
                    connection=connection,
                    do_commit=False)
                # update album metadata?
                # Some values come from album properties
                upd_dict: dict[AlbumMetadataModel, Any] = subsonic_util.convert_album_properties(album_properties=album_properties)
                # calculate or use existing album quality badge
                quality_badge: str | None = upd_dict.get(AlbumMetadataModel.QUALITY_BADGE, None)
                if quality_badge is None or len(quality_badge) == 0:
                    # recalculate from song list
                    msgproc_log(f"recalculating quality badge for album_id [{preloaded_album.album_id}]")
                    quality_badge = subsonic_util.calc_song_list_quality_badge(song_list=loaded_list)
                upd_dict[AlbumMetadataModel.QUALITY_BADGE] = quality_badge
                # average bitrate
                song_info_list: list[SongInfo] = subsonic_util.get_song_info_list(song_list=loaded_list)
                average_bitrate: int | None = subsonic_util.get_avg_bitrate_int(song_info_list=song_info_list)
                if average_bitrate is not None:
                    upd_dict[AlbumMetadataModel.ALBUM_AVERAGE_BITRATE] = average_bitrate
                # replaygain is calculated from song list, if available
                calculated_replaygain: float | None = subsonic_util.get_album_replaygain(song_list=loaded_list)
                upd_dict[AlbumMetadataModel.ALBUM_REPLAY_GAIN] = calculated_replaygain
                # calculate album track quality summary
                album_track_quality_summary: str | None = subsonic_util.calc_song_quality_summary(song_list=loaded_list)
                # msgproc.log(f"init album_track_quality_summary for album_id [{preloaded_album.album_id}] -> [{album_track_quality_summary}]")
                upd_dict[AlbumMetadataModel.ALBUM_TRACK_QUALITY_SUMMARY] = album_track_quality_summary
                # album replay gain
                upd_dict[AlbumMetadataModel.ALBUM_REPLAY_GAIN] = subsonic_util.get_album_replaygain(song_list=loaded_list)
                # update album path
                album_path: list[str] = album_util.get_album_path_list_by_song_list(song_list=loaded_list)
                upd_dict[AlbumMetadataModel.ALBUM_PATH] = json.dumps(album_path)
                # update album comment using comment from tracks
                upd_dict[AlbumMetadataModel.ALBUM_COMMENT] = subsonic_util.calc_album_comment(song_list=loaded_list)
                # album groupings
                grouping_list: list[str] = subsonic_util.get_album_groupings(album=preloaded_album.album, album_metadata=album_metadata)
                upd_dict[AlbumMetadataModel.ALBUM_GROUPING] = json.dumps(grouping_list) if grouping_list is not None and len(grouping_list) > 0 else None
                if len(upd_dict) > 0:
                    persistence.update_album_metadata_table(
                        album_id=song.getAlbumId(),
                        values=upd_dict,
                        connection=connection,
                        do_commit=False)
                    # we are finished with this album,
                    # so we don't need to update the local "album_metadata" variable anymore
                    # it's on db so available for next use
                # purge from loaded_by_album_id
                del loaded_by_album_id[song.getAlbumId()]
                matched_album_count += 1
        total_stored += retrieved
        # commit for every slice of entries
        persistence.commit(connection=connection)
        # close connection if it was not provided
        if provided_connection == None:
            connection.close()
        # allow main thread
        _yield()
        if iteration_count % log_every == 0:
            msgproc_log(f"stored [{total_stored}] "
                        f"ins:[{insert_count}] "
                        f"upd:[{update_count}] "
                        f"skp:[{skip_count}] "
                        f"completed albums [{matched_album_count}/{preload_albums_result.album_count}]")
        if (retrieved < req_count):
            # finished.
            break
        song_offset += retrieved
    # pruning phase
    ext_connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
    count_before_prune: int = persistence.get_table_count(
        table_name=TableName.ALBUM_METADATA_V1,
        connection=ext_connection)
    prune_count: int = persistence.prune_song_metadata(
        update_timestamp=preload_start,
        connection=ext_connection,
        do_commit=False)
    # commit latest cleanup operations
    persistence.commit(connection=ext_connection)
    # close connection if it was not provided
    if provided_connection == None:
        ext_connection.close()
    elapsed: float = time.time() - start
    per_sec: float = float(total_stored) / elapsed
    msgproc_log(f"loaded [{total_stored}] "
                f"count_before_prune [{count_before_prune}] "
                f"pruned [{prune_count}] "
                f"completed albums [{matched_album_count}/{preload_albums_result.album_count}] "
                f"in [{elapsed:.3f}] "
                f"[{per_sec:.3f}] songs/sec")


class _PreloadArtistsResultEntry(NamedTuple):
    artist_id: str
    artist_musicbrainz_id: str | None


def preload_albums(
        counter: int,
        artist_info_dict: dict[str, _PreloadArtistsResultEntry],
        provided_connection: sqlite3.Connection | None = None) -> PreloadAlbumsResult:
    def msgproc_log(msg: str):
        msgproc.log(f"preload_albums {msg}")
    msgproc_log(f"starting with counter = [{counter}] ...")
    result: PreloadAlbumsResult = PreloadAlbumsResult()
    verbose_logging: bool = config.get_verbose_logging()
    preload_verbose_logging: bool = (verbose_logging and
                                     config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_VERBOSE_LOGGING))
    start: float = time.time()
    preload_start: datetime.datetime = datetime_util.now()
    album_offset: int = 0
    total_stored: int = 0
    req_count: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_SEARCH_SIZE)
    log_every: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_LOG_EVERY_N_SEARCHES)
    insert_count: int = 0
    update_count: int = 0
    iteration_count: int = 0
    while True:
        res: SearchResult = connector_provider.get().search(
            query="",
            albumCount=req_count,
            albumOffset=album_offset,
            artistCount=0,
            songCount=0,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        iteration_count += 1
        retrieved: int = len(res.getAlbums())
        connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
        for cnt, album in enumerate(res.getAlbums(), start=1):
            album_metadata: AlbumMetadata | None = None
            if preload_verbose_logging:
                msgproc_log(f"for [{album.getId()}] "
                            f"[{cnt}] of [{retrieved}] ([{cnt + album_offset}])...")
            album_artists_lst: list[dict[str, Any]] = album.getItem().getListByName(constants.ItemKey.ALBUM_ARTISTS.value, [])
            has_album_artist: bool = album_artists_lst is not None and len(album_artists_lst) > 0
            if has_album_artist:
                msgproc_log(f"WARNING album [{album.getId()}] "
                            f"has [{constants.ItemKey.ALBUM_ARTISTS.value}] unexpectedly")
            song_save_mode: persistence.SaveMode | None = None
            try:
                current_album_metadata: persistence.AlbumMetadata | None = persistence.get_album_metadata(
                    album_id=album.getId(),
                    connection=connection)
                album_metadata = metadata_converter.build_album_metadata(
                        album=album,
                        current_metadata=current_album_metadata)
                # anything else to save here, using previously loaded information?
                album_artist_id: str | None = album.getArtistId()
                artist_info: _PreloadArtistsResultEntry | None = (artist_info_dict.get(album_artist_id, None)
                                                                  if album_artist_id else None)
                artist_mb_id: str | None = artist_info.artist_musicbrainz_id if artist_info else None
                album_metadata.set_value(album_metadata_model=AlbumMetadataModel.ALBUM_ARTIST_MB_ID, value=artist_mb_id)
                _, song_save_mode = persistence.save_album_metadata(
                    album_metadata=album_metadata,
                    context="preload",
                    connection=connection,
                    do_commit=False)
            except Exception as ex:  # noqa: BLE001
                msgproc_log(f"error while saving album_id [{album.getId()}] [{type(ex)}] [{ex}]")
            if song_save_mode is None:
                raise InitException(f"Invalid mode [{song_save_mode}]")
            if song_save_mode == persistence.SaveMode.INSERTED:
                insert_count += 1
            elif song_save_mode == persistence.SaveMode.UPDATED:
                update_count += 1
            album_properties = subsonic_util.build_album_properties(
                album=album,
                album_metadata=album_metadata)
            # filter properties based on enumerated AlbumPropertyKey
            album_properties = {k: v for k, v in album_properties.items() if k in [x.property_key for x in AlbumPropertyKey]}
            # save properties
            persistence.save_album_properties(
                album_id=album.getId(),
                properties=album_properties,
                connection=connection,
                do_commit=False)
            # update album artists
            album_artist_list: list[artist_from_album.ArtistFromAlbum] = subsonic_util.get_artists_from_album(album=album)
            aar: int = persistence.update_album_artists(
                    album_id=album.getId(),
                    album_artists=album_artist_list,
                    connection=connection,
                    do_commit=False)
            # update album discs
            album_discs: list[subsonic_util.DiscTitle] = subsonic_util.get_disc_titles_from_album(album=album)
            ad: int = persistence.update_album_discs(
                album_id=album.getId(),
                album_discs=album_discs,
                connection=connection,
                do_commit=False)
            # genres
            album_genres: list[str] = subsonic_util.get_album_genres(
                album=album,
                album_metadata=album_metadata)
            ag: int = persistence.update_album_genres(
                    album_id=album.getId(),
                    album_genres=album_genres,
                    connection=connection,
                    do_commit=False)
            # record_labels
            album_record_labels: list[str] = subsonic_util.get_album_record_label_names(album=album)
            arl: int = persistence.update_album_record_labels(
                album_id=album.getId(),
                album_record_labels=album_record_labels,
                connection=connection,
                do_commit=False)
            # moods
            album_moods: list[str] = subsonic_util.get_album_moods(album=album)
            am: int = persistence.update_album_moods(
                album_id=album.getId(),
                album_moods=album_moods,
                connection=connection,
                do_commit=False)
            # release_types
            release_types: list[str] = subsonic_util.get_album_release_types(
                album=album,
                print_function=lambda x: msgproc.log(x)).types
            art: int = persistence.update_album_release_types(
                album_id=album.getId(),
                album_release_types=release_types,
                connection=connection,
                do_commit=False)
            result.add_album(album=PreloadedAlbum(
                album_id=album.getId(),
                song_count=album.getSongCount(),
                album=album,
                album_comment=album_metadata.album_comment if album_metadata else None))
            if preload_verbose_logging:
                msgproc_log(f"saved album_id [{album.getId()}] "
                            f"artists [{aar}] "
                            f"discs [{ad}] "
                            f"genres [{ag}] "
                            f"record labels [{arl}] "
                            f"moods [{am}] "
                            f"release types [{art}]")
        total_stored += retrieved
        if iteration_count % log_every == 0:
            msgproc_log(f"stored [{total_stored}] "
                        f"ins [{insert_count}] "
                        f"upd [{update_count}])")
        # commit for every slice of entries
        persistence.commit(connection=connection)
        # close connection if it was not provided
        if provided_connection == None:
            connection.close()
        if (retrieved < req_count):
            # finished.
            break
        album_offset += retrieved
        # allow main thread
        _yield()
    # get count after loading entries
    ext_connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
    count_before_prune: int = persistence.get_table_count(
        table_name=TableName.ALBUM_METADATA_V1,
        connection=ext_connection)
    # prune
    prune_count: int = persistence.prune_album_metadata(
        update_timestamp=preload_start,
        connection=ext_connection,
        do_commit=False)
    persistence.commit(connection=ext_connection)
    if provided_connection == None:
        ext_connection.close()
    elapsed: float = time.time() - start
    per_sec: float = float(total_stored) / elapsed
    msgproc_log(f"loaded [{total_stored}] "
                f"count_before_prune [{count_before_prune}] "
                f"pruned [{prune_count}] "
                f"in [{elapsed:.3f}] "
                f"[{per_sec:.3f}] albums/sec")
    return result


def preload_artists(counter: int, provided_connection: sqlite3.Connection | None = None) -> dict[str, _PreloadArtistsResultEntry]:
    def msgproc_log(msg: str):
        msgproc.log(f"preload_artists {msg}")
    res: dict[str, _PreloadArtistsResultEntry] = {}
    msgproc_log(f"starting with counter = [{counter}] ...")
    start: float = time.time()
    preload_start: datetime.datetime = datetime_util.now()
    msgproc_log("connection created ...")
    artist_offset: int = 0
    total_stored: int = 0
    req_count: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_SEARCH_SIZE)
    log_every: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_LOG_EVERY_N_SEARCHES)
    iteration_count: int = 0
    while True:
        search_res: SearchResult = connector_provider.get().search(
            query="",
            artistCount=req_count,
            artistOffset=artist_offset,
            albumCount=0,
            songCount=0,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        iteration_count += 1
        retrieved: int = len(search_res.getArtists())
        cn: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
        artist: Artist
        for artist in search_res.getArtists():
            res[artist.getId()] = _PreloadArtistsResultEntry(
                artist_id=artist.getId(),
                artist_musicbrainz_id=subsonic_util.get_artist_musicbrainz_id(artist=artist))
            artist_name: str = artist.getName()
            if artist_name is None or len(artist_name) == 0:
                msgproc_log(f"*** WARN *** Artist [{artist.getId()}] has empty name!")
            artist_sort_name: str | None = subsonic_util.get_artist_sort_name(artist=artist)
            if artist_sort_name is None or len(artist_sort_name) == 0:
                msgproc_log(f"*** WARN *** Artist [{artist.getId()}] has empty sort name!")
            artist_roles: list[str] = subsonic_util.get_artist_roles(artist=artist)
            artist_metadata: persistence.ArtistMetadata = metadata_converter.build_artist_metadata(artist=artist)
            persistence.save_artist_metadata(
                artist_metadata=artist_metadata,
                connection=cn,
                do_commit=False)
            persistence.update_artist_roles(
                artist_id=artist.getId(),
                artist_roles=artist_roles,
                connection=cn,
                do_commit=False)
        total_stored += retrieved
        if iteration_count % log_every == 0:
            msgproc_log(f"stored [{total_stored}]) artists")
        # commit for every slice of entries
        persistence.commit(connection=cn)
        # close connection if it was not provided
        if provided_connection == None:
            cn.close()
        if (retrieved < req_count):
            # finished.
            break
        artist_offset += retrieved
        # allow main thread
        _yield()
    # prune
    connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
    prune_count: int = persistence.prune_artist_metadata(
        update_timestamp=preload_start,
        connection=connection,
        do_commit=False)
    persistence.commit(connection=connection)
    if provided_connection == None:
        connection.close()
    elapsed: float = time.time() - start
    per_sec: float = float(total_stored) / elapsed
    msgproc.log(f"preload_artists stored [{total_stored}] "
                f"pruned [{prune_count}] "
                f"in [{elapsed:.3f}] "
                f"[{per_sec:.3f}] artists/sec")
    return res


def initial_caching():
    preload_artists_enabled: bool = config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ARTISTS)
    preload_albums_enabled: bool = preload_artists_enabled and config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ALBUMS)
    preload_songs_enabled: bool = preload_albums_enabled and config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_SONGS)
    if preload_artists_enabled or preload_albums_enabled or preload_songs_enabled:
        msgproc.log(f"initial_caching starting with "
                    f"preload_artists [{preload_artists_enabled}] "
                    f"preload_albums [{preload_albums_enabled}] "
                    f"preload_songs [{preload_songs_enabled}]")
        thread = threading.Thread(target=initial_caching_executor)
        # Start it
        thread.start()
    else:
        msgproc.log("initial_caching not enabled")


def _yield():
    yield_msec_int: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_YIELD_MILLISEC)
    yield_msec: float = float(yield_msec_int) / 1000_0.0
    time.sleep(yield_msec)


def initial_caching_executor():
    preload_interval: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_INTERVAL_SEC)
    msgproc.log(f"preloading_worker interval [{preload_interval}] seconds")
    counter: int = 0
    while True:
        if (counter > 0 or not config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_SKIP_FIRST)):
            msgproc.log(f"Executing iteration [{counter}] ...")
            initial_caching_executor_iteration(counter=counter)
        else:
            msgproc.log(f"Skipped iteration [{counter}].")
        counter += 1
        # run self test once
        if counter == 1:
            _self_test()
        time.sleep(preload_interval)


def initial_caching_executor_iteration(counter: int):
    preload_success: bool = True
    preload_start: float = time.time()
    initial_caching_start: datetime.datetime = datetime_util.now()
    preload_max_delta_sec: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_MAX_DELTA_SEC)
    preload_artists_enabled: bool = config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ARTISTS)
    preload_albums_enabled: bool = preload_artists_enabled and config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ALBUMS)
    preload_songs_enabled: bool = preload_albums_enabled and config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_SONGS)
    msgproc.log(f"initial_caching preload artists [{preload_artists_enabled}] "
                f"preload albums [{preload_albums_enabled}] "
                f"preload songs [{preload_songs_enabled}]")
    artist_info_dict: dict[str, _PreloadArtistsResultEntry] = {}
    oldest: datetime.datetime | None
    if preload_artists_enabled:
        oldest = None if counter > 0 else persistence.get_oldest_metadata(table_name=TableName.ARTIST_METADATA_V1)
        artist_initial_count: int = persistence.get_table_count(
            table_name=TableName.ARTIST_METADATA_V1)
        msgproc.log(f"initial_caching {TableName.ARTIST_METADATA_V1.value} "
                    f"current count [{artist_initial_count}] "
                    f"oldest [{oldest}]")
        if oldest is None or (initial_caching_start - oldest).total_seconds() > preload_max_delta_sec:
            try:
                artist_info_dict = preload_artists(counter=counter, provided_connection=None)
            except Exception as ex:  # noqa: BLE001
                msgproc.log(f"preload_artists failed [{type(ex)}] [{ex}]")
        else:
            msgproc.log("initial_caching skipping preload_artists because "
                        f"start - oldest [{(initial_caching_start - oldest).total_seconds()}] <= "
                        f"max_delta [{preload_max_delta_sec}]")
    preload_albums_result: PreloadAlbumsResult = PreloadAlbumsResult()
    if preload_albums_enabled:
        oldest = None if counter > 0 else persistence.get_oldest_metadata(table_name=TableName.ALBUM_METADATA_V1)
        album_initial_count: int = persistence.get_table_count(table_name=TableName.ALBUM_METADATA_V1)
        msgproc.log(f"initial_caching {TableName.ALBUM_METADATA_V1.value} "
                    f"current count [{album_initial_count}] "
                    f"oldest [{oldest}]")
        if oldest is None or (initial_caching_start - oldest).total_seconds() > preload_max_delta_sec:
            try:
                preload_albums_result = preload_albums(
                    counter=counter,
                    artist_info_dict=artist_info_dict,
                    provided_connection=None)
                preload_success = True
            except Exception as ex:  # noqa: BLE001
                msgproc.log(f"preload_albums failed [{type(ex)}] [{ex}]")
        else:
            msgproc.log("initial_caching skipping preload_albums because "
                        f"start - oldest [{(initial_caching_start - oldest).total_seconds()}] <= "
                        f"max_delta [{preload_max_delta_sec}]")
    if preload_songs_enabled:
        msgproc.log(f"Preloaded [{preload_albums_result.album_count if preload_albums_result else 0}] albums, "
                    "starting song preload")
        oldest = None if counter > 0 else persistence.get_oldest_metadata(table_name=TableName.SONG_METADATA_V1)
        song_initial_count: int = persistence.get_table_count(table_name=TableName.SONG_METADATA_V1)
        msgproc.log(f"initial_caching {TableName.SONG_METADATA_V1.value} "
                    f"current count [{song_initial_count}] "
                    f"oldest [{oldest}]")
        if oldest is None or (initial_caching_start - oldest).total_seconds() > preload_max_delta_sec:
            try:
                preload_songs(counter=counter, preload_albums_result=preload_albums_result, provided_connection=None)
            except Exception as ex:  # noqa: BLE001
                msgproc.log(f"preload_songs failed [{type(ex)}] [{ex}]")
        else:
            msgproc.log("initial_caching skipping preload_songs because "
                        f"start - oldest [{(initial_caching_start - oldest).total_seconds()}] <= "
                        f"max_delta [{preload_max_delta_sec}]")
    preload_elapsed: float = time.time() - preload_start
    if preload_artists_enabled or preload_albums_enabled or preload_songs_enabled:
        msgproc.log(f"initial_caching completed with success [{preload_success}] "
                    f"in [{preload_elapsed:.3f}]")


def maybe_purge_id_cache():
    if config.get_config_param_as_bool(constants.ConfigParam.PURGE_IDENTIFIER_CACHE):
        persistence.purge_id_cache()
