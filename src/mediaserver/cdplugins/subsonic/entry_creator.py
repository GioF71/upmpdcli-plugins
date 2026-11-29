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

import os
from typing import Any

import upmpdmeta
import upmplgutils

import album_util
import art_retriever
import audio_codec
import cache_actions
import codec
import config
import connector_provider
import constants
import identifier_util
import persistence
import subsonic_util
import upnp_util
from album_metadata import AlbumMetadata
from album_util import (
    AlbumTracks,
    MultiCodecAlbum,
    get_album_base_path,
    get_album_year_str,
    get_dir_from_path,
    get_last_path_element,
    has_year,
    strip_codec_from_album,
)
from element_type import ElementType
from item_identifier import ItemIdentifier
from item_identifier_key import ItemIdentifierKey
from metadata_model import AlbumMetadataModel
from msgproc_provider import msgproc
from option_key import OptionKey
from option_util import get_option
from retrieved_art import RetrievedArt
from song_metadata import SongMetadata
from subsonic_connector.album import Album
from subsonic_connector.album_list import AlbumList
from subsonic_connector.artist import Artist
from subsonic_connector.artist_list_item import ArtistListItem
from subsonic_connector.genre import Genre
from subsonic_connector.list_type import ListType
from subsonic_connector.playlist import Playlist
from subsonic_connector.playlist_entry import PlaylistEntry
from subsonic_connector.response import Response
from subsonic_connector.song import Song


def genre_artist_to_entry(
        objid,
        genre: str,
        artist_id: str,
        artist_name: str,
        album_cover_art: str | None = None) -> dict[str, Any]:
    msgproc.log(f"genre_artist_to_entry genre:[{genre}] artist_id:[{artist_id}] artist_name:[{artist_name}]")
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.GENRE_ARTIST.element_name,
        artist_id)
    identifier.set(ItemIdentifierKey.GENRE_NAME, genre)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry = upmplgutils.direntry(
        id,
        objid,
        artist_name)
    if artist_id:
        entry: dict[str, Any] = artist_to_entry_raw(
            objid=objid,
            artist_id=artist_id,
            artist_entry_name=artist_name,
            album_cover_art=album_cover_art)
    return entry


