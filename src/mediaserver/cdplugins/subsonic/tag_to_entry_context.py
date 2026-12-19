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

import config
import connector_provider
import constants
import persistence
import subsonic_util
from album_metadata import AlbumMetadata
from msgproc_provider import msgproc
from structures import RandomObjectForCoverArt
from subsonic_connector.album import Album
from subsonic_connector.album_list import AlbumList
from subsonic_connector.response import Response


class TagToEntryContext:

    def __init__(self):
        self._random_obj_list: list[RandomObjectForCoverArt] = []

    def msgproc_log(self, msg: str):
        msgproc.log(f"TagToEntryContext {msg}")

    def pop_obj(self) -> RandomObjectForCoverArt | None:
        album_list: list[RandomObjectForCoverArt] = self._random_albums
        if album_list is None or len(album_list) == 0:
            # nothing is available
            return None
        # pop first
        select: RandomObjectForCoverArt = album_list.pop()
        return select

    @property
    def _random_albums(self) -> list[RandomObjectForCoverArt]:
        verbose: bool = config.get_verbose_logging()
        if verbose:
            self.msgproc_log("_random_albums enter ...")
        if not self._random_obj_list or len(self._random_obj_list) == 0:
            # reload
            self._random_obj_list = self._load_random_obj_list(verbose=verbose)
        if verbose:
            self.msgproc_log(f"_random_albums return a list with [{len(self._random_obj_list)}] items")
        return self._random_obj_list

    def _load_random_obj_list(self, verbose: bool) -> list[RandomObjectForCoverArt]:
        cnt: int = config.get_items_per_page()
        res: list[RandomObjectForCoverArt] = []
        # try with persistence first
        md_list: list[AlbumMetadata] = persistence.get_random_albums_with_cover_art(album_count=config.get_items_per_page())
        self.msgproc_log(f"_load_random_obj_list got [{len(md_list)}] from database")
        res.extend([RandomObjectForCoverArt(
            obj=x,
            object_name=x.album_name,
            object_id=x.album_id,
            cover_art=x.album_cover_art)
            for x in md_list])
        # need more? use api and try to load some more
        if len(res) < cnt:
            album_id_set: set[str] = {x.object_id for x in res}
            # load some more via api
            # we might use "cnt - len(res)" as count parameter, but as there might be duplicates, we will still
            # try to extract "cnt" random albums again avoiding duplicates
            # anyway, this path is unlikely to be used
            self.msgproc_log(f"_load_random_obj_list we need [{cnt - len(res)}] more using api ...")
            api_list: list[Album] = self._load_random_album_list_from_api(verbose=verbose, count=cnt)
            for album in api_list:
                if album.getId() not in album_id_set:
                    # ok to add
                    res.append(RandomObjectForCoverArt(
                        obj=album,
                        object_name=subsonic_util.get_album_name(album),
                        object_id=album.getId(),
                        cover_art=album.getCoverArt()))
                    album_id_set.add(album.getId())
                else:
                    # log
                    self.msgproc_log(f"duplicate album coming from api [{album.getId()}]")
            self.msgproc_log(f"_load_random_obj_list got [{len(api_list)}] from api")
        return res

    def _load_random_album_list_from_api(self, count: int, verbose: bool) -> list[Album]:
        # load some random albums
        if verbose:
            self.msgproc_log("_load_random_album_list_from_api (loading) ...")
        res: Response[AlbumList] | None = None
        music_folder_id: str | None = config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID)
        # don't use cache
        if verbose:
            self.msgproc_log("_load_random_album_list_from_api loading random albums ...")
        res = connector_provider.get().getRandomAlbumList(
            size=count,
            musicFolderId=music_folder_id)
        random_album_list: list[Album] = []
        if res and res.isOk():
            # store.
            res_list: list[Album] = res.getObj().getAlbums()
            random_album_list = list(res_list) if res_list else []
        return random_album_list
