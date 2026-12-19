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

import secrets
from collections.abc import Callable

import cache_actions
import config
import connector_provider
import constants
import persistence
import request_cache
import subsonic_util
from msgproc_provider import msgproc
from persistence_tuple import ArtistAlbumCoverArt
from retrieved_art import RetrievedArt
from structures import RandomObjectForCoverArt
from subsonic_connector.album import Album
from subsonic_connector.album_list import AlbumList
from subsonic_connector.artist import Artist
from subsonic_connector.list_type import ListType
from subsonic_connector.playlist import Playlist
from subsonic_connector.playlists import Playlists
from subsonic_connector.response import Response
from subsonic_connector.song import Song
from subsonic_connector.starred import Starred
from tag_to_entry_context import TagToEntryContext
from tag_type import TagType


def _get_cover_art_from_res_album_list(
        response: Response[AlbumList],
        random: bool = False) -> RetrievedArt | None:
    if not response or not response.isOk() or len(response.getObj().getAlbums()) == 0:
        return None
    album_list: list[Album] = response.getObj().getAlbums()
    return _get_cover_art_from_album_list(album_list=album_list, random=random)


def _get_cover_art_from_album_list(album_list: list[Album], random: bool = False) -> RetrievedArt | None:
    album_list = _filter_album_without_cover_art(album_list=album_list)
    if not album_list or len(album_list) == 0:
        return None
    select_album: Album = (secrets.choice(album_list) if random else album_list[0])
    return RetrievedArt(obj=select_album)


def _filter_album_without_cover_art(album_list: list[Album] | None) -> list[Album]:
    if not album_list:
        return []
    return [album for album in album_list if album.getCoverArt()]


def _consume_random_object_for_cover_art(tag_to_entry_context: TagToEntryContext | None = None) -> RandomObjectForCoverArt | None:
    def msgproc_log(msg: str):
        msgproc.log(f"_consume_random_object_for_cover_art {msg}")
    if tag_to_entry_context is None:
        msgproc_log("cannot return an album because a context is not available")
        return None
    #random_album_list: list[Album] = tag_to_entry_context.random_album_list
    #msgproc_log(f"Albums available in tagToEntryContext [{len(random_album_list)}] ...")
    # select: Album | None = None
    while (select := tag_to_entry_context.pop_obj()) is not None:
        # does the album have a cover art?
        if select.cover_art is not None:
            msgproc_log(f"consumed object [{select.object_id}] "
                        f"type [{type(select.obj).__name__}] [{select.object_name}]")
            return select
        else:
            msgproc_log(f"skipping album [{select.object_id}] "
                        f"type [{type(select.obj).__name__}] [{select.object_name}] (no cover art)")
    msgproc_log(f"cannot return a [{type(RandomObjectForCoverArt).__name__}] instance")
    return None


def group_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    msgproc.log(f"group_albums_art_retriever tag_to_entry_context is set: [{tag_to_entry_context is not None}]")
    # try in favorites (pick random), if allowed
    allow_fav: bool = config.get_config_param_as_bool(constants.ConfigParam.ALLOW_FAVORITES_FOR_FRONT_PAGE_TAGS)
    art: RetrievedArt | None = favourite_albums_art_retriever() if allow_fav else None
    if art is not None:
        return art
    # else random album from context, if available
    random_obj: RandomObjectForCoverArt | None = _consume_random_object_for_cover_art(tag_to_entry_context=tag_to_entry_context)
    # set RetrievedArt if album is found
    art = RetrievedArt(obj=random_obj.obj) if random_obj is not None else None
    # otherwise fallback to random
    if not art:
        art = random_albums_art_retriever()
    return art


def group_artists_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    # try in favorites (pick random)
    allow_fav: bool = config.get_config_param_as_bool(constants.ConfigParam.ALLOW_FAVORITES_FOR_FRONT_PAGE_TAGS)
    art: RetrievedArt | None = favourite_artist_art_retriever() if allow_fav else None
    # else random album from context, if available
    random_obj: RandomObjectForCoverArt | None = _consume_random_object_for_cover_art(tag_to_entry_context=tag_to_entry_context)
    # set RetrievedArt if album is found
    art = RetrievedArt(obj=random_obj.obj) if random_obj is not None else None
    # otherwise fallback to random
    if not art:
        art = random_albums_art_retriever()
    return art