def album_to_navigable_entry(
        objid,
        album: Album,
        album_metadata: AlbumMetadata | None = None,
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    album_entry_name: str = subsonic_util.get_album_name(album)
    album_metadata = cache_actions.on_album(album=album, album_metadata=album_metadata)
    album_quality_badge: str | None = album_metadata.quality_badge if album_metadata else None
    album_lossless_status: str | None = album_metadata.get_value(AlbumMetadataModel.ALBUM_LOSSLESS_STATUS) if album_metadata else None
    album_avg_bitrate: int | None = album_metadata.get_value(AlbumMetadataModel.ALBUM_AVERAGE_BITRATE) if album_metadata else None
    if (
        album_quality_badge is not None
        and album_lossless_status is not None
        and album_avg_bitrate is not None
        and audio_codec.get_lossless_status_by_value(v=album_lossless_status) != audio_codec.LosslessStatus.LOSSLESS
    ):
        # for lossy, we want to add bitrate to the quality badge
        album_quality_badge = f"{album_quality_badge}@{album_avg_bitrate}kb/s)"
    # explicit?
    album_entry_name = subsonic_util.append_explicit_if_needed(album_entry_name, album)
    album_date_for_sorting: str = subsonic_util.get_album_date_for_sorting(album)
    if config.get_config_param_as_bool(constants.ConfigParam.DUMP_ALBUM_SORTABLE_DATE):
        msgproc.log(f"Album [{album.getId()}] [{subsonic_util.get_album_name(album)}] "
                    f"by [{subsonic_util.get_album_display_artist(album=album)}] "
                    f"Sortable Date [{album_date_for_sorting}]")
    prepend_number: int = get_option(options=options, option_key=OptionKey.PREPEND_ENTRY_NUMBER_IN_ALBUM_TITLE)
    if prepend_number:
        album_entry_name = f"[{prepend_number:02}] {album_entry_name}"
    artist: str | None = subsonic_util.get_album_display_artist(album=album)
    identifier: ItemIdentifier = ItemIdentifier(ElementType.NAVIGABLE_ALBUM.element_name, album.getId())
    # ask to skip artist?
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    if has_year(album):
        if config.get_config_param_as_bool(constants.ConfigParam.APPEND_YEAR_TO_ALBUM_CONTAINER):
            album_entry_name = f"{album_entry_name} [{get_album_year_str(album)}]"
    else:
        msgproc.log(f"Cannot find year for album [{album.getId()}] "
                    f"[{subsonic_util.get_album_name(album)}] by "
                    f"[{subsonic_util.get_album_display_artist(album=album)}]")
    # append genre if allowed
    album_entry_name = subsonic_util.append_genre_to_artist_entry_name_if_allowed(
        entry_name=album_entry_name,
        album=album,
        config_getter=(lambda: config.get_config_param_as_bool(constants.ConfigParam.ALLOW_GENRE_IN_ALBUM_CONTAINER)),
        album_metadata=album_metadata)
    album_entry_name = subsonic_util.append_album_badge_to_album_title(
        current_albumtitle=album_entry_name,
        album_quality_badge=album_quality_badge,
        album_entry_type=constants.AlbumEntryType.ALBUM_CONTAINER,
        is_search_result=False)
    album_version: str | None = subsonic_util.get_album_version(album)
    album_entry_name = subsonic_util.append_album_version_to_album_title(
        current_album_name=album_entry_name,
        clean_album_name=subsonic_util.get_album_name(album),
        album_version=album_version,
        album_entry_type=constants.AlbumEntryType.ALBUM_CONTAINER,
        is_search_result=False)
    append_artist: bool = (config.get_config_param_as_bool(
                           constants.ConfigParam.ALLOW_APPEND_ARTIST_IN_ALBUM_CONTAINER) and
                           get_option(options=options, option_key=OptionKey.APPEND_ARTIST_IN_ALBUM_TITLE))
    if append_artist and (artist is not None and len(artist) > 0):
        album_entry_name = f"{album_entry_name} - {artist}"
    entry_title: str = album_entry_name
    if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ALBUM_MBID_IN_ALBUM_CONTAINER):
        # available here?
        album_mbid: str | None = subsonic_util.get_album_musicbrainz_id(album)
        if album_mbid:
            if config.get_config_param_as_bool(constants.ConfigParam.DUMP_ACTION_ON_MB_ALBUM_CACHE):
                msgproc.log(f"Album album_mbid for [{album.getId()}] -> [{album_mbid}]")
            # display it if requested
            if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ALBUM_MB_ID_AS_PLACEHOLDER):
                entry_title = f"{entry_title} [mb]"
            else:
                entry_title = f"{entry_title} [mb:{album_mbid}]"
    # anomalies
    show_album_genre_information(
        album=album,
        album_metadata=album_metadata)
    entry: dict[str, Any] = upmplgutils.direntry(
        id=id,
        pid=objid,
        title=entry_title,
        artist=artist)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_QUALITY, album_quality_badge, entry)
    subsonic_util.set_album_metadata(
        album_metadata=album_metadata,
        target=entry)
    upnp_util.set_album_art_from_uri(
        album_art_uri=RetrievedArt(obj=album).art_url,
        target=entry)
    upnp_util.set_album_id(album.getId(), entry)
    if config.get_config_param_as_bool(constants.ConfigParam.SET_CLASS_TO_ALBUM_FOR_NAVIGABLE_ALBUM):
        upnp_util.set_class_album(entry)
    else:
        upnp_util.set_class(upnp_class="object.container", target=entry)
    return entry


def show_album_genre_information(
        album: Album,
        album_metadata: AlbumMetadata | None = None):
    if not config.get_config_param_as_bool(constants.ConfigParam.DUMP_ALBUM_GENRE):
        return
    genre_list: list[str] = subsonic_util.get_album_genres(album=album, album_metadata=album_metadata)
    if not genre_list or len(genre_list) == 0:
        msgproc.log(f"WARN: Album [{album.getId()}] [{subsonic_util.get_album_name(album)}] "
                    f"by [{subsonic_util.get_album_display_artist(album=album)}] has no genres")
    else:
        msgproc.log(f"Album [{album.getId()}] [{subsonic_util.get_album_name(album)}] by "
                    f"[{subsonic_util.get_album_display_artist(album=album)}] "
                    f"has genres [{genre_list}]")


