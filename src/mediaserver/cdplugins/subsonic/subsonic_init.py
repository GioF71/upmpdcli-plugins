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
import config
import connector_provider
import constants
import metadata_converter
import persistence
import subsonic_util
from album_metadata import AlbumMetadata, album_metadata_equals
from album_property_key import (
    AlbumPropertyKey,
    AlbumPropertyKeyOccurrence,
    get_filtered_enabled_album_property_key_list,
)
from artist_from_album import ArtistFromAlbum, album_artists_equals
from artist_metadata import ArtistMetadata, artist_metadata_equals
from disc_title import DiscTitle, disc_list_equals
from element_type import ElementType
from metadata_model import AlbumMetadataModel
from msgproc_provider import msgproc
from song_info import SongInfo
from song_metadata import SongMetadata, song_metadata_equals
from structures import SongArtist, SongArtistType, SongContributor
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
        enabled_album_property_key_list: tuple[AlbumPropertyKey, ...] = config.get_enabled_album_property_key_list()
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
    album_metadata: AlbumMetadata | None
    album_comment: str | None
    album_properties: dict[str, list[Any]]


class PreloadAlbumsResult:

    def __init__(self):
        self.__albums: dict[str, PreloadedAlbum] = {}
        self.__new_albums: set[str] = set()

    def add_album(self, album: PreloadedAlbum, new_album: bool):
        self.__albums[album.album_id] = album
        if new_album:
            self.__new_albums.add(album.album_id)

    def get_album(self, album_id: str) -> PreloadedAlbum | None:
        return self.__albums.get(album_id, None)

    def in_new_albums(self, album_id: str) -> bool:
        return album_id in self.__new_albums

    @property
    def album_count(self) -> int:
        return len(self.__albums)

    @property
    def new_album_count(self) -> int:
        return len(self.__new_albums)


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
    verbose: bool = config.get_verbose_logging()
    dump_api_elapsed: bool = config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_DUMP_API_ELAPSED)
    preload_verbose_logging: bool = (verbose and
                                     config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_VERBOSE_LOGGING))
    start: float = time.time()
    full_scan_every: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_FULL_SCAN_EVERY)
    is_full: bool = counter % full_scan_every == 0
    msgproc_log(f"counter [{counter}] full scan every [{full_scan_every}] -> full [{is_full}]")
    if not is_full and preload_albums_result.new_album_count == 0:
        # nothing to do
        msgproc_log("no new albums for a partial scan, nothing to do")
        return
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
    enabled_album_property_keys: set[str] = {x.property_key for x in config.get_enabled_album_property_key_list()}
    iteration_count: int = 0
    all_song_id_list: list[str] = []
    while True:
        api_start: float = time.time()
        res: SearchResult = connector_provider.get().search(
            query="",
            songCount=req_count,
            songOffset=song_offset,
            artistCount=0,
            albumCount=0,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        api_elapsed: float = time.time() - api_start
        iteration_count += 1
        res_song_list: list[Song] = res.getSongs()
        song_id_list: list[str] = [x.getId() for x in res_song_list]
        if dump_api_elapsed:
            msgproc_log(f"API call: {api_elapsed:.3f} seconds for [{len(song_id_list)}] songs")
        all_song_id_list.extend(song_id_list)
        retrieved: int = len(res_song_list)
        connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
        # load existing data in single queries
        song_md_dict: dict[str, SongMetadata] = persistence.get_song_metadata_dict(song_id_list=song_id_list, connection=connection)
        song_album_artists_dict: dict[str, list[persistence.SongAlbumArtistEntry]] = persistence.get_song_album_artists_dict(song_id_list=song_id_list, connection=connection)
        song_artists_dict: dict[str, list[persistence.SongArtistEntry]] = persistence.get_song_artists_dict(song_id_list=song_id_list, connection=connection)
        song_contributors_dict: dict[str, list[persistence.SongContributorEntry]] = persistence.get_song_contributors_dict(song_id_list=song_id_list, connection=connection)
        if verbose:
            msgproc_log(f"loaded [{len(song_md_dict)}] song metadata records")
            msgproc_log(f"loaded [{len(song_album_artists_dict)}] song album artists records")
            msgproc_log(f"loaded [{len(song_artists_dict)}] song artists records")
            msgproc_log(f"loaded [{len(song_contributors_dict)}] song contributors records")
        cnt: int = 0
        for song in res_song_list:
            if not is_full and not preload_albums_result.in_new_albums(song.getAlbumId()):
                # skip pre-existing album
                continue
            existing_song_metadata: SongMetadata | None = song_md_dict.get(song.getId())
            preloaded_album: PreloadedAlbum | None = preload_albums_result.get_album(song.getAlbumId()) if preload_albums_result else None
            album_exists: bool = song.getAlbumId() in album_id_set
            if not album_exists and song.getAlbumId() not in missing_album_id_set:
                album_md: AlbumMetadata | None = preloaded_album.album_metadata if preloaded_album else None
                if album_md is None:
                    # try loading as the last resort
                    msgproc_log(f"actually loading album_metadata for album_id [{song.getAlbumId()}] ...")
                    album_md = persistence.get_album_metadata(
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
                updated_song_metadata: SongMetadata | None = metadata_converter.build_song_metadata(song=song)
                if not song_metadata_equals(existing_song_metadata, updated_song_metadata):
                    if verbose:
                        msgproc_log(f"song_id [{song.getId()}] metadata changed, saving ...")
                    _, song_save_mode = persistence.save_song_metadata(
                        song_metadata=updated_song_metadata,
                        existing_song_metadata=existing_song_metadata,
                        force_insert=existing_song_metadata is None,
                        context="preload",
                        connection=connection,
                        do_commit=False)
                else:
                    if verbose:
                        msgproc_log(f"no changes for song_id [{song.getId()}] not saving ...")
                    # mark as updated anyway for now
                    song_save_mode = persistence.SaveMode.UPDATED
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
            song_album_artist_list: list[SongArtist] = subsonic_util.get_song_artists_by_type(
                    song=song,
                    song_artist_type=SongArtistType.SONG_ALBUM_ARTIST)
            if not persistence.song_album_artists_equals(song_album_artist_list, song_album_artists_dict.get(song.getId(), [])):
                if verbose:
                    msgproc_log(f"updating song album artists for song [{song.getId()}]")
                persistence.save_song_album_artist_list(
                    song_id=song.getId(),
                    album_id=song.getAlbumId(),
                    song_album_artist_list=song_album_artist_list,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update song album artists for song [{song.getId()}]")
            song_artist_list: list[SongArtist] = subsonic_util.get_song_artists_by_type(
                    song=song,
                    song_artist_type=SongArtistType.SONG_ARTIST)
            if not persistence.song_artists_equals(song_artist_list, song_artists_dict.get(song.getId(), [])):
                if verbose:
                    msgproc_log(f"updating song artists for song [{song.getId()}]")
                persistence.save_song_artist_list(
                    song_id=song.getId(),
                    album_id=song.getAlbumId(),
                    song_artist_list=song_artist_list,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update song artists for song [{song.getId()}]")
            song_contributor_list: list[SongContributor] = subsonic_util.get_song_contributors(song=song, include_song_artist=False)
            if not persistence.song_contributors_equals(song_contributor_list, song_contributors_dict.get(song.getId(), [])):
                if verbose:
                    msgproc_log(f"updating song contributors for song [{song.getId()}]")
                persistence.save_song_contributor_list(
                    song_id=song.getId(),
                    album_id=song.getAlbumId(),
                    song_contributor_list=song_contributor_list,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update song contributors for song [{song.getId()}]")
            loaded_list: list[Song] = get_loaded_song_list(loaded_by_album_id=loaded_by_album_id, album_id=song.getAlbumId())
            loaded_list.append(song)
            curr_album_song_count: int = (song_count_by_album_id[song.getAlbumId()] + 1
                                          if song.getAlbumId() in song_count_by_album_id else 1)
            song_count_by_album_id[song.getAlbumId()] = curr_album_song_count
            if preloaded_album and preloaded_album.song_count == curr_album_song_count:
                # song count for album complete, actions?
                # about time to get album_metadata
                completed_album_preloaded: PreloadedAlbum | None = preload_albums_result.get_album(preloaded_album.album_id)
                album_metadata: AlbumMetadata | None = completed_album_preloaded.album_metadata if completed_album_preloaded else None
                if album_metadata is None:
                    # try loading as the last resort
                    msgproc_log(f"actually loading album_metadata for completed album_id [{song.getAlbumId()}] ...")
                    album_metadata = persistence.get_album_metadata(
                        album_id=preloaded_album.album_id,
                        connection=connection)
                # album metadata: preserve previous comment value
                previous_album_comment: str | None = album_metadata.album_comment if album_metadata is not None else ""
                # should definitely exist
                # we might want to update album_metadata with information we can collect now that we have tracks
                # but before we use album_metadata for mappings (like groupings)
                pre_update_dict: dict[AlbumMetadataModel, Any] = {}
                # we recalculate album_comment
                album_comment: str | None = subsonic_util.calc_album_comment(song_list=loaded_list)
                if album_metadata is not None and album_comment != preloaded_album.album_comment:
                    album_metadata.set_value(album_metadata_model=AlbumMetadataModel.ALBUM_COMMENT, value=album_comment)
                    if album_comment != previous_album_comment:
                        if verbose:
                            msgproc_log(f"updating album comment for album_id [{preloaded_album.album_id}] "
                                        f"from [{preloaded_album.album_comment}] to [{album_comment}]")
                        pre_update_dict[AlbumMetadataModel.ALBUM_COMMENT] = album_comment
                # others to be recalculated?
                # we update album_metadata on db if any value is different
                # conditions for an update?
                # update if pre_update_dict has at least one key
                if len(pre_update_dict) > 0:
                    if verbose:
                        msgproc_log(f"updating album_metadata for album_id [{preloaded_album.album_id}] "
                                    f"with values [{pre_update_dict}]")
                    persistence.update_album_metadata_table(
                        album_id=song.getAlbumId(),
                        values=pre_update_dict,
                        connection=connection,
                        do_commit=False)
                else:
                    if verbose:
                        msgproc_log(f"no need to update album_metadata for album_id [{preloaded_album.album_id}]")
                # build album properties using songs
                album_properties: dict[str, list[Any]] = subsonic_util.build_album_properties_from_songs(
                    album=preloaded_album.album,
                    song_list=loaded_list,
                    album_metadata=album_metadata,
                    enabled_album_property_keys=enabled_album_property_keys)
                # filter album properties based on keys in the enumerated AlbumPropertyKey
                album_properties = {k: v for k, v in album_properties.items() if k in [x.property_key for x in AlbumPropertyKey]}
                existing_album_properties: dict[str, list[Any]] = (
                    completed_album_preloaded.album_properties
                    if completed_album_preloaded is not None else {})
                if not persistence.album_properties_contained(
                        album_id=preloaded_album.album_id,
                        album_properties=album_properties,
                        album_properties_dict={preloaded_album.album_id: existing_album_properties}):
                    if verbose:
                        msgproc_log(f"updating album properties for album_id [{preloaded_album.album_id}]")
                    persistence.save_album_properties(
                        album_id=song.getAlbumId(),
                        properties=album_properties,
                        connection=connection,
                        do_commit=False)
                else:
                    if verbose:
                        msgproc_log(f"no need to update album properties for album_id [{preloaded_album.album_id}]")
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
                if album_metadata is not None:
                    upd_dict = {
                        model: value
                        for model, value in upd_dict.items()
                        if album_metadata.get_value(model) != value
                    }
                if len(upd_dict) > 0:
                    if verbose:
                        msgproc_log(f"updating album metadata for album_id [{preloaded_album.album_id}] "
                                    f"with values [{upd_dict}]")
                    persistence.update_album_metadata_table(
                        album_id=song.getAlbumId(),
                        values=upd_dict,
                        connection=connection,
                        do_commit=False)
                    # we are finished with this album,
                    # so we don't need to update the local "album_metadata" variable anymore
                    # it's on db so available for next use
                else:
                    if verbose:
                        msgproc_log(f"no need to update album metadata for album_id [{preloaded_album.album_id}]")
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
            album_count: int = preload_albums_result.album_count if is_full else preload_albums_result.new_album_count
            msgproc_log(f"stored [{total_stored}] "
                        f"ins:[{insert_count}] "
                        f"upd:[{update_count}] "
                        f"skp:[{skip_count}] "
                        f"completed albums [{matched_album_count}/{album_count}]")
        if (retrieved < req_count):
            # finished.
            break
        song_offset += retrieved
    # pruning phase
    ext_connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
    if is_full:
        count_before_prune: int = persistence.get_table_count(
            table_name=TableName.ALBUM_METADATA_V1,
            connection=ext_connection)
        prune_count: int = persistence.delete_song_metadata_not_in(
            song_id_list=all_song_id_list,
            connection=ext_connection,
            do_commit=False)
    # commit latest cleanup operations, if any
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
    artist_metadata: ArtistMetadata
    artist_id: str
    artist_musicbrainz_id: str | None


def preload_albums(
        counter: int,
        artist_info_dict: dict[str, _PreloadArtistsResultEntry],
        provided_connection: sqlite3.Connection | None = None) -> PreloadAlbumsResult:
    def msgproc_log(msg: str):
        msgproc.log(f"preload_albums {msg}")
    verbose: bool = config.get_verbose_logging()
    dump_api_elapsed: bool = config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_DUMP_API_ELAPSED)
    msgproc_log(f"starting with counter = [{counter}] ...")
    result: PreloadAlbumsResult = PreloadAlbumsResult()
    preload_verbose_logging: bool = (verbose and config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_VERBOSE_LOGGING))
    start: float = time.time()
    album_offset: int = 0
    total_stored: int = 0
    req_count: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_SEARCH_SIZE)
    log_every: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_LOG_EVERY_N_SEARCHES)
    insert_count: int = 0
    update_count: int = 0
    iteration_count: int = 0
    enabled_album_property_keys: set[str] = {x.property_key for x in config.get_enabled_album_property_key_list()}
    # this will be needed for pruning
    all_album_id_list: list[str] = []
    while True:
        api_start: float = time.time()
        res: SearchResult = connector_provider.get().search(
            query="",
            albumCount=req_count,
            albumOffset=album_offset,
            artistCount=0,
            songCount=0,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        api_elapsed: float = time.time() - api_start
        res_album_list: list[Album] = res.getAlbums()
        album_id_list: list[str] = [x.getId() for x in res_album_list]
        if dump_api_elapsed:
            msgproc_log(f"API call: {api_elapsed:.3f} seconds for [{len(album_id_list)}] albums")
        all_album_id_list.extend(album_id_list)
        connection: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
        # msgproc_log(f"loading data structures albums for [{len(album_id_list)}] albums ...")
        # load album metadata in one query
        album_md_dict: dict[str, AlbumMetadata] = persistence.get_album_metadata_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_md_dict)}] album metadata records")
        # load album properties in one query
        album_properties_dict: dict[str, dict[str, list[Any]]] = persistence.get_album_properties_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_properties_dict)}] album property lists")
        # load album properties in one query
        album_artists_dict: dict[str, list[ArtistFromAlbum]] = persistence.get_album_artists_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_artists_dict)}] album artists")
        # load album genres in one query
        album_genres_dict: dict[str, list[str]] = persistence.get_album_genres_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_genres_dict)}] album genres")
        # load album disc titles in one query
        album_discs_dict: dict[str, list[DiscTitle]] = persistence.get_album_discs_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_discs_dict)}] album disc titles")
        # load album moods in one query
        album_moods_dict: dict[str, list[str]] = persistence.get_album_moods_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_moods_dict)}] album moods")
        # load album release types in one query
        album_release_types_dict: dict[str, list[str]] = persistence.get_album_release_types_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_release_types_dict)}] album release types")
        # load album record labels in one query
        album_record_labels_dict: dict[str, list[str]] = persistence.get_album_record_labels_dict(album_id_list=album_id_list, connection=connection)
        # msgproc_log(f"loaded [{len(album_record_labels_dict)}] album record labels")
        # msgproc_log(f"loaded data structures for [{len(album_id_list)}] albums")
        if verbose:
            msgproc_log(f"loaded [{len(album_md_dict)}] album metadata records")
            msgproc_log(f"loaded [{len(album_properties_dict)}] album property lists")
            msgproc_log(f"loaded [{len(album_artists_dict)}] album artists")
            msgproc_log(f"loaded [{len(album_genres_dict)}] album genres")
            msgproc_log(f"loaded [{len(album_discs_dict)}] album disc titles")
            msgproc_log(f"loaded [{len(album_moods_dict)}] album moods")
            msgproc_log(f"loaded [{len(album_release_types_dict)}] album release types")
            msgproc_log(f"loaded [{len(album_record_labels_dict)}] album record labels")
        iteration_count += 1
        retrieved: int = len(res.getAlbums())
        for cnt, album in enumerate(res_album_list, start=1):
            album_metadata: AlbumMetadata | None = None
            if preload_verbose_logging:
                msgproc_log(f"for [{album.getId()}] "
                            f"[{cnt}] of [{retrieved}] ([{cnt + album_offset}])...")
            album_artists_lst: list[dict[str, Any]] = album.getItem().getListByName(constants.ItemKey.ALBUM_ARTISTS.value, [])
            has_album_artist: bool = album_artists_lst is not None and len(album_artists_lst) > 0
            if has_album_artist:
                msgproc_log(f"WARNING album [{album.getId()}] "
                            f"has [{constants.ItemKey.ALBUM_ARTISTS.value}] unexpectedly")
            current_album_metadata: persistence.AlbumMetadata | None = album_md_dict.get(album.getId())
            song_save_mode: persistence.SaveMode | None = None
            album_record_labels: list[str] = subsonic_util.get_album_record_label_names(album=album)
            album_moods: list[str] = subsonic_util.get_album_moods(album=album)
            release_types: list[str] = subsonic_util.get_album_release_types(
                album=album,
                print_function=lambda x: msgproc.log(x)).types
            album_groupings: list[str] = subsonic_util.get_album_groupings(
                album=album,
                album_metadata=current_album_metadata)
            album_artist_list: list[ArtistFromAlbum] = subsonic_util.get_artists_from_album(album=album)
            album_discs: list[DiscTitle] = subsonic_util.get_disc_titles_from_album(album=album)
            album_genres: list[str] = subsonic_util.get_album_genres(
                album=album,
                album_metadata=current_album_metadata)
            try:
                # reload if album md was not found
                if current_album_metadata is None:
                    current_album_metadata = persistence.get_album_metadata(
                        album_id=album.getId(),
                        connection=connection)
                # keep track of existing if available
                existing_album_metadata: AlbumMetadata | None = current_album_metadata
                album_metadata = metadata_converter.build_album_metadata(
                        album=album,
                        current_metadata=current_album_metadata,
                        album_record_labels=album_record_labels,
                        album_moods=album_moods,
                        release_types=release_types,
                        album_groupings=album_groupings,
                        album_discs=album_discs,
                        album_genres=album_genres)
                # anything else to save here, using previously loaded information?
                album_artist_id: str | None = album.getArtistId()
                artist_info: _PreloadArtistsResultEntry | None = (artist_info_dict.get(album_artist_id, None)
                                                                  if album_artist_id else None)
                artist_mb_id: str | None = artist_info.artist_musicbrainz_id if artist_info else None
                album_metadata.set_value(album_metadata_model=AlbumMetadataModel.ALBUM_ARTIST_MB_ID, value=artist_mb_id)
                if not album_metadata_equals(existing_album_metadata, album_metadata):
                    if verbose:
                        msgproc_log(f"Update needed for album [{album.getId()}]")
                    _, song_save_mode = persistence.save_album_metadata(
                        album_metadata=album_metadata,
                        existing_album_metadata=existing_album_metadata,
                        context="preload",
                        connection=connection,
                        do_commit=False)
                else:
                    if verbose:
                        msgproc_log(f"no need to update album [{album.getId()}]")
                    # mark as updated anyway for now
                    song_save_mode = persistence.SaveMode.UPDATED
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
                album_metadata=album_metadata,
                album_record_labels=album_record_labels,
                album_moods=album_moods,
                release_types=release_types,
                album_groupings=album_groupings,
                album_artists=album_artist_list,
                album_genres=album_genres,
                enabled_album_property_keys=enabled_album_property_keys)
            # save properties if relevant
            if not persistence.album_properties_contained(
                    album_id=album.getId(),
                    album_properties=album_properties,
                    album_properties_dict=album_properties_dict):
                if verbose:
                    msgproc_log(f"updating album properties for album_id [{album.getId()}]")
                persistence.save_album_properties(
                    album_id=album.getId(),
                    properties=album_properties,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update album properties for album_id [{album.getId()}]")
            # update album artists
            aar: int = 0
            if not album_artists_equals(album_artist_list, album_artists_dict.get(album.getId(), [])):
                if verbose:
                    msgproc_log(f"updating album artists for album_id [{album.getId()}]")
                aar = persistence.update_album_artists(
                    album_id=album.getId(),
                    album_artists=album_artist_list,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update album artists for album_id [{album.getId()}]")
            # update album discs
            ad: int = 0
            existing_album_discs: list[DiscTitle] | None = album_discs_dict.get(album.getId())
            if not disc_list_equals(album_discs, album_discs_dict.get(album.getId())):
                if verbose:
                    msgproc_log(f"updating album discs for album_id [{album.getId()}] [{existing_album_discs}] -> [{album_discs}]")
                ad = persistence.update_album_discs(
                    album_id=album.getId(),
                    album_discs=album_discs,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update album discs for album_id [{album.getId()}]")
            # genres
            ag: int = 0
            if not subsonic_util.genre_list_equals(album_genres, album_genres_dict.get(album.getId(), [])):
                if verbose:
                    msgproc_log(f"updating album genres for album_id [{album.getId()}]")
                ag = persistence.update_album_genres(
                        album_id=album.getId(),
                        album_genres=album_genres,
                        connection=connection,
                        do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update album genres for album_id [{album.getId()}]")
            # record_labels
            arl: int = 0
            if not subsonic_util.record_label_list_equals(album_record_labels, album_record_labels_dict.get(album.getId(), [])):
                if verbose:
                    msgproc_log(f"updating album record labels for album_id [{album.getId()}]")
                arl = persistence.update_album_record_labels(
                    album_id=album.getId(),
                    album_record_labels=album_record_labels,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update album record labels for album_id [{album.getId()}]")
            # moods
            am: int = 0
            if not subsonic_util.mood_list_equals(album_moods, album_moods_dict.get(album.getId(), [])):
                if verbose:
                    msgproc_log(f"updating album moods for album_id [{album.getId()}]")
                am = persistence.update_album_moods(
                    album_id=album.getId(),
                    album_moods=album_moods,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update album moods for album_id [{album.getId()}]")
            # release_types
            art: int = 0
            if not subsonic_util.release_type_list_equals(release_types, album_release_types_dict.get(album.getId(), [])):
                if verbose:
                    msgproc_log(f"updating album release types for album_id [{album.getId()}]")
                art = persistence.update_album_release_types(
                    album_id=album.getId(),
                    album_release_types=release_types,
                    connection=connection,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"no need to update album release types for album_id [{album.getId()}]")
            result.add_album(
                album=PreloadedAlbum(
                    album_id=album.getId(),
                    song_count=album.getSongCount(),
                    album=album,
                    album_metadata=album_metadata,
                    album_comment=album_metadata.album_comment if album_metadata else None,
                    album_properties=album_properties),
                new_album=song_save_mode == persistence.SaveMode.INSERTED)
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
    prune_count: int = persistence.delete_album_metadata_not_in(
        album_id_list=all_album_id_list,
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
    verbose: bool = config.get_verbose_logging()
    dump_api_elapsed: bool = config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_DUMP_API_ELAPSED)
    res: dict[str, _PreloadArtistsResultEntry] = {}
    msgproc_log(f"starting with counter = [{counter}] ...")
    start: float = time.time()
    msgproc_log("connection created ...")
    artist_offset: int = 0
    total_stored: int = 0
    req_count: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_SEARCH_SIZE)
    log_every: int = config.get_config_param_as_int(constants.ConfigParam.PRELOAD_LOG_EVERY_N_SEARCHES)
    iteration_count: int = 0
    all_artist_id_list: list[str] = []
    while True:
        api_start: float = time.time()
        search_res: SearchResult = connector_provider.get().search(
            query="",
            artistCount=req_count,
            artistOffset=artist_offset,
            albumCount=0,
            songCount=0,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        api_elapsed: float = time.time() - api_start
        artist_list: list[Artist] = search_res.getArtists()
        iteration_count += 1
        retrieved: int = len(artist_list)
        all_artist_id_list.extend([x.getId() for x in artist_list])
        artist_id_list: list[str] = list({x.getId() for x in artist_list})
        if dump_api_elapsed:
            msgproc_log(f"API call: {api_elapsed:.3f} seconds for [{len(artist_id_list)}] albums")
        cn: sqlite3.Connection = persistence.get_working_connection(provided=provided_connection)
        existing_artist_metadata_dict: dict[str, ArtistMetadata] = persistence.get_artist_metadata_dict(artist_id_list=artist_id_list)
        existing_artist_role_dict: dict[str, list[str]] = persistence.get_artist_roles_dict(artist_id_list=artist_id_list)
        if verbose:
            msgproc_log(f"loaded [{len(existing_artist_metadata_dict)}] {ArtistMetadata.__name__}")
        for artist in artist_list:
            artist_name: str = artist.getName()
            if artist_name is None or len(artist_name) == 0:
                msgproc_log(f"*** WARN *** Artist [{artist.getId()}] has empty name!")
            artist_sort_name: str | None = subsonic_util.get_artist_sort_name(artist=artist)
            if artist_sort_name is None or len(artist_sort_name) == 0:
                msgproc_log(f"*** WARN *** Artist [{artist.getId()}] has empty sort name!")
            artist_roles: list[str] = subsonic_util.get_artist_roles(artist=artist)
            existing_metadata: ArtistMetadata | None = existing_artist_metadata_dict.get(artist.getId())
            if verbose:
                msgproc_log(f"for artist_id [{artist.getId()}] "
                            f"existing_metadata is available [{existing_metadata is not None}]")
            artist_metadata: persistence.ArtistMetadata = metadata_converter.build_artist_metadata(artist=artist)
            # only save if needed
            if existing_metadata is None or not artist_metadata_equals(artist_metadata, existing_metadata):
                if verbose:
                    msgproc_log(f"Updating artist_metadata for [{artist.getId()}]")
                artist_metadata = persistence.save_artist_metadata(
                    artist_metadata=artist_metadata,
                    connection=cn,
                    existing_metadata=existing_metadata,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"No need for updating artist_metadata for [{artist.getId()}]")
            # update artist roles only when needed
            curr_roles: list[str] | None = existing_artist_role_dict.get(artist.getId(), [])
            if len(curr_roles) == 0:
                msgproc_log(f"Artist [{artist.getId()}] [{artist.getName()}] has no roles!")
            if set(curr_roles) != set(artist_roles):
                if verbose:
                    msgproc_log(f"artist_id [{artist.getId()}] updating artist roles [{curr_roles}] to [{artist_roles}]")
                persistence.update_artist_roles(
                    artist_id=artist.getId(),
                    artist_roles=artist_roles,
                    connection=cn,
                    do_commit=False)
            else:
                if verbose:
                    msgproc_log(f"artist_id [{artist.getId()}] no change for artist roles [{artist_roles}]")
            res[artist.getId()] = _PreloadArtistsResultEntry(
                artist_metadata=artist_metadata,
                artist_id=artist.getId(),
                artist_musicbrainz_id=subsonic_util.get_artist_musicbrainz_id(artist=artist))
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
    prune_count: int = persistence.delete_artist_metadata_not_in(all_artist_id_list, connection=connection, do_commit=False)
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
    yield_msec: float = float(yield_msec_int) / 1000.0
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