def group_songs_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    # try in favorites (pick random)
    allow_fav: bool = config.get_config_param_as_bool(constants.ConfigParam.ALLOW_FAVORITES_FOR_FRONT_PAGE_TAGS)
    art: RetrievedArt | None = _art_for_favourite_song(random=True) if allow_fav else None
    # else random album from context, if available
    random_obj: RandomObjectForCoverArt | None = _consume_random_object_for_cover_art(tag_to_entry_context=tag_to_entry_context)
    # set RetrievedArt if album is found
    art = RetrievedArt(obj=random_obj.obj) if random_obj is not None else None
    # else random
    if not art:
        art = random_albums_art_retriever()
    return art


def newest_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    response: Response[AlbumList] = request_cache.get_first_newest_album_list()
    return _get_cover_art_from_res_album_list(response=response, random=False)


def recently_added_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    response: Response[AlbumList] = connector_provider.get().getNewestAlbumList(
        size=1,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    return _get_cover_art_from_res_album_list(response=response)


def random_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    random_obj: RandomObjectForCoverArt | None = _consume_random_object_for_cover_art(tag_to_entry_context=tag_to_entry_context)
    if random_obj is not None:
        return RetrievedArt(obj=random_obj.obj)
    response: Response[AlbumList] = request_cache.get_random_album_list(
        size=config.get_items_per_page(),
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    return _get_cover_art_from_res_album_list(response=response, random=True)


def recently_played_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    response: Response[AlbumList] = connector_provider.get().getAlbumList(
        ltype=ListType.RECENT,
        size=1,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    return _get_cover_art_from_res_album_list(response=response)


def highest_rated_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    response: Response[AlbumList] = connector_provider.get().getAlbumList(
        ltype=ListType.HIGHEST,
        size=1,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    return _get_cover_art_from_res_album_list(response=response)


def most_played_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    response: Response[AlbumList] = connector_provider.get().getAlbumList(
        ltype=ListType.FREQUENT,
        size=1,
        musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
    return _get_cover_art_from_res_album_list(response=response)


def get_album_cover_art_uri_by_artist(artist: Artist, force_save: bool = False) -> str | None:
    # best option, the artist has its coverArt
    artist_cover_art: str | None = subsonic_util.get_artist_cover_art(artist=artist)
    if artist_cover_art:
        return subsonic_util.build_cover_art_url(item_id=artist_cover_art, force_save=force_save)
    # maybe look at the albums if available
    album_list: list[Album] = artist.getAlbumList()
    if config.get_verbose_logging():
        msgproc.log(f"get_album_cover_art_uri_by_artist [{artist.getId()}] [{artist.getName()}] "
                    f"album_list len is [{len(album_list)}]")
    if not album_list:
        album_list = []
    non_appearances: list[Album] = subsonic_util.get_artist_albums_as_appears_on(
        artist_id=artist.getId(),
        album_list=album_list,
        opposite=True)
    appearances: list[Album] = subsonic_util.get_artist_albums_as_appears_on(
        artist_id=artist.getId(),
        album_list=album_list,
        opposite=False)
    if len(non_appearances) > 0:
        subsonic_util.sort_albums_by_date(album_list=non_appearances)
        # take first with a coverArt
        non_appearances_cover_art: str | None = _get_first_cover_art_from_album_list(album_list=non_appearances)
        if non_appearances_cover_art:
            return subsonic_util.build_cover_art_url(item_id=non_appearances_cover_art)
    # fallback into appearances
    if len(appearances) > 0:
        subsonic_util.sort_albums_by_date(album_list=appearances)
        # take first with a coverArt
        appearances_cover_art: str | None = _get_first_cover_art_from_album_list(album_list=appearances)
        if appearances_cover_art:
            return subsonic_util.build_cover_art_url(item_id=appearances_cover_art)
    # otherwise we fallback to other options
    return get_album_cover_art_url_by_artist_id(artist_id=artist.getId())


def get_album_cover_art_by_artist_id(artist_id: str | None, skip_artist_metadata_cache: bool = False) -> str | None:
    def msgproc_log(msg: str):
        msgproc.log(f"get_album_cover_art_by_artist_id {msg}")
    if artist_id is None:
        return None
    verbose: bool = config.get_verbose_logging()
    if verbose:
        msgproc_log(f"for [{artist_id}] skip_artist_metadata_cache [{skip_artist_metadata_cache}]")
    artist_metadata: persistence.ArtistMetadata | None = (persistence.get_artist_metadata(artist_id=artist_id)
                                                          if not skip_artist_metadata_cache
                                                          else None)
    if artist_metadata and artist_metadata.artist_cover_art:
        # found in cache.
        if verbose:
            msgproc_log(f"metadata cache hit for [{artist_id}] -> [{'yes' if artist_metadata else 'no'}]")
        return artist_metadata.artist_cover_art
    # second option is album cover art by artist id table
    album_cover_art_list: list[ArtistAlbumCoverArt] = persistence.get_cover_art_list_by_artist_id(artist_id=artist_id)
    # filter by cover art set
    album_cover_art_list_with_cover: list[ArtistAlbumCoverArt] = list(filter(
        lambda x: x.cover_art,
        album_cover_art_list))
    if len(album_cover_art_list_with_cover) > 0:
        if verbose:
            msgproc_log(f"for [{artist_id}] skip_artist_metadata_cache [{skip_artist_metadata_cache}] "
                        f"found [{len(album_cover_art_list)}] "
                        "using get_cover_art_list_by_artist_id")
        return secrets.choice(album_cover_art_list_with_cover).cover_art
    album_cover_art_list_without_cover: list[ArtistAlbumCoverArt] = list(filter(
            lambda x: x.cover_art is None,
            album_cover_art_list))
    if len(album_cover_art_list_without_cover) > 0:
        # at least we have album id, let's see if we have cover art
        # choose one randomly
        sel_album_without: ArtistAlbumCoverArt = secrets.choice(album_cover_art_list_without_cover)
        return sel_album_without.cover_art
    # if there is precaching, we are finished here.
    if config.get_config_param_as_bool(constants.ConfigParam.PRELOAD_SONGS):
        return None
    # load artist
    if verbose:
        msgproc_log(f"loading artist by id [{artist_id}] ...")
    artist: Artist | None = subsonic_util.try_get_artist(artist_id=artist_id)
    artist_cover_art: str | None = subsonic_util.get_artist_cover_art(artist=artist) if artist else None
    if artist_cover_art:
        # use this!
        if verbose:
            msgproc_log(f"using artist coverArt for artist_id [{artist_id}]")
        return artist_cover_art
    album_list: list[Album] = artist.getAlbumList() if artist else []
    select_album_list: list[Album] = album_list
    # try to avoid "appearances" first
    as_main_artist_album_list: list[Album] = subsonic_util.get_artist_albums_as_appears_on(
        artist_id=artist_id,
        album_list=album_list,
        opposite=True)
    if verbose:
        msgproc_log(f"select_album_list for [{artist_id}] "
                    f"[{artist.getName() if artist else None}] "
                    f"full length [{len(album_list) if album_list else 0}] "
                    f"as main artist only [{len(as_main_artist_album_list)}]")
    if len(as_main_artist_album_list) > 0:
        select_album_list = as_main_artist_album_list
    subsonic_util.sort_albums_by_date(select_album_list)
    select_album: Album | None = _get_first_album_with_cover_art_from_album_list(select_album_list)
    if verbose:
        msgproc_log(f"for artist_id [{artist_id}] "
                    f"select_album [{select_album.getId() if select_album else 'None'}]")
    if select_album:
        cache_actions.on_album(album=select_album)
    return select_album.getCoverArt() if select_album else None


def get_album_cover_art_url_by_artist_id(artist_id: str, skip_artist_metadata_cache: bool = False) -> str | None:
    cover_art: str | None = get_album_cover_art_by_artist_id(
        artist_id=artist_id,
        skip_artist_metadata_cache=skip_artist_metadata_cache)
    return subsonic_util.build_cover_art_url(item_id=cover_art) if cover_art else None


def _get_first_album_with_cover_art_from_album_list(album_list: list[Album]) -> Album | None:
    for album in album_list if album_list else []:
        if album.getCoverArt():
            if config.get_verbose_logging():
                msgproc.log(f"_get_first_album_with_cover_art_from_album_list using album [{album.getId()}] "
                            f"coverArt [{album.getCoverArt()}]")
            return album
    # none found
    return None


def _get_first_cover_art_from_album_list(album_list: list[Album]) -> str | None:
    album: Album | None = _get_first_album_with_cover_art_from_album_list(album_list=album_list)
    return album.getCoverArt() if album else None


def favourite_albums_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    fav: RetrievedArt | None = __favourite_albums_art_retriever()
    return fav if fav else random_albums_art_retriever()


def __favourite_albums_art_retriever() -> RetrievedArt | None:
    response: Response[Starred] = request_cache.get_starred()
    if not response.isOk():
        return None
    album_list: list[Album] = response.getObj().getAlbums()
    return _get_cover_art_from_album_list(album_list=album_list, random=True)


def favourite_artist_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    fav: RetrievedArt | None = _favourite_artist_art_retriever()
    msgproc.log(f"favourite_artist_art_retriever fav found: [{'yes' if fav else 'no'}]")
    return fav if fav is not None else random_albums_art_retriever()


def _favourite_artist_art_retriever() -> RetrievedArt | None:
    verbose: bool = config.get_verbose_logging()
    response: Response[Starred] = request_cache.get_starred()
    if not response.isOk():
        msgproc.log("_favourite_artist_art_retriever no starred artists")
        return None
    artist_list: list[Artist] = response.getObj().getArtists()
    with_id: list[Artist] = list(filter(lambda a: a.getId() is not None, artist_list if artist_list else []))
    select_artist: Artist | None = secrets.choice(with_id) if with_id and len(with_id) > 0 else None
    msgproc.log(f"_favourite_artist_art_retriever select_artist is set: {'yes' if select_artist else 'no'}")
    msgproc.log("_favourite_artist_art_retriever selected artist "
                f"[{select_artist.getId() if select_artist else None}] "
                f"[{select_artist.getName() if select_artist else None}]")
    if not select_artist:
        return None
    msgproc.log("*** new for _favourite_artist_art_retriever ***")
    retrieved_art: RetrievedArt = RetrievedArt(obj=select_artist)
    artist_cover_art: str | None = retrieved_art.obj_cover_art
    #art_url: str = None
    if verbose:
        msgproc.log("_favourite_artist_art_retriever got cover art from artist "
                    f"[{select_artist.getId()}] [{select_artist.getName()}]: "
                    f"[{'yes' if artist_cover_art else 'no'}] "
                    f"-> CoverArt: [{artist_cover_art}]")
    if artist_cover_art is not None:
        msgproc.log(f"_favourite_artist_art_retriever [{select_artist.getId()}] [{select_artist.getName()}] "
                    f"using artist information (best option)")
        return retrieved_art
    # look in cache first
    select_artist_metadata: persistence.ArtistMetadata | None = persistence.get_artist_metadata(artist_id=select_artist.getId())
    if select_artist_metadata and select_artist_metadata.artist_cover_art:
        msgproc.log(f"_favourite_artist_art_retriever [{select_artist.getId()}] [{select_artist.getName()}] "
                    f"using artist metadata (second best option)")
        return RetrievedArt(obj=select_artist_metadata)
    # last chance, load artist, get albums, then select one
    msgproc.log(f"_favourite_artist_art_retriever [{select_artist.getId()}] [{select_artist.getName()}] "
                f"loading artist, worst option")
    return RetrievedArt(obj=select_artist)


def favourite_song_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    fav: RetrievedArt | None = _favourite_song_retriever()
    return fav if fav else random_albums_art_retriever()


def _favourite_song_retriever() -> RetrievedArt | None:
    return _art_for_favourite_song(random=True)


def _art_for_favourite_song(random: bool = False) -> RetrievedArt | None:
    response: Response[Starred] = request_cache.get_starred()
    if not response.isOk():
        return None
    song_list: list[Song] = response.getObj().getSongs()
    if not song_list or len(song_list) == 0:
        return None
    select_song: Song = secrets.choice(song_list) if random else song_list[0]
    return RetrievedArt(obj=select_song)


def playlists_art_retriever(tag_to_entry_context: TagToEntryContext | None = None) -> RetrievedArt | None:
    response: Response[Playlists] = request_cache.get_playlists()
    if not response.isOk():
        msgproc.log("playlists_art_retriever - cannot get playlists")
        return None
    playlist_list: list[Playlist] = response.getObj().getPlaylists()
    if not playlist_list or len(playlist_list) == 0:
        msgproc.log("playlists_art_retriever - no playlists")
        return None
    select_playlist: Playlist = secrets.choice(playlist_list)
    if not select_playlist:
        msgproc.log("playlists_art_retriever - no playlist selected")
        return None
    return RetrievedArt(obj=select_playlist)


def execute_art_retriever(
        tag: TagType,
        context: TagToEntryContext | None = None) -> RetrievedArt | None:
    tagname: str = tag.tag_name
    if tagname in __tag_art_retriever_dict:
        try:
            return __tag_art_retriever_dict[tagname](context)
        except Exception as ex:  # noqa: BLE001
            msgproc.log(f"Cannot retrieve art for tag [{tagname}] [{type(ex)}] [{ex}]")


__tag_art_retriever_dict: dict[str, Callable[[TagToEntryContext | None], RetrievedArt | None]] = {
    TagType.ALBUMS.tag_name: group_albums_art_retriever,
    TagType.ARTIST_ROLES.tag_name: group_artists_art_retriever,
    TagType.ARTISTS.tag_name: group_artists_art_retriever,
    TagType.SONGS.tag_name: group_songs_art_retriever,
    TagType.RECENTLY_ADDED_ALBUMS.tag_name: recently_added_albums_art_retriever,
    TagType.ALPHABETICAL_BY_NAME_ALBUMS.tag_name: random_albums_art_retriever,
    TagType.ALPHABETICAL_BY_ARTIST_ALBUMS.tag_name: random_albums_art_retriever,
    TagType.NEWEST_ALBUMS.tag_name: newest_albums_art_retriever,
    TagType.OLDEST_ALBUMS.tag_name: random_albums_art_retriever,
    TagType.RECENTLY_PLAYED_ALBUMS.tag_name: recently_played_albums_art_retriever,
    TagType.HIGHEST_RATED_ALBUMS.tag_name: highest_rated_albums_art_retriever,
    TagType.FAVORITE_ALBUMS.tag_name: favourite_albums_art_retriever,
    TagType.MOST_PLAYED_ALBUMS.tag_name: most_played_albums_art_retriever,
    TagType.RANDOM.tag_name: random_albums_art_retriever,
    TagType.ALBUM_BROWSER.tag_name: random_albums_art_retriever,
    TagType.RANDOM_SONGS_LIST.tag_name: random_albums_art_retriever,
    TagType.GENRES.tag_name: random_albums_art_retriever,
    TagType.ALL_ARTISTS.tag_name: random_albums_art_retriever,
    TagType.ALL_ARTISTS_UNSORTED.tag_name: random_albums_art_retriever,
    TagType.ALL_ARTISTS_INDEXED.tag_name: random_albums_art_retriever,
    TagType.FAVORITE_ARTISTS.tag_name: favourite_artist_art_retriever,
    TagType.PLAYLISTS.tag_name: playlists_art_retriever,
    TagType.FAVORITE_SONGS.tag_name: favourite_song_retriever,
    TagType.FAVORITE_SONGS_LIST.tag_name: favourite_song_retriever,
    TagType.RECENTLY_PLAYED_SONGS.tag_name: recently_played_albums_art_retriever,
    TagType.DUPLICATE_ALBUMS_BY_TITLE.tag_name: random_albums_art_retriever,
    TagType.DUPLICATE_ALBUMS_BY_TITLE_VERSION.tag_name: random_albums_art_retriever
}