def genre_to_entry(
        objid,
        current_genre: Genre) -> dict[str, Any]:
    verbose: bool = config.get_verbose_logging()
    genre_name: str = current_genre.getName()
    genre_retrieved_art: RetrievedArt | None = None
    genre_art: str | None = None
    genre_art_url: str | None = None
    # first, query the db
    album_metadata: AlbumMetadata | None = persistence.get_random_album_by_genre(genre_name=genre_name)
    if album_metadata:
        if verbose:
            msgproc.log("genre_to_entry got from db "
                        f"album_id [{album_metadata.album_id}] "
                        f"cover_art [{album_metadata.album_cover_art}]")
        genre_retrieved_art = RetrievedArt(obj=album_metadata)
        genre_art = genre_retrieved_art.obj_cover_art
        genre_art_url = genre_retrieved_art.art_url
    if (not genre_art and
            config.get_config_param_as_bool(constants.ConfigParam.GENRE_VIEW_SEARCH_ALBUMS_FOR_COVER_ART)):
        # load up to 5 albums
        res: Response[AlbumList] = connector_provider.get().getAlbumList(
            ltype=ListType.BY_GENRE,
            genre=genre_name,
            size=5,
            musicFolderId=config.get_config_param_as_str(constants.ConfigParam.MUSIC_FOLDER_ID))
        if not res or not res.isOk():
            msgproc.log(f"Cannot get albums by genre [{genre_name}]")
        album_list: AlbumList | None = res.getObj()
        msgproc.log(f"Loaded [{len(album_list.getAlbums()) if album_list and album_list.getAlbums() else 0}] "
                    f"albums for genre [{genre_name}]")
        if album_list and len(album_list.getAlbums()) > 0:
            # look for one with a cover art
            album: Album
            for album in album_list.getAlbums():
                if not album.getCoverArt():
                    continue
                # keep track of selected genre_art
                genre_art = album.getCoverArt()
                genre_art_url = RetrievedArt(obj=album).art_url
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.GENRE.element_name,
        current_genre.getName())
    id: str = identifier_util.create_objid(
        objid,
        identifier_util.create_id_from_identifier(identifier))
    entry = upmplgutils.direntry(id, objid, genre_name)
    upnp_util.set_album_art_from_uri(genre_art_url, entry)
    return entry


def maybe_append_roles(entry_name: str, artist: Artist | ArtistListItem) -> str:
    if config.get_config_param_as_bool(constants.ConfigParam.APPEND_ROLES_TO_ARTIST):
        artist_roles: list[str] = subsonic_util.get_artist_roles(artist=artist)
        disp: list[str] = list(map(subsonic_util.name_key_to_display, artist_roles))
        return f"{entry_name} [{', '.join(disp)}]"
    else:
        return entry_name


