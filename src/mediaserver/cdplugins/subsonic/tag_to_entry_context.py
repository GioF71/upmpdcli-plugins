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

import random
from typing import NamedTuple

import config
import connector_provider
import constants
import request_cache
from msgproc_provider import msgproc
from subsonic_connector.album import Album
from subsonic_connector.album_list import AlbumList
from subsonic_connector.response import Response


class _RandomAlbumListLoadResult(NamedTuple):
    first_load: bool
    random_album_list: list[Album]


class TagToEntryContext:

    def __init__(self):
        self._first_load: bool = True
        self._random_album_list: list[Album] = []
        # we want to use db if preload is active
        # TODO uncomment the following and implement sibling of _load_random_album_list_from_api
        # self._use_db: bool = config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_ALBUMS)

    def msgproc_log(self, msg: str):
        msgproc.log(f"TagToEntryContext {msg}")

    @property
    def random_album_list(self) -> list[Album]:
        verbose: bool = config.get_verbose_logging()
        if verbose:
            self.msgproc_log("random_album_list enter ...")
        if not self._random_album_list or len(self._random_album_list) == 0:
            load_result: _RandomAlbumListLoadResult = self._load_random_album_list(verbose=verbose)
            self._first_load = load_result.first_load
            self._random_album_list = load_result.random_album_list
        if verbose:
            self.msgproc_log(f"random_album_list return a list with [{len(self._random_album_list)}] items")
        return self._random_album_list

    def _load_random_album_list(self, verbose: bool) -> _RandomAlbumListLoadResult:
        # just use api for now
        return self._load_random_album_list_from_api(verbose=verbose)

    def _load_random_album_list_from_api(self, verbose: bool) -> _RandomAlbumListLoadResult:
        # load some random albums
        if verbose:
            self.msgproc_log("_load_random_album_list_from_api (loading) ...")
        res: Response[AlbumList] | None = None
        music_folder_id: str | None = config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID)
        if self._first_load:
            if verbose:
                self.msgproc_log("_load_random_album_list_from_api loading from request cache ...")
            res = request_cache.get_random_album_list(
                size=config.get_items_per_page(),
                musicFolderId=music_folder_id)
        else:
            # don't use cache
            if verbose:
                self.msgproc_log("_load_random_album_list_from_api loading random albums ...")
            res = connector_provider.get().getRandomAlbumList(
                size=config.get_items_per_page(),
                musicFolderId=music_folder_id)
        random_album_list: list[Album] = []
        if res and res.isOk():
            # store.
            res_list: list[Album] = res.getObj().getAlbums()
            random_album_list = list(res_list) if res_list else []
            if (len(random_album_list) > 0 and
                    config.get_config_param_as_bool(constants.ConfigParam.ALLOW_SHUFFLE_RANDOM_ALBUM_FOR_FRONT_PAGE_TAGS)):
                random.shuffle(random_album_list)
        return _RandomAlbumListLoadResult(
            first_load=False,
            random_album_list=random_album_list)