def artist_to_entry(
        objid,
        artist: Artist | ArtistListItem,
        entry_name: str | None = None,
        cover_art: str | None = None,
        additional_identifier_properties: dict[ItemIdentifierKey, Any] | None = None,
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    verbose: bool = config.get_verbose_logging()
    # reload cover art if not set
    cover_art = cover_art if cover_art else subsonic_util.get_artist_cover_art(artist)
    artist_roles: list[str] = subsonic_util.get_artist_roles(artist=artist) if isinstance(artist, Artist) else []
    if verbose:
        msgproc.log(f"artist_to_entry artist [{artist.getId()}] [{artist.getName()}] -> "
                    f"roles [{artist_roles}] "
                    f"coverArt [{cover_art}]")
    select_artist_entry_name: str = entry_name if entry_name else maybe_append_roles(artist.getName(), artist)
    artist_entry: dict[str, Any] = artist_to_entry_raw(
        objid=objid,
        artist_id=artist.getId(),
        artist_entry_name=select_artist_entry_name,
        artist_cover_art=cover_art,
        additional_identifier_properties=additional_identifier_properties,
        options=options)
    subsonic_util.set_artist_metadata(artist=artist, target=artist_entry)
    return artist_entry


def artist_to_entry_raw(
        objid,
        artist_id: str,
        artist_entry_name: str,
        artist_cover_art: str | None = None,
        album_cover_art: str | None = None,
        additional_identifier_properties: dict[ItemIdentifierKey, Any] | None = None,
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    def msgproc_log(msg: str):
        msgproc.log(f"artist_to_entry_raw {msg}")
    verbose: bool = config.get_verbose_logging()
    skip_art: bool = get_option(options=options, option_key=OptionKey.SKIP_ART)
    if verbose:
        msgproc_log(f"artist_id [{artist_id}] [{artist_entry_name}] "
                    f"artist_cover_art [{artist_cover_art}] "
                    f"album_cover_art [{album_cover_art}] "
                    f"skip_art [{skip_art}]")
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.ARTIST.element_name,
        artist_id)
    k: ItemIdentifierKey
    for k, v in additional_identifier_properties.items() if additional_identifier_properties else {}.items():
        msgproc.log(f"Adding [{k}]: [{v}]")
        identifier.set(k, v)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = upmplgutils.direntry(id=id, pid=objid, title=artist_entry_name)
    album_art_uri: str | None = (subsonic_util.build_cover_art_url(item_id=artist_cover_art)
                                 if artist_cover_art is not None
                                 else None)
    if verbose:
        msgproc_log(f"for artist_id [{artist_id}] [{artist_entry_name}] -> "
                    f"artist_cover_art [{artist_cover_art}]")
    if not album_art_uri and (not skip_art and artist_id):
        # first we try in the cache ...
        if verbose:
            msgproc_log(f"retrieving cover art for artist_id [{artist_id}] in metadata cache ...")
        artist_metadata: persistence.ArtistMetadata | None = persistence.get_artist_metadata(artist_id=artist_id)
        if artist_metadata is not None and artist_metadata.artist_cover_art is not None:
            if verbose:
                msgproc_log(f"artist_id [{artist_id}] "
                            f"metadata item found -> cover_art [{artist_metadata.artist_cover_art}]")
            album_art_uri = RetrievedArt(obj=artist_metadata).art_url
            if verbose:
                msgproc_log(f"artist_id [{artist_id}] -> album_art_uri [{album_art_uri}]")
            if verbose:
                msgproc_log(f"found cached cover_art for artist_id [{artist_id}] -> "
                            f"[{artist_metadata.artist_cover_art}] -> "
                            f"album_art_uri [{album_art_uri}]")
        else:
            # was the function argument album_cover_art provided?
            if album_cover_art:
                if verbose:
                    msgproc_log(f"for artist_id [{artist_id}] "
                                f"we are using album cover art [{album_cover_art}] ...")
                    album_art_uri = subsonic_util.build_cover_art_url(item_id=album_cover_art)
            else:
                # find art from albums
                if verbose:
                    msgproc_log("retrieving cover art for "
                                f"artist_id [{artist_id}] from albums, this is slow ...")
                album_art_uri = art_retriever.get_album_cover_art_url_by_artist_id(artist_id)
    if album_art_uri:
        upnp_util.set_album_art_from_uri(
            album_art_uri=album_art_uri,
            target=entry)
    upnp_util.set_class_artist(entry)
    subsonic_util.set_artist_metadata_by_artist_id(
        artist_id=artist_id,
        target=entry)
    return entry


def artist_initial_to_entry(
        objid,
        artist_initial: str) -> dict[str, Any]:
    encoded_artist_initial: str = codec.base64_encode(artist_initial)
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.ARTIST_BY_INITIAL.element_name,
        encoded_artist_initial)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = upmplgutils.direntry(id, objid, artist_initial)
    return entry


def build_intermediate_url(track_id: str, suffix: str | None) -> str:
    verbose: bool = config.get_verbose_logging()
    enable_track_intermediate_url: bool = config.get_config_param_as_bool(constants.ConfigParam.ENABLE_TRACK_INTERMEDIATE_URL)
    if verbose:
        msgproc.log(f"build_intermediate_url enable_track_intermediate_url [{enable_track_intermediate_url}] "
                    f"track_id [{track_id}] "
                    f"suffix [{suffix}] "
                    f"transcode_format [{config.get_transcode_codec()}] "
                    f"transcode max bitrate [{config.get_transcode_max_bitrate()}]")
    if enable_track_intermediate_url:
        http_host_port = os.environ["UPMPD_HTTPHOSTPORT"]
        url = (f"http://{http_host_port}/{constants.PluginConstant.PLUGIN_NAME.value}"
               f"/track/version/1/trackId/{track_id}")
        if config.get_config_param_as_bool(constants.ConfigParam.LOG_INTERMEDIATE_URL):
            msgproc.log(f"intermediate_url for track_id {track_id} -> [{url}]")
        return url
    else:
        tr_format: str | None = config.get_transcode_codec()
        tr_bitrate: int | None = config.get_transcode_max_bitrate()
        if tr_format is not None and suffix is not None and tr_format.lower() == suffix.lower():
            # same suffix, avoid transcoding
            if verbose:
                msgproc.log(f"build_intermediate_url transcoding skipped because "
                            f"transcoding suffix is [{suffix}] "
                            f"and transcoding format is [{tr_format}]")
            tr_format = None
            tr_bitrate = None
        return connector_provider.get().buildSongUrl(
            song_id=track_id,
            format=tr_format,
            max_bitrate=tr_bitrate)


def set_song_quality_flags(song: Song | PlaylistEntry, entry: dict[str, Any]):
    verbose: bool = config.get_verbose_logging()
    # declaring channel count, bit depth, sample rate and bit rate
    cc: int | None = 2
    bd: int | None = 0
    sr: int | None = 0
    br: int | None = 0
    mimetype: str | None = ""
    cc = subsonic_util.get_song_channel_count(song=song)
    upnp_util.set_channel_count(cc, entry)
    bd = subsonic_util.get_song_bit_depth(song=song)
    sr = subsonic_util.get_song_sampling_rate(song=song)
    upnp_util.set_sample_rate(sr, entry)
    # will transcoding be applied?
    tr_format: str | None = config.get_transcode_codec()
    tr_bitrate: int | None = config.get_transcode_max_bitrate()
    song_suffix: str | None = song.getSuffix()
    transcoding_applies: bool = (tr_format is not None and
                                    song_suffix is not None and
                                    tr_format.lower() != song_suffix.lower())
    if verbose:
        msgproc.log(f"set_song_quality_flags transcoding applies [{transcoding_applies}] "
                    f"song_suffix [{song.getSuffix()}] "
                    f"tr_format [{tr_format}] -> "
                    f"[{transcoding_applies}]")
    if transcoding_applies:
        # transcoding applies
        # we set values from transcoding configuration
        if tr_bitrate is not None:
            br = tr_bitrate
        upnp_util.set_bit_rate(tr_bitrate, entry)
        # set bitdepth
        tr_bitdepth: int | None = constants.get_default_bitdepth_by_codec(tr_format) if tr_format else None
        if verbose:
            msgproc.log(f"set_song_quality_flags tr_bitdepth for [{tr_format}] -> [{tr_bitdepth}]")
        # update bd with tr_bitdepth if meaningful
        bd = tr_bitdepth if tr_bitdepth else bd
        upnp_util.set_bit_depth(bd, entry)
        # guess mime type from suffx
        guessed_mimetype: str | None = subsonic_util.get_mime_type_from_extension(tr_format) if tr_format else None
        if verbose:
            msgproc.log(f"set_song_quality_flags guessed_mimetype from tr_format [{tr_format}]: [{guessed_mimetype}]")
        mimetype = guessed_mimetype
        upnp_util.set_mimetype(mimetype, entry)
    else:
        # transcoding does not apply
        upnp_util.set_bit_depth(bd, entry)
        sbr: Any = song.getBitRate()
        if sbr is not None:
            br = int(sbr)
        upnp_util.set_bit_rate(br, entry)
        # mime type from song itself
        mimetype = song.getContentType()
        upnp_util.set_mimetype(mimetype, entry)
        # size is known
        upnp_util.set_size(subsonic_util.get_song_size(song=song) if song else None, entry)


def song_to_entry(
        objid,
        song: Song,
        force_cover_art_save: bool = False,
        options: dict[str, Any] | None = None) -> dict:
    verbose: bool = config.get_verbose_logging()
    entry = {}
    identifier: ItemIdentifier = ItemIdentifier(ElementType.SONG.element_name, song.getId())
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry['id'] = id
    entry['pid'] = song.getId()
    upnp_util.set_class_music_track(entry)
    suffix: str | None = song.getSuffix()
    song_uri: str = build_intermediate_url(track_id=song.getId(), suffix=suffix)
    entry['uri'] = song_uri
    title: str | None = song.getTitle()
    multi_codec_album: MultiCodecAlbum = get_option(options=options, option_key=OptionKey.MULTI_CODEC_ALBUM)
    if (MultiCodecAlbum.YES == multi_codec_album and
        config.get_config_param_as_bool(constants.ConfigParam.ALLOW_BLACKLIST_CODEC_IN_SONG) and
            (suffix is not None and suffix.lower() not in config.get_whitelist_codecs())):
        title = f"{title} [{song.getSuffix()}]"
    upnp_util.set_track_title(title, entry)
    entry['tp'] = 'it'
    entry['discnumber'] = song.getDiscNumber()
    track_num: int | None = song.getTrack()
    force_track_number: int = get_option(options=options, option_key=OptionKey.FORCE_TRACK_NUMBER)
    if force_track_number:
        track_num = force_track_number
    upnp_util.set_track_number(track_num, entry)
    upnp_util.set_artist(subsonic_util.get_song_display_artist(song=song), entry)
    song_album_artist: str | None = subsonic_util.get_song_display_album_artist(song=song)
    if (song_album_artist and
            config.get_config_param_as_bool(constants.ConfigParam.ALLOW_SONG_DIDL_ALBUMARTIST)):
        if verbose:
            msgproc.log(f"Setting didlfrag with [{song_album_artist}] ...")
        upnp_util.set_didlfrag(
            didlfrag=upnp_util.build_didlfrag(
                key="upnp:artist",
                role="AlbumArtist",
                value=song_album_artist),
            target=entry)
    entry['upnp:album'] = song.getAlbum()
    entry['upnp:genre'] = song.getGenre()
    album_art_uri: str | None = subsonic_util.build_cover_art_url(
        item_id=song.getCoverArt(),
        force_save=force_cover_art_save)
    upnp_util.set_album_art_from_uri(album_art_uri=album_art_uri, target=entry)
    if duration := song.getDuration():
        entry["duration"] = str(duration)
    set_song_quality_flags(song=song, entry=entry)
    if verbose:
        msgproc.log(f"song_to_entry song id [{song.getId()}] -> [{entry}]")
    subsonic_util.set_song_metadata(
        song=song,
        target=entry)
    return entry


def playlist_to_entry(
        objid,
        playlist: Playlist) -> dict[str, Any]:
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.PLAYLIST.element_name,
        playlist.getId())
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry = upmplgutils.direntry(id, objid, playlist.getName())
    art_uri: str | None = RetrievedArt(obj=playlist).art_url
    upnp_util.set_album_art_from_uri(album_art_uri=art_uri, target=entry)
    upnp_util.set_class_playlist_container(target=entry)
    return entry


def album_to_entry(
        objid,
        album: Album,
        album_metadata: AlbumMetadata | None = None,
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    def msgproc_log(msg: str):
        msgproc.log(f"album_to_entry {msg}")
    verbose: bool = config.get_verbose_logging()
    # get/update metadata
    # this won't necessarily load album so that we have tracks available
    album_metadata = cache_actions.on_album(album=album, album_metadata=album_metadata)
    is_search_result: bool = get_option(options=options, option_key=OptionKey.SEARCH_RESULT)
    title: str = subsonic_util.get_album_name(album)
    album_version: str | None = subsonic_util.get_album_version(album)
    album_quality_badge: str | None = album_metadata.quality_badge if album_metadata else None
    any_lossy: bool = album_metadata.get_value(AlbumMetadataModel.ALBUM_LOSSLESS_STATUS) in [
            audio_codec.LosslessStatus.LOSSY.value,
            audio_codec.LosslessStatus.MIXED.value] if album_metadata else False
    lossless_status: str | None = album_metadata.get_value(AlbumMetadataModel.ALBUM_LOSSLESS_STATUS) if album_metadata else None
    msgproc_log(f"album [{album.getId()}] "
                f"lossless status [{lossless_status}] "
                f"any_lossy [{any_lossy}]")
    # explicit?
    title = subsonic_util.append_explicit_if_needed(title, album)
    append_artist: bool = (config.get_config_param_as_bool(
                           constants.ConfigParam.ALLOW_APPEND_ARTIST_IN_ALBUM_VIEW) and
                           get_option(options=options, option_key=OptionKey.APPEND_ARTIST_IN_ALBUM_TITLE)
                           if not is_search_result
                           else config.get_config_param_as_bool(constants.ConfigParam.ALLOW_APPEND_ARTIST_IN_SEARCH_RES))
    if append_artist:
        display_artist: str | None = subsonic_util.get_album_display_artist(album=album)
        if display_artist:
            title = f"{display_artist} - {title}"
    prepend_number: int = get_option(options=options, option_key=OptionKey.PREPEND_ENTRY_NUMBER_IN_ALBUM_TITLE)
    if prepend_number:
        title = f"[{prepend_number:02}] {title}"
    append_year: bool = (config.get_config_param_as_bool(constants.ConfigParam.APPEND_YEAR_TO_ALBUM_SEARCH_RES)
                         if is_search_result
                         else config.get_config_param_as_bool(constants.ConfigParam.APPEND_YEAR_TO_ALBUM_VIEW))
    if append_year and has_year(album):
        title = f"{title} [{get_album_year_str(album)}]"
    append_codecs_to_album: bool = config.get_config_param_as_bool(constants.ConfigParam.APPEND_CODECS_TO_ALBUM)
    if verbose:
        msgproc_log(f"append_codecs_to_album [{append_codecs_to_album}]")
    if append_codecs_to_album:
        msgproc_log(f"for album_id: [{album.getId()}] "
                    f"badge [{album_quality_badge if album_quality_badge else 'not available'}] "
                    "processing songs ...")
        # load album
        suffix_list: list[str] = []
        # try on db first
        loaded_songs_from_db: dict[str, list[SongMetadata]] = persistence.load_album_song_metadata_list(album_id_list=[album.getId()])
        loaded: bool = len(loaded_songs_from_db.get(album.getId(), [])) > 0
        version_count: int = 1
        msgproc_log(f"loaded from db: [{len(loaded_songs_from_db.get(album.getId(), []))}] songs")
        if loaded:
            song_metadata_list: list[SongMetadata] = loaded_songs_from_db.get(album.getId(), [])
            suffix_list = [x.song_suffix.lower() for x in song_metadata_list]
            creator: album_util.CodecSetByPathCreator = album_util.CodecSetByPathCreator()
            curr_md_song: SongMetadata
            for curr_md_song in song_metadata_list:
                creator.push(path=curr_md_song.song_path, suffix=curr_md_song.song_suffix)
            version_count = len(creator.codec_set_by_path.keys())
        else:
            # we use api here
            get_album_tracks_result: subsonic_util.GetAlbumTracksResult = subsonic_util.get_album_tracks(
                album_id=album.getId(),
                album=album)
            album_tracks: AlbumTracks | None = get_album_tracks_result.tracks if get_album_tracks_result else None
            song_list: list[Song] = album_tracks.getSongList() if album_tracks else []
            suffix_list = [x.getSuffix().lower() for x in song_list]
            version_count = album_tracks.getAlbumVersionCount() > 1 if album_tracks else 1
        # show version count if version count > 1
        if version_count > 1:
            title = f"{title} [{version_count} versions]"
        # work on codecs
        codecs: list[str] = []
        whitelist_count: int = 0
        blacklist_count: int = 0
        suffix: str
        for suffix in suffix_list:
            if suffix not in codecs:
                codecs.append(suffix)
                if suffix not in config.get_whitelist_codecs():
                    blacklist_count += 1
                else:
                    whitelist_count += 1
        # show or not?
        all_whitelisted: bool = len(codecs) == whitelist_count
        show_codecs: bool = len(codecs) > 1 or not all_whitelisted
        msgproc_log(f"codecs [{codecs}] all_whitelisted [{all_whitelisted}] -> show [{show_codecs}]")
        if show_codecs:
            codecs.sort()
            if len(codecs) == 1:
                title = strip_codec_from_album(title, set(codecs))
            codecs_str: str = ",".join(codecs)
            # add codecs if more than one or there is no quality_badge
            if (len(codecs) > 1) or (not album_quality_badge or len(album_quality_badge) == 0):
                title = f"{title} [{codecs_str}]"
    # set badge
    if any_lossy:
        # add bitrate to quality badge
        avg_bitrate: int | None = album_metadata.get_value(AlbumMetadataModel.ALBUM_AVERAGE_BITRATE) if album_metadata else None
        if avg_bitrate is not None:
            album_quality_badge = f"{album_quality_badge}@{avg_bitrate}kb/s)"
    title = subsonic_util.append_album_badge_to_album_title(
        current_albumtitle=title,
        album_quality_badge=album_quality_badge,
        album_entry_type=constants.AlbumEntryType.ALBUM_VIEW,
        is_search_result=is_search_result)
    title = subsonic_util.append_album_version_to_album_title(
        current_album_name=title,
        clean_album_name=subsonic_util.get_album_name(album),
        album_version=album_version,
        album_entry_type=constants.AlbumEntryType.ALBUM_VIEW,
        is_search_result=is_search_result)
    # musicbrainz?
    album_mbid: str | None = subsonic_util.get_album_musicbrainz_id(album)
    if verbose:
        msgproc_log(f"album [{album.getId()}] "
                    f"qbadge [{album_quality_badge}] "
                    f"with album_mbid [{album_mbid}] "
                    f"title [{subsonic_util.get_album_name(album)}] "
                    f"by [{subsonic_util.get_album_display_artist(album=album)}]")
    show_mbid: bool = config.get_config_param_as_bool(
        constants.ConfigParam.SHOW_ALBUM_MBID_IN_ALBUM_SEARCH_RES
        if is_search_result
        else constants.ConfigParam.SHOW_ALBUM_MBID_IN_ALBUM_VIEW)
    if album_mbid and show_mbid:
        if config.get_config_param_as_bool(constants.ConfigParam.SHOW_ARTIST_MB_ID_AS_PLACEHOLDER):
            title = f"{title} [mb]"
        else:
            title = f"{title} [{album_mbid}]"
    artist: str | None = subsonic_util.get_album_display_artist(album=album)
    identifier: ItemIdentifier = ItemIdentifier(ElementType.ALBUM.element_name, album.getId())
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry: dict[str, Any] = upmplgutils.direntry(id, objid, title=title, artist=artist)
    didl_fragment: str = ""
    # add album artist
    if config.get_config_param_as_bool(constants.ConfigParam.SET_ALBUM_ARTIST_ROLE_ALBUMARTIST) and artist:
        didl_fragment += upnp_util.build_didlfrag(key="upnp:artist", role="albumartist", value=artist)
    if didl_fragment:
        upnp_util.set_didlfrag(didlfrag=didl_fragment, target=entry)
    # we save the cover art even if it's already there
    cover_art_url: str | None = subsonic_util.build_cover_art_url(item_id=album.getCoverArt(), force_save=True)
    upnp_util.set_album_art_from_uri(cover_art_url, entry)
    upnp_util.set_album_id(album.getId(), entry)
    upnp_util.set_artist(artist=subsonic_util.get_album_display_artist(album=album), target=entry)
    upnp_util.set_date_from_album(album=album, target=entry)
    upnp_util.set_class_album(entry)
    upnp_util.set_upmpd_meta(upmpdmeta.UpMpdMeta.ALBUM_QUALITY, album_quality_badge, entry)
    # do we have album gain?
    album_replay_gain: float | None = subsonic_util.get_album_replaygain(song_list=album.getSongs())
    if verbose:
        msgproc_log(f"album [{album.getId()}] replay gain [{album_replay_gain}]")
    subsonic_util.set_album_metadata(
        album_metadata=album_metadata,
        target=entry)
    return entry


def _load_album_version_tracks(
        album: Album,
        album_version_path: str) -> list[Song]:
    track_list: list[Song] = []
    current_song: Song
    for current_song in album.getSongs():
        song_path: str = get_dir_from_path(current_song.getPath())
        song_path = get_album_base_path(song_path)
        if album_version_path == song_path:
            track_list.append(current_song)
    return track_list


def album_id_to_album_focus(
        objid,
        album: Album) -> dict[str, Any]:
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.ALBUM_FOCUS.element_name,
        album.getId())
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    art_uri = RetrievedArt(obj=album).art_url
    entry = upmplgutils.direntry(id, objid, "Focus")
    upnp_util.set_album_art_from_uri(album_art_uri=art_uri, target=entry)
    return entry


def artist_id_to_artist_focus(
        objid,
        artist_id: str) -> dict[str, Any]:
    identifier: ItemIdentifier = ItemIdentifier(
        ElementType.ARTIST_FOCUS.element_name,
        artist_id)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    entry = upmplgutils.direntry(id, objid, "Focus")
    return entry


def album_version_to_entry(
        objid,
        current_album: Album,
        version_number: int,
        album_version_path: str,
        codec_set: set[str]) -> dict[str, Any]:
    identifier: ItemIdentifier = ItemIdentifier(ElementType.ALBUM_VERSION.element_name, current_album.getId())
    avp_encoded: str = codec.base64_encode(album_version_path)
    identifier.set(ItemIdentifierKey.ALBUM_VERSION_PATH_BASE64, avp_encoded)
    id: str = identifier_util.create_objid(
        objid=objid,
        id=identifier_util.create_id_from_identifier(identifier))
    title: str = f"Version #{version_number}"
    if (config.get_config_param_as_bool(constants.ConfigParam.APPEND_YEAR_TO_ALBUM_VIEW) and
            has_year(current_album)):
        title = f"{title} [{get_album_year_str(current_album)}]"
    codecs_str: str = ",".join(codec_set)
    title = f"{title} [{codecs_str}]"
    last_path: str = get_last_path_element(album_version_path)
    title = f"{title} [{last_path}]"
    # album badge on the list of tracks
    track_list: list[Song] = _load_album_version_tracks(
        album=current_album,
        album_version_path=album_version_path)
    album_quality_badge: str | None = subsonic_util.calc_song_list_quality_badge(song_list=track_list)
    msgproc.log(f"album_version_to_entry album [{current_album.getId()}] -> badge [{album_quality_badge}]")
    if album_quality_badge:
        title = f"{title} [{album_quality_badge}]"
        msgproc.log(f"album_version_to_entry title [{title}]")
    artist = subsonic_util.get_album_display_artist(album=current_album)
    entry: dict[str, Any] = upmplgutils.direntry(id, objid, title=title, artist=artist)
    current_album_cover_art: str | None = subsonic_util.build_cover_art_url(item_id=current_album.getCoverArt())
    upnp_util.set_album_art_from_uri(current_album_cover_art, entry)
    upnp_util.set_class_album(entry)
    return entry
